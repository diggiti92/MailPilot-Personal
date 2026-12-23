"""Read the original sender and document details from local EML data."""

import base64
import re
from dataclasses import dataclass, field
from datetime import date
from email import policy
from email.message import Message
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from functools import lru_cache


@dataclass(frozen=True)
class ForwardedOriginal:
    sender: str
    outgoing_number: str
    original_date: str
    subject: str
    body: str
    message: Message | None = field(default=None, repr=False, compare=False)
    container: Message | None = field(default=None, repr=False, compare=False)


FORWARD_SUBJECT = re.compile(r'^(?:fwd?(?:\[\d+\])?|пересылка|переслано|переадресация)\s*:', re.I)
FORWARD_COVER = re.compile(r'\b(?:пересылаю|пересылаем|переадресую|forwarding|forwarded)\b', re.I)
REPLY_SUBJECT = re.compile(r'^(?:re|aw|ответ)(?:\[\d+\])?\s*:', re.I)
FORWARD_MARKER = re.compile(
    r'^\s*[-–—_]*\s*(?:begin forwarded message|forwarded message|'
    r'пересылаемое сообщение|пересланное сообщение|перенаправленное сообщение|'
    r'пересылаемое письмо)\s*:?[\s–—_-]*$',
    re.I,
)
HISTORY_MARKER = re.compile(r'^\s*(?:(?:[-–—_]+\s*)?(?:original message|исходное сообщение)'
                            r'\s*:?[\s–—_-]*|on .+ wrote:)\s*$', re.I)
QUOTE = re.compile(r'^[ \t]*(?:>[ \t]*)+')
HEADER = re.compile(
    r'^\s*(from|от кого|от|sender|отправитель|sent|date|отправлено|дата(?: отправки)?|'
    r'to|кому|subject|тема|cc|копия)\s*:\s*(.*?)\s*$', re.I,
)
HEADER_LABELS = {
    'from': 'sender', 'от кого': 'sender', 'от': 'sender', 'sender': 'sender',
    'отправитель': 'sender', 'sent': 'date', 'date': 'date', 'отправлено': 'date',
    'дата': 'date', 'дата отправки': 'date', 'to': 'to', 'кому': 'to',
    'subject': 'subject', 'тема': 'subject', 'cc': 'cc', 'копия': 'cc',
}
NUMERIC_DATE = re.compile(r'(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)|'
                          r'(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4}|\d{2})(?!\d)')
RUSSIAN_MONTHS = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля',
                  'августа', 'сентября', 'октября', 'ноября', 'декабря')
RUSSIAN_DATE = re.compile(r'(?<!\d)(\d{1,2})\s+(' + '|'.join(RUSSIAN_MONTHS) +
                          r')\s+(\d{4})(?!\d)', re.I)
NUMBER = r'(?P<number>[\w]+(?:[./\\‐‑‒–—−-][\w]+)*)'
LETTER_SERIAL = r'[А-ЯЁA-Z]{2,12}[‐‑‒–—−-]\d+(?:[./-]\d+)*'
_DOCUMENT_END = r'(?=[\s,;:.)]|$)'
DOCUMENT = re.compile(
    r'\b(?:исх(?:одящ(?:ий|его|ее|ая))?\.?\s*(?:номер|[№#]|N(?:o\.?|°)?)\s*:?\s*'
    rf'|(?=исх{LETTER_SERIAL}{_DOCUMENT_END})'
    rf'|(?:исходящее\s+письмо\s+(?:№\s*)?|исх(?:\.\s*|\s+))(?={LETTER_SERIAL}{_DOCUMENT_END}))'
    + NUMBER + _DOCUMENT_END, re.I,
)
DOCUMENT_HEADER = re.compile(
    rf'^\s*(?:письмо\s+)?(?:№\s*|(?={LETTER_SERIAL}\s+от\s+))' + NUMBER + r'(?=\s+от\s+)', re.I,
)
FOLLOWING_DATE = re.compile(r'^\s*[,;]?\s*от\s+', re.I)
REFERENCE = re.compile(r'(?:\bв\s+ответ\s+на|\bответ\s+на|\bваш(?:е|его|ему)?\b|'
                       r'\b(?:на|к)\s+(?:письм\w*|исх\.))[^\n!?;]{0,120}$|\bна\s*$', re.I)
