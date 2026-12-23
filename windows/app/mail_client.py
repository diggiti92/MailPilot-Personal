"""Server folder actions and user-triggered SMTP delivery. No automatic resend."""
import base64,hashlib,json,re,ssl,smtplib,mimetypes,os
from functools import lru_cache
from pathlib import Path
from sys import getsizeof
from email import policy
from email.message import EmailMessage
from email.parser import BytesHeaderParser,BytesParser
from email.utils import getaddresses,make_msgid,formatdate
from review_set import DASHES,REVISION_SEPARATOR,extract_review_sets
from mail_providers import auth_error, connection_error, login_for, normalize, password_for

RESERVED='_MailPilot_Sync'
from profile_runtime import policy as _office
TASK_FOLDER='_MailPilot_Tasks_v2' if _office else '_MailPilot_Tasks_Public_v2'

def internal_folder(name):
 return name.strip().casefold() in (RESERVED.casefold(),'_mailpilot_tasks_public_v2','_mailpilot_tasks_v2')

def decode_folder(value):
 value=value.decode('ascii') if isinstance(value,bytes) else value
 def convert(m):
  token=m.group(1)
  if not token:return '&'
  token=token.replace(',','/');return base64.b64decode(token+'='*((-len(token))%4),validate=True).decode('utf-16-be')
 return re.sub(r'&([^-]*)-',convert,value)

def parse_folder(part):
 if isinstance(part,tuple):line,literal=part
 else:line,literal=part,None
 if not isinstance(line,bytes):raise ValueError('Неверная строка LIST')
 match=re.fullmatch(rb'\(([^)]*)\)\s+("(?:\\.|[^"\\])*"|NIL)\s+(.+)',line)
 if not match:raise ValueError('Не распознана папка сервера')
 flags=match[1].decode('ascii').split();name=match[3]
 if marker:=re.fullmatch(rb'\{(\d+)\+?\}',name):
  if not isinstance(literal,bytes) or len(literal)!=int(marker[1]):raise ValueError('Неполное имя папки')
  name=literal
 elif name.startswith(b'"') and name.endswith(b'"'):name=re.sub(rb'\\(.)',rb'\1',name[1:-1])
 name=decode_folder(name)
 separator=None if match[2]==b'NIL' else re.sub(rb'\\(.)',rb'\1',match[2][1:-1]).decode('ascii')
 return {'name':name,'flags':flags,'separator':separator}

_SEARCH_REPLACEMENTS = tuple((chr(code), chr(char)) for code, char in (
    DASHES | str.maketrans('асеорхуктмвн', 'aceopxyktmbh')
).items())
_LETTER_NUMBER_SPACE = re.compile(r'(?<=[a-z])\s+(?=\d)')
_SEARCH_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
_REVISION_WORD = re.compile(r'(?:рев\.?|ред(?:\.|акция)?|rev(?:\.|ision)?)', re.I)
_SEARCH_FIELDS = ('subject', 'sender', 'recipients', 'summary', 'action', 'project',
                  'body', 'text', 'search_codes', 'original_sender', 'contractor',
                  'outgoing_number', 'review_sets')


def normal_search(value):
    value = str(value).casefold()
    if not value.isascii():
        for source, target in _SEARCH_REPLACEMENTS:
            value = value.replace(source, target)
    if '.' in value:
        parts = value.split('.')
        parts[0] = parts[0].rstrip()
        parts[-1] = parts[-1].lstrip()
        for index in range(1, len(parts) - 1):
            parts[index] = parts[index].strip()
        value = '.'.join(parts)
    return _LETTER_NUMBER_SPACE.sub('', value)


_NORMALIZED_REVISION = normal_search('ревизия')


@lru_cache(maxsize=4096)
def _cached_search_text(source):
    return normal_search(source)


