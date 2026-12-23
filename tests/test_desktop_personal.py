"""Run with the bundled python, optionally against a Personal test install."""
from contextlib import ExitStack
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

base = Path(__file__).resolve().parents[1]
installed = os.environ.get('PERSONAL_TEST_INSTALL')
if installed:
    root = Path(installed).resolve()
    version = json.loads((root / 'current.json').read_text(encoding='utf-8-sig'))['version']
    src = root / 'versions' / version
else:
    root = Path(os.environ.get('PERSONAL_TEST_RUNTIME', base/'windows'))
    src = base / 'windows' / 'app'
os.environ['MAILPILOT_ROOT'] = str(root)
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ.pop('MAILPILOT_PUBLIC_DATA', None)
sys.path[:0] = [str(src), str(root)]
import app
import mail_client
import mail_rules
import windows_startup
import personal_tasks
import registry_export
import update_ui
from openpyxl import load_workbook

ACCOUNT = 'owner@example.test'


class PersonalDesktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = app.QApplication.instance() or app.QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)
        assert Path(app.__file__).resolve().parent == src

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.data = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.assertEqual(app.DATA.name, 'MailPilotPublic')
        stack.enter_context(patch.object(app, 'DATA', self.data))
        stack.enter_context(patch.object(app, 'is_startup_enabled', return_value=False))
        stack.enter_context(patch.object(app.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=False))
        self.server = stack.enter_context(patch.object(app, 'Mailbox', side_effect=AssertionError('unexpected network')))
        stack.enter_context(patch.object(app, 'request_original', return_value=False))
        stack.enter_context(patch('socket.create_connection', side_effect=AssertionError('unexpected network')))
        self.start()

    def start(self):
        self.w = app.App()
        self.w.show()
        self.qt.processEvents()

    def stop(self):
        self.w.closing = True
        self.w.close()
        self.qt.processEvents()
        self.w.store.db.close()
        self.w.analysis_cache.db.close()
        self.w.deleteLater()
        self.w = None

    def tearDown(self):
        if self.w:
            self.stop()
        self.server.assert_not_called()

    def deliver(self, idx, body, title='Документация'):
        w = self.w
        w.settings['account'] = ACCOUNT
        w.store.set_meta('account', ACCOUNT)
        m = EmailMessage()
        m['From'], m['To'], m['Subject'] = 'office@example.test', ACCOUNT, title
        m['Date'], m['Message-ID'] = format_datetime(datetime.now(app.MSK)), f'<item{idx}@example.test>'
        m.set_content(body)
        raw = m.as_bytes()
        w.process(raw, Mock(mail_notification_baseline=None), location=(ACCOUNT, 'INBOX', '1', str(idx)))
        w.refresh()
        return app.message_identity(raw)

    def test_isolation_and_first_import(self):
        w = self.w
        self.assertIn('MailPilot Personal', w.windowTitle())
        self.assertEqual(w.settings['account'], '')
        self.assertFalse(w.records or w.personal_tasks or w.task_link.enabled())
        self.assertEqual(w.creds.root.parent, self.data)
        self.assertEqual(windows_startup._VALUE_NAME, 'MailPilotPersonal')
        self.assertEqual(mail_client.TASK_FOLDER, '_MailPilot_Tasks_Public_v2')
        self.assertTrue(all(mail_client.internal_folder(name) for name in
                            ('_MailPilot_Sync', '_MailPilot_Tasks_v2', mail_client.TASK_FOLDER)))
        for section in (9, 0, 6, 7, 8):
            w.open_section(section)
            self.qt.processEvents()
        w.settings['account'] = ACCOUNT
        w.password.setText('synthetic')
        with patch.object(w, 'sync') as sync:
            w.auto_sync()
            sync.assert_not_called()
            for key, value in (('account', ACCOUNT), ('last_mail_sync', '2026-01-01'),
                               ('last_mail_source', app.source_key(w.settings))):
                w.store.set_meta(key, value)
            w.auto_sync()
            sync.assert_called_once_with(automatic=True)

    def test_support_opens_only_on_click_without_user_data(self):
        import settings_page
        w = self.w
        with patch.object(settings_page.QDesktopServices, 'openUrl', return_value=True) as launch:
            w.open_section(7)
            self.qt.processEvents()
            buttons = w.findChildren(app.QPushButton, 'supportProject')
            self.assertEqual(len(buttons), 1)
            button = buttons[0]
            self.assertEqual(button.text(), 'Поддержать MailPilot')
            launch.assert_not_called()
            for account in ('', ACCOUNT):
                w.settings['account'] = account
                w.update_mail_account()
                before = json.dumps(w.settings, sort_keys=True)
                button.click()
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0].toString(),
                                 'https://pay.cloudtips.ru/p/2e23af2f')
                self.assertEqual(json.dumps(w.settings, sort_keys=True), before)
                launch.reset_mock()
            launch.return_value = False
            with patch.object(settings_page.QMessageBox, 'exec', return_value=0) as notice:
                button.click()
                notice.assert_called_once()

    def test_update_check_and_clean_exit(self):
        w = self.w
        w.open_section(8)
        with patch.object(update_ui, 'check_update', return_value=b'signed') as check, \
                patch.object(update_ui, 'verify_manifest', return_value=Mock(version='0.10.0')), \
                patch.object(update_ui, 'install_update', return_value=self.data / 'MailPilot.exe') as install:
            w.updates.start()
            self.assertTrue(w.updates.timer.isActive())
            w.updates.automatic()
            end = time.monotonic() + 2
            while w.updates.job and time.monotonic() < end:
                self.qt.processEvents()
                time.sleep(0.01)
            self.assertIsNone(w.updates.job)
            check.assert_called_once()
            self.assertIn('0.10.0', w.update_status.text())
            self.assertFalse(w.update_apply.isHidden())
            self.assertIsNone(w.updates.after_exit())
            install.assert_not_called()
            w.updates.apply()
            self.qt.processEvents()
            self.assertTrue(w.updates.restart)
            install.assert_not_called()
            self.assertEqual(w.updates.after_exit(), self.data / 'MailPilot.exe')
            install.assert_called_once_with(self.data/'updates', app.VERSION, b'signed')

    def test_opt_out_and_do_not_interrupt_existing_work(self):
        w = self.w
        w.auto_update.setChecked(False)
        with patch.object(update_ui, 'check_update') as check:
            w.updates.start()
            w.updates.automatic()
            self.assertFalse(w.updates.timer.isActive())
            check.assert_not_called()
        w.updates.pending = b'ready'
        with patch.object(w, 'export_worker', Mock()):
            w.updates.apply()
        self.assertFalse(w.closing)
        self.assertFalse(w.updates.restart)
        with patch.object(update_ui, 'install_update') as install:
            w.close()
            w.updates.after_exit()
            install.assert_not_called()
        self.stop()
        self.start()
        self.assertFalse(self.w.auto_update.isChecked())

    def test_initial_sync_does_not_move_mail_or_store_attachments(self):
        w = self.w
        w.save_mail_connection(ACCOUNT, 'synthetic', False)
        m = EmailMessage()
        m['From'], m['To'], m['Subject'] = 'author@example.test', ACCOUNT, 'На проверку'
        m['Date'], m['Message-ID'] = format_datetime(datetime.now(app.MSK)), '<new@example.test>'
        m.set_content('Объект: Мост\nПросим проверить рабочую документацию. Шифр: 12345-04-СС.1')
        m.add_attachment(b'ARCHIVE-BYTES-ONLY-TEST', maintype='application', subtype='zip', filename='project.zip')
        loc = (ACCOUNT, 'INBOX', '1', '155')
        scanned = []
        class Inbox:
            received = {}
            fetch_issues = []
            def list_folders(self):
                return [{'name': name} for name in ('INBOX', 'Sent', '_MailPilot_Sync', '_MailPilot_Tasks_v2',
                                                    '_MailPilot_Tasks_Public_v2', 'Мост')]
            def reconcile(self, folder, store):
                pass
            def fetch(self, folder, since, store, **kw):
                scanned.append((folder, since))
                if folder == 'INBOX':
                    yield m.as_bytes(), loc, 1
            def close(self):
                pass
        date = '2025-01-03'
        def accept(dialog):
            dialog.since.setText(date)
            return app.QDialog.DialogCode.Accepted
        with patch.object(w, 'job', lambda work: work(app.Worker(work))), \
             patch.object(app, 'connect_mail', return_value=Inbox()), patch.object(app, 'read_flags'):
            with patch.object(app.InitialMailDialog, 'exec', return_value=app.QDialog.DialogCode.Rejected):
                w.manual_sync()
            self.assertFalse(scanned)
            with patch.object(app.InitialMailDialog, 'exec', accept):
                w.manual_sync()
            self.assertEqual(scanned, [('INBOX', date), ('Sent', date)])
            self.assertTrue(app.mail_loaded(w.store, w.settings))
        w.refresh()
        row, = w.records.values()
        self.assertEqual(row['project'], 'Мост')
        self.assertFalse(w.message_seen(row))
        self.assertEqual(w.store.locations(row['id'])[0][1], 'INBOX')
        self.assertEqual(w.store.db.execute('SELECT length(raw) FROM letters').fetchone()[0], 0)
        self.assertNotIn('_MailPilot_', w.store.meta('mail_folders'))
        self.assertFalse(list(self.data.rglob('*.zip')))
        for item in self.data.rglob('*'):
            if item.is_file():
                self.assertNotIn(b'ARCHIVE-BYTES-ONLY-TEST', item.read_bytes())

    def test_rule_on_new_scan_moves_once_and_keeps_flags(self):
        from datetime import timedelta
        import io
        from PIL import Image, ImageDraw, ImageFont
        w = self.w
        w.save_mail_connection(ACCOUNT, 'synthetic', False)
        names = ['INBOX', 'Sent', 'Проверка', 'Корзина', 'Spam', '_MailPilot_Tasks_Public_v2']
        inventory = [{'name': name} for name in names] + [{'name':'Old', 'flags':[r'\Trash']}]
        w.store.set_meta('mail_folders', json.dumps(inventory))
        self.assertEqual(mail_rules.folder_choices(w), ['Проверка'])
        rule = dict(name='Чертежи', sender='AUTHOR', subject='REVIEW', contains='документация',
                    project='Порт', important=True, read=True, folder='Проверка', enabled=True)
        with self.assertRaises(ValueError):
            mail_rules.save_rules(w, [dict(rule, folder='Old')])
        mail_rules.save_rules(w, [rule, dict(rule, name='Второе', project='Другой объект')])
        start = datetime.now(app.MSK)
        scan = Image.new('RGB',(1400,300),'white')
        f = ImageFont.truetype(str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arial.ttf'),36)
        ImageDraw.Draw(scan).text((40,60),'Рабочая документация на проверку',fill='black',font=f)
        pdf = io.BytesIO()
        scan.save(pdf,format='PDF',resolution=160)
        rows = []
        def append(uid, seconds, sender='author@example.test'):
            m = EmailMessage()
            m['From'], m['To'], m['Subject'] = sender, ACCOUNT, 'Review ' + uid
            m['Date'], m['Message-ID'] = format_datetime(start), f'<{uid}@example.test>'
            m.set_content('Добрый день! См. вложение.')
            m.add_attachment(pdf.getvalue(), maintype='application', subtype='pdf', filename='scan.pdf')
            raw = m.as_bytes()
            rows.append((raw,(ACCOUNT,'INBOX','1',uid), (start+timedelta(seconds=seconds)).isoformat()))
            return app.message_identity(raw)
        first = append('3', 1)
        class Inbox(mail_client.MailActions):
            received = {}
            fetch_issues = []
            account = ACCOUNT
            _move_caps = {b'MOVE', b'UIDPLUS'}
            client = Mock()
            def list_folders(self):return inventory
            def reconcile(self,*args):pass
            def close(self):pass
            def verify(self,loc,identity):
                assert [app.message_identity(x) for x,l,_ in rows if l==loc] == [identity]
            def fetch(self, folder, since, store, **kw):
                for raw, loc, stamp in rows:
                    if folder==loc[1] and not store.exists_location(loc):
                        self.received[loc] = stamp
                        yield raw, loc, len(rows)
        box = Inbox()
        box.client.select.return_value=('OK', [])
        box.client.response.side_effect=lambda name: ('OK',[b'1' if name=='UIDVALIDITY' else b'2 5 10'])
        box.client.uid.return_value=('OK',[])
        data_dir = next((p for p in (root/'components/tessdata',base/'windows/build/components/tessdata')
                         if (p/'rus.traineddata').is_file()),None)
        if not data_dir:
            self.skipTest('Run windows/prepare.py or set PERSONAL_TEST_INSTALL to test OCR')
        w.settings['tessdata'] = str(data_dir)
        w.fields['tessdata'].setText(w.settings['tessdata'])
        with patch.object(w, 'job', lambda work: work(app.Worker(work))), \
             patch.object(app, 'connect_mail', return_value=box), patch.object(app, 'read_flags'):
            w.sync()
            box.client.uid.assert_not_called()
            old = append('4', -600)
            new = append('5', 50)
            other = append('6', 51, 'different@example.test')
            w.sync(automatic=True)
        w.refresh()
        commands = [c.args for c in box.client.uid.call_args_list]
        self.assertEqual([x[:2] for x in commands], [('STORE','5'),('STORE','5'),('MOVE','5')])
        self.assertTrue(all('Deleted' not in str(c) for c in commands))
        box.client.create.assert_not_called()
        self.assertEqual(w.store.locations(new),[(ACCOUNT,'Проверка','2','10')])
        self.assertEqual(w.records[new]['project'],'Порт')
        self.assertTrue(w.records[new]['important'])
        self.assertTrue(w.message_seen(w.records[new]))
        for item in (first,old,other):
            self.assertEqual(w.store.locations(item)[0][1],'INBOX')
            self.assertEqual(w.records[item]['project'],'Без объекта')
        self.assertFalse(list(self.data.rglob('*.pdf')))
        self.assertEqual(w.store.db.execute('SELECT max(length(raw)) FROM letters').fetchone()[0],0)
        w.settings['account']='other@example.test'
        self.assertFalse(mail_rules.get_rules(w))

    def test_unknown_domain_requires_service(self):
        d = app.MailConnectionDialog(self.w, '', '', False)
        d.account.setText(ACCOUNT)
        self.assertIsNone(d.provider.currentData())
        self.assertFalse(d.password.isEnabled())
        for address, key in [('one@gmail.com','gmail'), ('two@mail.ru','mailru'), ('three@ya.ru','yandex')]:
            d.account.setText(address)
            self.assertEqual(d.provider.currentData(), key)
            self.assertTrue(d.password.isEnabled())
            self.assertEqual(d.password.text(), '')
            d.password.setText('synthetic')
        d.provider.setCurrentIndex(d.provider.findData('custom'))
        self.assertEqual(d.password.text(), '')
        d.close()

    def test_mail_card_filters_export_restart(self):
        a = self.deliver(1, 'Проект: Порт\nНаправляем на проверку рабочую документацию. Шифр: 12345-04-СС.1 ревизия 1')
        b = self.deliver(2, 'Направляем материалы для ознакомления.', 'Памятка')
        w = self.w
        w.show_project_filter(app.FILTERS.index('Входящие'))
        self.assertEqual(len(w.filtered()), 2)
        self.assertEqual(w.records[a]['project'], 'Порт')
        self.assertTrue(w.records[a]['review_candidate'])
        self.assertFalse(w.message_seen(w.records[a]))
        self.assertEqual(w.records[b]['project'], 'Без объекта')
        w.selection = b
        w.show_record(w.records[b])
        w.project.setEditText('Парк')
        w.edit_card()
        self.assertEqual(w.registry_index[b]['project'], 'Парк')
        for combo in (w.mail_conditions.project, w.registry_project, w.tasks_page.project):
            self.assertGreater(combo.findData('Парк'), 0)
        w.open_section(6)
        self.assertEqual(w.registry_model.rowCount(), 2)
        w.registry_project.setCurrentIndex(w.registry_project.findData('Парк'))
        self.qt.processEvents()
        self.assertEqual(w.registry_model.rowCount(), 1)
        path = self.data / 'register.xlsx'
        registry_export.write_registry_xlsx(path, list(w.registry_index.values()))
        book = load_workbook(path)
        headers, *rows = book.active.values
        self.assertEqual({row[headers.index('Объект')] for row in rows}, {'Парк', 'Порт'})
        book.close()
        self.stop()
        self.start()
        self.assertEqual(self.w.registry_index[b]['project'], 'Парк')
        self.assertEqual(self.w.store.locations(a)[0][1], 'INBOX')

    def test_no_preselected_folder_from_message(self):
        self.deliver(1, 'Объект: Мост\nПлан работ.')
        w = self.w
        w.show_project_filter(app.FILTERS.index('Входящие'))
        def inspect(dialog):
            table = dialog.findChild(app.QTableWidget)
            self.assertEqual(table.rowCount(), 1)
            self.assertEqual(table.item(0,3).text(), 'Мост')
            self.assertEqual(table.item(0,0).checkState(), app.Qt.CheckState.Unchecked)
            return 0
        with patch.object(app.QDialog, 'exec', inspect):
            w.sort_dialog(False)

    def test_custom_personal_sticker(self):
        d = personal_tasks.StickerDialog(self.w)
        d.title.setText('Сверить график')
        d.project.setEditText('Выставка')
        self.assertTrue(d.submit.isEnabled())
        personal_tasks.save(self.w.store.db, d.identity, d.result_task())
        d.close()
        self.w.refresh()
        self.w.open_section(7)
        self.assertEqual(self.w.personal_tasks[d.identity]['project'], 'Выставка')
        self.assertGreater(self.w.tasks_page.project.findData('Выставка'), 0)
        self.assertFalse(self.w.registry_index)


if __name__ == '__main__':
    unittest.main()
