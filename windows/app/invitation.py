"""Read active commission and meeting invitations without contacting a calendar."""

from datetime import date, timedelta
import re
from urllib.parse import urlsplit

from mail_context import MEETING, QUOTED_REPLY, REPLY, top
from original_mail import RUSSIAN_MONTHS


COMMISSION = r'\bкомисси(?:я|и|ю|ей|ями|ях|ям)\b|\bкомиссионн\w*\s+(?:осмотр|обследован)'
EVENT = re.compile(rf'{COMMISSION}|{MEETING}', re.I)
COMMISSION_KIND = re.compile(COMMISSION, re.I)
ACTIVE = re.compile(
    r'\b(?:приглаша\w*|приглашение|состоится|запланирован\w*|назначен\w*|перенос\w*|перенес\w*|'
    r'проводим|будет\s+проводиться|проводится|принять\s+участие|просьба\s+присутствовать|явка\s+обязательна)\b', re.I,
)
PAST_TOPIC = re.compile(r'^(?:(?:re|fw|fwd|ответ)\s*:\s*)*(?:протокол|итоги|результаты|отч[её]т)\b', re.I)
INACTIVE = re.compile(r'\b(?:отмен(?:яется|ен\w*|ён\w*|или|яем)|не\s+состоится|состоял(?:ось|ась|ся)|'
                      r'прошедш\w*|состоявш\w*|прошл(?:о|а)|прошлого)\b', re.I)
DATE = re.compile(
    r'(?<![\w./-])(?:(?P<iso>20\d\d-\d{1,2}-\d{1,2})|'
    r'(?P<day>\d{1,2})(?:[./](?P<month>\d{1,2})(?:[./](?P<year>20\d\d|\d\d))?|'
    r'\s+(?P<named>' + '|'.join(RUSSIAN_MONTHS) + r')(?:\s+(?P<named_year>20\d\d))?))'
    r'(?![\w/-]|\.\d)', re.I,
)
ANNOUNCEMENT_DATE = re.compile(r'\b(?:дата(?:\s+и\s+время|\s+проведения)?|когда|начало)(?:\s*[:–—-]|\s*$)', re.I)
RESPONSE_DATE = re.compile(r'\b(?:до|не\s+позднее)\s*$', re.I)
RESCHEDULED_DATE = re.compile(r'\b(?:перенос\w*|перенес\w*).{0,90}\bна\s*$', re.I)
TIME = re.compile(r'(?<![\d.:])(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)(?!\d)')
LABELED_TIME = re.compile(
    r'\b(?:в|на(?=\s*\d{1,2}[-–—])|начало\s*[:–—-]|время\s*[:–—-]|вкс\s*:)\s*(?P<hour>[01]?\d|2[0-3])'
    r'[.\-–—](?P<minute>[0-5]\d)(?!\d|[.\-]\d)', re.I,
)
RELATIVE_DAY = re.compile(r'\b(сегодня|завтра)\b', re.I)
CONFIRMED_TIME = re.compile(r'(?<!не )\b(?:согласован[аоы]?|подтвержд[её]н[аоы]?|подтверждаю|подтверждаем|перенес[её]н[аоы]?)\b', re.I)
LOCATION = re.compile(r'\b(?:место(?:\s+(?:проведения|встречи|сбора))?|адрес|площадка|сбор)\s*[:–—-]\s*(.+)', re.I)
EVENT_LOCATION = re.compile(
    r'\b(?:место\s+(?:проведения|встречи|сбора)|сбор)(?:\s+(?:комиссии|совещания|участников))?\s*[:–—-]\s*(.+)',
    re.I,
)
LOCATION_PHRASE = re.compile(r'\b(?:КПП|штаб\w*\s+(?:строительства|объекта)|в\s+(?:переговорн\w*|'
                             r'кабинет\w*|офис\w*|зал\w*|штаб\w*)|на\s+(?:площадк\w*|объект\w*)|онлайн)'
                             r'[^;\n]*', re.I)
URL = re.compile(r'https?://[^\s<>"\']+', re.I)
LINK_LABEL = re.compile(r'\b(?:ссылка|подключ|присоедин|вкс|join)', re.I)


def _segments(text):
    return [line.strip() for line in re.split(r'[\n;]+|(?<=[.!?])\s+(?=[А-ЯЁA-Z])', text) if line.strip()]


def _event_date(match, received):
    if match['iso']:
        year, month, day = map(int, match['iso'].split('-'))
    else:
        day = int(match['day'])
        month = int(match['month']) if match['month'] else RUSSIAN_MONTHS.index(match['named'].casefold()) + 1
        year = match['year'] or match['named_year']
        if year is not None:
            year = int(year) + (2000 if len(year) == 2 else 0)
        elif received is None:
            return ''
        else:
            year = received.year + (received.month >= 11 and month <= 2)
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ''


