"""Read PDF cover documents and opening pages in memory for project routing."""

from dataclasses import dataclass, field
import re

from invitation import read_invitation
from mail_context import (
    NEGATION, RD_TERMS, REMINDER, REVIEW_DELIVERY, REVIEW_IMPERATIVE, REVIEW_PASSIVE_DELIVERY,
    REVIEW_TASK, rd_instruction,
)
from reader_ui import _current_text
from review_set import DASHES, REVISION_SEPARATOR, extract_review_sets

MAX_PDF_SIZE = 8 * 1024 * 1024
MAX_DOCUMENTS = 3
MAX_OPENING_PAGES = 2
_COVER_NAME = re.compile(r'(?<!\w)(?:письм\w*|сопровод\w*|исх|вх|cover\b)', re.I)
_DRAWING_NAME = re.compile(
    r'(?<!\w)(?:рабочая\s+документация|комплект\s+рд|черт[её]ж\w*|'
    r'схем\w*|пояснительная\s+записка|альбом\w*)\b', re.I,
)

_RD_HEADING = re.compile(
    r'(?im)^[ \t]*[\[«"]?\s*(о\s+(?:направлении|представлении|передаче)\s+'
    r'(?:рабочей\s+документации|рд\b)[^\n\]»]{0,160}(?:\n[^\n\]»]{0,160}){0,2})',
)
_DESIGN_CODE = re.compile(
    r'(?<![\w./-])\d{4,12}(?:\s*-\s*[А-ЯЁA-Z0-9]{1,12}){2,5}'
    r'(?:\s*\.\s*[А-ЯЁA-Z0-9]{1,12}){0,3}(?![\w/-])',
)
_RD_RESULTS = (
    r'(?:ответ\w*\s+на\s+замечани\w*|замечани\w*|заключени\w*|'
    r'результат\w*\s+(?:оценки|проверки|рассмотрения)|таблиц\w*\s+замечани\w*)'
)
_RESULTS_AFTER_ACTION = re.compile(
    r'^[\s,«"(:]*(?:(?:подготовленн|сводн|прилагаем|полученн)\w*\s+)*' + _RD_RESULTS, re.I,
)
_RESULTS_APPENDIX = re.compile(r'\b(?:и|а\s+также|вместе\s+с)\s+' + _RD_RESULTS, re.I)
_DELIVERY_ACTION = re.compile(r'\b(?:направля|переда|представля|высыла|прилага)(?:ю|ем)\b', re.I)
_RD_DOCUMENT = r'(?:рд\b|рабоч\w*\s+документац\w*)'
_STAMPED_FOR_PRODUCTION = (
    r'проштампованн\w*\s+[«"“]?\s*(?:к\s+производству|в\s+производство)\s+работ\s*[»"”]?'
)
_APPROVED_RD = re.compile(
    rf'\b(?:(?:утвержд[её]нн\w*|согласованн\w*\s+и\s+{_STAMPED_FOR_PRODUCTION})\s*'
    rf'(?:(?:электронн\w*|скан\w*|отсканированн\w*|комплект\w*)\s+){{0,3}}{_RD_DOCUMENT}'
    rf'|согласованн\w*\s+{_RD_DOCUMENT}\s*,\s*{_STAMPED_FOR_PRODUCTION})',
    re.I,
)
_APPROVED_HEADING = re.compile(
    r'(?im)^[ \t]*[\[«"“]?[ \t]*о\s+(?:направлении|передаче|представлении)[^\n\]»”]{1,160}',
)
_COPY_PREFIX = re.compile(
    r'^(?:[вb][аa][мm]\s+)?'
    r'(?:(?:электронн\w*|верси\w*|копи\w*|скан\w*|отсканированн\w*|комплект\w*|экземпляр\w*)\s+){0,7}',
    re.I,
)
_SCAN_OR_COPY = re.compile(r'\b(?:верси|копи|скан|отсканир|экземпляр)\w*', re.I)
_RD_AT_START = re.compile(r'^' + _RD_DOCUMENT, re.I)
_SET_LABEL_AT_START = re.compile(r'^\s*(?:шифр|код|обозначение)(?:\s+(?:комплекта|рд))?\s*[:№]', re.I)
_APPENDIX_HEADING = re.compile(r'(?im)^[ \t]*приложени[ея]\s*:')
_APPENDIX_ITEM = re.compile(r'(?m)^[ \t]*[0-9]{1,2}[.)][ \t]*')
_QUOTES_OR_CLAUSE_BREAK = re.compile(
    r'«(?:[^«»]|«[^«»]*»)*»|“[^”]*”|"[^"\n]*"'
    r'|(?P<paragraph>\n\s*\n)|(?P<sentence>(?<=[.!?;])\s+(?=[А-ЯЁA-Z]))',
)
_ADDRESS_ABBREVIATION = re.compile(r'\b(?:ул|пр|просп|пер|наб|ш)\.$', re.I)
_COVER_REQUISITES = re.compile(r'\b(?:исх(?:одящ\w*)?\.?\s*№|на\s+№)', re.I)
_LOOKALIKE_LATIN = str.maketrans('ABCEHKMOPTXY', 'АВСЕНКМОРТХУ')
_CYRILLIC = re.compile(r'[А-ЯЁ]')
_RESULT_HEADING = re.compile(
    r'\b(?:[оo]\s+(?:рассмотрении|(?:направлении\s+)?результат(?:ах|ов)\s+(?:рассмотрения|проверки))'
    r'|(?:[оo]\s+)?повторном\s+рассмотрении)'
    r'\s+(?:комплект\w*\s+)?' + _RD_DOCUMENT, re.I)
