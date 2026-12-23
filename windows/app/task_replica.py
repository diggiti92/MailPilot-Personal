"""Account-bound task state exchanged between Windows and Android.

Only explicit board edits are replicated. Ordinary mail, automatic deadlines,
analysis events and the legacy IMAP journal never enter the transport. Each key
has one (milliseconds, writer) version. An unapplied version may precede the
corresponding letter by months, so it remains in SQLite across restarts.
"""
from datetime import date
import hashlib
import json
import re
import time

from core import NO_PROJECT, valid_project
from unicodedata import normalize


_SERVICE_FOLDER = re.compile(
    r'mail[\W_]*pilot|спам|корзин|черновик|удаленн|нежелательн|'
    r'trash|spam|junk|drafts?|deleted[\W_]*items|outbox|исходящие'
)


def safe_folder(name):
    """Exclude drafts, deleted mail, spam and service folders from task exchange."""
    if not isinstance(name, str) or re.search(r'[\x00-\x1f]', name):
        return False
    key = normalize('NFKC', name).casefold().replace('ё', 'е').strip()
    return bool(key) and not _SERVICE_FOLDER.search(key)


_STATES = {'Информация': 'open', 'В работе': 'doing',
           'Ожидаю ответ': 'wait', 'Завершено': 'done'}
_LABELS = {v: k for k, v in _STATES.items()}
_SEED_ORDER = {'doing': 2, 'wait': 3, 'done': 4}
_KEY = re.compile(r'(?:[sd]:[a-f0-9]{64}|p:[a-f0-9]{32})')
_WRITER = re.compile(r'[a-f0-9]{32}')
_PERSONAL = {'title', 'notes', 'state', 'project', 'due', 'important'}
_DAY = 86_400_000
# Negative rows are retained for reclassification, never sent or applied.
_WITHHELD, _PENDING, _APPLIED = -1, 0, 1


def _now():
    return time.time_ns() // 1_000_000


def _date(value):
    if not isinstance(value, str):
        return False
    if not value:
        return True
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _text(value, limit):
    if not isinstance(value, str) or '\0' in value or len(value) > limit:
        return False
    try:
        # Match Android InputFilter.LengthFilter even for non-BMP characters.
        return len(value.encode('utf-16-le')) <= 2 * limit
    except UnicodeError:
        return False


def _valid_value(key, value):
    if key[0] == 's':
        return isinstance(value, str) and (value in _LABELS or value == 'off')
    if key[0] == 'd':
        return _date(value)
    return value is None or (
        isinstance(value, dict) and value.keys() == _PERSONAL
        and _text(value['title'], 220) and bool(value['title'].strip())
        and _text(value['notes'], 3000)
        and isinstance(value['state'], str) and value['state'] in _LABELS
        and valid_project(value['project'])
        and _date(value['due']) and type(value['important']) is bool
    )


def valid(key, entry):
    """Do not allow a malformed or far-future value to supersede a local edit."""
    return (isinstance(key, str) and _KEY.fullmatch(key) is not None
            and isinstance(entry, list) and len(entry) == 3
            and type(entry[0]) is int and 0 < entry[0] <= _now() + _DAY
            and isinstance(entry[1], str) and _WRITER.fullmatch(entry[1]) is not None
            and _valid_value(key, entry[2]))


def _hash(message_id, folder, validity, uid):
    message_id = (message_id or '').strip()
    if not message_id:
        if not (str(validity).isdigit() and str(uid).isdigit() and int(validity) > 0 and int(uid) > 0):
            return ''
        message_id = f'uid:{folder}:{int(validity)}:{int(uid)}'
    return hashlib.sha256(message_id.encode('utf-8')).hexdigest()


def _write(db, key, stamp, writer, value, applied):
    data = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    db.execute('INSERT OR REPLACE INTO task_replica VALUES (?,?,?,?,?)',
               (key, stamp, writer, data, int(applied)))