@lru_cache(maxsize=128)
def _prepare_search(query):
    terms = []
    for word in query.split():
        word = word.strip('(),;«»') or word
        token = normal_search(word)
        pattern = None
        if re.fullmatch(r'\w+(?:[./-]\w+)+', token) and re.search(r'\d', token):
            # ПОД.2 can match the end of a drawing code, but never ПОД.20.
            pattern = re.compile(r'(?<![\w])' + re.escape(token) + r'(?![\w]|\.\d)')
        terms.append((token, pattern, bool(_REVISION_WORD.fullmatch(word))))
    revisions = []
    if re.search(r'\b(?:рев|ред|rev)', query, re.I):
        for label in extract_review_sets('', query):
            code, _, revision = label.partition(REVISION_SEPARATOR)
            if revision:
                revisions.append((normal_search(code), revision))
    return terms, revisions


def displayed_review_set(labels, query):
    """Prefer a searched code for the one visible line. Preserve the stored order."""
    if not labels or not query or len(labels)==1:
        return labels[0] if labels else ''
    # Keep genuinely different identifiers distinct even if Latin and Cyrillic letters look alike.
    literal = query.strip().casefold()
    for label in labels:
        if label.partition(REVISION_SEPARATOR)[0].casefold() == literal:
            return label
    terms, revisions = _prepare_search(query)
    codes = [normal_search(label.partition(REVISION_SEPARATOR)[0]) for label in labels]
    for wanted, revision in revisions:
        for label, code in zip(labels,codes):
            if code == wanted and label.partition(REVISION_SEPARATOR)[2] == revision:
                return label
    for token, _, _ in terms:
        if token in codes:
            return labels[codes.index(token)]
    for token, pattern, _ in terms:
        if pattern or (len(token) >= 3 and any(c.isdigit() for c in token) and any(c.isalpha() for c in token)):
            for label, code in zip(labels,codes):
                if token in code and (not pattern or pattern.search(code)):
                    return label
    return labels[0]


def matches(record, query):
    terms, revisions = _prepare_search(query)
    if not terms:
        return True
    review_sets = record.get('review_sets') or ()
    if revisions and review_sets:
        indexed = {}
        for label in review_sets:
            code, _, revision = label.partition(REVISION_SEPARATOR)
            if revision:
                indexed.setdefault(normal_search(code),set()).add(revision)
        if any(code in indexed and revision not in indexed[code] for code, revision in revisions):
            return False
    dates = [str(record.get(key) or '')[:10] for key in ('date', 'original_date')]
    dates += ['.'.join(reversed(stamp.split('-'))) for stamp in dates if _SEARCH_DATE.fullmatch(stamp)]
    fields = ' '.join(str(record.get(key, '')) for key in _SEARCH_FIELDS)
    attachments = ' '.join(str(a.get('name', '')) + ' ' + str(a.get('text', ''))
                           for a in record.get('attachments', []))
    source = ' '.join((fields, ' '.join(dates), attachments))
    # Bound the retained text and ignore oversized messages when filling the cache.
    text = _cached_search_text(source) if getsizeof(source) <= 8192 else normal_search(source)
    for token, pattern, revision_alias in terms:
        if pattern is not None:
            if token not in text or not pattern.search(text):
                return False
        elif token not in text and (not revision_alias or _NORMALIZED_REVISION not in text):
            return False
    return True

def addresses(value):
 value=value.replace(';',',')
 if any(c in value for c in '\r\n\0'):raise ValueError('Адрес содержит недопустимые символы')
 parsed=getaddresses([value]);result=[]
 for name,addr in parsed:
  if not addr or not re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+',addr):raise ValueError('Проверьте адрес получателя: '+addr)
  addr.encode('ascii');result.append(addr)
 if not result:raise ValueError('Введите получателя')
 return list(dict.fromkeys(result))