_RESULT_CODE = re.compile(
    r'\bпо\s+(?:результатам|итогам)\s+(?:повторного\s+)?(?:рассмотрения|проверки)\s+'
    r'(?:комплект\w*\s+)?' + _RD_DOCUMENT +
    r'\s*[,:(–—-]?\s*(?:(?:шифр(?:ом)?|код(?:ом)?)\s*[:№]?\s*)?'
    r'(?P<code>[А-ЯЁA-Z0-9]{1,12}(?:[./-][А-ЯЁA-Z0-9]{1,12}){1,7})'
    r'(?![\w/?-]|\.\w)(?:\s*[,;(]?\s*(?:ревизия|рев\.?|Pes\.|редакция)\s*№?\s*(?P<rev>\d{1,4})(?!\w|\.\d))?',
    re.I,
)


@dataclass(frozen=True)
class PdfRouting:
    project: str
    evidence: list[str]
    invitation: dict = field(default_factory=dict)
    review_instruction: str = ''
    review_sets: tuple[str, ...] = ()
    approved_sets: tuple[str, ...] = ()
    approved_delivery: bool = False
    result_sets: tuple[str, ...] = ()


def routing_pdf_sources(files, tessdata, progress):
    if not files or len(files) > MAX_DOCUMENTS:
        return []

    import fitz

    sources = []
    files = [
        (name, content, bool(_DRAWING_NAME.search(name) and not _COVER_NAME.search(name)))
        for name, content in files
    ]
    for name, content, drawing in sorted(files, key=lambda item: item[2]):
        if not content:
            if drawing:
                continue
            return []
        try:
            with fitz.open(stream=content, filetype='pdf') as document:
                if document.needs_pass:
                    if drawing:
                        continue
                    return []
                pages = []
                for page in document.pages(stop=min(len(document), MAX_OPENING_PAGES)):
                    progress('Проверяю объект во вложении: ' + name)
                    text = page.get_text()
                    raster_allowed = max(page.rect.width, page.rect.height) <= 1600
                    if raster_allowed and tessdata and sum(char.isalpha() for char in text) < 160:
                        recognized = page.get_textpage_ocr(
                            language='rus+eng', dpi=150, full=True, tessdata=str(tessdata),
                        )
                        text = page.get_text(textpage=recognized)
                        # Isolated marks from a stamp or margin are not quoted
                        # mail. Keep lines such as "> Ранее направляли ..." intact.
                        text = re.sub(r'(?m)^[ \t]*>[ \t]*$', '', text)
                    if text.strip():
                        pages.append(text)
                if pages:
                    sources.append((name, '\n'.join(pages)))
                elif not drawing:
                    return []
        except (RuntimeError, TypeError, ValueError):
            if not drawing:
                return []
    return sources


