# SPDX-License-Identifier: AGPL-3.0-only
"""Load an optional local extension once, before importing mail modules.

The common installer contains no extension, provisioning tool or profile data.
Only the explicit Work entry point accepts a separately provisioned extension.
"""
import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys
import zipfile

policy = None
_handle = None


def home():
    return Path(os.environ['LOCALAPPDATA']) / 'MailPilot'


def data_dir():
    if policy is not None:
        return home()
    if '--work' in sys.argv[1:]:
        raise RuntimeError('Сначала необходимо проверить рабочий профиль.')
    local = Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share')))
    data = Path(os.environ.get('MAILPILOT_PUBLIC_DATA', local / 'MailPilotPublic'))
    if data.resolve().is_relative_to((local / 'MailPilot').resolve()):
        raise RuntimeError('Для личного профиля нужна отдельная папка.')
    return data


def activate():
    """Never infer Work mode by looking for another installation or mailbox."""
    global policy, _handle
    if '--work' not in sys.argv[1:] or policy is not None:
        return
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from personal_update import PUBLIC_KEY, _open_locked
    folder = home() / 'Profiles' / 'Work' / 'v1'
    manifest = folder / 'profile.json'
    bundle = folder / 'policy.zip'
    if (manifest.resolve(strict=True) != manifest.absolute() or manifest.stat().st_size > 8192
            or bundle.stat().st_size > 4 * 1024 * 1024):
        raise ValueError('Неверные файлы рабочего профиля.')
    obj = json.loads(manifest.read_bytes())
    raw = base64.b64decode(obj['payload'], validate=True)
    public = serialization.load_der_public_key(base64.b64decode(PUBLIC_KEY, validate=True))
    public.verify(base64.b64decode(obj['signature'], validate=True),
                  b'MailPilot local profile v1\n' + raw, ec.ECDSA(hashes.SHA256()))
    spec = json.loads(raw)
    stream = _open_locked(bundle)
    try:
        if spec != dict(api=1, profile='Work', sha256=hashlib.file_digest(stream, 'sha256').hexdigest()):
            raise ValueError('Версия рабочего профиля не подходит.')
        with zipfile.ZipFile(stream) as archive:
            items = archive.infolist()
            names = {item.filename for item in items}
            if (len(names) != len(items) or 'local_policy.py' not in names or len(names) > 48
                    or sum(i.file_size for i in items) > 8 * 1024 * 1024
                    or any(not re.fullmatch(r'[a-z][a-z0-9_]*\.py', n) for n in names)
                    or names.intersection({'app.py','bootstrap.py','profile_runtime.py','personal_update.py',
                                           'update_ui.py','credentials.py','core.py','mail_client.py','mailbox.py',
                                           'state.py','windows_startup.py','settings_page.py','task_exchange.py'})):
                raise ValueError('Неподдерживаемое содержимое рабочего профиля.')
        sys.path.insert(0, str(bundle))
        try:
            module = importlib.import_module('local_policy')
            if module.API != 1 or Path(module.__file__).parent != bundle:
                raise ValueError('Не удалось подключить рабочий профиль.')
        except BaseException:
            sys.path.remove(str(bundle))
            raise
        # Keep the verified file locked against replacement while Python can import it.
        _handle = stream
        policy = module
    except BaseException:
        stream.close()
        raise
