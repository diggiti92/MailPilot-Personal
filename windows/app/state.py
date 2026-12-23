"""Append-only causal journal. Conflict resolution is explicit, not clock based."""
import json, uuid, socket, hashlib, re
from datetime import datetime, timezone
from dataclasses import asdict
from core import Record, Store, message_identity, valid_project
from deadlines import is_rd_review, review_due
from original_mail import active_document_details, contractor_from_mail
from review_set import REVISION_SEPARATOR, extract_review_sets, filter_review_sets

FIELDS={'analysis','project','state','due','important','settings','move'}
SYNC_KEYS=('id','date','sender','recipients','subject','direction','project','evidence','summary','action','priority','deadline','warnings','summary_mode')
ORIGINAL_KEYS = ('original_sender', 'outgoing_number', 'original_date')
REGISTRY_KEYS = (*ORIGINAL_KEYS, 'contractor')
WORKFLOW_KEYS = ('invitation', 'review_sets', 'body_project')
ROUTING_KEYS = ('attachment_project', 'review_from_pdf', 'approved_rd', 'review_result')

def event_heads(events):
    parents={parent for event in events for parent in event['parents']}
    return sorted((event for event in events if event['id'] not in parents),key=lambda event:event['id'])


def _head_value(heads, default=None):
    if not heads:
        return default, False
    value = heads[0]['value']
    if len(heads) == 1:
        return value, False
    distinct = {json.dumps(event['value'], sort_keys=True, ensure_ascii=False) for event in heads}
    return value, len(distinct) > 1


