"""Reader presentation only; original messages and analysis records stay intact."""
import re
from dataclasses import dataclass
from datetime import date
from html import escape
from original_mail import (FORWARD_MARKER, FORWARD_SUBJECT, REPLY_SUBJECT, _inspect_inline,
                           displayed_sender, is_mobile_mail_footer, original_author, sender_identity, sender_source)
from presentation import mail_timestamp, message_html, safe_url
from review_set import REVISION_SEPARATOR, filter_review_sets
from themes import palette
from letter_layout import before_contact_block, people, formatted_rows, roster_html

_REPLY_ATTRIBUTION = re.compile(
    r'(?im)^[ \t]*(?:\d{1,2}[./]\d{1,2}[./]\d{2,4}|20\d\d-\d\d-\d\d)'
    r'[^\r\n]{0,220}\b(?:пишет|писал(?:а|\(а\))?|написал(?:а|\(а\))?)\s*:[ \t]*$',
)
_URL = re.compile(r'https?://[^\s<>"\']+', re.I)
_SIGNATURE = re.compile(r'^(?:--+\s*$|(?:с|заранее)\s+(?:уважением|благодарю)\b)', re.I)
_CONTACT = re.compile(
    r'^(?:контакт\w*\s*(?:лицо|телефон)?\s*[:.]|(?:тел(?:ефон)?|моб(?:ильный)?|e-?mail|'
    r'почта|факс)\s*[.:+]|\+?\d[\d ().-]{7,}$|[^\s<>@]+@[^\s<>@]+$)', re.I,
)
_GREETING = re.compile(r'^(?:добрый\s+(?:день|вечер)|доброе\s+утро|здравствуйте)(?:,?\s+коллеги)?[.!\s]*$', re.I)
_FORWARD_COVER = re.compile(r'^(?:см\.?\s+ниже|пересылаю|переслано|пересылаем)\b[ .!]*$', re.I)
_DIRECT_REQUEST = re.compile(
    r'^(?:пожалуйста,?\s+)?(?:прошу|просим|просьба|направьте|проверьте|'
    r'подтвердите|предоставьте|сообщите|уточните|согласуйте)\b', re.I,
)
_INVITATION_REQUEST = re.compile(
    r'\b(?:приглаша\w*|приглашение|принять\s+участие|просьба\s+присутствовать|явка\s+обязательна)\b', re.I,
)
_CALL_SUBJECT = re.compile(r'^(?:вызовы?|график вызовов)\b', re.I)
_CALL_STAMP = re.compile(
    r'(?P<date>\d{1,2}\.\d{1,2}\.20\d{2})\s+(?:в\s+)?(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)',
    re.I,
)
_CALL_SITE = re.compile(r'^(?:(?:Объект|Проект)\s*[:№]\s*(?P<project>[^,;]{1,80})[,;]\s*)?(?P<place>.+)$', re.I)
_CALL_PURPOSE = re.compile(r'^(?:вызов\s+(?:строительного|геодезического)\b|комиссия\b)', re.I)
_SITE_LABEL = re.compile(r'^(?:объект|площадка)\s*:\s*(.+)$', re.I)
_SCHEDULE_LABEL = re.compile(r'^(дата|время)\s*:\s*(.+)$', re.I)


def _history_start(body):
    for match in re.finditer(r'(?im)^\s*(?:From:|От кого:|От:|[- ]*(?:Пересылаемое сообщение|Original Message|Исходное сообщение)|On .+wrote:|>{1,})',body):
        rest=body[match.start():]
        if re.match(r'(?i)\s*(?:From:|От кого:|От:)',rest):
            # A lone field name in prose is not a quoted mail header.
            if not re.search(r'(?im)^\s*(?:Sent:|To:|Date:|Отправлено:|Кому:|Дата:)',rest[:1000]):continue
        return match.start()
    return len(body)


def split_history(body):
    end = _history_start(body)
    if end == len(body):
        return body.strip(), False
    current = body[:end].strip()
    # Forwarded-only mail must not become an empty reading pane.
    return (current,True) if current else (body.strip(),False)

