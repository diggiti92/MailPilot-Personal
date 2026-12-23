"""Prioritize the incoming letters that still need a human decision."""

from datetime import date
from core import EXTERNAL_ATTACHMENTS_WARNING

READ = 'К прочтению'
REVIEW = 'Проверка РД'
INVITATIONS = 'Приглашения'
CHECK = 'Проверить'
WORK = 'К работе'
WORK_CATEGORIES = (READ, REVIEW, INVITATIONS)


def work_category(record, seen, today=None):
    if record['direction'] == 'Исходящее':
        return ''
    if (record.get('conflicts') or record.get('project') in ('Проверить', 'Смешанное') or
            any(w != EXTERNAL_ATTACHMENTS_WARNING for w in record.get('warnings') or ())):
        return CHECK
    active = record['state'] != 'Завершено' and record.get('task_enabled') is not False
    if record.get('review_candidate'):
        return REVIEW if active else ''
    if invitation := record.get('invitation'):
        if not active:
            return ''
        if event_date := invitation.get('date'):
            try:
                return INVITATIONS if date.fromisoformat(event_date) >= (today or date.today()) else ''
            except ValueError:
                return CHECK
        pending = not seen or record.get('task_enabled') is True or record['state'] in ('В работе', 'Ожидаю ответ')
        return INVITATIONS if pending else ''
    return '' if seen else READ
