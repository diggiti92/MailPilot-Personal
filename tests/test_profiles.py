"""Profile separation, using only disposable keys and synthetic local files."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

if os.environ.get('PERSONAL_TEST_INSTALL'):
    root = Path(os.environ['PERSONAL_TEST_INSTALL'])
    version = json.loads((root / 'current.json').read_bytes())['version']
    sys.path.insert(0, str(root / 'versions' / version))
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows' / 'app'))
import personal_update
import profile_runtime as runtime


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {'LOCALAPPDATA':str(self.home)}))
        os.environ.pop('MAILPILOT_PUBLIC_DATA', None)
        self.enterContext(patch.object(sys, 'argv', ['mailpilot']))
        self.enterContext(patch.object(sys, 'path', sys.path.copy()))
        self.enterContext(patch.object(runtime, 'policy', None))
        self.enterContext(patch.object(runtime, '_handle', None))
        self.folder = self.home / 'MailPilot' / 'Profiles' / 'Work' / 'v1'
        self.folder.mkdir(parents=True)
        self.bundle = self.folder / 'policy.zip'

    def provision(self, extra=None):
        def encode(data):
            return base64.b64encode(data).decode('ascii')
        key = ec.generate_private_key(ec.SECP256R1())
        public = key.public_key().public_bytes(serialization.Encoding.DER,
                                               serialization.PublicFormat.SubjectPublicKeyInfo)
        self.enterContext(patch.object(personal_update, 'PUBLIC_KEY', encode(public)))
        with zipfile.ZipFile(self.bundle, 'w') as archive:
            archive.writestr('local_policy.py', 'API = 1\n')
            if extra:
                archive.writestr(extra, 'raise RuntimeError()\n')
        digest = hashlib.sha256(self.bundle.read_bytes()).hexdigest()
        raw = json.dumps(dict(api=1, profile='Work', sha256=digest)).encode()
        sig = key.sign(b'MailPilot local profile v1\n' + raw, ec.ECDSA(hashes.SHA256()))
        (self.folder/'profile.json').write_text(json.dumps(dict(payload=encode(raw),signature=encode(sig))))

    def tearDown(self):
        if runtime._handle:
            runtime._handle.close()
        sys.modules.pop('local_policy', None)
        sys.path_importer_cache.pop(str(self.bundle), None)

    def test_explicit_mode_only(self):
        self.provision()
        runtime.activate()
        self.assertIsNone(runtime.policy)
        self.assertEqual(runtime.data_dir(), self.home/'MailPilotPublic')
        sys.argv.append('--work')
        runtime.activate()
        self.assertEqual(runtime.policy.API, 1)
        self.assertEqual(runtime.data_dir(), self.home/'MailPilot')

    def test_personal_rejects_work_path(self):
        os.environ['MAILPILOT_PUBLIC_DATA'] = str(self.home/'MailPilot')
        with self.assertRaises(RuntimeError):
            runtime.data_dir()

    def test_missing_and_modified_extension(self):
        sys.argv.append('--work')
        with self.assertRaises(FileNotFoundError):
            runtime.activate()
        self.provision()
        with self.bundle.open('ab') as stream:
            stream.write(b'x')
        with self.assertRaises(ValueError):
            runtime.activate()
        self.assertNotIn(str(self.bundle), sys.path)
        with self.assertRaises(RuntimeError):
            runtime.data_dir()

    def test_no_override_of_updater(self):
        self.provision('personal_update.py')
        sys.argv.append('--work')
        with self.assertRaises(ValueError):
            runtime.activate()
        self.assertIsNone(runtime.policy)
        self.assertNotIn(str(self.bundle), sys.path)
