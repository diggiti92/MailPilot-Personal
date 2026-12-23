"""Build a confirmed drawing-set chronology from existing local mail records."""

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import re

from original_mail import _date, displayed_sender
from review_set import DASHES, REVISION_SEPARATOR, filter_review_sets


_UNASSIGNED = {'Без объекта', 'Проверить', 'Смешанное'}
_DIRECTIONS = frozenset(('Входящее', 'Исходящее'))
_MOSCOW = timezone(timedelta(hours=3))
_MESSAGE_ID = re.compile(r'<[^<>\s]+>')
_CODE_SPACE = re.compile(r'\s*([./-])\s*')
_DOCUMENT_REPLY = re.compile(
    r'\b(?:(?:в\s+)?ответ\s+на\s+|на\s+(?=ваш(?:е)?\s+))'
    r'(?:ваш(?:е)?\s+)?(?:письмо\s*)?(?:(?:исх|вх)(?:одящ(?:ее|ий))?\.?\s*)?'
    r'(?:№|#|N(?:o\.?)?)\s*(?P<number>[\w]+(?:[./\\‐‑‒–—−-][\w]+)*)'
    r'(?:\s+от\s+(?P<date>20\d{2}-\d{1,2}-\d{1,2}|\d{1,2}[./]\d{1,2}[./](?:20\d{2}|\d{2})(?!\d)))?',
    re.I,
)


def _code_key(value):
    code = value.split(REVISION_SEPARATOR, 1)[0].strip().translate(DASHES).upper()
    return _CODE_SPACE.sub(r'\1', code)


def _stored_sets(record):
    result = {}
    labels = (label for label in (record.get('review_sets') or ()) if isinstance(label, str))
    for label in filter_review_sets(labels):
        code = _code_key(label)
        if not code:
            continue
        revisions = result.setdefault(code, [])
        revision = label.partition(REVISION_SEPARATOR)[2].strip()
        if revision and revision not in revisions:
            revisions.append(revision)
    return result


def review_codes(record):
    """Distinct base drawing codes in their indexed order."""
    return tuple(_stored_sets(record))


def _qualified_code(code):
    # A short section label can recur in unrelated drawings. For these, require a
    # direct message, document or manual link rather than joining by label alone.
    parts = re.split(r'[./-]', code)
    digits = sum(char.isdecimal() for char in code)
    letters = sum(char.isalpha() for char in code)
    return (digits > 0 and letters > 0 and
            ((len(parts) >= 3 and digits + letters >= 6) or
             (len(parts) == 2 and digits >= 4 and letters >= 2)))


def _number_key(value):
    return value.strip().lstrip('№').strip().translate(DASHES).upper()


def _project(record):
    value = (record.get('project') or '').strip()
    return value.casefold() if value and value not in _UNASSIGNED else None


def _date_order(record):
    try:
        stamp = datetime.fromisoformat(record.get('date') or '')
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=_MOSCOW)
        return (False, stamp.astimezone(timezone.utc), record['id'])
    except (OverflowError, TypeError, ValueError):
        return (True, datetime.max.replace(tzinfo=timezone.utc), record['id'])


def _mail_parents(records, headers):
    message_headers = {identity: headers.get(identity) or record for identity, record in records.items()}
    owners = defaultdict(list)
    for identity, fields in message_headers.items():
        identifiers = _MESSAGE_ID.findall(fields.get('message_id') or '')
        if len(identifiers) == 1:
            owners[identifiers[0]].append(identity)
    for identity, fields in message_headers.items():
        direct = _MESSAGE_ID.findall(fields.get('in_reply_to') or '')
        local = list(dict.fromkeys(key for key in direct if key in owners))
        if len(local) > 1:
            continue
        if not local:
            references = reversed(_MESSAGE_ID.findall(fields.get('references') or ''))
            local = [key] if (key := next((item for item in references if item in owners), None)) else []
        if local and len(owners[local[0]]) == 1:
            yield identity, owners[local[0]][0]


def _document_parents(records, selected):
    from reader_ui import _current_message

    by_number = defaultdict(list)
    for record in records.values():
        number = _number_key(record.get('outgoing_number') or '')
        if number:
            by_number[number].append(record)
    if not by_number:
        return
    for identity in selected:
        record = records[identity]
        direction = record.get('direction')
        if direction not in _DIRECTIONS:
            continue
        if not (_DOCUMENT_REPLY.search(record.get('subject') or '') or _DOCUMENT_REPLY.search(record.get('body') or '')):
            continue
        subject, body = _current_message(record)
        for source in (subject, body):
            for match in _DOCUMENT_REPLY.finditer(source):
                number = _number_key(match['number'])
                if not any(char.isdecimal() for char in number):
                    continue
                statement_date = _date(match['date'], leading=True) if match['date'] else ''
                if match['date'] and not statement_date:
                    continue
                possible = [other['id'] for other in by_number[number]
                            if other.get('direction') in _DIRECTIONS and other['direction'] != direction
                            and (not statement_date or other.get('original_date') == statement_date)]
                if len(possible) == 1:
                    yield identity, possible[0]


