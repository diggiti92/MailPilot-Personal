"""Short display text for the register, using only already indexed fields."""
import re

from original_mail import FORWARD_MARKER, HISTORY_MARKER, SUBJECT_CONTRACTOR, is_mobile_mail_footer
from presentation import mail_timestamp
from reader_ui import document_summary
from review_set import REVISION_SEPARATOR


_PREFIX = re.compile(r'^(?:(?:fwd?|re|aw|ответ|пересылка|переслано|переадресация)(?:\[\d+\])?\s*:\s*)+', re.I)
_REFERENCE = re.compile(
    r'^(?:письмо\s+)?(?:исх(?:одящ\w*)?\.?\s*[№#:]?\s*|№\s*)'
    r'(?=[\w./–—-]*\d)[\w./–—-]+(?:\s+от\s+\d{1,2}[./]\d{1,2}[./](?:\d{4}|\d{2})'
    r'(?:\s*г\.)?(?:_\d+)?)?', re.I)
_GREETING = re.compile(
    r'^(?:(?:добрый (?:день|вечер)|доброе утро|здравствуйте)(?:,?\s+коллеги)?|(?:уважаемые\s+)?коллеги)'
    r'(?:[!,.\s]+|$)', re.I)
_COVER = re.compile(
    r'(?:без темы|письмо|пересылка|см\.? ниже|для сведения|для работы|в работу|'
    r'пересыла(?:ю|ем)|(?:просим|прошу|просьба)(?: вас)? (?:направить|передать|принять) в работу|'
    r'ссылка(?: на (?:файл|материалы|документы))?|link)', re.I)
_CONTACT = re.compile(
    r'^(?:с уважением\b|--|(?:тел(?:ефон)?|моб|e-?mail|от кого|отправлено|кому|from|to|от)\s*[:.]|'
    r'\+?\d[\d ()-]{7,}|[^\s<>@]+@[^\s<>@]+$|\d{1,2}\.\d{1,2}\.\d{2,4}.{0,120}пишет\s*:)', re.I)
_SIGNATURE_NAME = re.compile(r'[А-ЯЁ][а-яё-]+(?:\s+[А-ЯЁ][а-яё-]+){1,2}'
                             r'(?:\s+(?i:моб|тел|e-?mail)[.:].*)?')
_REFERENCE_ONLY = re.compile(r'(?:комплект(?: рд)?|рд|рабочая документация|шифр|ревизия №?\s*\d+)', re.I)
_RESULT = re.compile(
    r'^(?:о направлении |направля(?:ю|ем) (?:вам )?)?результат(?:ы|ов) (?:проверки|рассмотрения)'
    r' (?:комплекта )?(?:рд|рабочей документации)\b', re.I)
_LINK = re.compile(r'(?:https?://|www\.)[^\s<>]+', re.I)
_SEPARATORS = ' .,:;!·–—-'
_REVIEW_REPLY = re.compile(r'^(?:комплект\s+)?рд на (?:проверку|рассмотрение|согласование)\b', re.I)
_FILE_EXT = re.compile(r'\.(?:pdf|zip|rar|7z|docx?|xlsx?|pptx?|dwg|rtf|od[tsp]|txt|eml|jpe?g|png|tiff?)$', re.I)
_PLACEHOLDER = re.compile(
    r'(?:скан|scan|img|dsc|image|файл|прил(?:ожение)?|письмо|исх|документ|архив|вложение|фото|'
    r'сопроводительное письмо|untitled|document|attachment|[а-яa-z]{0,2})[\s.№\d()/_-]*', re.I)


def _clean(line, record):
    line = _PREFIX.sub('', ' '.join(_LINK.sub('', line).split()))
    if not line or is_mobile_mail_footer(line) or _CONTACT.match(line):
        return ''
    line = _GREETING.sub('', line)
    if company := SUBJECT_CONTRACTOR.match(line):
        line = line[company.end():].lstrip(_SEPARATORS)
    line = _REFERENCE.sub('', line).strip(_SEPARATORS)
    if line.startswith('(') and line.endswith(')'):
        line = line[1:-1].strip()
    project = record.get('project')
    if project:
        line = line.removeprefix(project + ' · ').removeprefix(project + '. ')
    if not line or _COVER.fullmatch(line) or not any(c.isalpha() for c in line):
        return ''
    return line[:1].upper() + line[1:]