def source_html(raw,body,full=False):
    current,has_history=split_history(body)
    if rows:=people(current):
        body=body.replace(current,formatted_rows(rows),1)
        current=formatted_rows(rows)
    if full and has_history:
        return '<p><a href="mailpilot:history">Скрыть предыдущую переписку</a></p>'+message_html(raw,body),has_history
    html=message_html(b'' if has_history else raw,current)
    if has_history:html+='<br><p><a href="mailpilot:history">Показать предыдущую переписку</a></p>'
    return html,has_history

def _current_text(body):
    body = body[:_history_start(body)]
    attribution = _REPLY_ATTRIBUTION.search(body)
    if attribution:
        body = body[:attribution.start()]
    lines = []
    for line in body.splitlines():
        if FORWARD_MARKER.match(line):
            break
        lines.append(line)
    return '\n'.join(lines).strip()


def _before_signature(body):
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if _SIGNATURE.match(line) or is_mobile_mail_footer(line):
            break
        yield line


def _content_lines(body):
    lines = []
    for line in _before_signature(before_contact_block(body)):
        if _CONTACT.match(line) or _GREETING.fullmatch(line):
            continue
        line = ' '.join(_URL.sub('', line).split())
        if line and not re.fullmatch(r'(?:ссылка|link|[<>()[\].]+)\s*:?', line, re.I):
            lines.append(line)
    return lines


def _scope_conflicts(record):
    return {'analysis', 'project'}.intersection(record.get('conflicts') or ())


def _confirmed_review_sets(record):
    return [code for code in filter_review_sets(record.get('review_sets') or ()) if code.strip()]


def document_summary(record):
    """Show the known object, stage and set of an incoming RD letter."""
    from project_picker import project_name
    project = project_name(record)
    if record.get('direction') != 'Входящее' or _scope_conflicts(record):
        return ''
    sets = ', '.join(f'Шифр {code}' for code in _confirmed_review_sets(record))
    if record.get('approved_rd') is True:
        return ' · '.join(value for value in (project, 'Утверждённая РД', sets) if value)
    if record.get('review_result') is True:
        return ' · '.join(value for value in (project, 'Результаты рассмотрения РД', sets) if value)
    # A legacy review flag alone may have described a quoted request. Keep the
    # normal subject/text fallback unless the effective review is supported.
    verified = (record.get('review_candidate') is True or record.get('review_from_pdf') is True
                or project in (record.get('attachment_project'), record.get('body_project')))
    if record.get('review_requested') is True and (sets or verified):
        return ' · '.join(filter(None,(project, 'РД на проверку', sets or 'Шифр не определён')))
    return ''


@dataclass(frozen=True)
class ReaderHeader:
    title: str
    sender: str
    stamp: str
    project: str
    status: str


def reader_header(record):
    """Keep author, receipt timestamp, project and document category separate."""
    document = document_summary(record)
    title = document.removeprefix((record.get('project') or '')+' · ') or record.get('subject') or 'Без темы'
    sender = displayed_sender(record)
    stamp = mail_timestamp(record.get('date'))
    if ' ' in stamp:
        stamp += ' МСК'
    project = record.get('project') or ''
    if project == 'Проверить':
        project = 'Уточнить объект'

    status = ''
    if record.get('direction') == 'Исходящее':
        status = 'Исходящее'
    elif not _scope_conflicts(record):
        if record.get('approved_rd') is True:
            status = 'Утверждено'
        elif record.get('review_result') is True:
            status = 'Результаты рассмотрения'
        elif record.get('review_candidate') is True or (
            record.get('review_requested') is True and document
        ):
            status = 'Проверка РД'
        else:
            invitation = (record.get('invitation') or {}).get('kind')
            if invitation in ('Комиссия', 'Совещание'):
                status = invitation
    return ReaderHeader(title, sender, stamp, project, status)


def badge_colors(tone, dark=False):
    """Shared foreground and background for mail list and reader tags."""
    t = palette(dark)
    if tone == 'blue':
        return t.blue, t.blue_bg
    if tone == 'amber':
        return t.amber, t.amber_bg
    if tone == 'green':
        if t.name in ('fog', 'linen'):
            return '#155744', '#e5f4ed'
        return t.accent, t.selected
    return t.muted, t.subtle


