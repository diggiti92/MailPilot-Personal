# SPDX-License-Identifier: AGPL-3.0-only
"""Build a self-contained MailPilot Personal Windows installer from an isolated runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
APP = HERE / 'app'
NOTIFICATION_SOUNDS = ('soft.wav', 'short.wav', 'bell.wav')
QT_MODULES = ('Core', 'Gui', 'Widgets', 'Svg')
QT_DLLS = {f'Qt6{name}.dll' for name in QT_MODULES}
QT_BINDINGS = {f'Qt{name}.pyd' for name in QT_MODULES}
QT_PLUGINS = {'platforms', 'styles', 'imageformats', 'iconengines'}


def include_runtime(relative):
    if '__pycache__' in relative.parts or relative.suffix in {'.pyc', '.pyo', '.pyi', '.lib'}:
        return False
    if relative.parts[:3] != ('Lib', 'site-packages', 'PySide6'):
        return True
    parts = relative.parts[3:]
    if len(parts) == 1:
        name = parts[0]
        return (name.startswith(('msvcp', 'vcruntime')) or name in QT_DLLS | QT_BINDINGS |
                {'__init__.py', '_config.py', '_git_pyside_version.py', 'concrt140.dll', 'pyside6.abi3.dll'})
    return parts[0] == 'plugins' and parts[1] in QT_PLUGINS and parts[-1] != 'qpdf.dll'


def build(source, output):
    setup = HERE / "Setup.cs"
    version = re.search(r'AssemblyVersion\("(\d+\.\d+\.\d+)\.0"\)', setup.read_text(encoding='utf-8'))[1]
    framework = Path(os.environ['SystemRoot']) / 'Microsoft.NET' / 'Framework64' / 'v4.0.30319'
    compiler = framework / 'csc.exe'
    if not compiler.is_file():
        raise RuntimeError('The Windows .NET Framework x64 C# compiler is required.')

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.mailpilot-build-', dir=output.parent) as temp:
        staging = Path(temp)
        payload = staging / 'payload.zip'
        manifest = staging / 'payload.sha256'
        exe = staging / output.name
        lines = []
        stored_bytes = 0
        with ZipFile(payload, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in checked_files(source, version, staging, compiler):
                archive.writestr(name, data)
                lines.append(f'{hashlib.sha256(data).hexdigest()}\t{len(data)}\t{name}')
                stored_bytes += len(data)
        manifest.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        subprocess.run([
            str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
            f'/reference:{framework / "System.IO.Compression.dll"}',
            f'/resource:{payload},payload.zip', f'/resource:{manifest},payload.sha256',
            f'/out:{exe}', str(setup),
        ], check=True)
        subprocess.run([str(exe), '--verify-only'], check=True)
        # A rename from the private build directory keeps its Windows ACL.
        # Create the published file in dist so it inherits dist's permissions.
        published = output.parent / (staging.name + '.exe')
        target_exe = published.open('xb')
        try:
            with target_exe, exe.open('rb') as source_exe:
                shutil.copyfileobj(source_exe, target_exe, length=1024 * 1024)
            published.replace(output)
        finally:
            published.unlink(missing_ok=True)
    return version, len(lines), stored_bytes



def files(source, version, launcher):
    yield 'MailPilot.exe', launcher.read_bytes()
    for name in ('bootstrap.py', 'qt_runtime.py'):
        yield name, (HERE / name).read_bytes()
    yield 'current.json', json.dumps({'version': version}).encode()
    for module in (HERE / 'modules.txt').read_text(encoding='utf-8').splitlines():
        if not re.fullmatch(r'[a-z_0-9]+\.py', module):
            raise ValueError(module)
        yield f'versions/{version}/{module}', (APP / module).read_bytes()
    for asset in ('version.json', 'chevron.svg', *('sounds/' + x for x in NOTIFICATION_SOUNDS)):
        yield f'versions/{version}/{asset}', (APP / asset).read_bytes()
    yield 'LICENSE', (PROJECT / 'LICENSE').read_bytes()
    notices = PROJECT / 'notices'
    if not (notices / 'THIRD_PARTY_NOTICES.md').is_file():
        raise FileNotFoundError('Third-party notices are required')
    for item in sorted(notices.rglob('*')):
        if item.is_file() and not item.is_symlink():
            yield item.relative_to(PROJECT).as_posix(), item.read_bytes()
    for lang in ('eng', 'rus'):
        name = f'components/tessdata/{lang}.traineddata'
        yield name, (source / name).read_bytes()
    runtime = source / 'runtime'
    if not (runtime / 'pythonw.exe').is_file():
        raise FileNotFoundError('Prepare the embeddable Python runtime before running package.py')
    for path in sorted(runtime.rglob('*')):
        relative = path.relative_to(runtime)
        if path.is_file() and include_runtime(relative):
            yield 'runtime/' + relative.as_posix(), path.read_bytes()


def checked_files(source, version, staging, compiler):
    if version != json.loads((APP / 'version.json').read_text())['version']:
        raise ValueError('Update version.json and Setup.cs together')
    launcher = staging / 'MailPilot.exe'
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
                    '/codepage:65001', f'/out:{launcher}', str(HERE / 'Launcher.cs')], check=True)
    seen = set()
    for name, data in files(source, version, launcher):
        if (name.casefold() in seen or '..' in Path(name).parts or
                re.search(r'\.(db|log|sqlite3?|eml|dpapi|jks|keystore|pfx|p12|xls[xm]|bak)$', name, re.I)):
            raise ValueError('Unexpected file in package: ' + name)
        seen.add(name.casefold())
        if name.endswith('.py') and not name.startswith('runtime/'):
            compile(data, name, 'exec')
        yield name, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=HERE / 'build')
    parser.add_argument('--output-dir', type=Path, default=PROJECT / 'dist')
    args = parser.parse_args()
    version = json.loads((APP / 'version.json').read_text(encoding='utf-8'))['version']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Invalid version')
    output = args.output_dir.resolve() / f'MailPilot-Personal-{version}' / f'MailPilot-Setup-{version}.exe'
    version, count, size = build(args.source.resolve(strict=True), output)
    print(f'{output.name}: {output.stat().st_size:,} bytes, installed {size:,} bytes, {count} files.')


if __name__ == '__main__':
    main()
