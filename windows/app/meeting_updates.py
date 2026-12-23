"""Extract explicit meeting changes. Matching an occurrence is the board's job."""
from datetime import date, timedelta
import re

from invitation import DATE, EVENT_LOCATION, URL, _event_date, _link, _place
from mail_context import MEETING, QUOTED_REPLY, REPLY, top
from reader_ui import _before_signature, _current_text


_ACTION = re.compile(
    r'\b(?P<cancel>отмен(?:а|е|ен[аоы]?|яется|или|яю|яем)|не\s+состоится|'
    r'не\s+будет\s+проводиться|не\s+будет(?=[.!]|$))'
    r'\b|\b(?P<move>перенос(?:е|ится|им|ят)?|переношу|перенес(?:ен[аоы]?|ли|ем)|'
    r'(?:новое|изменено)\s+время|(?:новая|изменена)\s+дата|'
    r'(?:время|дата)(?:\s+проведения)?\s+изменен[ао]|изменение\s+(?:времени|даты))\b'
)
_EVENT = re.compile(rf'{MEETING}|\b(?:встреч[аиу]|заседани[ея])\b')
_UNDECIDED = re.compile(
    r'\?|\b(?:если|возможно|возможн\w+\s+(?:перенос|отмен)\w*|предлага\w*|планируем|обсу(?:жд|д)\w*|'
    r'уточните|подтвердите|согласуйте|предварительн\w*|ли|вопрос\s+о|в\s+случае|'
    r'не\s+(?:(?:был[ао]?|будет)\s+)?(?:отмен\w*|перен\w*|подтвержден\w*|планиру\w*)|'
    r'в\s+силе|по\s+плану)\b'
)
_OTHER = re.compile(
    r'\b(?:срок\w*|работ[уы]|выезд\w*|поставк\w*|заявк\w*|участи[ея]|командировк\w*|'
    r'согласовани[ея]|решени[ея]|поручени[ея]|доступ\w*|пропуск\w*|подписк\w*)'
    r'(?:\s+\w+){0,2}\s+(?:отмен\w*|перен\w*)\b|'
    r'\b(?:перен\w*|отмен\w*)\s+(?:срок\w*|работ\w*|участи[ея]|мероприяти[яй]\s+по|'
    r'выезд\w*|решени[ея]|перенос\w*|отмен\w*|согласовани[ея]|подписк\w*|(?:инженерных\s+)?сетей)\b'
)
_CLOCK = re.compile(r'(?<![\w./:\-])([01]?\d|2[0-3])([.:\-–—])([0-5]\d)(?![\w:/\-]|\.\d)')
_DAY = re.compile(r'\b(сегодня|завтра|послезавтра)\b')
_FROM = re.compile(r'\b(?:с|со|вместо|было|ранее|назначенн\w*|запланированн\w*)\b')
_TO = re.compile(r'\b(?:на|теперь|стало|новая дата|новое время)\b')
_PLACE = re.compile(r'\b(?:новое\s+место|место|площадка|адрес)\s*[:–—-]', re.I)
_LINK = re.compile(r'\b(?:ссылк\w*|подключ\w*|присоедин\w*|join)\b', re.I)
_SHORT = re.compile(r'\b(?:внимание|коллеги|добрый день|сообщаю|сообщаем|подтверждаю|'
                    r'уважаемые коллеги|что|о|об|сегодня|завтра|на|в)\b')
_REQUEST = re.compile(
    r'\b(?:(?:просьба|просим|прошу)(?!\s+обратить\s+внимание\b)|'
    r'уточняю|спрашиваю|отмените|игнорируйте|не\s+учитывайте)\b'
)
_FOLLOWUP = re.compile(
    r'\s+(?=(?:прошу|просьба|просим|повестк\w*|дополнительно|также|ссылк\w*|'
    r'вопрос\w* к совещанию|место проведения|место и повестка|сроки?|материалы)\b)'
)


def maybe_update(record):
    """Cheap prefilter before fetching extra thread headers or splitting quoted text."""
    for field in ('subject', 'body'):
        text = (record.get(field) or '').lower()
        if ('отмен' in text or 'перено' in text or 'перенес' in text
                or ('состоится' in text or 'будет' in text) and re.search(r'\bне\s+(?:состоится|будет)\b', text)
                or ('врем' in text or 'дат' in text) and ('измен' in text or 'новое' in text or 'новая' in text)):
            return True
    return False


