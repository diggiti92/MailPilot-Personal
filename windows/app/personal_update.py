# SPDX-License-Identifier: AGPL-3.0-only
"""Signed GitHub Releases updates for MailPilot Personal on Windows.

The GitHub repository is a mirror, not a signing authority. No mailbox,
GitHub accounts or authentication tokens are needed by this module.
"""
import base64
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


REPO = 'https://github.com/diggiti92/MailPilot-Personal'
FEED = REPO + '/releases/latest/download/update-v1.json'
PUBLIC_KEY = ('MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEY8suYrebdxdqSMV3LxfikeOF3w++'
              'LH9UCyJwB/s3CKHPNEWhXTCWx4N2ARU2iRSKJ2Du+MflO37NQzFaW7UawA==')
_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
MAX_METADATA = 24 * 1024
MAX_INSTALLER = 250 * 1024 * 1024
CHUNK = 256 * 1024


class InvalidUpdate(ValueError):
    """Do not show network errors, user paths or CDN request strings in the UI."""


class Cancelled(Exception):
    pass


def version_number(text):
    if not isinstance(text, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}', text):
        raise InvalidUpdate()
    return tuple(map(int, text.split('.')))


@dataclass(frozen=True)
class Release:
    version: str
    name: str
    size: int
    digest: str

    @property
    def url(self):
        return f'{REPO}/releases/download/v{self.version}/{self.name}'


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise InvalidUpdate()
    return result


def verify_manifest(envelope):
    try:
        if len(envelope) > MAX_METADATA:
            raise InvalidUpdate()
        obj = json.loads(envelope.decode('utf-8'), object_pairs_hook=_unique)
        data = base64.b64decode(obj['payload'], validate=True)
        signature = base64.b64decode(obj['signature'], validate=True)
        key = serialization.load_der_public_key(base64.b64decode(PUBLIC_KEY, validate=True))
        key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
        manifest = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
        if (type(manifest['schema']) is not int or manifest['schema'] != 1
                or manifest['product'] != 'MailPilot Personal'):
            raise InvalidUpdate()
        version = manifest['version']
        version_number(version)
        asset = manifest['windows']
        if (asset['name'] != f'MailPilot-Setup-{version}.exe'
                or type(asset['size']) is not int or not 0 < asset['size'] <= MAX_INSTALLER
                or not re.fullmatch('[a-f0-9]{64}', asset['sha256'])):
            raise InvalidUpdate()
        return Release(version, asset['name'], asset['size'], asset['sha256'])
    except Exception as exc:
        raise InvalidUpdate() from exc


