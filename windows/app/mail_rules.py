# SPDX-License-Identifier: AGPL-3.0-only
"""Account-scoped, opt-in rules. No network activity while a rule is being evaluated."""
from datetime import datetime
import json
import re
from unicodedata import normalize

from core import MSK, current_body, valid_project
from mail_client import internal_folder, set_flag
from mail_notifications import new_incoming_since, received_since
from task_replica import safe_folder


_FIELDS = {'name': 80, 'sender': 200, 'subject': 300, 'contains': 300, 'project': 80, 'folder': 240}
_FLAGS = ('enabled', 'read', 'important')
_BLOCKED = {r'\trash', r'\junk', r'\drafts', r'\sent', r'\noselect', r'\nonexistent',
            r'\all', r'\allmail', r'\flagged', r'\important', r'\inbox', r'\spam', r'\outbox', r'\archive'}
_STORED = 'incoming_rules'


def _text(value):
    value = normalize('NFKC', str(value or '')).casefold().replace('ё', 'е')
    return ' '.join(re.sub('[‐‑‒–—−]', '-', value).split())


def _destination(name):
    if not name or not safe_folder(name) or internal_folder(name):
        return False
    return _text(name) not in {'inbox', 'sent', 'sent mail', 'sent items', 'входящие',
                                'отправленные', 'вся почта', 'all mail', 'важные', 'помеченные',
                                'archive', 'архив', 'все письма'}


def destinations(settings, inventory):
    reserved = {_text(settings.get(field)) for field in ('inbox', 'sent')}
    return [f['name'] for f in inventory or () if isinstance(f, dict) and _destination(f.get('name'))
            and _text(f['name']) not in reserved
            and not _BLOCKED.intersection(str(flag).casefold() for flag in f.get('flags', ()))]


def folder_choices(app):
    if not app.store:
        return []
    try:
        return destinations(app.settings, json.loads(app.store.meta('mail_folders') or '[]'))
    except (ValueError, TypeError):
        return []


def valid_rule(rule):
    if not isinstance(rule, dict):
        return False
    for field, length in _FIELDS.items():
        value = rule.get(field, '')
        if not isinstance(value, str) or len(value) > length or re.search(r'[\x00-\x1f\x7f-\x9f]', value):
            return False
    if not all(type(rule.get(key, False)) is bool for key in _FLAGS):
        return False
    project, folder = rule.get('project', '').strip(), rule.get('folder', '')
    return bool(rule.get('name', '').strip()
                and any(_text(rule.get(field)) for field in ('sender', 'subject', 'contains'))
                and (project or folder or rule.get('important') or rule.get('read'))
                and (not project or valid_project(project))
                and (not folder or (_destination(folder) and folder == folder.strip())))


def get_rules(app):
    key = app.settings.get('account', '').strip().casefold()
    rows = app.settings.get(_STORED, {}).get(key, []) if key else []
    return [dict(row) for row in rows if valid_rule(row)]


def save_rules(app, rules):
    if getattr(app, 'worker', None):
        raise ValueError('Дождитесь окончания обновления почты.')
    key = app.settings.get('account', '').strip().casefold()
    if not key:
        raise ValueError('Сначала подключите почту.')
    allowed = folder_choices(app)
    previous = get_rules(app)
    updated = []
    now = datetime.now(MSK).isoformat()
    for proposed in rules:
        if not valid_rule(proposed):
            raise ValueError('Укажите название, хотя бы одно условие и действие. Проверьте длину полей.')
        row = {field: proposed.get(field, '').strip() for field in _FIELDS}
        row.update({flag: proposed.get(flag, flag == 'enabled') for flag in _FLAGS})
        old = next((p for p in previous if all(p.get(k) == v for k, v in row.items())), None)
        if row['enabled'] and row['folder'] and row['folder'] not in allowed and not old:
            raise ValueError('Выберите существующую папку из списка после обновления почты.')
        row['since'] = old.get('since', now) if old else now
        updated.append(row)
    saved = app.settings.get(_STORED, {})
    app.settings[_STORED] = {**saved, key: updated}
    try:
        app.write_settings()
    except OSError as exc:
        app.settings[_STORED] = saved
        raise ValueError('Не удалось сохранить правила на этом компьютере.') from exc


def matches(rule, record):
    """Match literal text within separate fields, never across message boundaries."""
    if record.get('direction') != 'Входящее' or not valid_rule(rule):
        return False
    sender = _text(rule.get('sender'))
    if sender and not any(sender in _text(record.get(k)) for k in ('sender', 'original_sender', 'contractor')):
        return False
    subjects = [record.get('subject'), record.get('_original_subject')]
    subject = _text(rule.get('subject'))
    if subject and not any(subject in _text(value) for value in subjects):
        return False
    needle = _text(rule.get('contains'))
    if not needle:
        return True
    texts = subjects + [current_body(record.get('body') or ''), record.get('text')]
    texts.extend(record.get('_active_texts') or ())
    texts.extend(item.get('name') for item in record.get('attachments') or ())
    texts.extend(record.get('review_sets') or ())
    return any(needle in _text(value) for value in texts if value)


def prepare(worker, location, received, record, fields):
    """Queue IMAP work until the inbox FETCH generator has released its selection."""
    if not new_incoming_since(record, received, worker.mail_notification_baseline):
        return None
    original_subject, active_texts = fields
    candidate = dict(record, _original_subject=original_subject, _active_texts=active_texts)
    for rule in worker.incoming_rules:
        if (rule.get('enabled') and received_since(received, rule.get('since'))
                and matches(rule, candidate)):
            if rule.get('read') or rule.get('important') or rule.get('folder'):
                worker.rule_queue.append((record['id'], location, rule))
            return rule
    return None


def apply_server_actions(app, box, worker, inventory):
    """Use only the existing safe destinations in this pass's live folder listing."""
    store = app.store
    allowed = set(destinations(app.settings, inventory))
    for identity, location, rule in worker.rule_queue:
        worker.checkpoint()
        name = rule['name']
        if (rule not in get_rules(app) or location[0].casefold() != app.settings['account'].casefold()
                or location[1] != app.settings['inbox'] or location not in store.locations(identity)):
            continue
        folder = rule['folder']
        if folder and folder not in allowed:
            worker.progress.emit(f'Правило «{name}» пропущено. Целевая папка недоступна.')
            worker.rule_errors += 1
            continue
        try:
            if folder:
                box.require_move()
            if rule['important']:
                set_flag(box, identity, location, r'\Flagged', True, store)
            if rule['read']:
                set_flag(box, identity, location, r'\Seen', True, store)
                store.clear_new_incoming({identity})
                if identity in worker.notification_letters:
                    worker.notification_letters.remove(identity)
            if folder:
                app.record_server_move(box, worker, {'id': identity}, location, folder, existing_only=True)
            worker.progress.emit(f'Применено правило «{name}»')
        except Exception:
            # Never repeat a possibly completed server MOVE on a guessed UID.
            worker.rule_errors += 1
            worker.progress.emit(f'Правило «{name}» выполнено не полностью. Проверьте письмо и доступ к папке.')
    worker.rule_queue.clear()