def _slot(text, received):
    """One unambiguous date and/or time. Ignore dates in references and quoted text."""
    days, times = set(), set()
    def clock(match):
        hour, separator, minute = match.groups()
        if separator == '.' and 1 <= int(minute) <= 12 and not re.search(r'\bв\s*$', text[:match.start()]):
            return match[0]  # 17.12 is normally a date.
        times.add(f'{int(hour):02}:{minute}')
        return ' '
    text = _CLOCK.sub(clock, text)
    for match in DATE.finditer(text):
        days.add(_event_date(match, received))
    for match in _DAY.finditer(text):
        offset = ('сегодня', 'завтра', 'послезавтра').index(match[0])
        if received is None or received > date.max - timedelta(days=offset):
            return None
        days.add((received + timedelta(days=offset)).isoformat())
    if '' in days or len(days) > 1 or len(times) > 1:
        return None
    return next(iter(days), ''), next(iter(times), '')


def _split_move(text, action):
    """Separate the original slot, including 'с ... на ...', from its replacement."""
    old, new = text[:action.start()], text[action.end():]
    if ' вместо ' in new:
        target, source = new.split(' вместо ', 1)
        if _CLOCK.search(target) or DATE.search(target) or _DAY.search(target):
            return old + ' ' + source, target
    for marker in _TO.finditer(new):
        prefix = new[:marker.start()]
        if (_FROM.search(prefix) or not _TO.search(prefix)) and (
                _CLOCK.search(prefix) or DATE.search(prefix) or _DAY.search(prefix)):
            return old + ' ' + prefix, new[marker.end():]
    return old, new


def _details(lines):
    # Avoid replacing a known conference link with a contractor's website.
    links, places = [], []
    for index, line in enumerate(lines):
        if _PLACE.search(line) or EVENT_LOCATION.search(line):
            places.append(line)
        if URL.search(line) and (_LINK.search(line) or (index and _LINK.search(lines[index - 1]))):
            links.append(line)
    return _link(links), _place(places, places)


def _plain(text):
    return ' '.join(URL.sub(' ', text).lower().replace('ё', 'е').replace('_', ' ').split())


def parse_update(record):
    """Return a change only when the current message actually announces one."""
    if not maybe_update(record):
        return None
    subject = (record.get('subject') or '').strip()
    body = top(record)
    # top() intentionally retains a quote if the reader would otherwise be empty.
    lines = list(_before_signature(_current_text(body))) if not QUOTED_REPLY.match(body) else []
    text = _plain(' '.join(lines))
    # A reply inherits the old title. Even on fresh mail prefer an explicit
    # change in the body to a heading such as "Перенос совещания".
    if not _ACTION.search(text) and not REPLY.match(subject):
        text = (_plain(subject) + ' ' + text).strip()
    action = _ACTION.search(text)
    if not action:
        return None
    # "Не состоится, переносится на ..." announces a replacement slot.
    if action.lastgroup == 'cancel':
        following = _ACTION.search(text, action.end())
        if (following and following.lastgroup == 'move'
                and re.fullmatch(r'[, .!;:–—-]+(?:(?:и|а)\s+)?', text[action.end():following.start()])):
            action = following
    # The agenda often follows immediately without punctuation and contains
    # unrelated dates, numbers and requests for the attendees.
    text = text[:action.end()] + _FOLLOWUP.split(text[action.end():], maxsplit=1)[0]
    lead = re.split(r'(?<=[.!?])\s+', text[:action.start()])[-1]
    sentence = lead + re.split(r'(?<=[.!?])\s+', text[action.start():], maxsplit=1)[0]
    if _UNDECIDED.search(sentence) or _OTHER.search(sentence) or _REQUEST.search(lead):
        return None
    if not _EVENT.search(sentence):
        # A reply may simply say "Отменено" or "Переносим на завтра в 14-30".
        tail = sentence.partition(action[0])[2].strip(' .!:,;–—-')
        if re.search(r'[a-zа-я]', _SHORT.sub('', lead)) or (
                tail and not re.match(r'(?:\d|на\b|в\b|с\b|сегодня\b|завтра\b|послезавтра\b)', tail)):
            return None
    try:
        received = date.fromisoformat((record.get('date') or '')[:10])
    except ValueError:
        received = None
    if action.lastgroup == 'cancel':
        if 'без изменений' in sentence or any(m.lastgroup != 'cancel' for m in _ACTION.finditer(text, action.end())):
            return None
        old, new = _slot(sentence, received), ('', '')
        link = place = ''
    else:
        before, after = _split_move(text, action)
        old, new = _slot(before, received), _slot(after, received)
        if not new or not any(new):
            return None
        link, place = _details(lines)
    if not old:
        return None
    return dict(action=action.lastgroup, old_date=old[0], old_time=old[1],
                date=new[0], time=new[1], link=link, place=place)
