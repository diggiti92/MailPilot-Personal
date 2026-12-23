"""Build Android from this repository with JDK 17, Android SDK 35 and Python 3."""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
DEPS = {
    'android-mail-1.6.7.jar': (
        'https://repo.maven.apache.org/maven2/com/sun/mail/android-mail/1.6.7/android-mail-1.6.7.jar',
        '12c4240aa3a4ccda37c49b4e6b880a797a21e03a4f8c7421a1b51e0db552b79c'),
    'android-activation-1.6.7.jar': (
        'https://repo.maven.apache.org/maven2/com/sun/mail/android-activation/1.6.7/android-activation-1.6.7.jar',
        '285713b2b549f382f26a57919ecddc4c83d9755737969fb7c006c905322bb253'),
    'tesseract4android-4.9.0.aar': (
        'https://jitpack.io/cz/adaptech/tesseract4android/tesseract4android/4.9.0/tesseract4android-4.9.0.aar',
        'bce5d6413a1a5ae3d7240033fbbc851ba3217d0a08d9769400e17a077f42cb2a'),
    'eng.traineddata': (
        'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata',
        '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'),
    'rus.traineddata': (
        'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/rus.traineddata',
        'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225'),
}


def dependency(name, destination):
    url, expected = DEPS[name]
    if not destination.exists():
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(64 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f'Unexpected download digest for {name}')
        destination.parent.mkdir(exist_ok=True, parents=True)
        with destination.open('xb') as out:
            out.write(data)
    if hashlib.sha256(destination.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Unexpected dependency digest for {name}')
    return destination


def run(*args, **kwargs):
    return subprocess.run([str(value) for value in args], check=True, **kwargs)


def build(args, work):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        raise ValueError("Invalid version")
    pin = os.environ.pop("MAILPILOT_SIGN_PIN", None)
    if args.keystore and not pin:
        raise ValueError('Provide the keystore password in MAILPILOT_SIGN_PIN')
    source = HERE / 'app/src/main'
    assets = args.tessdata or args.deps
    notices = args.notices.resolve(strict=True)
    for required in ('AGPL-3.0.txt', 'THIRD_PARTY_NOTICES.md', 'Apache-2.0.txt'):
        if not (notices / required).is_file():
            raise ValueError(f'Missing {required}')
    jar = args.platform / "android.jar"
    tool = args.tools
    java = args.jdk / "bin/java.exe"
    classes, generated, dex = (work / name for name in ("classes", "generated", "dex"))
    for directory in (classes, generated, dex):
        directory.mkdir()

    ocr = 'tesseract4android-4.9.0.aar'
    with ZipFile(dependency(ocr, args.ocr or args.deps / ocr)) as archive:
        ocr_jar = work / "classes.jar"
        ocr_jar.write_bytes(archive.read("classes.jar"))
    libs = [dependency(name, args.deps / name) for name in DEPS if name.endswith('.jar')] + [ocr_jar]
    resources = work / "res.zip"
    base = work / "base.apk"
    run(tool / "aapt2.exe", "compile", "--dir", source / "res", "-o", resources)
    run(tool / "aapt2.exe", "link", "-o", base, "-I", jar, "--manifest", source / "AndroidManifest.xml",
        "--java", generated, "--min-sdk-version", 26, "--target-sdk-version", 35,
        "--version-code", args.version_code, "--version-name", args.version, resources)
    java_sources = list((source / "java").rglob("*.java")) + list(generated.rglob("*.java"))
    run(args.jdk / "bin/javac.exe", "-encoding", "UTF-8", "--release", 8, "-sourcepath", str(source / "java"),
        "-cp", os.pathsep.join(str(p) for p in [jar] + libs), "-d", classes, *java_sources)
    app_jar = work / "app.jar"
    with ZipFile(app_jar, "w") as out:
        for cls in classes.rglob("*.class"):
            out.write(cls, cls.relative_to(classes).as_posix())
    run(java, "-cp", tool / "lib/d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", 26,
        "--lib", jar, "--output", dex, app_jar, *libs)

    with ZipFile(base, "a", ZIP_DEFLATED) as apk:
        for bytecode in dex.glob("*.dex"):
            apk.write(bytecode, bytecode.name)
        for language in ("rus", "eng"):
            name = language + ".traineddata"
            apk.write(dependency(name, assets / name), "assets/tessdata/" + name)
        for path in sorted(notices.rglob('*')):
            relative = path.relative_to(notices)
            if (path.is_file() and relative.parts[0] != 'windows'
                    and path.suffix in ('.md','.txt') and not path.is_symlink()):
                apk.write(path, 'assets/notices/' + relative.as_posix())
        with ZipFile(args.ocr or args.deps / ocr) as archive:
            for path in archive.namelist():
                if path.startswith("jni/") and path.endswith(".so"):
                    apk.writestr("lib/" + path[4:], archive.read(path))
        for lib in libs[:-1]:
            with ZipFile(lib) as archive:
                for path in archive.namelist():
                    if path.endswith("/") or path.endswith(".class") or path.endswith("MANIFEST.MF"):
                        continue
                    if path.startswith("META-INF/maven/") or path.endswith((".SF", ".RSA", ".DSA")):
                        continue
                    dest = "assets/licenses/" + lib.stem + "/" + path[9:] if path in ("META-INF/NOTICE.md","META-INF/LICENSE.md") else path
                    if dest not in apk.namelist():
                        apk.writestr(dest, archive.read(path))
    aligned = work / "aligned.apk"
    signed = work / "signed.apk"
    run(tool / "zipalign.exe", "-P", 16, "-f", 4, base, aligned)
    artifact = aligned
    suffix = '-unsigned'
    if args.keystore:
        run(java, "-jar", tool / "lib/apksigner.jar", "sign", "--ks", args.keystore, "--ks-key-alias", args.alias,
            "--ks-pass", "env:MAILPILOT_SIGN_PIN", "--v4-signing-enabled", "false", "--out", signed, aligned,
            env=dict(os.environ, MAILPILOT_SIGN_PIN=pin))
        result = run(java, "-jar", tool / "lib/apksigner.jar", "verify", "--verbose", "--print-certs", signed,
                     stdout=subprocess.PIPE)
        if args.cert and ("certificate SHA-256 digest: " + args.cert.lower()).encode() not in result.stdout:
            raise ValueError("Unexpected signing certificate")
        artifact = signed
        suffix = ''
    run(tool / "zipalign.exe", "-c", "-P", 16, 4, artifact)
    check_public(artifact, tool, args.version, args.version_code)
    output = args.output / f"MailPilot-Android-{args.version}{suffix}.apk"
    output.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(artifact, output)
    print(output)


def check_public(apk, tool, version, code):
    package = "ru.mailpilot.personal"
    badging = run(tool / "aapt2.exe", "dump", "badging", apk, stdout=subprocess.PIPE).stdout
    if ("package: name='" + package + "'").encode() not in badging:
        raise ValueError("Expected the standalone Personal application ID")
    if f"versionCode='{code}' versionName='{version}'".encode() not in badging or b"application-label:'MailPilot'" not in badging:
        raise ValueError("Unexpected application label or version")
    if b"application-debuggable" in badging:
        raise ValueError("Not a release build")
    with ZipFile(apk) as archive:
        for name in archive.namelist():
            if name.endswith((".p12", ".keystore", ".jks", ".pem", ".db", ".dpapi", ".sqlite", ".json", ".eml", ".xlsx")):
                raise ValueError("Unexpected file in application package")
            if name.endswith(".dex"):
                data = archive.read(name).decode("utf-8", "ignore").lower()
                if name == "classes.dex" and "_mailpilot_tasks_public_v2" not in data:
                    raise ValueError("Missing public task namespace")
                if name == "classes.dex" and not all(endpoint in data for endpoint in
                        ("/releases/latest/download/update-v1.json", "/main/channels/beta.json")):
                    raise ValueError("Missing update manifest endpoint")
    print("Verified package ID, resources and alignment.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for flag in ("jdk", "platform", "tools"):
        parser.add_argument("--" + flag, required=True, type=Path)
    for flag in ("ocr", "keystore", "tessdata"):
        parser.add_argument("--" + flag, type=Path)
    parser.add_argument('--deps', type=Path, default=HERE / 'build' / 'deps')
    parser.add_argument('--notices', type=Path, default=HERE.parent / 'notices')
    parser.add_argument('--output', type=Path, default=HERE / 'build')
    parser.add_argument('--alias', default='mailpilot')
    parser.add_argument('--cert')
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--version-code", default=8, type=int)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mailpilot-personal-") as temporary:
        build(args, Path(temporary))