SENTENCE_END = re.compile(r'(?<=[.!?;])\s+(?=[А-ЯЁA-Z])')
LEGAL_FORM = r'(?P<form>ООО|АО|ПАО|ЗАО|ОАО|НАО|ФГУП|ГУП|МУП)\s+'
COMPANY_NAME = r'(?P<name>"[^"\r\n]+"|«[^»\r\n]+»|“[^”\r\n]+”|[\w-]+)'
SUBJECT_CONTRACTOR = re.compile(
    r'^(?:письмо\s+)?от\s+' + LEGAL_FORM + COMPANY_NAME
    + r'(?=[\s,.;:–—-]*(?:$|№|исх(?:одящ(?:ий|его|ее|ая))?\b))', re.I,
)
SENDER_CONTRACTOR = re.compile(LEGAL_FORM + COMPANY_NAME, re.I)
# Some letter numbers look like dates and omit №. Require a separate written
# date and one complete heading so a list of letters cannot become one number.
SLASH_DOCUMENT = re.compile(
    r'(?:(?:письмо\s+)?от\s+' + LEGAL_FORM + COMPANY_NAME + r'[\s,.;–—-]*)?'
    r'исх\.?\s*:\s*(?P<number>\d{1,2}/\d{1,2}/\d{1,3})\s+от\s+'
    r'(?P<date>\d{1,2}\.\d{1,2}\.(?:\d{2}|\d{4}))(?:\s*г)?\.?', re.I,
)
_MOBILE_FOOTER = re.compile(
    r'(?:отправлено\s+из\s+(?:'
    r'мобильной\s+(?:версии\s+)?[«"]?почты\s+mail(?:\.ru)?[»"]?'
    r'|мобильного\s+приложения\s+[«"]?(?:почта\s+)?mail(?:\.ru)?[»"]?'
    r'|(?:приложения\s+)?outlook\s+для\s+(?:ios|android)'
    r'|(?:мобильного\s+приложения\s+|приложения\s+)?gmail)'
    r'|отправлено\s+с\s+(?:(?:моего|устройства|телефона)\s+)?(?:iphone|ipad|android)'
    r'|sent\s+from\s+(?:(?:my\s+)?(?:iphone|ipad|android)|outlook\s+for\s+(?:ios|android))'
    r'|(?:get\s+outlook\s+for|получить\s+outlook\s+для)\s+(?:ios|android))[.!]*', re.I,
)


def is_mobile_mail_footer(line):
    """Recognize a complete automatic mobile signature line."""
    return bool(_MOBILE_FOOTER.fullmatch(line.strip()))


def remove_mobile_mail_footers(text):
    return ''.join(line for line in text.splitlines(keepends=True) if not is_mobile_mail_footer(line))


def _show_envelope(record):
    # Forwarded text in a sent message describes a different delivery. Replies
    # can also contain an old From and company in their quoted history.
    return (record.get('direction') == 'Исходящее'
            or bool(REPLY_SUBJECT.match((record.get('subject') or '').strip())))


def sender_source(record):
    """Full address for the author shown in the UI. Never an SMTP reply target."""
    sender = (record.get('sender') or '').strip()
    if _show_envelope(record):
        return sender
    return (record.get('original_sender') or '').strip() or sender


def sender_identity(record):
    """Incoming contractor if identified, otherwise the author's full From."""
    if not _show_envelope(record):
        company = (record.get('contractor') or '').strip()
        if company:
            return company
    return sender_source(record)


@lru_cache(maxsize=1024)
def _name(value):
    # Plain names (including commas) are not necessarily RFC address lists.
    return (parseaddr(value)[0] or value) if '<' in value else value


def displayed_sender(record):
    """Short consistent author label for lists, reader, register and notifications."""
    return _name(sender_identity(record))


def original_author(record):
    """Keep the original author's name as secondary context for a forward."""
    source = (record.get('original_sender') or '').strip()
    sender = (record.get('sender') or '').strip()
    if not source or not sender or source == sender or REPLY_SUBJECT.match((record.get('subject') or '').strip()):
        return ''
    address = parseaddr(source)[1]
    if '@' in address and address.casefold() == parseaddr(sender)[1].casefold():
        return ''
    return _name(source)


def forwarded_by(record):
    if record.get('direction') != 'Исходящее' and original_author(record):
        return _name(record['sender'].strip())
    return ''


def _contractor_name(match):
    name = match['name']
    if name.startswith(('"', '«', '“')):
        name = name[1:-1]
    name = ' '.join(name.split())
    return f"{match['form'].upper()} «{name}»" if name else ''


def contractor_from_subject(subject):
    """Read an explicit company name prefixed by «от» in a subject."""
    match = SUBJECT_CONTRACTOR.match(subject.strip())
    return _contractor_name(match) if match else ''


def contractor_from_source(subject, sender):
    """Identify a company in the original subject or From display name."""
    if contractor := contractor_from_subject(subject):
        return contractor
    addresses = getaddresses([sender])
    if len(addresses) != 1:
        return ''
    display, _ = addresses[0]
    match = SENDER_CONTRACTOR.fullmatch(display.strip())
    return _contractor_name(match) if match else ''