def _record(db, key, value, seed=False):
    """Must share a transaction with the change to the actual sticker."""
    current = db.execute('SELECT payload,applied FROM task_replica WHERE key=?', (key,)).fetchone()
    if current and (seed or (current[1] == _APPLIED and json.loads(current[0]) == value)):
        return
    writer = db.execute("SELECT value FROM meta WHERE key='device'").fetchone()[0].replace('-', '').lower()
    if seed:
        # Previously existing manual edits lose to any real edit on either side.
        state = value.get('state') if isinstance(value, dict) else value
        stamp = _SEED_ORDER.get(state, 1)
    else:
        latest = db.execute('SELECT coalesce(max(stamp),0) FROM task_replica').fetchone()[0]
        stamp = max(_now(), latest + 1)
    _write(db, key, stamp, writer, value, _APPLIED)


def _eligible(store, identity):
    row = store.one(identity)
    if not row or row.get('conflicts'):
        return None
    if row.get('direction') != 'Входящее':
        return None
    return row


def _locations(store, identity):
    account = (store.meta('account') or store.meta('task_replica_account')).strip().lower()
    return [(folder, validity, uid) for owner, folder, validity, uid in store.locations(identity)
            if owner.strip().lower() == account]


def _digests(store, identity, locations):
    headers = store.message_headers(identity) or {}
    return {_hash(headers.get('message_id'), *loc) for loc in locations} - {''}


def record_mail(store, identity, field, *, seed=False):
    """Capture a manual mail task edit without copying the subject or the body."""
    locations = _locations(store, identity)
    if not locations or not all(safe_folder(loc[0]) for loc in locations):
        return
    row = _eligible(store, identity)
    if not row:
        return
    if field == 'due':
        code, value = 'd:', row['due'] if row.get('manual_due') else ''
    else:
        code = 's:'
        value = 'off' if row.get('task_enabled') is False else _STATES[row['state']]
    for digest in _digests(store, identity, locations):
        _record(store.db, code + digest, value, seed)


def _personal_key(identity):
    prefix, _, suffix = identity.partition(':')
    if prefix not in ('personal', 'local'):
        return ''
    key = 'p:' + suffix.replace('-', '').lower()
    return key if _KEY.fullmatch(key) else ''


def record_personal(db, identity, task, *, seed=False):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_replica'").fetchone():
        return  # Standalone local sticker stores.
    key = _personal_key(identity)
    if not key:
        return
    value = None
    if task is not None:
        value = dict(title=task['title'], notes=task['description'], state=_STATES[task['state']],
                     due=task['due'], important=bool(task['important']), project=task['project'] or NO_PROJECT)
        if not _valid_value(key, value):
            # Keep oversized personal notes local. If an already shared
            # task becomes private, withdraw only its former shared copy.
            if not db.execute('SELECT 1 FROM task_replica WHERE key=?', (key,)).fetchone():
                return
            value = None
    _record(db, key, value, seed)


def _prepare(store, account):
    owner = account.strip().lower()
    bound, prior = store.meta('account'), store.meta('task_replica_account')
    if not owner or any(a and a.strip().lower() != owner for a in (bound, prior)):
        raise ValueError('Синхронизация задач доступна только для ящика этой базы.')
    if prior:
        return owner
    db = store.db
    db.execute("INSERT INTO meta VALUES ('task_replica_account',?)", (owner,))
    # One-time upgrade. Seed manual edits only, never automatic 'open' defaults.
    changed = db.execute("""
        SELECT DISTINCT e.entity, e.field FROM events e JOIN letters l ON l.id=e.entity
        WHERE e.field IN ('state','due')
            OR (e.field='analysis' AND instr(e.payload,'"task_enabled"')>0)
    """).fetchall()
    for identity, field in changed:
        if field == 'analysis' and 'task_enabled' not in store.value(identity, 'analysis', {})[0]:
            continue
        record_mail(store, identity, field, seed=True)
    import personal_tasks
    for identity, task in personal_tasks.load(db).items():
        record_personal(db, identity, task, seed=True)
    return owner


def snapshot(store, account):
    """Return all known versions including tombstones, not just unacknowledged edits."""
    with store.db:
        _prepare(store, account)
        return {key: [stamp, writer, json.loads(payload)] for key, stamp, writer, payload in
                store.db.execute('SELECT key,stamp,writer,payload FROM task_replica WHERE applied>=0 ORDER BY key')}