def _matching_links(links, code, by_id):
    for edge in links:
        if not isinstance(edge, (tuple, list)) or len(edge) != 3 or not all(isinstance(value, str) for value in edge):
            continue
        left, right, label = edge
        if left != right and left in by_id and right in by_id and _code_key(label) == code:
            yield left, right


def _related_records(records, anchor_id, code, headers, links):
    by_id = {record['id']: record for record in records}
    if not isinstance(code, str) or anchor_id not in by_id:
        return {}, {}, {}
    code = _code_key(code)
    if not code:
        return {}, {}, {}
    manual = list(_matching_links(links, code, by_id))
    labels = {identity: _stored_sets(record) for identity, record in by_id.items()}
    if code not in labels[anchor_id] and not any(anchor_id in pair for pair in manual):
        return {}, {}, {}

    anchor = by_id[anchor_id]
    project = _project(anchor)
    qualified = _qualified_code(code) and anchor.get('project') != 'Смешанное'
    matching = {_project(record) for key, record in by_id.items() if code in labels[key]} - {None}
    if project is None:
        peers = {peer for edge in manual if anchor_id in edge for peer in edge if peer != anchor_id}
        linked_projects = {_project(by_id[peer]) for peer in peers}
        linked_projects.discard(None)
        if len(linked_projects) == 1:
            project = linked_projects.pop()
    if project is None and qualified and len(matching) == 1:
        project = next(iter(matching))
    compatible = {identity: record for identity, record in by_id.items()
                  if identity == anchor_id or (record.get('project') != 'Смешанное'
                                               and _project(record) in (None, project)
                                               and (not labels[identity] or code in labels[identity]))}

    adjacency = defaultdict(dict)

    def connect(edges, reason):
        for left, right in edges:
            if left != right and left in compatible and right in compatible:
                adjacency[left].setdefault(right, reason)
                adjacency[right].setdefault(left, reason)

    connect(manual, 'Связано вручную')
    connect(_mail_parents(by_id, headers), 'Связано по цепочке писем')
    connect(_document_parents(by_id, compatible), 'Ссылка на номер письма')

    reasons = {anchor_id: 'Выбранное письмо'}
    if qualified:
        # A complete matching code can establish history without a named project.
        # If several projects use it, do not infer a site from an unassigned letter.
        for identity, record in compatible.items():
            shared = _project(record) == project and project is not None
            if code in labels[identity] and (shared or len(matching) <= 1):
                same_project = shared and _project(anchor) == project
                reasons.setdefault(identity, 'Тот же шифр и объект' if same_project else 'Тот же шифр')
    queue = deque(reasons)
    while queue:
        current = queue.popleft()
        for identity, reason in adjacency[current].items():
            if identity not in reasons:
                reasons[identity] = reason
                queue.append(identity)
    revisions = {identity: tuple(labels[identity].get(code, ())) for identity in compatible}
    return compatible, reasons, revisions


def _history_entry(record, reason, revisions):
    return {
        'id': record['id'], 'date': record.get('date') or '', 'subject': record.get('subject') or '',
        'direction': record.get('direction') or '', 'project': record.get('project') or '',
        'organization': displayed_sender(record),
        'outgoing_number': record.get('outgoing_number') or '', 'original_date': record.get('original_date') or '',
        'revisions': revisions, 'reason': reason,
    }


def build_review_history(records, anchor_id, code, *, headers=None, links=()):
    """Return confirmed correspondence for a selected exact code, oldest first."""
    compatible, reasons, revisions = _related_records(records, anchor_id, code, headers or {}, links)
    ordered = sorted((compatible[identity] for identity in reasons), key=_date_order)
    return [_history_entry(record, reasons[record['id']], revisions[record['id']]) for record in ordered]


def review_history_candidates(records, anchor_id, code, *, headers=None, links=()):
    """Offer compatible, unlinked rows for an explicit user decision."""
    compatible, reasons, _ = _related_records(records, anchor_id, code, headers or {}, links)
    return sorted((record for identity, record in compatible.items() if identity not in reasons), key=_date_order)