def sender_contacts(records,account='',history=()):
 contacts={};own=account.strip().casefold()
 def add(value):
  value=str(value)
  if any(c in value for c in '\r\n\0'):return
  for name,addr in getaddresses([value.replace(';',',')]):
   try:addresses(addr)
   except (ValueError,UnicodeError):continue
   key=addr.casefold()
   if key not in contacts or (name and not contacts[key][0]):contacts[key]=(name,addr)
 add(account)
 for value in history:add(value)
 for record in sorted(records,key=lambda r:str(r.get('date','')),reverse=True):
  sender=str(record.get('sender',''));add(sender)
  if record.get('direction')=='Исходящее' or (own and own in {addr.casefold() for _,addr in getaddresses([sender])}):
   add(record.get('recipients',''));add(record.get('to',''));add(record.get('cc',''))
 return [__import__('email.utils',fromlist=['formataddr']).formataddr((name,addr),charset='utf-8') if name and name.isascii() else (name+' <'+addr+'>' if name else addr) for name,addr in contacts.values()]

def remember_recipients(store,to,cc):
 from email.utils import formataddr
 try:history=json.loads(store.meta('recipient_history') or '[]')
 except (ValueError,TypeError):history=[]
 if not isinstance(history,list):history=[]
 current=[]
 for name,addr in getaddresses([to.replace(';',','),cc.replace(';',',')]):
  try:addresses(addr)
  except (ValueError,UnicodeError):continue
  current.append(formataddr((name,addr)) if name.isascii() else name+' <'+addr+'>')
 contacts=sender_contacts([],history=current+history)
 store.set_meta('recipient_history',json.dumps(contacts[:500],ensure_ascii=False))

def reply_fields(raw,account,reply_all=False):
 m=BytesParser(policy=policy.default).parsebytes(raw)
 original=str(m.get('Reply-To') or m.get('From') or '')
 own=account.strip().casefold();to=[a for _,a in getaddresses([original]) if a and a.casefold()!=own]
 cc=[]
 if reply_all:
  for _,a in getaddresses([str(m.get('To','')),str(m.get('Cc',''))]):
   if a and a.casefold()!=own and a.casefold() not in {x.casefold() for x in to+cc}:cc.append(a)
 subject=str(m.get('Subject',''));subject=subject if re.match(r'(?i)^re\s*:',subject) else 'Re: '+subject
 ids=re.findall(r'<[^<>\r\n]+>',str(m.get('References',''))+' '+str(m.get('Message-ID','')))
 return {'to':', '.join(to),'cc':', '.join(cc),'subject':subject,'reply_to':str(m.get('Message-ID','')),'references':' '.join(ids[-20:])}

def compose(account,to,cc,subject,body,files=(),reply_to='',references='',body_html='',attachment_meta=None):
 to=to.replace(';',',');cc=cc.replace(';',',')
 recipients=addresses(to)+(addresses(cc) if cc.strip() else [])
 addresses(account)
 if any(c in subject+reply_to+references for c in '\r\n\0'):raise ValueError('Недопустимый заголовок письма')
 m=EmailMessage();m['From']=account;m['To']=to
 if cc.strip():m['Cc']=cc
 m['Subject']=subject;m['Date']=formatdate(localtime=True);m['Message-ID']=make_msgid(domain=account.split('@')[-1])
 if reply_to:m['In-Reply-To']=reply_to
 if references:m['References']=references
 m.set_content(body)
 if body_html:m.add_alternative(body_html,subtype='html')
 attachment_meta=attachment_meta or {}
 total=0
 for file in files:
  file=Path(file);size=file.stat().st_size;total+=size
  if total>20*1024*1024:raise ValueError('Вложения суммарно превышают 20 МБ')
  data=file.read_bytes()
  if len(data)!=size:raise ValueError('Файл изменился при чтении: '+file.name)
  meta=attachment_meta.get(str(file),{});kind=meta.get('content_type') or mimetypes.guess_type(file.name)[0] or 'application/octet-stream';maintype,subtype=kind.split('/',1)
  if body_html and meta.get('inline') and meta.get('cid'):
   m.get_body(preferencelist=('html',)).add_related(data,maintype=maintype,subtype=subtype,cid=meta['cid'],filename=file.name,disposition='inline')
  elif kind=='message/rfc822':
   m.add_attachment(BytesParser(policy=policy.default).parsebytes(data),filename=file.name)
  else:m.add_attachment(data,maintype=maintype,subtype=subtype,filename=file.name)
 return m,list(dict.fromkeys(recipients))