def _letters(store, account, wanted):
    # The compact headers table also works when raw IMAP originals were released.
    rows = store.db.execute("""
        SELECT l.id,l.folder,l.validity,l.uid,h.payload
        FROM locations l LEFT JOIN original_headers h ON h.id=l.id
        WHERE l.account=? COLLATE NOCASE
    """, (account,))
    matched = {}
    for identity, folder, validity, uid, payload in rows:
        mid = json.loads(payload).get('message_id') if payload else None
        digest = _hash(mid, folder, validity, uid)
        if digest not in wanted:
            continue
        # A reused Message-ID must never silently complete two distinct letters.
        if not safe_folder(folder) or matched.setdefault(digest, identity) != identity:
            matched[digest] = None
    return matched


def _apply_mail(store, identity, field, value):
    row = _eligible(store, identity)
    if not row:
        return None
    if field == 'd':
        due = value or None
        if store.value(identity, 'due', None)[0] == due:
            return False
        store._change(identity, 'due', due, from_replica=True)
        return True
    from task_model import make_task
    from meeting_history import update_for

    task = make_task(row)
    enable = value != 'off'
    changed = False
    # Explicit manual tasks can exist even if local analysis did not infer one.
    # A rescheduling/cancellation notice is a source of an existing meeting,
    # never a new standalone task.
    if ((not enable and row.get('task_enabled') is not False)
            or (enable and not task and not update_for(row, task))):
        analysis, conflict = store.value(identity, 'analysis', {})
        if conflict or not analysis:
            return None
        store._change(identity, 'analysis', dict(analysis, task_enabled=enable), from_replica=True)
        changed = True
    if enable and row['state'] != _LABELS[value]:
        store._change(identity, 'state', _LABELS[value], from_replica=True)
        changed = True
    return changed


def _apply_personal(db, key, value, existing):
    import personal_tasks
    old = existing.get(key)
    identity = old['id'] if old else 'personal:' + key[2:]
    if old and (not valid_project(old['project']) or not _text(old['description'], 3000)):
        return None
    task = None
    if value is not None:
        task = personal_tasks.sticker(identity, value['title'], value['notes'], value['project'],
                                      _LABELS[value['state']], value['due'], value['important'])
    if task == old:
        return False
    personal_tasks.write(db, identity, task)
    return True


def merge(store, account, updates):
    """Merge a trusted snapshot and apply any now-matchable deferred updates.

    Returns True only when the local board needs refreshing. Missing messages
    and conflicted records are retried, even when the network snapshot is empty.
    """
    if not isinstance(updates, dict):
        raise ValueError('Некорректный формат данных задач.')
    db = store.db
    changed = False
    with db:
        owner = _prepare(store, account)
        for key, entry in updates.items():
            if not valid(key, entry):
                continue
            current = db.execute('SELECT stamp,writer FROM task_replica WHERE key=?', (key,)).fetchone()
            if current is None or (entry[0], entry[1]) > current:
                _write(db, key, *entry, _PENDING)
        pending = db.execute('SELECT key,payload FROM task_replica WHERE applied<=0').fetchall()
        wanted = {key[2:] for key, _ in pending if not key.startswith('p:')}
        matches = _letters(store, owner, wanted) if wanted else {}
        personal = None
        for key, payload in pending:
            value = json.loads(payload)
            if key.startswith('p:'):
                if personal is None:
                    import personal_tasks
                    personal = {_personal_key(i): t for i, t in personal_tasks.load(db).items()}
                applied = _apply_personal(db, key, value, personal)
            else:
                digest = key[2:]
                if digest not in matches:
                    continue
                identity = matches[digest]
                applied = _apply_mail(store, identity, key[0], value) if identity else None
            status = _WITHHELD if applied is None else _APPLIED
            db.execute('UPDATE task_replica SET applied=? WHERE key=? AND applied<>?', (status, key, status))
            changed |= bool(applied)
    return changed