def _trusted(url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.netloc not in _HOSTS or parts.fragment
            or '\\' in url or any(ord(char) < 33 for char in url)):
        raise InvalidUpdate()


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _trusted(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _chunks(url, limit, cancelled):
    _trusted(url)
    request = Request(url, headers={'User-Agent':'MailPilot-Personal', 'Accept-Encoding':'identity',
                                    'Cache-Control':'no-cache'})
    end = time.monotonic() + (30 if limit == MAX_METADATA else 20 * 60)
    with build_opener(_Redirects()).open(request, timeout=10) as response:
        _trusted(response.geturl())
        size = response.headers.get('Content-Length')
        if (response.status != 200 or response.headers.get('Content-Encoding', 'identity') != 'identity'
                or (size is not None and not 0 < int(size) <= limit)):
            raise InvalidUpdate()
        total = 0
        while True:
            if cancelled():
                raise Cancelled()
            if time.monotonic() > end:
                raise TimeoutError()
            chunk = response.read1(CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise InvalidUpdate()
            yield chunk
        if size is not None and total != int(size):
            raise InvalidUpdate()


def _read_receipt(cache):
    # The receipt is also a signed high-water mark, including after installation.
    try:
        with (cache/'update-v1.json').open('rb') as previous:
            envelope = previous.read(MAX_METADATA + 1)
        return envelope, verify_manifest(envelope)
    except (OSError, InvalidUpdate):
        return None, None


def _verify_file(stream, release):
    if os.fstat(stream.fileno()).st_size != release.size:
        raise InvalidUpdate()
    if hashlib.file_digest(stream, 'sha256').hexdigest() != release.digest:
        raise InvalidUpdate()


def _ready(cache, release):
    try:
        with (cache/release.name).open('rb') as stream:
            _verify_file(stream, release)
        return True
    except (OSError, InvalidUpdate):
        return False


@contextmanager
def _atomic(target):
    temp = NamedTemporaryFile(dir=target.parent, prefix='mp-', suffix='.part', delete=False)
    path = Path(temp.name)
    try:
        with temp:
            yield temp
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)


def check_update(cache, current, cancelled, progress):
    """Return original signed bytes only when a verified upgrade is ready."""
    running = version_number(current)
    cache.mkdir(parents=True, exist_ok=True)
    # Only the single active instance writes to this directory. Remove remnants
    # of interrupted large downloads, even after an unexpected loss of power.
    for path in cache.glob('mp-*.part'):
        if path.is_file() and not path.is_symlink():
            path.unlink(missing_ok=True)
    old_envelope, old = _read_receipt(cache)
    if old and version_number(old.version) <= running:
        (cache/old.name).unlink(missing_ok=True)
    try:
        envelope = b''.join(_chunks(FEED, MAX_METADATA, cancelled))
    except OSError:
        if old and version_number(old.version) > running and _ready(cache, old):
            return old_envelope
        raise
    latest = verify_manifest(envelope)
    if version_number(latest.version) <= running:
        return None
    if old and (version_number(latest.version) < version_number(old.version)
                or (latest.version == old.version and latest != old)):
        raise InvalidUpdate()
    if cancelled():
        raise Cancelled()
    if not _ready(cache, latest):
        digest, count, last = hashlib.sha256(), 0, -1
        with _atomic(cache/latest.name) as temp:
            for chunk in _chunks(latest.url, latest.size, cancelled):
                temp.write(chunk)
                digest.update(chunk)
                count += len(chunk)
                percent = count * 100 // latest.size
                if percent != last:
                    progress(latest.version, percent)
                    last = percent
            if count != latest.size or digest.hexdigest() != latest.digest:
                raise InvalidUpdate()
    with _atomic(cache/'update-v1.json') as receipt:
        receipt.write(envelope)
    if old and old.name != latest.name:
        (cache/old.name).unlink(missing_ok=True)
    return envelope


def _open_locked(path):
    if path.is_symlink() or path.resolve(strict=True) != path.absolute():
        raise InvalidUpdate()
    if os.name != 'nt':
        return path.open('rb')
    # Hold a read-only, deny-write and deny-delete handle from the final
    # integrity check until the installer exits. No command shell is involved.
    import ctypes
    from ctypes import wintypes
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except Exception:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    return os.fdopen(fd, 'rb')


def install_update(cache, current, envelope):
    """Called after normal GUI shutdown with the Personal instance lock held."""
    release = verify_manifest(envelope)
    _, latest = _read_receipt(cache)
    if version_number(release.version) <= version_number(current) or latest != release:
        raise InvalidUpdate()
    target = Path(os.environ['LOCALAPPDATA'])/'Programs'/('MailPilot-Personal-' + release.version)
    setup = cache/release.name
    with _open_locked(setup) as stream:
        _verify_file(stream, release)
        subprocess.run([str(setup), '--install'], cwd=cache, timeout=300, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    launcher = target/'MailPilot.exe'
    if (not launcher.is_file() or launcher.resolve() != launcher.absolute()
            or json.loads((target/'current.json').read_text(encoding='utf-8-sig'))['version'] != release.version):
        raise InvalidUpdate()
    try:
        setup.unlink(missing_ok=True)
    except OSError:
        pass  # The next check cleans up the verified installer after a reboot.
    return launcher