def _date_and_line(lines, received):
    ranked = []
    for line in lines:
        if received and RELATIVE_DAY.search(line) and (EVENT.search(line) or ACTIVE.search(line) or _event_time([line])):
            for match in RELATIVE_DAY.finditer(line):
                if not RESPONSE_DATE.search(line[:match.start()]):
                    offset = int(match[0].casefold() == 'завтра')
                    if not offset or received < date.max:
                        ranked.append((2, (received + timedelta(days=offset)).isoformat(), line))
        for match in DATE.finditer(line):
            prefix = line[:match.start()]
            if RESPONSE_DATE.search(prefix):
                continue
            value = _event_date(match, received)
            if not value:
                continue
            rank = (4 if RESCHEDULED_DATE.search(prefix) else 3 if ANNOUNCEMENT_DATE.search(prefix) else
                    2 if EVENT.search(line) or ACTIVE.search(line) else 1)
            ranked.append((rank, value, line))
    best = max((rank for rank, _, _ in ranked), default=0)
    values = {value: line for rank, value, line in ranked if rank == best}
    return next(iter(values.items())) if len(values) == 1 else ('', '')


def _event_time(lines):
    for line in lines:
        for match in (*TIME.finditer(line), *LABELED_TIME.finditer(line)):
            if not RESPONSE_DATE.search(line[:match.start()]):
                return f'{int(match["hour"]):02}:{match["minute"]}'
    return ''


def _link(lines):
    labeled = []
    all_links = []
    for line in lines:
        for match in URL.finditer(line):
            value = match[0].rstrip('.,;)!]')
            try:
                host = urlsplit(value).hostname
            except ValueError:
                continue
            if host and len(value) <= 500:
                all_links.append(value)
                if LINK_LABEL.search(line[:match.start()]):
                    labeled.append(value)
    candidates = set(labeled or all_links)
    return candidates.pop() if len(candidates) == 1 else ''


def _place(lines, original_lines):
    for pattern in (EVENT_LOCATION, LOCATION):
        for line in original_lines if pattern is EVENT_LOCATION else lines:
            if label := pattern.search(line):
                place = URL.split(label[1], maxsplit=1)[0].strip(' .;,')
                if place:
                    return place[:300]
    for line in lines:
        if location := LOCATION_PHRASE.search(line):
            place = URL.split(location[0], maxsplit=1)[0].strip(' .;,')
            return place[:300]
    return ''


def read_invitation(record):
    """Extract an active event from its current subject and message text."""
    subject = record.get('subject', '').strip()
    body = top(record)
    reply = bool(REPLY.match(subject))
    if (reply and QUOTED_REPLY.match(body)) or PAST_TOPIC.match(subject) or INACTIVE.search(subject + '\n' + body):
        return {}
    body_lines = _segments(body)
    subject_lines = _segments(subject)
    active_lines = [line for line in body_lines if EVENT.search(line) and ACTIVE.search(line)]
    body_request = bool(active_lines or (EVENT.search(body) and ACTIVE.search(body)))
    subject_event = EVENT.search(subject)
    if reply and not body_request and not (subject_event and _event_time(body_lines) and
                                           CONFIRMED_TIME.search(body)):
        return {}
    if not (body_request or subject_event or (EVENT.search(body) and ACTIVE.search(subject))):
        return {}
    event_text = active_lines[0] if active_lines else subject if subject_event else body
    event = EVENT.search(event_text)
    kind = 'Комиссия' if COMMISSION_KIND.fullmatch(event[0]) else 'Совещание'
    try:
        received = date.fromisoformat(record.get('date', '')[:10])
    except ValueError:
        received = None
    event_date, date_line = _date_and_line(body_lines, received)
    if not event_date and not reply:
        event_date, date_line = _date_and_line(subject_lines, received)
    lines = ([date_line] if date_line else []) + body_lines + ([] if reply else subject_lines)
    return dict(kind=kind, date=event_date, time=_event_time(lines),
                place=_place(lines, body.splitlines() + ([] if reply else [subject])), link=_link(lines))


def invitation_details(record):
    stored = record.get('invitation')
    if not isinstance(stored, dict):
        return read_invitation(record)
    # Older letters may already have a saved meeting, but no time for "в 14-30".
    # Fill just the missing facts without rewriting the letter or its PDF evidence.
    if stored.get('kind') == 'Совещание' and (not stored.get('time') or not stored.get('date')):
        parsed = read_invitation(record)
        if parsed.get('kind') == 'Совещание':
            return {**stored, **{k: parsed[k] for k in ('date', 'time') if not stored.get(k) and parsed[k]}}
    return stored