def _format_date(year, month, day):
    year = int(year)
    if year < 100:
        year += 2000
    try:
        return date(year, int(month), int(day)).isoformat()
    except ValueError:
        return ''


def _date(text, *, leading=False):
    text = text.lstrip()
    if not leading:
        try:
            return parsedate_to_datetime(text).date().isoformat()
        except (ValueError, OverflowError, TypeError):
            pass
    numeric = NUMERIC_DATE.match if leading else NUMERIC_DATE.search
    named = RUSSIAN_DATE.match if leading else RUSSIAN_DATE.search
    if match := numeric(text):
        year, month, day = match.group(1, 2, 3) if match[1] else match.group(6, 5, 4)
        return _format_date(year, month, day)
    if match := named(text):
        day, month, year = match.groups()
        return _format_date(year, RUSSIAN_MONTHS.index(month.casefold()) + 1, day)
    return ''


def extract_document_details(text):
    """Return a consistently identified outgoing number and its written date."""
    if match := SLASH_DOCUMENT.fullmatch(text.strip()):
        if day := _date(match['date'], leading=True):
            return match['number'], day
    candidates = []
    for line in text.splitlines():
        if QUOTE.match(line):
            continue
        for match in DOCUMENT.finditer(line):
            prefix = SENTENCE_END.split(line[:match.start()])[-1]
            if REFERENCE.search(prefix) and not re.search(r'\bнаш\s*$', prefix, re.I):
                continue
            number = match['number']
            if any(char.isdecimal() for char in number):
                tail = line[match.end():]
                date_start = FOLLOWING_DATE.match(tail)
                candidates.append((number, _date(tail[date_start.end():], leading=True) if date_start else ''))
    if not candidates and (match := DOCUMENT_HEADER.match(text)):
        tail = text[match.end():]
        date_start = FOLLOWING_DATE.match(tail)
        if day := _date(tail[date_start.end():], leading=True):
            candidates.append((match['number'], day))
    numbers = {number for number, _ in candidates}
    if len(numbers) != 1:
        return '', ''
    dates = {day for _, day in candidates if day}
    return numbers.pop(), dates.pop() if len(dates) == 1 else ''


def active_document_details(subject, body):
    number, written_date = extract_document_details(body)
    if number or DOCUMENT.search(body):
        return number, written_date
    # A forwarded reply can still carry the previous document's number.
    subject = subject.strip()
    for _ in range(10):
        prefix = FORWARD_SUBJECT.match(subject)
        if not prefix:
            return ('', '') if REPLY_SUBJECT.match(subject) else extract_document_details(subject)
        subject = subject[prefix.end():].lstrip()
    return '', ''


def _unquote(line, level):
    return re.sub(r'^[ \t]*(?:>[ \t]*){1,' + str(level) + '}', '', line) if level else line


def _level(line):
    match = QUOTE.match(line)
    return match[0].count('>') if match else 0


def _inline_headers(lines, start):
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start == len(lines):
        return {}, start, 0
    level = _level(lines[start])
    values = {}
    while start < len(lines):
        row = _unquote(lines[start], level)
        match = HEADER.match(row)
        if not match:
            # HTML mail may put a blank line between each header field.
            if not row.strip() and start + 1 < len(lines) and HEADER.match(_unquote(lines[start + 1], level)):
                start += 1
                continue
            break
        name = HEADER_LABELS[match[1].casefold()]
        if name in values:
            break
        values[name] = match[2]
        start += 1
    if not values.get('sender') or not (values.get('date') or values.get('subject') or values.get('to')):
        return {}, start, level
    return values, start, level


def _content_without_history(body):
    lines = body.splitlines()
    for index, row in enumerate(lines):
        if FORWARD_MARKER.match(row) or HISTORY_MARKER.match(row) or QUOTE.match(row):
            return '\n'.join(lines[:index]).strip()
        if (match := HEADER.match(row)) and HEADER_LABELS[match[1].casefold()] == 'sender':
            headers, _, _ = _inline_headers(lines, index)
            if headers:
                return '\n'.join(lines[:index]).strip()
    return body.strip()


def _message_body(message):
    from core import HtmlText, clean

    part = message.get_body(preferencelist=('plain', 'html'))
    if not part:
        return ''
    try:
        body = part.get_content()
    except (LookupError, UnicodeError):
        body = (part.get_payload(decode=True) or b'').decode('utf-8', 'replace')
    if part.get_content_type() == 'text/html':
        parser = HtmlText()
        parser.feed(body)
        body = ''.join(parser.result)
    return clean(body)