def _normalize_design_codes(value):
    return _DESIGN_CODE.sub(lambda match: ''.join(match[0].split()), value.translate(DASHES))


def _review_from_cover(text, scope):
    active_text = _normalize_design_codes(text)
    instruction = rd_instruction(dict(scope, subject='', body=active_text), explicit_only=True,
                                 split_clauses=_pdf_clauses)
    if not instruction:
        return '', ()
    operation = (REVIEW_DELIVERY.search(instruction) or REVIEW_TASK.search(instruction)
                 or REVIEW_IMPERATIVE.match(instruction) or REVIEW_PASSIVE_DELIVERY.search(instruction))
    if not operation or _RESULTS_AFTER_ACTION.match(instruction[operation.end():]):
        return '', ()
    current = _RESULTS_APPENDIX.split(instruction[operation.start():], maxsplit=1)[0]
    if not RD_TERMS.search(current):
        return '', ()

    heading = _RD_HEADING.search(active_text)
    headline_sets = {
        label.partition(REVISION_SEPARATOR)[0]: label
        for label in extract_review_sets(heading[1], '')
    } if heading else {}
    labels = extract_review_sets('', current)
    if not labels:
        return current, tuple(headline_sets.values())
    return current, tuple(headline_sets.get(label, label) for label in labels)


def _consolidate_sets(labels):
    return extract_review_sets('', '\n'.join(
        'Шифр: ' + label.replace(REVISION_SEPARATOR, ' ревизия ') for label in labels
    ))


def _approved_appendix_sets(appendix):
    return tuple(
        label
        for item in _APPENDIX_ITEM.split(appendix)
        if _RD_AT_START.match(flat_item := ' '.join(item.split()))
        for label in extract_review_sets('', flat_item)
    )


def _approved_labels(current, appendix):
    def parts(label):
        code, _, revision = label.partition(REVISION_SEPARATOR)
        return code, revision

    listed = {code.translate(_LOOKALIKE_LATIN): (code, revision)
              for code, revision in map(parts, _approved_appendix_sets(appendix))}
    if not current:
        return _consolidate_sets(code + (REVISION_SEPARATOR + revision if revision else '')
                                 for code, revision in listed.values())
    matched = []
    for code, revision in map(parts, current):
        listed_code, listed_revision = listed.get(code.translate(_LOOKALIKE_LATIN), (code, ''))
        if len(_CYRILLIC.findall(listed_code)) > len(_CYRILLIC.findall(code)):
            code = listed_code
        version = revision or listed_revision
        matched.append(code + (REVISION_SEPARATOR + version if version else ''))
    return _consolidate_sets(matched)


def _pdf_clauses(body):
    start = 0
    for boundary in _QUOTES_OR_CLAUSE_BREAK.finditer(body):
        if boundary.lastgroup is None:
            continue
        if boundary.lastgroup == 'sentence' and _ADDRESS_ABBREVIATION.search(body, start, boundary.start()):
            continue
        yield body[start:boundary.start()]
        start = boundary.end()
    yield body[start:]