def write_json(path,data):
 tmp=path.with_suffix('.new');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,path)

class DeliveryUncertain(RuntimeError):pass
class DeliveryPartial(RuntimeError):
 def __init__(self,message,*,raw=None,archived=False):
  super().__init__(message);self.raw=raw;self.archived=archived
class DeliverySizeExceeded(RuntimeError):pass

class MailActions:
 def _q(self,name):
  from mailbox import quote
  return quote(name)
 def list_folders(self):
  status,parts=self.client.list()
  if status!='OK':raise RuntimeError('Не удалось получить список папок с сервера')
  result=[]
  for part in parts or []:
   if part in (None,b''):continue  # imaplib yields an empty tail after LIST literals
   folder=parse_folder(part)
   if {r'\noselect',r'\nonexistent'}.intersection(f.casefold() for f in folder['flags']) or internal_folder(folder['name']):continue
   result.append(folder)
  return result
 def create_folder(self,name):
  name=name.strip()
  if not name or internal_folder(name) or len(name)>240 or any(c in name for c in '\r\n\0'):raise ValueError('Некорректное имя папки')
  if self.client.create(self._q(name))[0]!='OK':
   if name not in [f['name'] for f in self.list_folders()]:raise RuntimeError('Сервер не подтвердил создание папки')
  return name
 def reconcile(self,folder,store):
  if self.client.select(self._q(folder),readonly=True)[0]!='OK':
   from mailbox import FolderUnavailable
   raise FolderUnavailable('Папка недоступна: '+folder)
  validity=(self.client.response('UIDVALIDITY')[1] or [b''])[0]
  if not validity:raise RuntimeError('Не получен UIDVALIDITY')
  status,parts=self.client.uid('SEARCH',None,'ALL')
  if status!='OK':raise RuntimeError('Не удалось проверить состав папки '+folder)
  uids={u.decode() for u in (parts[0].split() if parts and parts[0] else [])};validity=validity.decode()
  stale=[(v,u) for v,u in store.db.execute('SELECT validity,uid FROM locations WHERE account=? AND folder=?',(self.account,folder)) if v!=validity or u not in uids]
  for v,u in stale:store.db.execute('DELETE FROM locations WHERE account=? AND folder=? AND validity=? AND uid=?',(self.account,folder,v,u))
  store.db.commit()
  return validity,uids
 def move_capabilities(self):
  caps=getattr(self,'_move_caps',None)
  if caps is None:
   status,data=self.client.capability()
   if status!='OK':raise RuntimeError('Не удалось проверить возможности сервера после входа')
   caps=set(b' '.join(p for p in data or [] if isinstance(p,bytes)).upper().split())
   self._move_caps=caps
  return caps
 def require_move(self):
  if b'MOVE' not in self.move_capabilities():
   raise RuntimeError('Для автоматического переноса нужен сервер с поддержкой MOVE')
 def move_message(self,identity,location,destination,*,existing_only=False):
  if destination==location[1]:return location
  if existing_only:self.require_move()
  caps=self.move_capabilities()
  if b'MOVE' not in caps:
   if b'UIDPLUS' not in caps:raise RuntimeError('Сервер не поддерживает MOVE или UIDPLUS; перенос остановлен, письма сохранены')
   return self._copy_move(identity,location,destination)
  self.verify(location,identity)
  if not existing_only:self.create_folder(destination)
  if self.client.select(self._q(location[1]),readonly=False)[0]!='OK':raise RuntimeError('Исходная папка недоступна')
  validity=(self.client.response('UIDVALIDITY')[1] or [b''])[0]
  if not validity or validity.decode()!=location[2]:raise RuntimeError('Папка изменилась перед перемещением; обновите почту')
  if self.client.uid('MOVE',location[3],self._q(destination))[0]!='OK':raise RuntimeError('Сервер не подтвердил перемещение')
  response=(self.client.response('COPYUID')[1] or [b''])[0]
  if isinstance(response,bytes):
   match=re.fullmatch(rb'(\d+) (\d+) (\d+)',response)
   if match and match[2].decode()==location[3]:return (self.account,destination,match[1].decode(),match[3].decode())
  return None
 def _copy_move(self,identity,location,destination):
  """COPY, verify destination, then expunge only the selected source UID."""
  c=self.client
  self.verify(location,identity);self.create_folder(destination)
  if c.select(self._q(location[1]),readonly=False)[0]!='OK':raise RuntimeError('Исходная папка недоступна')
  validity=(c.response('UIDVALIDITY')[1] or [b''])[0]
  if not validity or validity.decode()!=location[2]:raise RuntimeError('Папка изменилась перед копированием; обновите почту')
  status,parts=c.uid('FETCH',location[3],'(UID FLAGS)')
  token=location[3].encode() if isinstance(location[3],str) else location[3]
  flags=[]
  for part in parts or []:
   if isinstance(part,bytes):
    uid=re.search(rb'\bUID (\d+)\b',part);match=re.search(rb'\bFLAGS \(([^)]*)\)',part)
    if uid and uid[1]==token and match:flags.append(match[1].upper().split())
  if status!='OK' or len(flags)!=1:raise RuntimeError('Не удалось проверить флаги исходного письма')
  if b'\\DELETED' in flags[0]:raise RuntimeError('Письмо помечено удалённым другим клиентом; обновите почту')
  # Discard any response left by an earlier copy on this connection.
  c.response('COPYUID')
  if c.uid('COPY',location[3],self._q(destination))[0]!='OK':raise RuntimeError('Сервер не подтвердил копирование. Исходное письмо сохранено.')
  try:
   parts=c.response('COPYUID')[1] or []
   match=re.fullmatch(rb'(\d+) (\d+) (\d+)',b' '.join(p for p in parts if isinstance(p,bytes)))
   if not match or match[2]!=token:raise RuntimeError('сервер не сообщил UID подтверждённой копии')
   new=(self.account,destination,match[1].decode(),match[3].decode())
   self.verify(new,identity)
   self.verify(location,identity)
   if c.select(self._q(location[1]),readonly=False)[0]!='OK':raise RuntimeError('исходная папка недоступна')
   validity=(c.response('UIDVALIDITY')[1] or [b''])[0]
   if not validity or validity.decode()!=location[2]:raise RuntimeError('исходная папка изменилась')
   if c.uid('STORE',location[3],'+FLAGS.SILENT','(\\Deleted)')[0]!='OK':raise RuntimeError('сервер не подтвердил завершение переноса')
   try:
    if c.uid('EXPUNGE',location[3])[0]!='OK':raise RuntimeError('сервер не подтвердил завершение переноса')
   except Exception:
    # Restore visibility when the connection still allows it. Never use global EXPUNGE.
    try:c.uid('STORE',location[3],'-FLAGS.SILENT','(\\Deleted)')
    except Exception:pass
    raise
   return new
  except Exception as error:
   raise RuntimeError('Копия создана в '+destination+', но перенос не завершён: '+str(error)+'. Обновите почту и проверьте обе папки перед повтором.') from None
 def archive_sent(self,raw,folder):
  from core import message_identity
  from mailbox import message_fetch_literals
  if not folder or internal_folder(folder):raise ValueError('Укажите папку отправленной почты.')
  if self.client.select(self._q(folder),readonly=True)[0]!='OK':
   self.create_folder(folder)
   if self.client.select(self._q(folder),readonly=True)[0]!='OK':raise RuntimeError('Папка отправленных недоступна')
  message_id=_message_id(raw)
  if not message_id:raise RuntimeError('У исходящего письма отсутствует Message-ID')
  status,ids=self.client.uid('SEARCH',None,'UNDELETED','HEADER','Message-ID','"'+message_id.replace('\\','\\\\').replace('"','\\"')+'"')
  if status!='OK':raise RuntimeError('Не удалось проверить копию отправленного письма')
  for uid in (ids[0] or b'').split() if ids else ():
   status,parts=self.client.uid('FETCH',uid,'(UID BODY.PEEK[])')
   if status!='OK':raise RuntimeError('Не удалось прочитать найденную копию отправленного письма')
   candidate=message_fetch_literals(parts,[uid])[uid][0]
   if _message_id(candidate)!=message_id:continue
   if message_identity(candidate)==message_identity(raw):return folder
   raise RuntimeError('В отправленных уже есть письмо с таким Message-ID и другим содержимым')
  if self.client.append(self._q(folder),'(\\Seen)',None,raw)[0]!='OK':raise RuntimeError('Не удалось сохранить копию в отправленных')
  return folder


