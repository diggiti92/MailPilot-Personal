"""IMAP over verified TLS. No SMTP, deletions or read flags. Moves require UID MOVE."""
import base64
import imaplib
import re
import ssl
from core import message_identity
from datetime import date,datetime
from email.utils import parsedate_to_datetime
from core import MSK
from mail_providers import auth_error, connection_error, login_for, normalize, password_for
from imaplib import IMAP4 as _IMAP

class FolderUnavailable(RuntimeError):pass

def encode_folder(value):
    result=[];run=[]
    def flush():
        if run:
            result.append('&'+base64.b64encode(''.join(run).encode('utf-16-be')).decode().rstrip('=').replace('/',',')+'-');run.clear()
    for c in value:
        if 32<=ord(c)<=126:
            flush();result.append('&-' if c=='&' else c)
        else:run.append(c)
    flush()
    return ''.join(result)

def quote(value):
    if '\r' in value or '\n' in value:raise ValueError('Некорректное имя папки')
    return '"'+encode_folder(value).replace('\\','\\\\').replace('"','\\"')+'"'

def server_received(parts):
    # imaplib may put metadata both before and after a message-body literal.
    # Inspect protocol metadata only: the message body is never a receipt date source.
    metadata=[]
    for part in parts or []:
        value=part[0] if isinstance(part,tuple) else part
        if isinstance(value,bytes):metadata.append(value)
    for stamp in re.finditer(rb'INTERNALDATE "([^"]+)"',b' '.join(metadata),re.IGNORECASE):
        try:
            received=parsedate_to_datetime(stamp.group(1).decode().replace('-',' ',2).strip())
            if received.tzinfo is not None:return received.astimezone(MSK).isoformat()
        except (ValueError,TypeError,UnicodeError,OverflowError):pass
    return None

from mail_client import MailActions

def message_fetch_literals(parts,requested):
    """Validate wire length and bind metadata to only its own FETCH response."""
    found={};parts=parts or []
    for index,part in enumerate(parts):
        if not isinstance(part,tuple):continue
        if len(part)!=2:raise RuntimeError('Неверная форма ответа FETCH')
        metadata,raw=part
        if not isinstance(metadata,bytes) or not isinstance(raw,bytes):raise RuntimeError('Неполное содержимое письма')
        literal=re.search(rb'\{(\d+)\+?\}$',metadata)
        if not literal or int(literal[1])!=len(raw):raise RuntimeError('Длина письма не совпадает с длиной передачи')
        chunks=[metadata];balance=metadata.count(b'(')-metadata.count(b')')
        for tail in parts[index+1:]:
            if balance<=0 or isinstance(tail,tuple):break
            if isinstance(tail,bytes):
                chunks.append(tail);balance+=tail.count(b'(')-tail.count(b')')
        if balance!=0:raise RuntimeError('Ответ FETCH получен не полностью')
        metadata=b' '.join(chunks)
        uids=re.findall(rb'\bUID (\d+)\b',metadata)
        if len(uids)!=1:raise RuntimeError('Неоднозначный UID письма')
        uid=uids[0]
        if uid not in requested:raise RuntimeError('Сервер вернул посторонний UID '+uid.decode())
        if uid in found:raise RuntimeError('Сервер повторил UID '+uid.decode())
        found[uid]=(raw,server_received([metadata]))
    missing=[uid for uid in requested if uid not in found]
    if missing:raise RuntimeError('Не получены UID: '+','.join(u.decode() for u in missing[:8]))
    return found

def _login(client, user, password):
    # imaplib quotes only the password. A Windows domain login contains at
    # least one backslash and must be escaped as an IMAP quoted string.
    caps = getattr(client, 'capabilities', ())
    if 'LOGINDISABLED' in caps or not (user.isascii() and password.isascii()):
        if 'AUTH=PLAIN' not in caps:
            raise _IMAP.error('Unsupported login method')
        # Called only after TLS. SASL PLAIN supports UTF-8 corporate logins.
        return client.authenticate('PLAIN', lambda _: ('\0' + user + '\0' + password).encode('utf-8'))
    if re.search(r'[\s(){}%*"\\\]]', user):
        user = '"' + user.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return client.login(user, password)


