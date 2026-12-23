# SPDX-License-Identifier: AGPL-3.0-only
"""Prepare a fresh Windows build directory using CPython 3.12 x64 and pip."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import urllib.request
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
EMBED_URL = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
OCR_URL = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/'


def fetch(url, target, sha256):
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError('Check download from ' + url)
    target.write_bytes(data)


def main():
    if sys.version_info[:2] != (3, 12) or sys.platform != 'win32' or struct.calcsize('P') != 8:
        raise SystemExit('Run with 64-bit Python 3.12 for Windows')
    dest = HERE / 'build'
    runtime = dest / 'runtime'
    if runtime.exists() and any(runtime.iterdir()):
        raise SystemExit('Please use a clean build directory')
    dest.mkdir(exist_ok=True)
    embed = dest / 'python.zip'
    fetch(EMBED_URL, embed, '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3')
    with ZipFile(embed) as archive:
        archive.extractall(runtime)
    (runtime / 'python312._pth').write_text('python312.zip\n.\nLib/site-packages\n..\nimport site\n', encoding='ascii')
    ocr = dest / 'components' / 'tessdata'
    ocr.mkdir(parents=True, exist_ok=True)
    for lang, sha256 in [('rus', 'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225'),
                         ('eng', '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2')]:
        name = lang + '.traineddata'
        fetch(OCR_URL + name, ocr / name, sha256)
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--only-binary=:all:', '--no-compile',
                    '--target', str(runtime / 'Lib' / 'site-packages'), '-r', str(HERE / 'requirements.txt')], check=True)
    print('Ready to run package.py')


if __name__ == '__main__':
    main()