def _message_id(raw):
 return str(BytesHeaderParser(policy=policy.default).parsebytes(raw).get('Message-ID',''))


def _spool_path(journal,entry):
 message_id=entry.get('message_id')
 if not isinstance(message_id,str) or not message_id or journal.is_symlink():
  return None
 identifier=hashlib.sha256(message_id.encode()).hexdigest()
 if journal.name!=identifier+'.json' or entry.get('file')!=identifier+'.eml':
  return None
 path=journal.with_suffix('.eml')
 return path if not path.is_symlink() else None


def _drop_spool(path,size):
 try:
  path.unlink()
 except OSError:
  return 0
 return size


def release_sent_spools(outgoing,account,has_server_copy):
 """Free archived duplicates only after a caller verifies the recorded server copy."""
 released=0
 for journal in Path(outgoing).glob('*.json'):
  if journal.is_symlink():continue
  try:
   entry=json.loads(journal.read_text(encoding='utf-8'))
   if not isinstance(entry,dict) or entry.get('account')!=account:continue
   status=entry.get('status')
   if status!='sent' and not (status=='partial' and entry.get('copy_saved') is True):continue
   folder=entry.get('sent_folder')
   path=_spool_path(journal,entry)
   if not path or not isinstance(folder,str) or not folder:continue
   raw=path.read_bytes()
   if _message_id(raw)!=entry['message_id']:continue
  except (OSError,ValueError):
   continue
  if has_server_copy(raw,folder):
   released+=_drop_spool(path,len(raw))
 return released