class Mailbox(MailActions):
    def __init__(self,account,password,config=None):
        self.account=account
        self.received={}
        self.fetch_issues=[]
        self.progress=lambda text:None
        self.config = config = normalize(config)
        user = login_for(config, account)
        if not user or any(ord(c) < 32 or ord(c) == 127 for c in user):
            raise ValueError('Проверьте логин почтового сервера.')
        password = password_for(config, password)
        host, port = config['imap_host'], config['imap_port']
        self.client = None
        try:
            context = ssl.create_default_context()
            if config['imap_security'] == 'starttls':
                self.client = imaplib.IMAP4(host, port, timeout=30)
                if self.client.starttls(ssl_context=context)[0] != 'OK':
                    raise ssl.SSLError('STARTTLS')
            else:
                self.client = imaplib.IMAP4_SSL(host, port, ssl_context=context, timeout=30)
        except (OSError, _IMAP.error) as error:
            self.close()
            if isinstance(error, _IMAP.error) and config['imap_security'] == 'starttls':
                raise RuntimeError(f'IMAP не подтвердил STARTTLS ({host}, порт {port}). Проверьте порт и тип шифрования.') from None
            raise RuntimeError(connection_error(config, 'imap', error)) from None
        try:
            if _login(self.client, user, password)[0] != 'OK':
                raise _IMAP.error('Login denied')
        except (OSError, _IMAP.abort) as error:
            self.close()
            raise RuntimeError(connection_error(config, 'imap', error)) from None
        except Exception as error:
            self.close()
            raise RuntimeError(auth_error(config, 'IMAP', error)) from None
    def close(self):
        try:self.client.logout()
        except Exception:pass
    def fetch(self,folder,since,store,limit=500,batch_size=1):
        if self.client.select(quote(folder),readonly=True)[0]!='OK':raise FolderUnavailable('Не удалось открыть папку '+folder)
        validity=(self.client.response('UIDVALIDITY')[1] or [b''])[0]
        if not validity:raise RuntimeError('Сервер не сообщил UIDVALIDITY')
        validity=validity.decode()
        d=date.fromisoformat(since);months=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
        criterion=f'{d.day:02d}-{months[d.month-1]}-{d.year}'
        status,data=self.client.uid('SEARCH',None,'SINCE',criterion)
        if status!='OK':raise RuntimeError('Не удалось найти письма')
        all_uids=data[0].split() if data and data[0] else []
        pending=sorted([u for u in all_uids if not store.exists_location((self.account,folder,validity,u.decode()))],key=int,reverse=True)
        progress=getattr(self,'progress',lambda text:None)
        progress(f'{folder}: не загружено {len(pending)}; читаю последние UID, до {limit} писем за операцию')
        if batch_size>1:
            yield from self.fetch_batches(folder,validity,pending[:limit],len(pending),batch_size)
            return
        for uid in pending[:limit]:
            progress(f'{folder}: загружаю UID {uid.decode()}')
            status,data=self.client.uid('FETCH',uid,'(BODY.PEEK[] INTERNALDATE)')
            if status!='OK':raise RuntimeError('Не удалось получить письмо')
            raw=next((p[1] for p in data if isinstance(p,tuple) and isinstance(p[1],bytes)),None)
            if raw is None:raise RuntimeError('Письмо получено не полностью')
            location=(self.account,folder,validity,uid.decode())
            received=server_received(data)
            if received is None:
                progress(f'{folder}, UID {uid.decode()}: повторно запрашиваю дату получения')
                receipt_status,receipt_data=self.client.uid('FETCH',uid,'(UID INTERNALDATE)')
                if receipt_status=='OK':received=server_received(receipt_data)
            if received is None:
                issue=f'{folder}, UID {uid.decode()}: дата получения не прочитана; письмо оставлено для повторной загрузки'
                if not hasattr(self,'fetch_issues'):self.fetch_issues=[]
                self.fetch_issues.append(issue);progress(issue)
                continue
            self.received[location]=received
            yield raw,location,len(pending)
    def fetch_batches(self,folder,validity,uids,total,batch_size):
        """Bound body batches by size; keep failed receipts pending for retry."""
        batch_size=max(1,min(50,batch_size));progress=getattr(self,'progress',lambda t:None)
        for offset in range(0,len(uids),batch_size):
            candidates=uids[offset:offset+batch_size];sizes={}
            status,parts=self.client.uid('FETCH',b','.join(candidates),'(UID RFC822.SIZE)')
            if status!='OK':raise RuntimeError('Не прочитаны размеры писем')
            for part in parts or []:
                if not isinstance(part,bytes):continue
                u=re.search(rb'\bUID (\d+)\b',part);size=re.search(rb'RFC822.SIZE (\d+)',part)
                if u and size and u[1] in candidates:sizes[u[1]]=int(size[1])
            if any(u not in sizes for u in candidates):raise RuntimeError('Получены не все размеры писем')
            batches=[];batch=[];length=0
            for uid in candidates:
                if batch and length+sizes[uid]>8*1024*1024:batches.append(batch);batch=[];length=0
                batch.append(uid);length+=sizes[uid]
            if batch:batches.append(batch)
            for batch in batches:
                progress(f'{folder}: пакет {len(batch)} писем ({offset+1}–{offset+len(candidates)} из {total})')
                status,parts=self.client.uid('FETCH',b','.join(batch),'(UID BODY.PEEK[] INTERNALDATE)')
                if status!='OK':raise RuntimeError('Не удалось получить пакет писем')
                try:
                    found=message_fetch_literals(parts,batch)
                    if any(len(found[u][0])!=sizes[u] for u in batch):raise RuntimeError('RFC822.SIZE отличается от переданной длины')
                except RuntimeError as error:
                    progress(f'{folder}: пакет не подтверждён: {error}; повторяю письма по одному')
                    found={}
                    for uid in batch:
                        progress(f'{folder}: повторно читаю UID {uid.decode()}')
                        status,parts=self.client.uid('FETCH',uid,'(UID BODY.PEEK[] INTERNALDATE)')
                        if status!='OK':raise RuntimeError(f'{folder}, UID {uid.decode()}: не удалось повторно получить письмо')
                        try:found.update(message_fetch_literals(parts,[uid]))
                        except RuntimeError as error:raise RuntimeError(f'{folder}, UID {uid.decode()}: {error}; письмо оставлено для повторной загрузки') from None
                        if len(found[uid][0])!=sizes[uid]:
                            progress(f'{folder}, UID {uid.decode()}: размер сервера {sizes[uid]}, получено {len(found[uid][0])}; UID и длина передачи подтверждены')
                for uid in batch:
                    raw,received=found[uid];location=(self.account,folder,validity,uid.decode())
                    if received is None:
                        receipt_status,receipt_data=self.client.uid('FETCH',uid,'(UID INTERNALDATE)')
                        if receipt_status=='OK':received=server_received(receipt_data)
                    if received is None:
                        issue=f'{folder}, UID {uid.decode()}: дата получения не прочитана; повторите загрузку';self.fetch_issues.append(issue);progress(issue);continue
                    self.received[location]=received;yield raw,location,total
    def verify(self,location,identity):
        account,folder,validity,uid=location
        if account.strip().lower()!=self.account.strip().lower():raise RuntimeError('Другой почтовый ящик')
        if self.client.select(quote(folder),readonly=True)[0]!='OK':raise RuntimeError('Папка недоступна')
        actual=(self.client.response('UIDVALIDITY')[1] or [b''])[0]
        if not actual or actual.decode()!=validity:raise RuntimeError('Папка изменилась: обновите почту')
        status,data=self.client.uid('FETCH',uid,'(UID BODY.PEEK[])')
        if status!='OK':raise RuntimeError('Не удалось проверить письмо; обновите почту')
        token=uid.encode() if isinstance(uid,str) else uid
        raw=message_fetch_literals(data,[token])[token][0]
        if message_identity(raw)!=identity:raise RuntimeError('Письмо уже перемещено или изменено. Обновите почту.')
        return raw
    def undo_move(self,identity,location,destination):
        self.verify(location,identity)
        if b'MOVE' not in self.client.capabilities:raise RuntimeError('Сервер не поддерживает MOVE')
        if self.client.select(quote(location[1]),readonly=False)[0]!='OK':raise RuntimeError('Папка недоступна')
        actual=(self.client.response('UIDVALIDITY')[1] or [b''])[0]
        if not actual or actual.decode()!=location[2]:raise RuntimeError('Папка изменилась перед возвратом; обновите почту')
        if self.client.uid('MOVE',location[3],quote(destination))[0]!='OK':raise RuntimeError('Возврат письма не выполнен')
