"""Offline release checks. Only synthetic updates and ephemeral signing keys."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tools'))
import create_feed
if os.environ.get('PERSONAL_TEST_INSTALL'):
    test_root = Path(os.environ['PERSONAL_TEST_INSTALL'])
    version = json.loads((test_root / 'current.json').read_text(encoding='utf-8-sig'))['version']
    sys.path[:0] = [str(test_root / 'versions' / version), str(test_root)]
else:
    sys.path[:0] = [str(root / 'windows' / 'app'), str(root / 'windows')]
import personal_update as u


def b64(data):
    return base64.b64encode(data).decode('ascii')


class FakeResponse(io.BytesIO):
    status = 200
    headers = {}

    def geturl(self):
        return 'https://release-assets.githubusercontent.com/github-production-release-asset/a'


class TestUpdate(unittest.TestCase):
    def setUp(self):
        private = ec.generate_private_key(ec.SECP256R1())
        self.key = private
        self.sign = lambda data: b64(private.sign(data, ec.ECDSA(hashes.SHA256())))
        public = private.public_key().public_bytes(serialization.Encoding.DER,
                                                   serialization.PublicFormat.SubjectPublicKeyInfo)
        self.enterContext(patch.object(u, 'PUBLIC_KEY', b64(public)))
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {'LOCALAPPDATA':str(self.cache)}))
        self.opener = self.enterContext(patch.object(u, 'build_opener')).return_value.open
        self.run_setup = self.enterContext(patch.object(u.subprocess, 'run'))
        self.blob = b'unit test data'
        self.progress = Mock()

    def envelope(self, payload):
        data = json.dumps(payload).encode('utf-8')
        return json.dumps({'payload':b64(data), 'signature':self.sign(data)}).encode('utf-8')

    def metadata(self, version='0.10.0', **changes):
        item = {'name':f'MailPilot-Setup-{version}.exe','size':len(self.blob),
                'sha256':hashlib.sha256(self.blob).hexdigest()}
        return dict({'schema':1, 'product':'MailPilot Personal', 'version':version,
                     'windows':item, 'android':{}}, **changes)

    def serve(self, metadata=None, content=None):
        value = self.envelope(metadata or self.metadata())
        self.opener.side_effect = [FakeResponse(value), FakeResponse(self.blob if content is None else content)]
        return value

    def check(self, current='0.9.9', cancelled=lambda:False, channel='stable'):
        return u.check_update(self.cache, current, cancelled, self.progress, channel=channel)

    def test_publisher_signs_notes_and_legacy_metadata_remains_supported(self):
        source = self.cache / 'release'
        source.mkdir()
        (source / 'MailPilot-Setup-1.0.0.exe').write_bytes(self.blob)
        (source / 'MailPilot-Android-1.0.0.apk').write_bytes(b'fake android installer')
        notes = 'Быстрый поиск.\nНастройки правил.'
        for track in ('stable', 'beta'):
            create_feed.create(source, '1.0.0', 8, self.key, channel=track, notes=notes)
            signed = (source / 'update-v1.json').read_bytes()
            release = u.verify_manifest(signed, track)
            self.assertEqual((release.version, release.channel, release.notes), ('1.0.0', track, notes))
            if track == 'beta':
                with self.assertRaises(u.InvalidUpdate):
                    u.verify_manifest(signed)
        old = u.verify_manifest(self.envelope(self.metadata('0.9.2')))
        self.assertEqual((old.channel, old.notes), ('stable', ''))
        for change in (dict(notes='а' * 601),dict(notes='\x00'),dict(notes=42),dict(channel='preview')):
            with self.assertRaises(ValueError):
                create_feed.create(source, '1.0.0', 8, self.key, **change)
            with self.assertRaises(u.InvalidUpdate):
                u.verify_manifest(self.envelope(self.metadata(**change)), 'beta')

    def test_stable_rejects_beta_even_from_official_source(self):
        self.serve(self.metadata('1.0.1', channel='beta'))
        with self.assertRaises(u.InvalidUpdate):
            self.check('1.0.0')
        self.assertEqual(self.opener.call_count, 1)
        self.assertEqual(self.opener.call_args.args[0].full_url, u.FEED)
        self.run_setup.assert_not_called()

    def test_beta_uses_newer_version_and_stable_cannot_apply_its_cache(self):
        stable = self.envelope(self.metadata('1.0.1'))
        beta = self.envelope(self.metadata('1.0.2', channel='beta'))
        self.opener.side_effect = [FakeResponse(stable), FakeResponse(beta), FakeResponse(self.blob)]
        self.assertEqual(self.check('1.0.0', channel='beta'), beta)
        self.assertEqual([x.args[0].full_url for x in self.opener.call_args_list], [
            u.FEED, u.BETA_FEED, u.REPO + '/releases/download/v1.0.2/MailPilot-Setup-1.0.2.exe'])
        with self.assertRaises(u.InvalidUpdate):
            u.install_update(self.cache, '1.0.0', beta)
        self.opener.side_effect = OSError()
        with self.assertRaises(OSError):
            self.check('1.0.0', channel='stable')
        self.run_setup.assert_not_called()

    def test_beta_falls_back_to_newer_stable_or_mirror(self):
        stable = self.envelope(self.metadata('1.0.3'))
        beta = self.envelope(self.metadata('1.0.2', channel='beta'))
        for a,b in ((stable, beta), (stable, None), (stable, stable), (None,stable), (stable,b'{}')):
            self.opener.side_effect = [FakeResponse(a) if a else OSError(), FakeResponse(b) if b else OSError(),
                                       FakeResponse(self.blob)]
            self.assertEqual(self.check('1.0.0', channel='beta'), stable)
        self.opener.side_effect = [FakeResponse(stable), FakeResponse(beta)]
        self.assertIsNone(self.check('1.0.4', channel='beta'))

    def test_work_install_requires_profile_and_routes_only_to_work(self):
        self.serve(self.metadata('1.0.1'))
        prepared = self.check('1.0.0')
        with self.assertRaises(u.InvalidUpdate):
            u.install_update(self.cache, '1.0.0', prepared, work=True)
        self.run_setup.assert_not_called()
        profile = self.cache/'MailPilot'/'Profiles'/'Work'/'v1'/'profile.json'
        profile.parent.mkdir(parents=True)
        profile.write_text('{}')
        target = self.cache/'Programs'/'MailPilot-Personal-1.0.1'
        target.mkdir(parents=True)
        (target/'MailPilot.exe').touch()
        (target/'current.json').write_text('{"version":"1.0.1"}')
        launcher = u.install_update(self.cache, '1.0.0', prepared, work=True)
        self.assertEqual(self.run_setup.call_args.args[0],
                         [str(self.cache/'MailPilot-Setup-1.0.1.exe'), '--install', '--work'])
        import update_ui
        with patch.object(sys, 'argv', ['bootstrap.py','--work']), \
                patch.object(update_ui.subprocess, 'Popen') as launch, \
                patch.object(update_ui.QMessageBox, 'warning') as warning:
            update_ui.relaunch(launcher)
            launch.assert_called_once_with([str(launcher), '--work'], cwd=launcher.parent)
            profile.unlink()
            update_ui.relaunch(launcher)
            self.assertEqual(launch.call_count, 1)
            warning.assert_called_once()

    def test_channel_switch_disarms_pending_update_and_notes_are_plain_text(self):
        import qt_runtime
        qt_runtime.configure_qt()
        from PySide6.QtWidgets import QApplication, QComboBox, QCheckBox, QPushButton, QLabel, QWidget
        from PySide6.QtCore import Qt
        import update_ui
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}):
            application = QApplication.instance() or QApplication([])
        window = QWidget()
        window.settings = {}
        window.write_settings = Mock()
        window.auto_update = QCheckBox(window)
        window.auto_update.setChecked(True)
        window.update_channel = QComboBox(window)
        for channel in ('stable','beta'):
            window.update_channel.addItem(channel.title(), channel)
        window.update_notes = QLabel(window)
        window.update_status = QLabel(window)
        window.update_check = QPushButton(window)
        window.update_apply = QPushButton(window)
        window.update_badge = QPushButton(window)
        controller = update_ui.UpdateController(window, self.cache, '1.0.0')
        self.assertEqual(controller.channel, 'stable')
        window.update_channel.setCurrentIndex(1)
        self.assertEqual(window.settings['update_channel'], 'beta')
        notes = 'Пример текста <img src="https://example.test/a">'
        controller.pending = self.envelope(self.metadata('1.0.1', channel='beta', notes=notes))
        controller.ready()
        self.assertEqual(window.update_notes.textFormat(), Qt.TextFormat.PlainText)
        self.assertIn(notes, window.update_notes.text())
        window.update_channel.setCurrentIndex(0)
        self.assertEqual(window.settings['update_channel'], 'stable')
        self.assertIsNone(controller.pending)
        self.assertTrue(window.update_apply.isHidden())
        self.assertTrue(window.update_notes.isHidden())
        controller.clean_exit = True
        with patch.object(update_ui,'install_update') as install:
            controller.after_exit()
            install.assert_not_called()
        window.close()
        application.processEvents()

    def test_signed_download_verify_recheck_and_apply(self):
        envelope = self.serve()
        self.assertEqual(self.check(), envelope)
        self.progress.assert_called_with('0.10.0', 100)
        self.assertEqual([x.args[0].full_url for x in self.opener.call_args_list],
                         [u.FEED, u.REPO + '/releases/download/v0.10.0/MailPilot-Setup-0.10.0.exe'])
        self.run_setup.assert_not_called()
        target = self.cache / 'Programs' / 'MailPilot-Personal-0.10.0'
        target.mkdir(parents=True)
        launcher = target/'MailPilot.exe'
        launcher.touch()
        (target/'current.json').write_text('{"version":"0.10.0"}')
        setup = self.cache/'MailPilot-Setup-0.10.0.exe'
        self.assertEqual(u.install_update(self.cache, '0.9.9', envelope), launcher)
        self.assertEqual(self.run_setup.call_args.args[0], [str(setup), '--install'])
        self.assertFalse(setup.exists())

    def test_untrusted_signature_payload_and_wrong_edition(self):
        correct = self.metadata()
        decoded = json.loads(self.envelope(correct))
        decoded['payload'] = b64(json.dumps(self.metadata('9.9.9')).encode())
        invalid = [json.dumps(decoded).encode(), b'{}', b'\xff', b'[]', b'a' * (u.MAX_METADATA+1),
                   self.envelope(self.metadata(schema=2)), self.envelope(self.metadata(schema=True)),
                   self.envelope(self.metadata(product='Other Edition'))]
        for version in ('1.2', '../2.0.0', '1.2.3-beta', '0.9.01', '1.2.3\n'):
            invalid.append(self.envelope(self.metadata(version)))
        for key, value in (('size',u.MAX_INSTALLER+1), ('size',-1), ('size',True),
                           ('sha256','*'*64), ('name','../setup.exe'), ('name','MailPilot-Setup-0.8.0.exe')):
            item = self.metadata()
            item['windows'][key] = value
            invalid.append(self.envelope(item))
        for bad in invalid:
            with self.assertRaises(u.InvalidUpdate):
                u.verify_manifest(bad)
        self.run_setup.assert_not_called()

    def test_signed_but_stale_version(self):
        for version in ('0.9.9', '0.9.8'):
            self.serve(self.metadata(version))
            self.assertIsNone(self.check())
        self.assertEqual(self.opener.call_count, 2)
        self.serve(self.metadata('0.11.0'))
        self.check()
        self.serve()
        with self.assertRaises(u.InvalidUpdate):
            self.check()
        self.run_setup.assert_not_called()

    def test_redirect_whitelist(self):
        for url in ('https://github.com/x','https://objects.githubusercontent.com/x',
                    'https://release-assets.githubusercontent.com/d?x=1'):
            u._trusted(url)
        for url in ('http://github.com/x','https://github.com@outside.test/x','https://other.test/x',
                    'https://github.com.outside.test/x','https://github.com:9090/x',
                    'file:///cache/foo','https://github.com\\@outside.test'):
            with self.assertRaises(u.InvalidUpdate):
                u._Redirects().redirect_request(None, None, 302, '', {}, url)

    def test_short_extra_wrong_and_interrupted(self):
        for altered in (self.blob[:-1], self.blob + b'0', b'x' * len(self.blob)):
            self.serve(content=altered)
            with self.assertRaises(u.InvalidUpdate):
                self.check()
        self.serve()
        with self.assertRaises(u.Cancelled):
            self.check(cancelled=Mock(side_effect=[False,False,False,False,True]))
        self.assertFalse(list(self.cache.iterdir()))
        self.run_setup.assert_not_called()

    def test_integrity_checked_again_immediately_before_install(self):
        self.serve()
        prepared = self.check()
        setup = self.cache / 'MailPilot-Setup-0.10.0.exe'
        setup.write_bytes(b'x' * len(self.blob))
        with self.assertRaises(u.InvalidUpdate):
            u.install_update(self.cache, '0.9.9', prepared)
        setup.write_bytes(self.blob)
        with self.assertRaises(u.InvalidUpdate):
            u.install_update(self.cache, '0.10.0', prepared)
        self.run_setup.assert_not_called()

    def test_offline_resume_only_if_previous_download_intact(self):
        self.serve()
        prepared = self.check()
        self.opener.side_effect = OSError()
        self.assertEqual(self.check(), prepared)
        (self.cache / 'MailPilot-Setup-0.10.0.exe').write_bytes(b'changed')
        with self.assertRaises(OSError):
            self.check()
        self.run_setup.assert_not_called()


if __name__ == '__main__':
    unittest.main()