def reader_badge_colors(label, dark=False):
    if label in ('Комиссия', 'Совещание'):
        tone = 'blue'
    elif label == 'Утверждено':
        tone = 'green'
    elif label in ('Проверка РД', 'Уточнить объект', 'Смешанное'):
        tone = 'amber'
    else:
        tone = 'neutral'
    return badge_colors(tone, dark)


def list_preview(record):
    """Prefer structured RD information, then the excerpt without mobile app footers."""
    if summary := document_summary(record):
        return summary
    if roster:=people(record.get('body') or ''):
        return 'Список сотрудников · ' + str(len(roster)) + ' чел.'
    if record.get('direction')=='Исходящее' and record.get('body'):
        subject,current=_current_message(record)
        clean=' '.join(_content_lines(current))
        if clean:return _clip(clean,240)
        if FORWARD_SUBJECT.match(record.get('subject') or ''):
            return _forwarded_topic(subject) or 'Пересланное письмо'
    summary = record.get('summary') or ''
    lines = summary.splitlines()
    for index, line in enumerate(lines):
        if is_mobile_mail_footer(line):
            return '\n'.join(_content_lines('\n'.join(lines[:index])))
    return summary


def _single_link(body):
    links = set()
    for line in _before_signature(body):
        if _CONTACT.match(line):
            continue
        for match in _URL.finditer(line):
            value = match[0].rstrip('.,;!?')
            for right, left in ((')', '('), (']', '[')):
                while value.endswith(right) and value.count(right) > value.count(left):
                    value = value[:-1]
            if safe_url(value):
                links.add(value)
    return next(iter(links)) if len(links) == 1 else ''


def _current_message(record):
    subject = record.get('subject') or ''
    body = record.get('body') or ''
    current = _current_text(body)
    cover = _content_lines(current)
    sender = record.get('original_sender')
    if sender and sender != record.get('sender') and not REPLY_SUBJECT.match(subject):
        if not cover or all(_FORWARD_COVER.fullmatch(line) for line in cover):
            original = _inspect_inline(subject, body, known_sender=sender)
            if original is not None:
                return original.subject, _current_text(original.body)
    return subject, current


def _forwarded_topic(subject):
    while prefix := FORWARD_SUBJECT.match(subject):
        subject = subject[prefix.end():].strip()
    if (REPLY_SUBJECT.match(subject) or _FORWARD_COVER.fullmatch(subject)
            or subject.casefold() in ('письмо', 'пересылка', 'без темы', '(без темы)')):
        return ''
    return ' '.join(_content_lines(subject))


