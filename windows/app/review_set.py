"""Recognize locally stated drawing set codes and their revisions."""

import re

from original_mail import LETTER_SERIAL


MAX_REVIEW_SETS = 40
MAX_REVIEW_SET_LENGTH = 120
REVISION_SEPARATOR = ' · ревизия '
DASHES = str.maketrans('‐‑‒–—−', '------')
_SPLIT_PREFIX = re.compile(r'(?<![\w./-])(\d{4,12})\s*-\s*(\d{1,8})\s*-\s*(?=[А-ЯЁA-Z])', re.I)

_LETTERS = 'A-Za-zА-Яа-яЁё'
_ALNUM = _LETTERS + '0-9'
_PART = rf'[{_ALNUM}]{{1,12}}'
_CODE = re.compile(rf'(?<![{_ALNUM}./-]){_PART}(?:[./-]{_PART}){{1,7}}(?![{_ALNUM}/-])')
_CODE_PREFIX = re.compile(
    r'\b(?:шифр|код|обозначение|комплект[а-яё]*)'
    r'(?:\s+(?:комплекта|рд|рабочей документации))?\s*[:№#"«(]?\s*$', re.I,
)
_LETTER_REFERENCE = re.compile(
    r'\b(?:исх(?:одящ[а-яё]+)?|вх(?:одящ[а-яё]+)?|письм[а-яё]+|договор[а-яё]*)[ .№:#]*$', re.I,
)
_PROJECT_FIELD = re.compile(r'\b(?:объект|проект|project)\s*[:№]?\s*$', re.I)
_SHORT_LABEL = re.compile(rf'[{_LETTERS}]+-\d{{1,2}}')
_TIMESTAMP = re.compile(r'\d{4}-\d\d-\d\d[TТ]\d\d$', re.I)
_REVISION_WORD = r'(?:ревизия|ревиз\.?|рев\.?|редакция|ред\.?|revision|rev\.?)'
_REVISION_VALUE = rf'(?:\d{{1,4}}(?:\.\d{{1,4}}){{0,2}}[{_LETTERS}]?|[{_LETTERS}]\d{{0,4}})(?![{_ALNUM}]|\.\d)'
_REVISION = re.compile(rf'^[\s.,:;()_\[\]«»"-]*{_REVISION_WORD}[\s_.:№#-]*({_REVISION_VALUE})', re.I)
_REVISION_SUFFIX = re.compile(rf'[-_.](?={_REVISION_WORD}[\s_.:№#-]*{_REVISION_VALUE})', re.I)
_FILE_EXTENSION = re.compile(r'\.(?:7z|csv|docx?|dwg|dxf|eml|ifc|jpe?g|pdf|png|rar|rtf|tiff?|txt|xlsx?|zip)$', re.I)
_ANNEX_LABEL = (r'(?:ПРИЛ(?:ОЖЕНИЕ)?|ANNEX|APPENDIX)(?:[ \t]*[./-][ \t]*|[ \t]+|(?=№))'
                r'(?:№[ \t]*)?\d{1,4}(?:\.\d{1,3})*')
_ANNEX_ONLY = re.compile(_ANNEX_LABEL, re.I)
_OUTGOING_REFERENCE = re.compile(r'исх\.?\s*' + LETTER_SERIAL, re.I)
_ANNEX_REFERENCE = re.compile(rf'(?<![{_ALNUM}./-]){_ANNEX_LABEL}(?![{_ALNUM}])(?:[ \t]*[-_.:]+(?=[{_ALNUM}]))?', re.I)
_GENERIC_PARTS = frozenset((
    'ИСХ', 'ВХ', 'КОМПЛЕКТ', 'КОПИЯ', 'ОТЧЕТ', 'ОТЧЁТ', 'ПИСЬМО', 'ПРИЛОЖЕНИЕ',
    'ПРОЕКТ', 'СКАН', 'ТОМ', 'COPY', 'MAIL', 'SCAN',
))
_STANDARD_PARTS = frozenset(('ГОСТ', 'ГОСТР', 'СП', 'СНИП', 'САНПИН', 'ФЗ'))


def _labels_in_line(line, is_filename):
    line = _ANNEX_REFERENCE.sub(' ', line.translate(DASHES))
    line = _REVISION_SUFFIX.sub(' ', line)
    found = []
    for match in _CODE.finditer(line):
        original = _FILE_EXTENSION.sub('', match.group())
        code = original.upper()
        prefix = line[:match.start()]
        parts = re.split(r'[./-]', code)
        letters = [char for char in code if char.isalpha()]
        if (len(parts) < 2 or not letters or not any(char.isdecimal() for char in code)
                or _PROJECT_FIELD.search(prefix) or _TIMESTAMP.fullmatch(code) or _REVISION.fullmatch(code)
                or _LETTER_REFERENCE.search(prefix) or _OUTGOING_REFERENCE.fullmatch(code)
                or any(part in _GENERIC_PARTS for part in parts)):
            continue

        revision = _REVISION.match(line[match.end():])
        explicit_code = _CODE_PREFIX.search(prefix)
        # A short label may refer to a room, a team or a site. Require an
        # explicit code marker or a revision before treating it as a drawing.
        if not (explicit_code or revision) and _SHORT_LABEL.fullmatch(code):
            continue
        if not explicit_code and parts[0] in _STANDARD_PARTS:
            continue
        qualified = explicit_code or revision or (is_filename and len(letters) >= 2)
        if not qualified and (original != original.upper() or len(letters) < 2):
            continue
        found.append((code, revision[1].upper() if revision else ''))
    return found


def filter_review_sets(labels):
    """Keep annex labels and outgoing letter numbers out of indexed sets."""
    def is_set(label):
        code = label.partition(REVISION_SEPARATOR)[0].strip().translate(DASHES)
        return not (_ANNEX_ONLY.fullmatch(code) or _OUTGOING_REFERENCE.fullmatch(code))
    return tuple(label for label in labels if is_set(label))


def extract_review_sets(subject, body, attachments=()):
    """Find distinct, stated sets. Keep the code alone when versions disagree."""
    sources = [(subject, False), (body, False)]
    for attachment in attachments:
        sources.extend(((_FILE_EXTENSION.sub('', attachment.get('name', '')), True),
                        (attachment.get('text', ''), False)))

    by_code = {}
    for source, is_filename in sources:
        if '-' in source or any(dash in source for dash in '‐‑‒–—−'):
            source = _SPLIT_PREFIX.sub(r'\1-\2-', source.translate(DASHES))
        for line in source.splitlines():
            if line.lstrip().startswith('>'):
                continue
            for code, revision in _labels_in_line(line, is_filename):
                if len(code) > MAX_REVIEW_SET_LENGTH or (code not in by_code and len(by_code) >= MAX_REVIEW_SETS):
                    continue
                versions = by_code.setdefault(code, set())
                if revision:
                    versions.add(revision)

    labels = []
    for code, versions in by_code.items():
        if len(versions) == 1:
            label = code + REVISION_SEPARATOR + next(iter(versions))
            if len(label) <= MAX_REVIEW_SET_LENGTH:
                labels.append(label)
                continue
        labels.append(code)
    return tuple(labels)