class State(Store):
    def __init__(self,path,progress=lambda text:None):
        self.progress=progress;progress('Открываю базу писем')
        super().__init__(path)
        self.db.executescript('''CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, entity TEXT, field TEXT, payload TEXT, sent INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS moves (id TEXT PRIMARY KEY,payload TEXT,undone INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS server_letters (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS local_seen (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS new_incoming (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS triage_done (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS task_replica (
            key TEXT PRIMARY KEY, stamp INTEGER NOT NULL, writer TEXT NOT NULL,
            payload TEXT NOT NULL, applied INTEGER NOT NULL);''')
        self.db.executescript('''CREATE INDEX IF NOT EXISTS events_entity_field ON events(entity,field);
        CREATE INDEX IF NOT EXISTS events_sent ON events(sent);
        CREATE TABLE IF NOT EXISTS review_refs (entity TEXT,ref TEXT,date TEXT,project TEXT,PRIMARY KEY(entity,ref));
        CREATE INDEX IF NOT EXISTS review_ref_lookup ON review_refs(ref,project,date);''')
        self.device=self.meta('device') or str(uuid.uuid4());self.set_meta('device',self.device)
        if not self.meta('identity_revision'):
            progress('Проверяю идентификаторы писем: выполняется один раз')
            self._migrate();self.set_meta('identity_revision','1')
        if not self.meta('review_index_revision'):
            progress('Подготавливаю индекс документов: выполняется один раз')
            for payload, in self.db.execute('SELECT payload FROM letters').fetchall():self._index_review(json.loads(payload))
            self.db.commit();self.set_meta('review_index_revision','1')
        if not self.meta('registry_fields_revision'):
            progress('Уточняю подрядчиков и шифры РД в локальном реестре')
            self._migrate_registry_fields()
        # Populate the journal for letters loaded by older prototypes.
        for payload,raw in self.db.execute("SELECT payload,raw FROM letters WHERE NOT EXISTS (SELECT 1 FROM events WHERE entity=letters.id AND field='analysis')").fetchall():
            record=json.loads(payload)
            if not self.heads(record['id'],'analysis'):self.save_analysis(Record(**record),raw)
        progress('База писем готова')
    def meta(self,key):
        r=self.db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone();return r[0] if r else ''
    def set_meta(self,key,value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',(key,value));self.db.commit()
    def set_local_seen(self, identities, seen):
        command = 'INSERT OR IGNORE INTO local_seen VALUES (?)' if seen else 'DELETE FROM local_seen WHERE id=?'
        with self.db:
            self.db.executemany(command, ((identity,) for identity in identities))
    def new_incoming_ids(self):
        return {identity for identity, in self.db.execute('SELECT id FROM new_incoming')}
    def mark_new_incoming(self, identity):
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO new_incoming VALUES (?)', (identity,))
    def clear_new_incoming(self, identities):
        with self.db:
            self.db.executemany('DELETE FROM new_incoming WHERE id=?', ((identity,) for identity in identities))
    def mark_triage_done(self, identity):
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO triage_done VALUES (?)', (identity,))
    def _migrate(self):
        for old,raw,payload in self.db.execute('SELECT id,raw,payload FROM letters').fetchall():
            new=message_identity(raw)
            if old!=new:
                p=json.loads(payload);p['id']=new
                self.db.execute('INSERT OR IGNORE INTO letters VALUES (?,?,?)',(new,json.dumps(p,ensure_ascii=False),raw))
                self.db.execute('UPDATE locations SET id=? WHERE id=?',(new,old));self.db.execute('DELETE FROM letters WHERE id=?',(old,))
        self.db.commit()
    def _migrate_registry_fields(self):
        with self.db:
            for identity, payload in self.db.execute('SELECT id,payload FROM letters').fetchall():
                record = json.loads(payload)
                updates = {}
                if not record.get('contractor'):
                    contractor = contractor_from_mail(
                        record['subject'], record.get('body') or '', record['sender'],
                        record.get('original_sender'),
                    )
                    if contractor:
                        updates['contractor'] = contractor
                labels = record.get('review_sets')
                if labels:
                    filtered = list(filter_review_sets(labels))
                    if labels != filtered:
                        updates['review_sets'] = filtered
                if updates:
                    record.update(updates)
                    self.db.execute('UPDATE letters SET payload=? WHERE id=?',
                                    (json.dumps(record, ensure_ascii=False), identity))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('registry_fields_revision','1')")
    def events(self,entity=None,field=None):
        sql='SELECT payload FROM events';args=[];filters=[]
        if entity is not None:filters.append('entity=?');args.append(entity)
        if field is not None:filters.append('field=?');args.append(field)
        if filters:sql+=' WHERE '+' AND '.join(filters)
        return [json.loads(r[0]) for r in self.db.execute(sql,args)]
    def heads(self,entity,field):
        return event_heads(self.events(entity,field))
    def _index_review(self,r):
        import re
        refs={'a:'+a['sha256'] for a in r['attachments'] if a.get('sha256')}|{'c:'+c for c in re.findall(r'(?i)\b[А-ЯA-Z0-9]+(?:[-.][А-ЯA-Z0-9]+){2,}\b',r['subject'])}
        self.db.execute('DELETE FROM review_refs WHERE entity=?',(r['id'],))
        self.db.executemany('INSERT INTO review_refs VALUES (?,?,?,?)',[(r['id'],ref,r['date'],r['project']) for ref in refs])
    def put(self,record,raw,location=None):
        payload = super().put(record, raw, location)
        self._index_review(payload)
        self.db.commit()
        return payload
    def value(self,entity,field,default=None):
        return _head_value(self.heads(entity,field),default)
    def change(self,entity,field,value):
        return self.change_many([(entity,field,value)])[0]
    def change_many(self, changes):
        """Commit a board operation on all invitation letters, or none of them."""
        with self.db:
            return [self._change(*change) for change in changes]
    def _change(self,entity,field,value, *, from_replica=False):
        heads=self.heads(entity,field)
        event={'schema':1,'id':str(uuid.uuid4()),'entity':entity,'field':field,'value':value,
               'parents':[h['id'] for h in heads],'device':self.device,
               'device_name':socket.gethostname()[:80],'created':datetime.now(timezone.utc).isoformat()}
        self._write_event(event,False)
        from profile_runtime import policy
        if policy:
            policy.changed(self,entity,field,value,heads)
        # A reanalysis copies task_enabled; only an explicit toggle is a board change.
        toggled=(field=='analysis' and 'task_enabled' in value and
                 (not heads or any(h['value'].get('task_enabled') != value['task_enabled'] for h in heads)))
        if not from_replica and (field in ('state','due') or toggled):
            from task_replica import record_mail
            record_mail(self,entity,field)
        return event
    def receive(self,event,sent=True):
        with self.db:
            self._write_event(event,sent)
    def _write_event(self,event,sent):
        validate(event)
        self.db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)',(event['id'],event['entity'],event['field'],json.dumps(event,ensure_ascii=False),int(sent)))
        if sent:self.db.execute('UPDATE events SET sent=1 WHERE id=?',(event['id'],))
    def pending(self):return [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM events WHERE sent=0 ORDER BY rowid')]
    def acknowledge(self,id):self.db.execute('UPDATE events SET sent=1 WHERE id=?',(id,));self.db.commit()
    def confirm_pdf_codes(self, labels):
        confirmed = []
        for label in labels:
            code, separator, revision = label.partition(REVISION_SEPARATOR)
            parts = code.split('-')
            if code.endswith('З') and len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
                alternative = code[:-1] + '3'
                spellings = set()
                for payload, in self.db.execute('SELECT payload FROM letters WHERE instr(payload,?)>0 OR instr(payload,?)>0',
                                                (code, alternative)):
                    files = ({'name': a.get('name', '')} for a in (json.loads(payload).get('attachments') or ()))
                    spellings.update(item.partition(REVISION_SEPARATOR)[0] for item in extract_review_sets('', '', files))
                if spellings.intersection((code, alternative)) == {alternative}:
                    label = alternative + separator + revision
            confirmed.append(label)
        return list(dict.fromkeys(confirmed))
    def save_analysis(self,record,raw,location=None):
        if record.review_sets is not None:
            record.review_sets = list(filter_review_sets(record.review_sets))
        if record.review_from_pdf and record.review_sets:
            confirmed = self.confirm_pdf_codes(record.review_sets)
            if confirmed != record.review_sets:
                record.review_sets = confirmed
                from reader_ui import document_summary
                record.summary = document_summary(dict(direction=record.direction, project=record.project,
                                                       review_requested=record.review_requested, approved_rd=record.approved_rd,
                                                       review_result=record.review_result,
                                                       review_sets=confirmed)) or record.summary
        d=self.put(record,raw,location)
        value={k:d[k] for k in (*SYNC_KEYS, *ORIGINAL_KEYS)}
        if d['contractor'] is not None:
            value['contractor'] = d['contractor']
        value.update({key: d[key] for key in WORKFLOW_KEYS if d.get(key) is not None})
        if record.attachment_project:
            value['attachment_project'] = record.attachment_project
        if record.review_from_pdf:
            value['review_from_pdf'] = True
        if record.approved_rd:
            value['approved_rd'] = True
        if record.review_result:
            value['review_result'] = True
        value['attachments']=[{k:a[k] for k in ('name','sha256','size','status')} for a in d['attachments']]
        source=record.subject+' '+record.body+' '+record.text+' '+' '.join(a['name'] for a in d['attachments'])
        value['search_codes']=list(dict.fromkeys(__import__('re').findall(r'(?i)\b[А-ЯЁA-Z]{1,8}\s?\d+(?:[.-]\d+){0,4}\b',source)))[:500]
        if isinstance(d.get('review_requested'), bool):
            value['review_requested'] = d['review_requested']
        if record.direction == 'Входящее' and record.date and self.meta('received:'+record.id) == record.date:
            value['server_receipt'] = True
        previous,task_conflict=self.value(record.id,'analysis',{})
        if not task_conflict and isinstance(previous.get('task_enabled'),bool):value['task_enabled']=previous['task_enabled']
        for k,limit in [('summary',6000),('action',2000),('deadline',2000)]:value[k]=value[k][:limit]
        self.change(record.id,'analysis',value)
    def hydrate(self,record,raw,location,remote):
        # Raw letter remains local, remote result never overwrites raw content.
        for k in SYNC_KEYS:
            if k!='id':setattr(record,k,remote[k])
        for k in (*REGISTRY_KEYS, *WORKFLOW_KEYS, *ROUTING_KEYS):
            if k in remote:
                setattr(record, k, remote[k])
        if 'review_requested' in remote:
            record.review_requested = remote['review_requested']
        record.attachments=self.snapshot_attachments(remote['attachments'])
        record.text='Текст вложений ещё не извлечён на этом компьютере. Откройте оригинал либо выполните повторный анализ.'
        self.put(record,raw,location)
    @staticmethod
    def snapshot_attachments(attachments):
        result=[]
        for item in attachments:
            if not isinstance(item,dict) or not isinstance(item.get('name'),str):
                continue
            size=item.get('size',0)
            result.append({
                'name':item['name'],
                'size':size if type(size) is int and 0<=size<2**63 else 0,
                'sha256':item['sha256'] if isinstance(item.get('sha256'),str) else '',
                'status':item['status'] if isinstance(item.get('status'),str) else '',
                'text':'',
            })
        return result
    def restore_registry(self):
        """Materialize register metadata from the received journal, without IMAP originals."""
        missing=self.db.execute('''SELECT DISTINCT entity FROM events
            WHERE field='analysis' AND sent=1
              AND NOT EXISTS (SELECT 1 FROM letters WHERE letters.id=events.entity)''').fetchall()
        restored=0
        with self.db:
            for identity, in missing:
                entries=self.db.execute("SELECT payload FROM events WHERE entity=? AND field='analysis' AND sent=1",
                                        (identity,))
                heads=event_heads([json.loads(payload) for payload, in entries])
                if not heads:continue
                remote=heads[0]['value']
                fields={key:remote[key] for key in (*SYNC_KEYS,*REGISTRY_KEYS,*WORKFLOW_KEYS,'review_requested')
                        if key in remote}
                payload=asdict(Record(**fields,attachments=self.snapshot_attachments(remote['attachments']),
                                      body='',text=''))
                for key in ROUTING_KEYS:
                    payload.pop(key)
                inserted=self.db.execute("INSERT OR IGNORE INTO letters(id,payload,raw) VALUES (?,?,X'')",
                                         (identity,json.dumps(payload,ensure_ascii=False)))
                if not inserted.rowcount:continue
                self.db.execute('INSERT OR IGNORE INTO server_letters VALUES (?)',(identity,))
                self._index_review(payload)
                restored+=1
        return restored
    def all(self):
        result=super().all()
        # Only local letters and the fields read by effective() affect this list.
        groups = {}
        events = self.db.execute('''
            SELECT events.payload FROM letters
            JOIN events ON events.entity = letters.id
            WHERE events.field IN ('analysis', 'project', 'state', 'important', 'due')
        ''')
        for payload, in events:
            event = json.loads(payload)
            groups.setdefault((event['entity'], event['field']), []).append(event)
        values={}
        for key,events in groups.items():
            heads=event_heads(events)
            if heads:values[key]=_head_value(heads)
        def value(entity,field,default=None):return values.get((entity,field),(default,False))
        return [self.context_headers(self.effective(r,value)) for r in result]
    def context_headers(self,r):
        import re
        from mail_context import MEETING
        from meeting_updates import maybe_update
        # Most letters never mention changes. Avoid rescanning every body on a
        # board refresh. Recheck if the locally stored text has since changed.
        if not hasattr(self, '_notice_cache'):
            self._notice_cache = {}
        signature = hash((r.get('subject'), r.get('body')))
        previous = self._notice_cache.get(r['id'])
        if not previous or previous[0] != signature:
            previous = self._notice_cache[r['id']] = (signature, maybe_update(r))
        r['_notice_candidate'] = previous[1]
        if not ((r.get('invitation') or {}).get('kind') == 'Совещание'
                or re.search(MEETING,r.get('subject',''),re.I) or r['_notice_candidate']):
            return r
        from email.parser import BytesHeaderParser
        from email import policy
        if not hasattr(self,'_header_cache'):self._header_cache={}
        if r['id'] not in self._header_cache:
            saved=self.message_headers(r['id'])
            if saved is None:
                raw=self.raw(r['id'])
                if not raw:return r
                m=BytesHeaderParser(policy=policy.default).parsebytes(raw)
                saved={key:str(m.get(header,'')) for key,header in [('message_id','Message-ID'),('in_reply_to','In-Reply-To'),('references','References')]}
            self._header_cache[r['id']]=saved
        r.update(self._header_cache[r['id']]);return r
    def one(self,identity):
        row=self.db.execute('SELECT payload FROM letters WHERE id=?',(identity,)).fetchone()
        return self.context_headers(self.effective(json.loads(row[0]),self.value)) if row else None
    @staticmethod
    def effective(r,value):
        a,conflict=value(r['id'],'analysis',{})
        if a:
            for k in SYNC_KEYS:
                if k!='id':r[k]=a[k]
        for k in ORIGINAL_KEYS:
            r[k] = a.get(k, r.get(k, ''))
        r['contractor'] = a.get('contractor') or r.get('contractor') or ''
        r['server_receipt'] = a.get('server_receipt') is True
        for k in (*WORKFLOW_KEYS, *ROUTING_KEYS):
            r[k] = a.get(k, r.get(k))
        if r['review_sets']:
            r['review_sets'] = list(filter_review_sets(r['review_sets']))
        subject = (r.get('subject') or '').strip()
        if not conflict and not r['outgoing_number'] and r.get('original_sender'):
            number, original_date = active_document_details(subject, '')
            if number:
                r['outgoing_number'] = number
                r['original_date'] = original_date or r['original_date']
        r['search_codes']=a.get('search_codes',[]) if isinstance(a.get('search_codes',[]),list) else []
        r['conflicts']=['analysis'] if conflict else []
        for field,default in [('project',r['project']),('state','Информация'),('important',False),('due',None)]:
            field_value,c=value(r['id'],field,default);r[field]=field_value
            if c:r['conflicts'].append(field)
        r['review_requested'] = a.get('review_requested', r.get('review_requested'))
        scope_conflict = 'analysis' in r['conflicts'] or 'project' in r['conflicts']
        r['review_candidate'] = not scope_conflict and is_rd_review(r)
        r['task_enabled'] = a.get('task_enabled')
        r['manual_due'] = r['due'] is not None
        r['calculated_due'] = ''
        automatic_source = ''
        if r['review_candidate'] and r['task_enabled'] is not False:
            try:
                r['calculated_due'] = review_due(r['date'])
                automatic_source = '5 рабочих дней от получения'
            except ValueError:
                automatic_source = 'Автосрок недоступен. Проверьте дату получения и рабочий календарь.'
        if r['manual_due']:
            r['due_kind'] = 'Ручной срок' if r['due'] else ''
        else:
            r['due'] = r['calculated_due']
            r['due_kind'] = automatic_source
        if r['conflicts']:r['priority']='Конфликт — проверить'
        return r

def validate(e):
    if not isinstance(e,dict) or e.get('schema')!=1:raise ValueError('Неизвестный формат синхронизации')
    uuid.UUID(e['id']);uuid.UUID(e['device'])
    if e.get('field') not in FIELDS:raise ValueError('Неизвестное изменение')
    if not isinstance(e.get('entity'),str) or len(e['entity'])>128:raise ValueError('Некорректный идентификатор')
    if not isinstance(e.get('parents'),list) or len(e['parents'])>1000:raise ValueError('Некорректные зависимости')
    for p in e['parents']:uuid.UUID(p)
    if e['id'] in e['parents']:raise ValueError('Цикл изменений')
    if len(json.dumps(e).encode())>400000:raise ValueError('Изменение слишком велико')
    f=e['field'];v=e['value']
    if f=='analysis':
        if not isinstance(v,dict) or any(k not in v for k in SYNC_KEYS) or v['id']!=e['entity']:raise ValueError('Неполный результат анализа')
        for k in SYNC_KEYS:
            if not isinstance(v[k],list if k in ('evidence','warnings') else str):raise ValueError('Некорректное поле анализа')
        if any(k in v and not isinstance(v[k], str) for k in REGISTRY_KEYS):
            raise ValueError('Некорректные реквизиты оригинала')
        if v.get('original_date'):
            __import__('datetime').date.fromisoformat(v['original_date'])
        if not isinstance(v.get('attachments'),list):raise ValueError('Некорректные вложения')
        if v.get('calculated_due'):__import__('datetime').date.fromisoformat(v['calculated_due'])
        if 'search_codes' in v and (not isinstance(v['search_codes'],list) or len(v['search_codes'])>500 or any(not isinstance(c,str) or len(c)>100 for c in v['search_codes'])):raise ValueError('Некорректные коды для поиска')
        if 'task_enabled' in v and not isinstance(v['task_enabled'],bool):raise ValueError('Некорректная отметка задачи')
        if 'review_requested' in v and not isinstance(v['review_requested'], bool):
            raise ValueError('Некорректная отметка запроса на проверку')
        if 'server_receipt' in v and not isinstance(v['server_receipt'], bool):
            raise ValueError('Некорректная отметка даты получения')
        if 'review_from_pdf' in v and not isinstance(v['review_from_pdf'], bool):
            raise ValueError('Некорректная отметка чтения шифра из PDF')
        if 'approved_rd' in v and not isinstance(v['approved_rd'], bool):
            raise ValueError('Некорректная отметка утверждённой РД')
        if 'review_result' in v and not isinstance(v['review_result'], bool):
            raise ValueError('Некорректная отметка результатов рассмотрения РД')
        if not valid_project(v['project']):
            raise ValueError('Некорректный объект')
        if v.get('body_project', '') != '' and not valid_project(v['body_project']):
            raise ValueError('Некорректный объект в тексте письма')
        if v.get('attachment_project', '') != '' and not valid_project(v['attachment_project']):
            raise ValueError('Некорректный объект во вложении')
        sets = v.get('review_sets', [])
        if not isinstance(sets, list) or len(sets) > 100 or any(not isinstance(item, str) or len(item) > 200 for item in sets):
            raise ValueError('Некорректные шифры комплектов')
        invitation = v.get('invitation', {})
        if not isinstance(invitation, dict) or any(not isinstance(item, str) or len(item) > 500 for item in invitation.values()):
            raise ValueError('Некорректное приглашение')
        if invitation:
            if set(invitation) != {'kind', 'date', 'time', 'place', 'link'} or invitation['kind'] not in ('Комиссия', 'Совещание'):
                raise ValueError('Некорректные поля приглашения')
            if invitation['date']:
                __import__('datetime').date.fromisoformat(invitation['date'])
            if invitation['time']:
                __import__('datetime').time.fromisoformat(invitation['time'])
    if f=='project' and not valid_project(v):raise ValueError('Укажите объект длиной до 80 символов без переноса строки.')
    if f=='state' and v not in ('Информация','В работе','Завершено','Ожидаю ответ'):raise ValueError('Некорректное состояние')
    if f=='important' and not isinstance(v,bool):raise ValueError('Некорректный флаг')
    if f=='due' and v:__import__('datetime').date.fromisoformat(v)
    if f=='settings' and (not isinstance(v,dict) or set(v)-{'since','inbox','sent','destination'}):raise ValueError('Недопустимые настройки')