def _clip(value, limit):
    if len(value) <= limit:
        return value
    excerpt = value[:limit].rstrip()
    shortened, separator, _ = excerpt.rpartition(' ')
    return (shortened if separator and len(shortened) > limit // 2 else excerpt) + '…'


@dataclass(frozen=True)
class _Call:
    day: date
    time: str
    project: str
    place: str
    purpose: str


def _slot_time(stamp):
    if stamp is None:
        return None
    day, month, year = map(int, stamp['date'].split('.'))
    try:
        scheduled = date(year, month, day)
    except ValueError:
        return None
    return scheduled, f'{int(stamp["hour"]):02}:{stamp["minute"]}'


def _construction_calls(subject, body):
    if not _CALL_SUBJECT.match(subject):
        return [], False
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    slots = [(index, match) for index, line in enumerate(lines) if (match := _CALL_STAMP.fullmatch(line))]
    calls = []
    for position, (start, stamp) in enumerate(slots):
        end = slots[position + 1][0] if position + 1 < len(slots) else len(lines)
        block = lines[start + 1:end]
        if not block or not (site := _CALL_SITE.fullmatch(block[0])):
            continue
        details = _content_lines('\n'.join(block[1:]))
        if not details or not _CALL_PURPOSE.match(details[0]):
            continue
        scheduled = _slot_time(stamp)
        place = _content_lines(site['place'])
        if not scheduled or not place:
            continue
        continuation = [line for line in details[1:3]
                        if line[0].islower() or line.startswith(('-', '–', '—', '•', 'На '))]
        purpose = _clip(' '.join([details[0], *continuation]), 240)
        calls.append(_Call(*scheduled, site['project'] or '',
                           _clip(place[0], 180), purpose))
    return calls, len(calls) < len(slots)


def _labeled_visits(body):
    from invitation import EVENT

    lines = _content_lines(body)
    sites = [(index, label[1]) for index, line in enumerate(lines) if (label := _SITE_LABEL.fullmatch(line))]
    if len(sites) < 2:
        return [], False
    introduction = ' '.join(lines[:sites[0][0]])
    if not (_INVITATION_REQUEST.search(introduction) and EVENT.search(introduction)):
        return [], False
    calls = []
    for position, (start, place) in enumerate(sites):
        end = sites[position + 1][0] if position + 1 < len(sites) else len(lines)
        fields = {'дата': set(), 'время': set()}
        for line in lines[start + 1:end]:
            if label := _SCHEDULE_LABEL.fullmatch(line):
                fields[label[1].casefold()].add(label[2])
        if any(len(values) != 1 for values in fields.values()):
            continue
        day, time = (next(iter(fields[key])) for key in ('дата', 'время'))
        scheduled = _slot_time(_CALL_STAMP.fullmatch(day + ' ' + time))
        if scheduled:
            calls.append(_Call(*scheduled, '', _clip(place, 180), ''))
    return calls, len(calls) < len(sites)


def _date_text(value):
    try:
        return date.fromisoformat(value).strftime('%d.%m.%Y')
    except (TypeError, ValueError):
        return value or ''


def _overview_section(title, paragraphs):
    return '<p class="section">' + escape(title) + '</p>' + ''.join(paragraphs)


def _paragraph(text, css=''):
    return f'<p class="{css}">' + escape(text).replace('\n', '<br>') + '</p>'


def _labeled(label, value, css=''):
    return f'<p class="{css}"><span class="field">{escape(label)}</span> · {escape(value)}</p>'


def _pdf_source(record):
    """Name a PDF only if stored evidence and attachment metadata agree."""
    paths = dict.fromkeys(
        entry['name'] for entry in record.get('attachments') or ()
        if entry.get('name', '').lower().endswith('.pdf')
    )
    evidence = record.get('evidence') or ()
    sources = [name for name in paths if any(item.startswith(name + ':') for item in evidence)]
    return _clip(sources[0], 165) if len(sources) == 1 else 'Вложение PDF'


def _call_paragraph(call):
    stamp = call.day.strftime('%d.%m.%Y') + ' в ' + call.time
    place = ' · '.join(value for value in (call.project, call.place) if value)
    purpose = '<br><span class="secondary">' + escape(call.purpose) + '</span>' if call.purpose else ''
    return '<p class="slot"><b>' + escape(stamp) + '</b><br>' + escape(place) + purpose + '</p>'


def _message_overview(record, subject, body, *, incomplete_calls, desktop=False):
    from invitation import read_invitation
    from mail_context import rd_instruction

    structured_document = document_summary(record)
    lines = _content_lines(body)
    active = {'subject': subject, 'body': '\n'.join(lines), 'date': record.get('date') or ''}
    explicit_invitation = _INVITATION_REQUEST.search(active['body']) or (
        not REPLY_SUBJECT.match(subject) and _INVITATION_REQUEST.search(subject)
    )
    event = read_invitation(active) if not incomplete_calls else {}
    if event and not (lines and (event['date'] or event['time'] or explicit_invitation)):
        event = {}
    attachment_event = record.get('invitation') if record.get('attachment_project') else None
    if not event and not incomplete_calls and attachment_event:
        event = attachment_event
    if record.get('direction') == 'Исходящее':
        action = ''
        review = False
    else:
        review = not record.get('approved_rd') and not _scope_conflicts(record) and bool(
            (structured_document and record.get('review_requested') is True) or (lines and rd_instruction(active))
        )
        sentences = re.split(r'\n|(?<=[.!?])\s+(?=[А-ЯЁA-Z])', active['body'])
        action = next((sentence for sentence in sentences if _DIRECT_REQUEST.search(sentence)), '')
    if structured_document and record.get('review_result'):
        action = record.get('action') or 'Ознакомиться с результатами рассмотрения РД.'
        if desktop:
            review = False
    elif review:
        action = 'Проверить комплект РД' if desktop else 'Проверить рабочую документацию.'
    elif event and explicit_invitation and not action and record.get('direction') != 'Исходящее':
        action = 'Участвовать в комиссии.' if event['kind'] == 'Комиссия' else 'Участвовать в совещании.'

    summary_lines = [line for line in lines if line != action]
    if not summary_lines and action and lines:
        summary_lines = [subject] if subject and not REPLY_SUBJECT.match(subject) else lines
    summary = structured_document or ('Приглашение на комиссию во вложении PDF.' if attachment_event else
                                      _clip('\n'.join(summary_lines[:3]), 480))
    if not summary and any(_URL.search(line) for line in _before_signature(body)):
        summary = 'В новом тексте передана ссылка.'
    if not summary and not record.get('body') and not REPLY_SUBJECT.match(subject):
        summary = _clip('\n'.join(_content_lines(record.get('summary') or '')[:3]), 480)
    original_subject = record.get('subject') or ''
    if not summary and (subject != original_subject or FORWARD_SUBJECT.match(original_subject)):
        summary = _clip(_forwarded_topic(subject), 480)
    if not summary:
        summary = 'Откройте «Текст письма», чтобы прочитать сообщение.'

    details = [_paragraph(_clip(action, 420) if action else 'Явного поручения в новом тексте нет.',
                          'action' if action else 'secondary')]
    if event:
        stamp = ' в '.join(value for value in (_date_text(event['date']), event['time']) if value)
        if stamp:
            details.append(_labeled('Комиссия' if event['kind'] == 'Комиссия' else 'Совещание', stamp, 'compact'))
        if event['place']:
            details.append(_labeled('Место', event['place'], 'compact'))
    if record.get('due') and not desktop:
        due = _date_text(record['due'])
        if record.get('due_kind'):
            due += ' · ' + record['due_kind']
        details.append(_labeled('Срок проверки РД' if review else 'Срок задачи', due, 'compact'))
    deadline = record.get('deadline') or ''
    if action and deadline and deadline in active['body'] and not deadline.startswith(('Не определ', 'Не задан')):
        details.append(_labeled('Срок из письма', _clip(deadline, 250), 'compact'))
    return summary, details, review


def _desktop_facts(record, theme):
    """Keep each revision on the same row as its drawing, including multi-set mail."""
    sets = [label.partition(REVISION_SEPARATOR) for label in _confirmed_review_sets(record)]
    number = record.get('outgoing_number') or ''
    original = _date_text(record.get('original_date'))
    if not (sets or number or original):
        return ''
    with_revision = any(revision for _, _, revision in sets)
    rows = []
    for i, (code, _, revision) in enumerate(sets or [('', '', '')]):
        cells = []
        if code:
            value = escape(code)
            if not _scope_conflicts(record):
                target = 'mailpilot:history' + (f'?set={i}' if i else '')
                value = f'<a style="color:{theme.blue}" href="{target}">{value}</a>'
            cells.append(('Шифр РД', value))
            if with_revision:
                cells.append(('Ревизия', escape(revision) or '—'))
        if number or original:
            value = escape(number)
            if original:
                value += ('<br><span class="caption">от ' + escape(original) + '</span>'
                          if number else escape(original))
            forwarded = record.get('direction')=='Исходящее' and record.get('original_sender') not in ('', None, record.get('sender'))
            cells.append((('Исх. № оригинала' if number else 'Дата оригинала') if forwarded else
                          ('Исх. №' if number else 'Дата письма'), value if not i else ''))
        row = ''
        for label, value in cells:
            border = f'border-left:1px solid {theme.line};padding-left:12px;' if row else ''
            heading = f'<span class="caption">{label}</span><br>' if not i else ''
            row += f'<td valign="top" style="{border}padding-right:8px">{heading}<b>{value}</b></td>'
        rows.append('<tr>' + row + '</tr>')
    return '<table width="100%" cellspacing="0" cellpadding="3">' + ''.join(rows) + '</table>'


def _desktop_cards(record, details, review, theme):
    # QTextBrowser supports rich text tables across the bundled Qt versions.
    due = record.get('due')
    deadline = ''
    basis = ''
    if due:
        label = 'Срок проверки' if review else 'Срок задачи'
        basis = _paragraph(str(record['due_kind']), 'caption') if record.get('due_kind') else ''
        deadline = (f'<td width="33%" style="border-left:1px solid {theme.line}">'
                    f'<span class="caption">{label}</span><br>'
                    f'<b style="color:{theme.accent}">{escape(_date_text(due))}</b></td>')
    action = ('<p class="caption">Что требуется</p>' if not review else '') + ''.join(details) + basis
    html = (f'<table width="100%" cellspacing="0" cellpadding="12" bgcolor="{theme.selected}" '
            f'style="margin-top:14px"><tr><td>{action}</td>{deadline}</tr></table>')
    if not details and not deadline:html=''
    attachments = record.get('attachments') or ()
    if attachments:
        item = attachments[0]
        name = (item.get('name') or '').replace('\\', '/').rsplit('/', 1)[-1] or 'Вложение'
        ext = name.rpartition('.')[2] if '.' in name else ''
        label = (f'<b style="color:{theme.blue}">{escape(ext.upper())}</b> &nbsp; '
                 if 1 <= len(ext) <= 5 and ext.isalnum() else '')
        size = item.get('size')
        extra = ''
        if isinstance(size, int) and size > 0:
            extra += f' · {round(size / 1024)} КБ' if size >= 1024 else f' · {size} Б'
        if len(attachments) > 1:
            extra += f' · ещё {len(attachments) - 1}'
        html += (f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{theme.subtle}" '
                 f'style="margin-top:12px"><tr><td>{label}{escape(_clip(name, 100))}'
                 f'<span class="caption">{extra}</span></td><td align="right">'
                 '<a href="mailpilot:attachments">Вложения</a></td></tr></table>')
    return html


def overview_html(record, dark=False, *, desktop=False):
    t = palette(dark)
    foreground, muted, link_color = t.fg, t.muted, t.accent
    if not desktop and isinstance(dark, bool):  # Retain exact foreground for legacy rich-text callers.
        foreground = '#eaf1fc' if dark else '#172941'
    desktop_css = f'''
p.section, .caption {{color:{muted};font-size:13px;}}
p.summary {{font-size:17px;font-weight:600;line-height:125%;margin-bottom:10px;}}
p.action {{font-size:15px;}}
td {{color:{t.fg};font-size:14px;}}
''' if desktop else ''
    html = f'''<style>
body {{ font-family: "Segoe UI"; font-size: 14px; color: {foreground}; }}
p.section {{ font-size: 15px; font-weight: 700; margin-top: 13px; margin-bottom: 4px; }}
p {{ margin-top: 0; margin-bottom: 5px; }}
p.summary {{ line-height: 145%; }}
p.action {{ font-weight: 600; }}
p.slot {{ margin-top: 8px; margin-bottom: 10px; }}
p.compact {{ margin-bottom: 3px; font-size: 13px; }}
.field, .secondary {{ color: {muted}; }}
p.provenance {{ color: {muted}; font-size: 12px; margin-top: 3px; }}
a {{ color: {link_color}; text-decoration: underline; }}
{desktop_css}</style><body>'''
    subject, body = _current_message(record)
    calls, incomplete = _construction_calls(subject, body)
    if not calls and not incomplete:
        calls, incomplete = _labeled_visits(body)
    if calls:
        review = False
        summary = 'График выездов по объектам.' if len(calls) > 1 else 'Вызов на работы по объекту.'
        if len(calls) == 1 and calls[0].purpose.casefold().startswith('комиссия'):
            summary = 'Вызов на комиссию.'
        action = 'Участие по графику выездов.' if record.get('direction') != 'Исходящее' else 'Время и место выездов'
        details = [_paragraph(action, 'action'), *(_call_paragraph(call) for call in calls)]
    else:
        summary, details, review = _message_overview(record, subject, body, incomplete_calls=incomplete,
                                                      desktop=desktop)
    if desktop and not calls and document_summary(record) and _confirmed_review_sets(record):
        # Use the same cleaned, indexed topic as the registry, not the forwarding cover.
        from registry_topic import topic_lines
        topic, _ = topic_lines(dict(record, subject=subject))
        summary = _clip(topic, 180)
    summary_paragraphs = [_paragraph(summary, 'summary')]
    if not calls and not document_summary(record) and (roster:=people(body)):
        summary_paragraphs=[_paragraph('Список сотрудников', 'summary'), roster_html(roster,t)]
    elif record.get('direction')=='Исходящее' and subject!=record.get('subject') and FORWARD_SUBJECT.match(record.get('subject') or ''):
        summary_paragraphs.insert(0,_paragraph('Текст пересланного письма','caption'))
    if record.get('review_from_pdf') and document_summary(record):
        summary_paragraphs.append(_paragraph('По вложению · ' + _pdf_source(record), 'provenance'))
    if link := _single_link(body):
        summary_paragraphs.append('<p><a href="' + escape(link, quote=True) + '">Открыть ссылку из письма</a></p>')
    html += _overview_section('О чём письмо', summary_paragraphs)
    if desktop and record.get('direction')=='Исходящее' and not record.get('due') and not calls:
        html += _desktop_facts(record,t)
        if record.get('attachments'):
            html += _desktop_cards(record, [], False, t)
    elif desktop:
        html += _desktop_facts(record, t) + _desktop_cards(record, details, review, t)
    else:
        html += _overview_section('Что требуется', details)
        context = []
        projects = list(dict.fromkeys(call.project for call in calls if call.project))
        project = ', '.join(projects) if projects and not incomplete else record.get('project')
        if project:
            context.append(_labeled('Объект', project, 'compact'))
        if sender := displayed_sender(record):
            context.append(_labeled('Подрядчик' if sender_identity(record) != sender_source(record)
                                    else 'Автор письма', sender, 'compact'))
        if record.get('outgoing_number'):
            number = record['outgoing_number']
            if record.get('original_date'):
                number += ' от ' + _date_text(record['original_date'])
            context.append(_labeled('Исх. №', number, 'compact'))
        if codes := _confirmed_review_sets(record):
            context.append(_labeled('Комплект РД', ', '.join(codes), 'compact'))
        if context:
            html += _overview_section('Реквизиты', context)

    warnings = []
    if incomplete:
        warnings.append('Проверьте адреса и время остальных выездов в тексте письма.')
    if record.get('conflicts'):
        warnings.append('Есть противоречащие правки. Проверьте карточку письма.')
    warnings.extend(record.get('warnings') or ())
    if warnings:
        html += _overview_section('Что уточнить', [_paragraph(_clip(str(warning), 350), 'secondary') for warning in warnings])
    return html + '</body>'

def compact_meta(record):
    sender=displayed_sender(record)
    stamp=mail_timestamp(record.get('date'))
    return ' · '.join(value for value in (sender,stamp,record.get('project','')) if value)

def details_html(record):
    fields=[('Отправитель',record.get('sender',''))]
    if original_author(record):
        fields.append(('Автор оригинала',record['original_sender']))
    fields += [('Получатели',record.get('recipients','')),('Дата и время',mail_timestamp(record.get('date'))),('Направление',record.get('direction','')),('Основания определения объекта','\n'.join(record.get('evidence',[]))),('Режим анализа',record.get('summary_mode',''))]
    return ''.join('<h3>'+escape(label)+'</h3><p>'+escape(str(value)).replace('\n','<br>')+'</p>' for label,value in fields if value)
