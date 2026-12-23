# SPDX-License-Identifier: AGPL-3.0-only
"""Sign release metadata with an operator-provided P-256 key, offline."""
from base64 import b64encode
from hashlib import file_digest
from pathlib import Path
import argparse
import getpass
import json
import re
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def create(folder, version, android_code, key, *, notes='', channel='stable'):
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError('Expected a P-256 key')
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}', version) or android_code <= 0:
        raise ValueError('Invalid version')
    if channel not in ('stable', 'beta'):
        raise ValueError('Invalid release channel')
    if (not isinstance(notes, str) or len(notes) > 600
            or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]', notes)):
        raise ValueError('Release notes must be plain text up to 600 characters')
    # Keep the original product identity and schema for existing clients.
    data = dict(schema=1, product='MailPilot Personal', version=version,
                notes=notes.strip(), channel=channel)
    checksums = []
    for platform, name in (('windows', f'MailPilot-Setup-{version}.exe'),
                           ('android', f'MailPilot-Android-{version}.apk')):
        path = folder / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError(name)
        with path.open('rb') as stream:
            digest = file_digest(stream, 'sha256').hexdigest()
        data[platform] = dict(name=name, size=path.stat().st_size, sha256=digest)
        checksums.append(f'{digest}  {name}\n')
    data['android']['versionCode'] = android_code
    payload = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    signature = key.sign(payload, ec.ECDSA(hashes.SHA256()))
    envelope = dict(payload=b64encode(payload).decode(), signature=b64encode(signature).decode())
    (folder / 'SHA256SUMS.txt').write_text(''.join(checksums), encoding='ascii', newline='\n')
    (folder / 'update-v1.json').write_text(json.dumps(envelope) + '\n', encoding='utf-8', newline='\n')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('version')
    parser.add_argument('android_code', type=int)
    parser.add_argument('--channel', choices=['stable', 'beta'], default='stable')
    parser.add_argument('--notes', default='', help='Plain text release notes, up to 600 characters')
    parser.add_argument('--key', required=True, type=Path, help='Encrypted PEM file outside the repository')
    args = parser.parse_args()
    secret = getpass.getpass('Key password: ').encode()
    key = serialization.load_pem_private_key(args.key.read_bytes(), password=secret)
    print(create(args.folder, args.version, args.android_code, key,
                 notes=args.notes, channel=args.channel))
