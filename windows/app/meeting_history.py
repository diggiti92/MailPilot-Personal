"""Rebuild meeting changes from local mail, without modifying original letters."""

import re
from email.utils import parseaddr

from invitation import COMMISSION_KIND, DATE
from mail_context import MEETING, top
from meeting_updates import maybe_update, parse_update
from original_mail import FORWARD_SUBJECT, _inspect_inline


_SLOT = re.compile(r'(?<!\d)(?:[01]?\d|2[0-3])[:\-–—][0-5]\d(?!\d)')
_CALENDAR_WORDS = re.compile(r'\b(?:сегодня|завтра|сегодняшн\w*|завтрашн\w*)\b', re.I)
_GENERIC = re.compile(
    rf'\b(?:{MEETING}|встреч\w*|перенос\w*|перенес\w*|отмен\w*|состоится|время|времени|дат[ауые]|'
    r'нов[а-я]*|начал[оа]|изменени[ея]|приглашени[ея]|re|fw|fwd|aw|ответ|о|об|с|в|во|к|на|по|не|от)\b',
    re.I,
)


def organizer(sender):
    sender = sender.strip().casefold()
    address = parseaddr(sender)[1]
    return address if '@' in address else sender


def _without_slot(subject):
    # Outlook subjects often keep an earlier occurrence of a recurring meeting.
    subject = re.sub(r'(\d{1,2}\.\d{1,2}\.)\s+(20\d\d)\b', r'\1\2', subject)
    subject = _SLOT.sub(' ', DATE.sub(' ', subject))
    return _CALENDAR_WORDS.sub(' ', subject)


def _topic(subject):
    content = _GENERIC.sub(' ', _without_slot(subject.casefold().replace('ё','е')))
    return ' '.join(re.findall(r'[а-яa-z0-9]+', content))


def meeting_title(subject):
    title = re.sub(r'\b(?:в|на|от)\s*(?=$|[,;·])', '', _without_slot(subject), flags=re.I)
    title = re.sub(r'\s+([,;])', r'\1', title)
    title = re.sub(r'\(\s*\)', '', title)
    return ' '.join(title.split()).strip(' ·,;:_–—-') or 'Совещание'


def update_for(record, task):
    if (record.get('direction') != 'Входящее'
            or record.get('task_enabled') is False or record.get('conflicts')
            or not record.get('date') or (task and task['kind'] != 'Совещание')
            or record.get('_notice_candidate') is False or not maybe_update(record)):
        return None
    subject = record.get('subject','')
    if FORWARD_SUBJECT.match(subject.strip()):
        # A secretary's forwarding note and quoted, earlier replies are not decisions.
        original = _inspect_inline(subject, record.get('body',''), known_sender=record.get('original_sender'))
        if not original:
            return None
        record = dict(record, subject=original.subject, body=original.body,
                      original_sender=original.sender, date=original.original_date or record['date'])
    if COMMISSION_KIND.search(record.get('subject','')):
        return None
    update = parse_update(record)
    if update:
        update['subject'] = record.get('subject','')
        update['organizer'] = organizer(record.get('original_sender') or record.get('sender',''))
        update['body'] = top(record)
    return update


def discussion_only(record):
    """A rejected change in a reply isn't a second invitation."""
    if record.get('task_enabled') is True or record.get('conflicts'):
        return False
    content = top(record)
    return bool(re.search(r'\b(?:перенос\w*|перенес\w*|отмен\w*)\b', content, re.I)
                and not re.search(r'\b(?:приглаша\w*|состоится|проводим|назначено)\b', content, re.I))


def _repeat(task, update):
    if not task.get('event_updates'):
        return False
    prior = task['event_updates'][-1]
    return (update['action'] == prior['action']
            and all(not update.get(k) or update[k] == prior[k] for k in ('date','time','old_date','old_time')))


def _compatible(task, record, update):
    if (not update['organizer'] or organizer(task['sender']) != update['organizer']
            or task['conflicts'] or (task.get('event_updates') or [{}])[-1].get('action') == 'cancel'):
        return False
    if (task['project'] != record.get('project') and task['project'] not in ('Без объекта', 'Проверить', '')
            and record.get('project') not in ('Без объекта', 'Проверить', '', None)):
        return False
    event = task['invitation']
    if not _repeat(task, update) and any(update.get('old_' + k) and event.get(k) and update['old_' + k] != event[k]
                                         for k in ('date','time')):
        return False
    # Recurring meetings can share one long reply chain. An update without a
    # source date cannot silently alter an occurrence that's already in the past.
    return not (event.get('date') and event['date'] < record['date'][:10] and not update.get('old_date'))


def target_for(update, record, parent, meetings):
    topic = _topic(update['subject'])
    if parent is not None:
        # A participant can reuse a reply chain with a new, unrelated agenda.
        original = _topic(parent['title'])
        if (topic and original and re.search(MEETING, update['subject'], re.I)
                and set(topic.split()).isdisjoint(original.split())):
            return None
        return parent if _compatible(parent, record, update) else None
    # An unthreaded announcement needs a distinctive agenda or a full old slot.
    # A reusable conference URL and a date alone are both unsafe identifiers.
    matches = []
    for task in meetings:
        if not _compatible(task, record, update):
            continue
        event = task['invitation']
        original_topic = _topic(task['title'])
        if topic and original_topic and topic != original_topic:
            continue
        same_topic = topic and topic == original_topic and re.search(r'[а-яa-z]{3,}', topic)
        same_slot = all(event.get(k) and event[k] == update.get('old_' + k) for k in ('date','time'))
        if (same_topic or same_slot) and event.get('date'):
            matches.append(task)
    return matches[0] if len(matches) == 1 else None


def apply_update(task, record, update):
    """Keep the original sticker identity. Only its derived schedule changes."""
    event = dict(task['invitation'])
    before = (event.get('date',''), event.get('time',''))
    task['event_ids'] = (*task.get('event_ids', (task['id'],)), record['id'])
    task['important'] |= record.get('important',False)
    if update['action'] == 'cancel':
        task['state'] = 'Завершено'
    else:
        for field in ('date','time','link','place'):
            if update.get(field):
                event[field] = update[field]
        # Older saved locations can contain the rest of the sentence, including
        # the previous start time. Keep just the location on the new sticker.
        event['place'] = re.split(r'\s+(?:в\s+\d{1,2}[:\-–—.]\d\d|переносится|состоится)\b',
                                  event.get('place',''), maxsplit=1, flags=re.I)[0].strip()
        if not task.get('manual_due'):
            task['due'] = event.get('date','')
            task['due_source'] = 'Дата события из письма' if task['due'] else ''
    task['invitation'] = event
    if _repeat(task, update):
        return
    task['description'] = (update['body'] or update['subject'])[:1800]
    task.setdefault('event_updates', []).append(dict(
        action=update['action'], id=record['id'], received=record['date'],
        old_date=before[0], old_time=before[1], date=event.get('date',''), time=event.get('time',''),
    ))