def _smtp_login(smtp, user, password):
 """SMTP.login only handles ASCII. Corporate servers may also allow UTF-8 SASL PLAIN."""
 if user.isascii() and password.isascii():
  smtp.login(user,password)
  return
 smtp.ehlo_or_helo_if_needed()
 if 'PLAIN' not in smtp.esmtp_features.get('auth','').upper().split():
  raise smtplib.SMTPNotSupportedError('No UTF-8 AUTH PLAIN')
 token=base64.b64encode(('\0'+user+'\0'+password).encode('utf-8')).decode('ascii')
 code,reply=smtp.docmd('AUTH','PLAIN '+token)
 if code!=235:raise smtplib.SMTPAuthenticationError(code,reply)


def deliver(box,password,message,recipients,sent_folder,outgoing,progress=lambda t:None):
 # Use the same verified account profile as the IMAP connection, not a second
 # domain guess. A legacy box without a profile always represented Mail.ru.
 config=normalize(vars(box).get('config'))
 password=password_for(config,password)
 host,port=config['smtp_host'],config['smtp_port']
 outgoing=Path(outgoing);outgoing.mkdir(parents=True,exist_ok=True)
 identifier=hashlib.sha256(str(message['Message-ID']).encode()).hexdigest();file=outgoing/(identifier+'.eml');statusfile=outgoing/(identifier+'.json')
 if statusfile.exists():
  old=json.loads(statusfile.read_text(encoding='utf-8'))
  if old.get('status') in ('sending','uncertain','accepted','partial','sent'):raise DeliveryUncertain('Эта отправка уже начата. Проверьте отправленные; автоматический повтор заблокирован.')
 raw=message.as_bytes(policy=policy.SMTP);file.write_bytes(raw)
 state={'status':'prepared','message_id':str(message['Message-ID']),'to':message['To'],'subject':str(message['Subject']),'file':file.name,'sent_folder':sent_folder,'account':box.account};write_json(statusfile,state)
 stage='connect'
 try:
  progress(f'Подключаюсь к исходящей почте · {host}')
  context=ssl.create_default_context()
  starttls=config['smtp_security']=='starttls'
  connection=(smtplib.SMTP(host,port,timeout=30) if starttls
              else smtplib.SMTP_SSL(host,port,context=context,timeout=30))
  with connection as smtp:
   if starttls:
    stage='starttls'
    if smtp.starttls(context=context)[0]!=220:raise ssl.SSLError('STARTTLS')
   stage='login'
   _smtp_login(smtp,login_for(config,box.account),password)
   stage='submit'
   features=getattr(smtp,'esmtp_features',{})
   limit=features.get('size','') if isinstance(features,dict) else ''
   if str(limit).isdigit() and len(raw)>int(limit):raise DeliverySizeExceeded('Размер письма с вложениями превышает ограничение исходящего сервера. Уменьшите вложения; письмо сохранено локально.')
   state['status']='sending';write_json(statusfile,state)
   refused=smtp.sendmail(box.account,recipients,raw)
   state['status']='partial' if refused else 'accepted';state['refused']=list(refused);write_json(statusfile,state)
 except DeliverySizeExceeded:
  state['status']='failed';write_json(statusfile,state);raise
 except (smtplib.SMTPRecipientsRefused,smtplib.SMTPSenderRefused,smtplib.SMTPDataError):
  state['status']='failed';write_json(statusfile,state);raise RuntimeError('Сервер отклонил отправку. Копия сохранена локально. Проверьте адреса и размер письма.') from None
 except Exception as error:
  if state['status']=='sending':
   state['status']='uncertain';write_json(statusfile,state)
   raise DeliveryUncertain('Соединение прервано после начала отправки. Проверьте отправленные письма. Автоматического повтора не будет.') from None
  if state['status'] not in ('accepted','partial'):
   state['status']='failed';write_json(statusfile,state)
   if stage=='login' and isinstance(error,smtplib.SMTPException):
    detail=auth_error(config,'SMTP',error)
   elif stage=='starttls' and isinstance(error,smtplib.SMTPException):
    detail=f'SMTP не подтвердил STARTTLS ({host}, порт {port}). Проверьте порт и тип шифрования.'
   else:
    detail=connection_error(config,'smtp',error)
   raise RuntimeError(detail+' Письмо сохранено локально.') from None
 # SMTP acceptance is final: an IMAP failure must never trigger retransmission.
 progress('Сервер принял письмо. Сохраняю копию в отправленных.')
 try:box.archive_sent(raw,sent_folder)
 except Exception:
  write_json(statusfile,state);raise DeliveryPartial('Сервер принял письмо, но копия в отправленных не подтверждена. Не отправляйте повторно. Используйте «Восстановить копии отправленных».',raw=raw) from None
 partial=state['status']=='partial'
 state['status']='partial' if partial else 'sent';state['copy_saved']=True;write_json(statusfile,state)
 if path:=_spool_path(statusfile,state):_drop_spool(path,len(raw))
 if partial:raise DeliveryPartial('Письмо принято только для части адресатов. Подробности сохранены в исходящих задачах. Автоматического повтора нет.',raw=raw,archived=True)
 return raw

