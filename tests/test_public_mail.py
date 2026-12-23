"""Offline tests for the Windows public profile using synthetic messages only."""
from datetime import date
from email.message import EmailMessage
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows' / 'app'))

from core import Extractor, NO_PROJECT, analyze, classify, valid_project
from mail_client import TASK_FOLDER, internal_folder, matches
from review_history import build_review_history
from review_set import extract_review_sets
from state import State
from task_model import make_task
from task_replica import safe_folder, valid
from workdesk import CHECK, INVITATIONS, READ, REVIEW, work_category


ACCOUNT = 'owner@example.net'
CODE = '12345-04-СС.1'


def cover(*lines):
    """Produce a searchable Cyrillic PDF in memory with the bundled font."""
    import fitz
    with fitz.open() as document:
        page = document.new_page()
        page.insert_font(fontname='Demo', fontbuffer=fitz.Font('helv').buffer)
        for i, line in enumerate(lines):
            page.insert_text((32, 70 + 22 * i), line, fontname='Demo', fontsize=11)
        return document.tobytes()


class PublicMail(unittest.TestCase):
    def setUp(self):
        self.store = State(':memory:')
        self.addCleanup(self.store.db.close)
        self.store.set_meta('account', ACCOUNT)
        self.uid = 0

    def letter(self, body, title='Письмо', *, pdf=None, sender='sender@example.org'):
        self.uid += 1
        message = EmailMessage()
        message['From'] = sender
        message['To'] = ACCOUNT
        message['Subject'] = title
        message['Date'] = 'Mon, 02 Feb 2026 10:00:00 +0300'
        message['Message-ID'] = f'<{self.uid}@example.org>'
        message.set_content(body)
        if pdf:
            message.add_attachment(pdf, maintype='application', subtype='pdf', filename='Письмо.pdf')
        raw = message.as_bytes()
        record = analyze(raw, ACCOUNT, Extractor(), {
            'analysis_mode': 'fast', 'attachments_mode': 'on_demand', 'route_pdf': True,
        })
        self.store.save_analysis(record, raw, (ACCOUNT, 'INBOX', '1', str(self.uid)))
        return self.store.one(record.id)

    def test_ordinary_incoming_does_not_require_a_project(self):
        record = self.letter('Завтра сообщу подробности.')
        self.assertEqual(record['project'], NO_PROJECT)
        self.assertEqual(record['priority'], 'Информация')
        self.assertEqual(work_category(record, False), READ)
        self.assertEqual(work_category(record, True), '')
        self.assertIsNone(make_task(record))
        self.assertEqual(work_category(dict(record, warnings=['Не удалось прочитать файл']), False), CHECK)

    def test_project_field_and_manual_override(self):
        row = self.letter('Проект: «Маяк»\nСогласуйте план.')
        self.assertEqual(row['project'], 'Маяк')
        self.store.change(row['id'], 'project', 'Новый офис')
        self.assertEqual(self.store.one(row['id'])['project'], 'Новый офис')
        with self.assertRaises(ValueError):
            self.store.change(row['id'], 'project', 'A\nB')
        self.assertEqual(classify([('Письмо', 'Проект: А\nОбъект: Б')])[0], 'Смешанное')
        self.assertEqual(classify([('Письмо', 'Обсудим проект «Маяк».')])[0], NO_PROJECT)

    def test_review_is_based_on_current_request(self):
        row = self.letter('Просим проверить рабочую документацию.\nШифр: ' + CODE + ' ревизия 2.')
        self.assertEqual(row['project'], NO_PROJECT)
        self.assertEqual(work_category(row, False), REVIEW)
        self.assertEqual(make_task(row)['kind'], REVIEW)
        self.assertEqual(row['calculated_due'], '2026-02-06')
        self.assertTrue(matches(row, CODE))
        self.store.change(row['id'], 'due', '2026-02-17')
        self.assertEqual(self.store.one(row['id'])['due'], '2026-02-17')
        self.assertIsNone(make_task(self.letter('Спасибо.\n> Просим проверить РД.', 'Re: РД на проверку')))
        self.assertIsNone(make_task(self.letter('Просим проверить РД.', sender=ACCOUNT)))

    def test_pdf_review_and_result_need_no_named_project(self):
        request = self.letter('См. вложение.', pdf=cover('Просим проверить рабочую документацию ' + CODE + ' ревизия 3'))
        self.assertTrue(request['review_from_pdf'])
        self.assertEqual(request['review_sets'], [CODE + ' · ревизия 3'])
        self.assertEqual(make_task(request)['kind'], REVIEW)
        result = self.letter('См. вложение.', pdf=cover('О рассмотрении РД.',
                                                      'По результатам рассмотрения РД ' + CODE + ' ревизия 3'))
        self.assertTrue(result['review_result'])
        self.assertIsNone(make_task(result))
        history = build_review_history(self.store.all(), request['id'], CODE)
        self.assertEqual({row['id'] for row in history}, {request['id'], result['id']})

    def test_history_does_not_cross_projects(self):
        a = self.letter('Объект: Маяк\nШифр: ' + CODE)
        b = self.letter('Проект: Маяк\nШифр: ' + CODE + ' ревизия 2.')
        self.letter('Объект: Башня\nШифр: ' + CODE)
        self.letter('Шифр: ' + CODE)
        history = build_review_history(self.store.all(), a['id'], CODE)
        self.assertEqual({row['id'] for row in history}, {a['id'], b['id']})
        self.assertEqual(extract_review_sets('Письмо', 'Шифр: 12345 - 04 - СС.1'), (CODE,))
        self.assertEqual(extract_review_sets('Письмо', 'Объект: ТЕСТ-4'), ())
        self.assertEqual(extract_review_sets('Встреча ТЕСТ-4', 'Проверить повестку'), ())
        self.assertEqual(extract_review_sets('РД', 'Шифр: ТЕСТ-4'), ('ТЕСТ-4',))

    def test_invitation_and_outgoing_number(self):
        invitation = self.letter('Совещание состоится 12.02.2026 в 10:00. Просим принять участие.',
                                 'Приглашение на совещание')
        self.assertEqual(work_category(invitation, False, date(2026, 2, 2)), INVITATIONS)
        self.assertEqual(make_task(invitation)['kind'], 'Совещание')
        row = self.letter('Для сведения.', 'Исх. № ABC-54 от 03.10.2026')
        self.assertEqual(row['outgoing_number'], 'ABC-54')
        self.assertEqual(row['original_date'], '2026-10-03')
        self.assertEqual(row['review_sets'], [])

    def test_task_exchange_project_contract(self):
        self.assertEqual(TASK_FOLDER, '_MailPilot_Tasks_Public_v2')
        self.assertTrue(internal_folder(TASK_FOLDER))
        self.assertTrue(internal_folder('_MailPilot_Tasks_v2'))
        self.assertTrue(safe_folder('Проекты/Офис'))
        for name in ('Спам', 'Trash', 'Черновики', TASK_FOLDER):
            self.assertFalse(safe_folder(name))
        key = 'p:' + '0' * 32
        task = dict(title='Отчёт', notes='', state='open', due='', important=False)
        for name, allowed in ((NO_PROJECT, True), ('Маяк', True), ('🎯' * 40, True), ('🎯' * 41, False),
                              ('A' * 81, False), ('', False), ('   ', False), ('A\x7fB', False), ('A\nB', False)):
            self.assertEqual(valid_project(name), allowed)
            self.assertEqual(valid(key, [1, 'a' * 32, dict(task, project=name)]), allowed)


if __name__ == '__main__':
    unittest.main()