def _approved_from_cover(text):
    active_text = _normalize_design_codes(text)
    heading = _APPROVED_HEADING.search(active_text)
    approved_heading = bool(heading and _APPROVED_RD.search(heading[0]))
    appendix = _APPENDIX_HEADING.search(active_text)
    body = active_text[:appendix.start()] if appendix else active_text
    appendix_text = active_text[appendix.end():] if appendix else ''
    clauses = list(_pdf_clauses(body))
    for index, clause in enumerate(clauses):
        clause = ' '.join(clause.split())
        delivery = _DELIVERY_ACTION.search(clause)
        if not delivery or NEGATION.search(clause[:delivery.start()]) or REMINDER.search(clause[:delivery.start()]):
            continue
        tail = _RESULTS_APPENDIX.split(clause[delivery.end():].strip(), maxsplit=1)[0]
        prefix = _COPY_PREFIX.match(tail)
        document = tail[prefix.end():]
        if not (_APPROVED_RD.match(document) or (
            approved_heading and _SCAN_OR_COPY.search(prefix[0]) and _RD_AT_START.match(document)
        )):
            continue
        if index + 1 < len(clauses) and _SET_LABEL_AT_START.match(clauses[index + 1]):
            document += '\n' + ' '.join(clauses[index + 1].split())
        current = extract_review_sets('', document)
        return True, _approved_labels(current, appendix_text)
    return False, ()


def _result_from_cover(name, text, scope):
    """Only take the current finding, never an old set listed in an appendix."""
    if not (
            _COVER_NAME.search(name) or _COVER_REQUISITES.search(text)
            or _RESULT_HEADING.search(scope.get('subject',''))):
        return ()
    body = _normalize_design_codes(' '.join(text.split()))
    heading = _RESULT_HEADING.search(body,0,1400)
    if not heading:
        return ()
    # A reply can mention old drawing sets later in the text or in its appendices.
    result = _RESULT_CODE.search(body, heading.end(), heading.end()+1600)
    if not result:
        return ()
    code = result['code'].upper()
    if code not in extract_review_sets('', 'Шифр: ' + code):
        return ()
    revision = result['rev'] or ''
    # The PDF can spell Cyrillic СС as Latin CC. Only prefer the spelling from
    # the subject if the complete section identifier agrees.
    tail = code.split('-',2)[-1]
    subject_sets = extract_review_sets(scope.get('subject',''),'')
    for label in subject_sets:
        short, _, version = label.partition(REVISION_SEPARATOR)
        if short.translate(_LOOKALIKE_LATIN) not in (
                tail.translate(_LOOKALIKE_LATIN), code.translate(_LOOKALIKE_LATIN)):
            continue
        if version and revision and version != revision:
            return ()
        revision = revision or version
        if len(_CYRILLIC.findall(short)) > len(_CYRILLIC.findall(tail)):
            code = code[:-len(short)] + short
        break
    else:
        if subject_sets:
            return ()
    return (code + (REVISION_SEPARATOR + revision if revision else ''),)


def analyze_routing_pdf(files, tessdata, scope, classify, progress, *, rule_texts=None):
    """Use cover text for reviews and invitations, even without an object name."""
    sources = routing_pdf_sources(files, tessdata, progress)
    scopes = [(name, _current_text(text)) for name, text in sources]
    if rule_texts is not None:
        rule_texts.extend(text for _, text in scopes)
    project, evidence = classify(scopes)
    if project == 'Смешанное':
        return PdfRouting(project, evidence)

    invitation = {}
    review_instruction = ''
    review_labels = []
    approved_delivery = False
    approved_labels = []
    result_labels = []
    for name, text in scopes:
        event = read_invitation(dict(scope, subject='', body=text))
        if not invitation and event.get('kind') == 'Комиссия':
            invitation = event
        instruction, labels = _review_from_cover(text, scope)
        if instruction:
            review_instruction = review_instruction or instruction
            review_labels.extend(labels)
            continue
        approved, labels = _approved_from_cover(text)
        if approved:
            approved_delivery = True
            approved_labels.extend(labels)
        else:
            result_labels.extend(_result_from_cover(name, text, scope))
    return PdfRouting(project, evidence, invitation, review_instruction, _consolidate_sets(review_labels),
                      _consolidate_sets(approved_labels), approved_delivery, _consolidate_sets(result_labels))