def repair_sent(box,outgoing):
 count=0
 for path in Path(outgoing).glob('*.json'):
  if path.is_symlink():continue
  try:
   data=json.loads(path.read_text(encoding='utf-8'))
   if not isinstance(data,dict) or data.get('account')!=box.account:continue
   if data.get('status') not in ('accepted','partial') or data.get('copy_saved') is True:continue
   folder=data.get('sent_folder')
   file=_spool_path(path,data)
   if not file or not isinstance(folder,str) or not folder:continue
   raw=file.read_bytes()
   if _message_id(raw)!=data['message_id']:continue
  except (OSError,ValueError):
   continue
  box.archive_sent(raw,folder);data['copy_saved']=True
  if data['status']=='accepted':data['status']='sent'
  write_json(path,data);_drop_spool(file,len(raw));count+=1
 return count

def ensure_client_tables(store):
 store.db.execute('CREATE TABLE IF NOT EXISTS mail_flags(account TEXT,folder TEXT,validity TEXT,uid TEXT,seen INTEGER,flagged INTEGER,PRIMARY KEY(account,folder,validity,uid))');store.db.execute('CREATE TABLE IF NOT EXISTS server_letters(id TEXT PRIMARY KEY)');store.db.execute('INSERT OR IGNORE INTO server_letters SELECT DISTINCT id FROM locations');store.db.commit()

