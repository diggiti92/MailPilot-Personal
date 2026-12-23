"""Current instructions and event scope, separate from quoted history."""
import re
from reader_ui import split_history

MEETING=r'совещан\w*|план[её]рк\w*|видеоконференц\w*|\bвкс\b'
RD_TERMS = re.compile(r'\bрд\b|рабоч\w*\s+документац', re.I)
REVIEW_NOUN = r'(?:проверку|рассмотрение|согласование|утверждение)\b'
REVIEW_INFINITIVE = r'(?:проверить|рассмотреть|согласовать|утвердить)'
REVIEW_TASK = re.compile(
    r'\b(?:прошу|просим|просьба|необходимо|пожалуйста|требуется)\b'
    r'(?P<lead>.{0,100}?)(?:\b' + REVIEW_INFINITIVE + r'\b|'
    r'\b(?:провести|выполнить|начать)\s+(?:повторн\w*\s+)?' + REVIEW_NOUN + r')', re.I,
)
REVIEW_IMPERATIVE = re.compile(r'^\s*(?:пожалуйста,?\s+)?(?:проверьте|рассмотрите|согласуйте|утвердите)\b', re.I)
REVIEW_DELIVERY = re.compile(
    r'\b(?:направля|переда|представля|высыла|прилага)(?:ю|ем|[её]тся|ются)\b'
    r'(?P<lead>.{0,120}?)\bна\s+(?:повторн\w*\s+)?' + REVIEW_NOUN, re.I,
)
_PASSIVE_VERB = r'(?:направлен|представлен|передан|выслан)[аоы]?'
_PASSIVE_RD = (
    r'(?:(?:нов|доработан|откорректирован|скорректирован|исправлен|обновл[её]н)\w*\s+){0,2}'
    r'(?:комплект\w*\s+)?(?:рд\b|рабоч\w*\s+документац\w*)'
)
_PASSIVE_TARGET = r'на\s+(?:повторн\w*\s+)?' + REVIEW_NOUN
REVIEW_PASSIVE_DELIVERY = re.compile(
    rf'(?:\b{_PASSIVE_TARGET}\s+(?:(?:вам|вновь|повторно)\s+)*{_PASSIVE_VERB}\s+{_PASSIVE_RD}'
    rf'|^\s*{_PASSIVE_RD}(?:(?!\b(?:не|ранее|был[аоы]?)\b).){{0,140}}?'
    rf'\b{_PASSIVE_VERB}\s+(?:(?:вам|вновь|повторно)\s+)*{_PASSIVE_TARGET})',
    re.I,
)
REVIEW_TOPIC = re.compile(r'\bна\s+(?:повторн\w*\s+)?' + REVIEW_NOUN, re.I)
NO_REVIEW_OBJECT = re.compile(r'^\s*[,«"]?\s*(?:что\b|статус|ход\b|срок|график|результат|наличие)', re.I)
NO_REVIEW_REQUEST = re.compile(r'\b(?:не(?!\s+позднее)|сообщить|уточнить|проинформировать|подтвердить)\b', re.I)
NO_REVIEW_DELIVERY = re.compile(r'^\s*(?:вам\s+)?(?:информаци|сведения|уведомлен|письмо\s+о\b|замечани|заключени|результат)', re.I)
REMINDER = re.compile(r'\b(?:напомина\w*|ранее|был[аоы]?)\b', re.I)
PREVIOUS_SUBMISSION = re.compile(r'\b(?:напомина\w*|ранее\s+(?:направл\w*|переда\w*|представл\w*))\b', re.I)
REVISED_DOCUMENT = re.compile(
    r'\b(?:нов\w*|доработан\w*|откорректирован\w*|скорректирован\w*|исправлен\w*|обновл[её]н\w*)\s+'
    r'(?:комплект\w*|верси\w*|редакци\w*|ревизи\w*|рд\b|рабоч\w*\s+документац|документац)', re.I,
)
NEGATION = re.compile(r'\bне\s*$', re.I)
INFORMATION = re.compile(
    r'\b(?:для сведения|к сведению|информационн\w*|уведомляем|напомина\w*|ответ\s+на|'
    r'результат\w*\s+(?:рассмотрени|проверк)|по\s+результат\w*|рассмотрен\w*|рассмотрел\w*|'
    r'проверен[аоы]?\b|согласован[аоы]?\b|направлен[аоы]?\b|направляли|находится\s+на|'
    r'отзываем|отменяем|не\s+(?:проверять|направля\w*|(?:просим|нужно|требуется|следует)\s+проверить)|'
    r'замечани\w*\s+(?:прилага|направ|во\s+влож)|направля\w*.{0,60}замечани|'
    r'заключени\w*\s+(?:прилага|направ)|(?:сообщить|уточнить|подтвердить|проинформировать)'
    r'.{0,90}(?:статус|ход\b|стади|срок|результат))', re.I,
)
RESULT_TOPIC = re.compile(r'^(?:(?:re|fw|fwd)\s*:\s*)*(?:результат\w*\s+(?:рассмотрени|проверк)|замечания\b|заключение\b)', re.I)
REPLY = re.compile(r'^(?:re|aw|ответ)\s*:', re.I)
QUOTED_REPLY = re.compile(r'^\s*(?:>|on .+ wrote:|(?:[-–—]+\s*)?(?:original message|исходное сообщение)|'
                          r'(?:from|от(?: кого)?)\s*:)', re.I)