def _forwarded_parts(message):
    # Stop at each attached original. Its own attachments belong to its history.
    if message.get_content_type() == 'message/rfc822' or (message.get_filename() or '').casefold().endswith('.eml'):
        yield message
    elif message.is_multipart():
        for part in message.iter_parts():
            yield from _forwarded_parts(part)


def _decode_forwarded_part(container):
    payload = container.get_payload()
    if not isinstance(payload, list):
        raw = container.get_payload(decode=True)
        return BytesParser(policy=policy.default).parsebytes(raw) if raw else None
    if len(payload) != 1 or not isinstance(original := payload[0], Message):
        return None
    # Some providers encode an attached message although RFC 2046 forbids it.
    if container.get('Content-Transfer-Encoding', '').lower() != 'base64':
        return original
    encoded = original.get_payload()
    if not isinstance(encoded, str):
        return None
    try:
        raw = base64.b64decode(''.join(encoded.split()), validate=True)
    except ValueError:
        return None
    return BytesParser(policy=policy.default).parsebytes(raw)


def looks_forwarded(message, body):
    subject = str(message.get('Subject', '')).strip()
    if REPLY_SUBJECT.match(subject):
        return False
    if FORWARD_SUBJECT.match(subject) or next(_forwarded_parts(message), None) is not None:
        return True
    return _has_forward_marker(body) or _inspect_inline(subject, body) is not None


def _has_forward_marker(body):
    for line in body.splitlines():
        if HISTORY_MARKER.match(line):
            break
        if FORWARD_MARKER.match(line):
            return True
    return False


def contractor_from_mail(subject, body, sender='', original_sender=None):
    """Recover the company from already-stored text and sender metadata."""
    subject = subject.strip()
    if original_sender == '':
        return ''
    if REPLY_SUBJECT.match(subject):
        return contractor_from_source('', sender)
    original = _inspect_inline(subject, body, known_sender=original_sender)
    if original:
        return contractor_from_source(original.subject, original.sender)
    if original_sender and original_sender != sender:
        return contractor_from_source('', original_sender)
    if FORWARD_SUBJECT.match(subject) or _has_forward_marker(body):
        return ''
    return contractor_from_source(subject, sender)


def _build_original(sender, date_header, subject, body, message=None, container=None):
    if not sender:
        return None
    number, document_date = active_document_details(subject, body)
    return ForwardedOriginal(sender, number, document_date or _date(date_header), subject, body, message, container)


def inspect_forwarded(message, body):
    """Recognize a single inline or attached original and keep its active body."""
    subject = str(message.get('Subject', '')).strip()
    if REPLY_SUBJECT.match(subject):
        return None
    attached = list(_forwarded_parts(message))
    if len(attached) > 1:
        return None
    if attached:
        container = attached[0]
        original = _decode_forwarded_part(container)
        if original is None:
            return None
        return _build_original(str(original.get('From', '')).strip(), str(original.get('Date', '')),
                               str(original.get('Subject', '')), _content_without_history(_message_body(original)),
                               original, container)

    return _inspect_inline(subject, body)


def _inspect_inline(subject, body, *, known_sender=None):
    matched_sender = known_sender is None
    original = None
    # Follow explicitly labeled forwards without interpreting a reply as another hop.
    for _ in range(10):
        hop = _inline_forward(subject, body)
        if hop is None:
            break
        original, body = hop
        matched_sender = matched_sender or original['sender'] == known_sender
        subject = original.get('subject', '').strip()
        if not FORWARD_SUBJECT.match(subject):
            break
    if original is None or not matched_sender:
        return None
    return _build_original(original['sender'], original.get('date', ''), subject, _content_without_history(body))


def _inline_forward(subject, body):
    forwarded_subject = bool(FORWARD_SUBJECT.match(subject))
    lines = body.splitlines()
    for index, row in enumerate(lines):
        history = HISTORY_MARKER.match(row)
        explicit_cover = index <= 8 and FORWARD_COVER.search('\n'.join(lines[:index]))
        if history and not (forwarded_subject or explicit_cover):
            return None
        marker = FORWARD_MARKER.match(row) or history
        sender_header = HEADER.match(row)
        if not marker and not (sender_header and HEADER_LABELS[sender_header[1].casefold()] == 'sender'):
            continue
        values, start, level = _inline_headers(lines, index + bool(marker))
        # Outlook and Mail.ru sometimes show only the header block. Require all
        # header fields after a short cover message in the absence of a forward marker.
        header_block = {'sender', 'date', 'subject', 'to'}.issubset(values)
        short_cover = index <= 8 and sum(map(len, lines[:index])) <= 280
        if values and (marker or forwarded_subject or (header_block and short_cover)):
            return values, '\n'.join(_unquote(line, level) for line in lines[start:])
    return None
