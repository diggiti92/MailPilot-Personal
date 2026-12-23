"""Tasks are projections of letters, identified by the original letter ID."""
import re
from datetime import date,timedelta
from deadlines import is_rd_review
from invitation import CONFIRMED_TIME, invitation_details
from mail_context import top
from meeting_history import apply_update, discussion_only, meeting_title, organizer, target_for, update_for
from review_set import filter_review_sets
from original_mail import displayed_sender, sender_source

KINDS=('Проверка РД','Совещание','Комиссия','Поручение')
STATES=('Информация','В работе','Ожидаю ответ','Завершено')
STATE_LABELS={
    'Информация': 'К работе',
    'В работе': 'В работе',
    'Ожидаю ответ': 'Ожидаю ответа',
    'Завершено': 'Выполнено',
}

def classify(record, invitation=None):
    if record.get('direction')!='Входящее':return None
    candidate = record.get('review_candidate')
    if not isinstance(candidate, bool):
        candidate = is_rd_review(record)
    if candidate:
        return 'Проверка РД'
    details = invitation_details(record) if invitation is None else invitation
    return details.get('kind')

def letter_due(record):
    # The current invitation date wins over a stale subject and quoted invitations.
    body=top(record)
    if re.match(r'\s*(?:re|aw|ответ)\s*:',record.get('subject',''),re.I) and not re.search(r'\d{1,2}[./]\d{1,2}',body):return ''
    text=body if re.search(r'\d{1,2}[./]\d{1,2}',body) else record.get('subject','')
    found=set()
    try:received=date.fromisoformat(record.get('date','')[:10])
    except ValueError:return ''
    for match in re.finditer(r'(?<![\w./-])(\d{1,2})[./](\d{1,2})(?:[./](20\d{2}|\d{2}))?(?![\w/-]|\.\d)',text):
        # Only a date attached to a deadline or event instruction is eligible.
        prefix=text[max(0,match.start()-120):match.start()]
        suffix=text[match.end():match.end()+180]
        if not re.search(r'\bдо\b|срок|не позднее|совещан|комисси|состоится|план[её]рк|видеоконференц',prefix,re.I) and not re.search(r'состоится.{0,45}совещан|совещан.{0,45}состоится',suffix,re.I):continue
        day,month=map(int,match.group(1,2));year=match.group(3)
        if year:year=int(year)+(2000 if len(year)==2 else 0)
        else:year=received.year+(1 if received.month>=11 and month<=2 else 0)
        try:found.add(date(year,month,day).isoformat())
        except ValueError:continue
    return next(iter(found)) if len(found)==1 else ''

def make_task(record):
    if record.get('task_enabled') is False:return None
    invitation = invitation_details(record)
    kind=classify(record, invitation)
    if not kind and record.get('task_enabled') is not True:return None
    if kind not in ('Комиссия', 'Совещание'):
        invitation = {}
    due=record.get('due','')
    source=record.get('due_kind','') or ('Срок карточки' if due else '')
    if not due and not record.get('manual_due') and kind != 'Проверка РД':
        due=invitation.get('date','') if invitation else letter_due(record)
        if due:source='Дата события из письма' if invitation else 'Дата из письма'
    state=record.get('state','Информация')
    if state not in STATES:state='Информация'
    title=record.get('subject') or 'Без темы'
    if kind == 'Совещание':
        title = _meeting_subject(title) or kind
    elif invitation.get('date'):
        title=kind+' · '+date.fromisoformat(invitation['date']).strftime('%d.%m.%Y')
    description=record.get('action') if record.get('action') and not record['action'].startswith('Прямой запрос') else record.get('summary','')
    if invitation:description=(record.get('summary') or top(record))[:1800]
    if kind == 'Проверка РД':
        sender = displayed_sender(record)
        review_sets = filter_review_sets(record.get('review_sets') or ())
    else:
        sender = sender_source(record) if kind=='Совещание' else displayed_sender(record)
        review_sets = ()
    return dict(id=record['id'],kind=kind or 'Поручение',title=title,description=description,
                project=record.get('project') or 'Без объекта',sender=sender or record.get('sender',''),
                due=due,due_source=source,manual_due=bool(record.get('manual_due')),state=state,
                important=record.get('important',False),conflicts=record.get('conflicts',[]),
                invitation=invitation,review_sets=review_sets)

def _meeting_subject(subject):
    return ' '.join(re.sub(r'^(?:(?:re|aw|ответ|fw|fwd)\s*:\s*)+', '', subject.strip(), flags=re.I).split())


_PROPOSED = re.compile(r'\b(?:предлага\w*|предварительн\w*|прошу согласовать время|просьба согласовать время)\b', re.I)


def _meeting_key(task):
    topic = task['title'].casefold().replace('ё', 'е')
    return organizer(task['sender']), topic, task['project']


def _same_meeting(previous, current, records):
    """Compare occurrences, never the subject or the recurring thread alone."""
    before, after = previous['invitation'], current['invitation']
    first, last = records[previous['id']], records[current['id']]
    if any(before.get(k) and after.get(k) and before[k] != after[k] for k in ('date','link','place')):
        return False
    day = before.get('date') or after.get('date')
    if not day:
        return False
    same_day = first.get('date','')[:10] == last.get('date','')[:10]
    both_dated = bool(before.get('date') and after.get('date'))
    if not both_dated and not (same_day and day == last.get('date','')[:10]):
        return False
    linked = bool(first.get('message_id') and first['message_id'] in
                  re.findall(r'<[^<>]+>', last.get('in_reply_to','') or last.get('references','')))
    same_link = bool(before.get('link') and before['link'] == after.get('link'))
    specific = bool(re.search(r'\b(?!вкс\b|совещани\w*\b|план[её]рк\w*\b|видеоконференц\w*\b)[а-яёa-z]{3,}',
                              current['title'], re.I))
    if not (linked or same_link or specific):
        return False
    if before.get('time') and after.get('time'):
        if before['time'] == after['time'] and (both_dated or linked or same_link):
            return True
        # A proposal followed by a confirmed slot (often sent as a fresh email).
        return bool(same_day and _PROPOSED.search(top(first)) and CONFIRMED_TIME.search(top(last)))
    return both_dated and linked and bool(before.get('place') or same_link)