def top(record):
    return split_history(record.get('body',''))[0]

def rd_request(record):
    stored = record.get('review_requested')
    return stored if isinstance(stored, bool) else bool(rd_instruction(record))


def rd_instruction(record, *, explicit_only=False, split_clauses=None):
    """Return the current request or subject that identifies an RD review."""
    subject = record.get('subject', '').strip()
    body = top(record)
    if REPLY.match(subject) and QUOTED_REPLY.match(body):
        return ''
    if not RD_TERMS.search(subject + '\n' + body):
        return ''
    previous_submission = bool(PREVIOUS_SUBMISSION.search(body))
    clauses = (split_clauses(body) if split_clauses else
               re.split(r'\n\s*\n|(?<=[.!?;])\s+(?=[А-ЯЁA-Z])', body))
    for clause in clauses:
        clause = ' '.join(clause.split())
        if previous_submission and not REVISED_DOCUMENT.search(clause):
            continue
        if request := REVIEW_TASK.search(clause):
            if (not NO_REVIEW_REQUEST.search(request['lead']) and
                    not NEGATION.search(clause[:request.start()]) and
                    not REMINDER.search(clause[:request.start()]) and
                    not NO_REVIEW_OBJECT.match(clause[request.end():])):
                return clause
        if (imperative := REVIEW_IMPERATIVE.match(clause)) and not NO_REVIEW_OBJECT.match(clause[imperative.end():]):
            return clause
        if delivery := REVIEW_DELIVERY.search(clause):
            if (not NO_REVIEW_DELIVERY.match(delivery['lead']) and
                    not NEGATION.search(clause[:delivery.start()]) and
                    not REMINDER.search(clause[:delivery.end()])):
                return clause
        if passive := REVIEW_PASSIVE_DELIVERY.search(clause):
            if not (NEGATION.search(clause[:passive.start()]) or REMINDER.search(clause[:passive.start()])):
                return clause
    # A reply may retain a previous review subject; only a current request counts.
    if explicit_only or previous_submission or REPLY.match(subject) or RESULT_TOPIC.match(subject) or INFORMATION.search(subject + '\n' + body):
        return ''
    if REVIEW_TOPIC.search(subject):
        return subject
    for clause in clauses:
        term = RD_TERMS.search(clause)
        if term and (REVIEW_TOPIC.search(clause, term.end()) or REVIEW_TOPIC.match(clause)):
            return ' '.join(clause.split())
    return ''