def read_flags(box,folder,store):
 ensure_client_tables(store)
 if box.client.select(box._q(folder),readonly=True)[0]!='OK':raise RuntimeError('Не удалось открыть папку для чтения отметок')
 validity=(box.client.response('UIDVALIDITY')[1] or [b''])[0]
 if not validity:raise RuntimeError('Не получен UIDVALIDITY отметок')
 validity=validity.decode();uids=[r[0].encode() for r in store.db.execute('SELECT uid FROM locations WHERE account=? AND folder=? AND validity=?',(box.account,folder,validity))]
 for offset in range(0,len(uids),100):
  batch=uids[offset:offset+100];status,parts=box.client.uid('FETCH',b','.join(batch),'(UID FLAGS)')
  if status!='OK':raise RuntimeError('Не удалось получить отметки писем')
  for p in parts or []:
   if not isinstance(p,bytes):continue
   uid=re.search(rb'\bUID (\d+)\b',p);flags=__import__('imaplib').ParseFlags(p)
   if not uid or uid[1] not in batch:continue
   store.db.execute('INSERT OR REPLACE INTO mail_flags VALUES (?,?,?,?,?,?)',(box.account,folder,validity,uid[1].decode(),b'\\Seen' in flags,b'\\Flagged' in flags))
 store.db.commit()

def set_flag(box,identity,location,flag,enabled,store):
 if flag not in ('\\Seen','\\Flagged'):raise ValueError('Недопустимая отметка')
 box.verify(location,identity)
 if box.client.select(box._q(location[1]),readonly=False)[0]!='OK':raise RuntimeError('Папка недоступна')
 current=(box.client.response('UIDVALIDITY')[1] or [b''])[0]
 if not current or current.decode()!=location[2]:raise RuntimeError('Папка изменилась; обновите почту')
 if box.client.uid('STORE',location[3],'+FLAGS.SILENT' if enabled else '-FLAGS.SILENT','('+flag+')')[0]!='OK':raise RuntimeError('Сервер не подтвердил изменение отметки')
 ensure_client_tables(store)
 old=store.db.execute('SELECT seen,flagged FROM mail_flags WHERE account=? AND folder=? AND validity=? AND uid=?',location).fetchone() or (False,False)
 seen,flagged=old
 if flag=='\\Seen':seen=enabled
 else:flagged=enabled
 store.db.execute('INSERT OR REPLACE INTO mail_flags VALUES (?,?,?,?,?,?)',(*location,seen,flagged));store.db.commit()