def _reply_parent(record, anchors, messages):
    """Find the closest occurrence. A recurring thread may have many anchors."""
    seen = set()
    while record:
        refs = re.findall(r'<[^<>]+>', record.get('in_reply_to',''))
        refs.extend(reversed(re.findall(r'<[^<>]+>', record.get('references',''))))
        mid = next((ref for ref in refs if ref not in seen and ref in messages), None)
        if not mid:
            return None
        if mid in anchors:
            return anchors[mid]
        seen.add(mid)
        record = messages[mid]


def _merge_invitations(previous, task, records):
    task['event_ids'] = (*previous.get('event_ids', (previous['id'],)), task['id'])
    task['important'] |= previous['important']
    if task['state'] == 'Информация' or (previous.get('event_updates') and
                                        previous['event_updates'][-1]['action'] == 'cancel'):
        task['state'] = previous['state']
    if previous.get('event_updates'):
        task['event_updates'] = previous['event_updates']
        task['id'] = previous['id']
    event = dict(task['invitation'])
    for field in ('date','time','place','link'):
        if not event.get(field):
            event[field] = previous['invitation'].get(field,'')
    task['invitation'] = event
    manual = next((records[i] for i in reversed(task['event_ids']) if records[i].get('manual_due')), None)
    if manual:
        task['manual_due'] = True
        task['due'], task['due_source'] = manual['due'], manual.get('due_kind','')
    else:
        task['due'], task['due_source'] = event['date'], 'Дата события из письма'


def _message(record, sender=''):
    return dict(id=record['id'], subject=record.get('subject',''), date=record.get('date',''),
                sender=sender or displayed_sender(record))


def tasks_from_records(records,since=''):
    records = list(records)
    by_id = {r['id']:r for r in records}
    messages={r.get('message_id'):r for r in records if r.get('message_id')}
    tasks, timeline = {}, []
    for r in records:
        if r.get('task_enabled') is False or (r.get('date') and r['date'][:10] < since):
            continue
        task = make_task(r)
        update = update_for(r, task)
        if update or (task and task['kind'] == 'Совещание'):
            timeline.append((r, task, update))
        elif task:
            tasks[r['id']] = task

    # Replay notices in delivery order even when the initial sync ran newest first.
    meetings, anchors, candidates = {}, {}, {}
    for r, task, update in sorted(timeline, key=lambda item: (item[0].get('date',''), bool(item[2]), item[0]['id'])):
        parent = _reply_parent(r, anchors, messages)
        if update:
            target = target_for(update, r, parent, meetings.values())
            if target:
                apply_update(target, r, update)
                if r.get('message_id'):
                    anchors[r['message_id']] = target
                continue
            if update['action'] == 'cancel' or not task:
                continue
        elif parent and discussion_only(r):
            continue

        key = _meeting_key(task)
        group = candidates.setdefault(key, [])
        if not update and key[0] and not task['conflicts']:
            matches = [t for t in group if not t['conflicts'] and _same_meeting(t, task, by_id)]
            if len(matches) == 1:
                previous = meetings.pop(matches[0]['id'])
                group.remove(previous)
                _merge_invitations(previous, task, by_id)
        group.append(task)
        meetings[task['id']] = task
        for i in task.get('event_ids', (task['id'],)):
            if by_id[i].get('message_id'):
                anchors[by_id[i]['message_id']] = task

    tasks.update(meetings)
    sources = set()
    for task in tasks.values():
        ids = task.get('event_ids', (task['id'],))
        sources.update(ids)
        task['messages'] = [_message(by_id[i], task['sender'] if i == task['id'] else '') for i in ids]
        if task.get('event_updates'):
            task['title'] = meeting_title(task['title'])
    for r in records:
        if r['id'] in sources or r.get('task_enabled') is False or not (r.get('in_reply_to') or r.get('references')):
            continue
        parent = _reply_parent(r, anchors, messages)
        if parent:
            parent['messages'].append(_message(r))
    for task in meetings.values():
        if len(task['messages'])>1:
            task['description']+='\nСвязанных писем: '+str(len(task['messages']))
    return [tasks[r['id']] for r in records if r['id'] in tasks]

def deadline_bucket(task,today):
    if task['state']=='Завершено':return 'Завершены'
    if not task['due']:return 'Без срока'
    try:due=date.fromisoformat(task['due'])
    except ValueError:return 'Без срока'
    if due<today:return 'Просрочены'
    if due==today:return 'Сегодня'
    if due<=today+timedelta(days=6-today.weekday()):return 'На этой неделе'
    return 'Позже'

def ordered(tasks):
    return sorted(tasks,key=lambda t:(t['state']=='Завершено',not bool(t['due']),t['due'] or '9999-12-31',
                                      t.get('invitation',{}).get('time') or '99:99',not t['important'],t['title'].casefold()))