def _excerpt(record):
    # Never scan the body, MIME parts, or attachment text during painting.
    for raw in (record.get('summary') or '')[:900].splitlines()[:10]:
        if raw.startswith('>') or FORWARD_MARKER.match(raw) or HISTORY_MARKER.match(raw):
            break
        if raw.strip().lower().startswith('с уважением'):
            break
        value = _clean(raw, record)
        if value and not _SIGNATURE_NAME.fullmatch(value):
            return value
    return ''


def _stage(record):
    if {'analysis','project'}.intersection(record.get('conflicts') or ()):
        return ''
    if record.get('approved_rd') is True:
        return 'РД утверждена'
    if record.get('review_candidate') is True or (
            record.get('review_requested') is True and document_summary(record)):
        return 'РД на проверку'
    return ''


def _without_code(title, record):
    for label in (record.get('review_sets') or ())[:4]:
        code = label.partition(REVISION_SEPARATOR)[0]
        if not code or code.casefold() not in title.casefold():
            continue
        title = re.sub(r'(?:шифр\s*[:№]?\s*)?(?<![\w./-])' + re.escape(code) +
                       r'(?![\w./-])(?:[\s·,]*(?:ревизия|рев\.?)\s*№?\s*\d+)?', '', title, flags=re.I)
    return ' '.join(title.replace('()', '').strip(_SEPARATORS).split())


def _file_hint(record):
    """Only indexed names are used. A filename isn't evidence of an instruction."""
    files = record.get('attachments') or ()
    for item in files[:12]:
        name = (item.get('name') or '')[:300].replace('\\','/').rsplit('/',1)[-1]
        stem = _FILE_EXT.sub('',name).replace('_',' ')
        caption = _clean(stem, record)
        if not caption or _PLACEHOLDER.fullmatch(caption) or not re.search(r'[a-zа-яё]{3}',caption,re.I):
            continue
        if _SIGNATURE_NAME.fullmatch(caption) or _REFERENCE_ONLY.fullmatch(caption):
            continue
        return caption, 'По имени вложения'
    if files:
        return 'Письмо с вложением' if len(files)==1 else 'Письмо с вложениями', ''
    return 'Без темы', ''


def topic_lines(record):
    """Return one main line and at most one complementary line for the current row."""
    if record.get('review_result') and not {'analysis','project'}.intersection(record.get('conflicts') or ()):
        action = record.get('action') or ''
        return 'Результаты рассмотрения РД', action if 'входящий номер' in action.lower() else ''
    subject = _clean((record.get('subject') or '')[:500], record)
    if stage := _stage(record):
        title = _without_code(subject, record)
        if (not title or _REFERENCE_ONLY.fullmatch(title) or
                title.casefold() in ('рд на проверку','утверждённая рд','рд утверждена')):
            return stage, ''
        return title, stage
    if event := record.get('invitation'):
        stamp = mail_timestamp(event.get('date'))
        details = ' · '.join(filter(None, (stamp, event.get('time'), event.get('place'))))
        return subject or event.get('kind') or 'Приглашение', details
    excerpt = _excerpt(record)
    # A reply may be reporting a decision under the original request's title.
    if _REVIEW_REPLY.match(subject) and re.match(r'^\s*(?:re|aw|ответ)\s*:', record.get('subject') or '', re.I):
        return (excerpt if excerpt and not _REVIEW_REPLY.match(excerpt) else 'Ответ по РД'), ''
    if result := _RESULT.match(subject):
        remaining = _without_code(subject[result.end():], record)
        if repeated := _RESULT.match(excerpt):
            excerpt = _without_code(excerpt[repeated.end():], record)
        return 'Результаты рассмотрения РД', remaining or excerpt
    if not subject:
        return (excerpt, '') if excerpt else _file_hint(record)
    if excerpt and excerpt.casefold() in subject.casefold():
        excerpt = ''
    elif excerpt.casefold().startswith(subject.casefold() + ' '):
        return excerpt, ''
    return subject, excerpt
