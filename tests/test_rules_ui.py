# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the Personal inbox rule dialogs against a disposable account."""
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

base = Path(__file__).resolve().parents[1]
installed = os.environ.get('PERSONAL_TEST_INSTALL')
if installed:
    root = Path(installed).resolve()
    src = root / 'versions' / json.loads((root / 'current.json').read_text(encoding='utf-8-sig'))['version']
else:
    root = Path(os.environ.get('PERSONAL_TEST_RUNTIME', base/'windows'))
    src = base/'windows'/'app'
os.environ['MAILPILOT_ROOT'] = str(root)
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path[:0] = [str(src), str(root)]
import app
import mail_rules
import rules_ui


class TestRulesPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = app.QApplication.instance() or app.QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.data = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(app, 'DATA', self.data))
        stack.enter_context(patch.object(app, 'is_startup_enabled', return_value=False))
        stack.enter_context(patch.object(app.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=False))
        stack.enter_context(patch('socket.create_connection', side_effect=AssertionError('unexpected network')))
        self.w = app.App()
        self.w.show()
        self.w.show_update_details()
        self.qt.processEvents()
        self.panel = self.w.rules_panel
        self.assertTrue(self.w.pages.currentWidget().isAncestorOf(self.panel))
        self.assertFalse(self.panel.create.isEnabled())
        self.w.save_mail_connection('worker@example.test', 'synthetic', False)
        self.w.store.set_meta('mail_folders', json.dumps([{'name':'INBOX'}, {'name':'Sent'},
                                                          {'name':'Корзина'}, {'name':'Счета'}]))
        self.qt.processEvents()
        self.assertTrue(self.panel.create.isEnabled())

    def tearDown(self):
        self.w.closing = True
        self.w.close()
        self.qt.processEvents()
        self.w.store.db.close()
        self.w.analysis_cache.db.close()
        self.w.deleteLater()

    def editor(self):
        return rules_ui.RuleEditor(self.panel, len(self.panel.rules))

    def test_create_edit_toggle_move_delete_and_account_switch(self):
        p = self.panel
        e = self.editor()
        self.assertFalse(e.save.isEnabled())
        e.name.setText('План')
        e.project.setEditText('Порт')
        self.assertFalse(e.save.isEnabled())
        e.fields['subject'].setText('работ')
        self.assertTrue(e.save.isEnabled())
        with patch.object(rules_ui, '_confirm', side_effect=AssertionError('local action')):
            e.save.click()
        self.assertEqual(p.table.rowCount(), 1)
        self.assertEqual(p.rules[0]['project'], 'Порт')
        self.assertFalse(p.up.isEnabled())
        e = self.editor()
        e.name.setText('Смета')
        e.fields['contains'].setText('расходы')
        self.assertFalse(e.save.isEnabled())
        e.project.setEditText('Парк')
        e.save.click()
        self.assertEqual(p.table.currentRow(), 1)
        p.up.click()
        self.assertEqual([r['name'] for r in p.rules], ['Смета', 'План'])
        p.toggle.click()
        self.assertFalse(p.rules[0]['enabled'])
        p.down.click()
        e = rules_ui.RuleEditor(p, 1)
        self.assertEqual(e.fields['contains'].text(), 'расходы')
        e.name.setText('Сводная смета')
        e.save.click()
        self.assertFalse(p.rules[1]['enabled'])
        with patch.object(rules_ui, '_confirm', return_value=False):
            p.remove.click()
        self.assertEqual(len(p.rules), 2)
        with patch.object(rules_ui, '_confirm', return_value=True):
            p.remove.click()
        self.assertEqual(len(p.rules), 1)
        self.assertEqual(json.loads(self.w.config.read_text(encoding='utf-8'))['incoming_rules']['worker@example.test'], p.rules)
        self.w.save_mail_connection('new@example.test', 'synthetic', False)
        self.assertEqual(p.rules, [])
        self.w.save_mail_connection('worker@example.test', 'synthetic', False)
        self.assertEqual(p.rules[0]['name'], 'План')

    def test_category_without_consent_cannot_modify_server(self):
        e = self.editor()
        self.assertFalse(e.folder.isEditable())
        self.assertEqual(e.folder.count(), 2)
        e.name.setText('Счета')
        e.fields['sender'].setText('@example.test')
        e.folder.setCurrentIndex(1)
        e.read.setChecked(True)
        e.important.setChecked(True)
        with patch.object(rules_ui, '_confirm', return_value=False) as confirm:
            e.save.click()
            self.assertIn('Перенести в «Счета»', confirm.call_args.args[2])
            self.assertIn('прочитанным', confirm.call_args.args[2])
            self.assertEqual(self.panel.rules, [])
        with patch.object(rules_ui, '_confirm', return_value=True):
            e.save.click()
        self.assertTrue(self.panel.rules[0]['enabled'])
        self.panel.toggle.click()
        with patch.object(rules_ui, '_confirm', return_value=False):
            self.panel.toggle.click()
        self.assertFalse(self.panel.rules[0]['enabled'])
        self.w.store.set_meta('mail_folders', '[]')
        e = rules_ui.RuleEditor(self.panel, 0)
        self.assertFalse(e.save.isEnabled())
        e.folder.setCurrentIndex(0)
        self.assertTrue(e.save.isEnabled())

    def test_preview_incoming_only_priority_and_no_mutation(self):
        records = {
            'a': dict(direction='Входящее', sender='a@example.test', subject='График', body='план'),
            'b': dict(direction='Входящее', sender='b@example.test', subject='График', body='план'),
            'c': dict(direction='Исходящее', sender='a@example.test', subject='График', body='план'),
            'd': dict(direction='Входящее', sender='a@example.test', subject='График', body='прочее'),
        }
        original = deepcopy(records)
        e = self.editor()
        e.name.setText('По проекту')
        e.fields['subject'].setText('график')
        e.fields['sender'].setText('@EXAMPLE.TEST')
        e.fields['contains'].setText('план')
        e.important.setChecked(True)
        earlier = dict(e.values(),name='Приоритет',sender='a@example.test')
        snapshot = self.w.config.read_bytes()
        with patch.object(self.w,'records',records):
            preview = rules_ui.RulePreview(e, self.w, e.values(), [earlier])
            preview.show()
            for _ in range(10):
                self.qt.processEvents()
            self.assertEqual((preview.total,preview.matched,preview.blocked),(3,2,1))
            self.assertEqual(preview.table.rowCount(),2)
            self.assertIn('Приоритет',preview.table.item(0,3).text())
            preview.reject()
        self.assertEqual(records, original)
        self.assertEqual(self.w.config.read_bytes(), snapshot)
        self.assertEqual(mail_rules.get_rules(self.w), [])


if __name__ == '__main__':
    unittest.main()
