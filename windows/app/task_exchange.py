"""Task snapshots in a dedicated IMAP folder. No SMTP, legacy journal or message bodies."""
from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid
from hashlib import sha256
import json
import re
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from mailbox import message_fetch_literals, quote
from mail_client import TASK_FOLDER
from task_replica import valid

MAX_MAIL = 2 * 1024 * 1024
CODE = re.compile('[A-Z2-7]{20}')
ROLES = ('pc','android')


def new_code():
    return ''.join(secrets.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ234567') for _ in range(20))


def format_code(code):
    return '-'.join(code[i:i+5] for i in range(0,len(code),5))


def secret(account, code):
    account=account.strip().lower()
    code=re.sub(r'[\s-]','',code).upper()
    if not CODE.fullmatch(code) or not account or '\n' in account:
        raise ValueError('Проверьте ящик и код подключения задач.')
    return sha256(('MailPilot.Tasks.v2\n'+account+'\n'+code).encode()).digest()


def subject(key, role):
    if role not in ROLES:raise ValueError('Неизвестный тип устройства')
    return 'MPTasks2 '+sha256(key).hexdigest()[:24]+' '+role


def encode(key, title, records):
    payload=json.dumps({'v':2,'records':records},ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    nonce=secrets.token_bytes(12)
    return b64encode(nonce+AESGCM(key).encrypt(nonce,payload,title.encode('ascii'))).decode('ascii')


def decode(key, title, body):
    if len(body)>MAX_MAIL:raise ValueError('Слишком большой пакет')
    packet=b64decode(re.sub(r'[ \t\r\n]','',body),validate=True)
    data=json.loads(AESGCM(key).decrypt(packet[:12],packet[12:],title.encode('ascii')).decode('utf-8'))
    if type(data) is not dict or data.get('v')!=2 or type(data.get('records')) is not dict:
        raise ValueError('Неизвестная версия данных задач')
    return data['records']


def message(key, role, records):
    title=subject(key,role)
    m=EmailMessage(policy=policy.SMTP)
    m['From']='MailPilot <tasks@mailpilot.invalid>'
    m['Date']=formatdate(localtime=False)
    m['Message-ID']=make_msgid(domain='mailpilot.invalid')
    m['Subject']=title
    body=encode(key,title,records)
    m.set_content('\n'.join(body[i:i+76] for i in range(0,len(body),76)), charset='us-ascii',cte='7bit')
    raw=m.as_bytes()
    if len(raw)>MAX_MAIL:raise ValueError('Слишком большой пакет задач.')
    return raw


def unpack(key, role, raw):
    if len(raw)>MAX_MAIL:raise ValueError('Размер снимка превышает лимит')
    m=BytesParser(policy=policy.default).parsebytes(raw)
    title=subject(key,role)
    if m.get_all('Subject')!=[title] or m.get_content_type()!='text/plain' or m.is_multipart():
        raise ValueError('Не удалось проверить источник данных задач')
    return decode(key,title,m.get_payload(decode=True).decode('ascii'))


def combine(*maps):
    """Last edit of each field wins. Replayed snapshots cannot revive a deleted sticker."""
    merged={}
    for changes in maps:
        for name,value in changes.items():
            if not valid(name,value):
                continue
            if name not in merged or tuple(value[:2])>tuple(merged[name][:2]):
                merged[name]=value
    return merged


@dataclass
class Cache:
    # Stored in RAM only. After restart at most one snapshot per device is read.
    channel:str=''
    validity:int=0
    next_uid:int=0
    count:int=0
    latest:dict=field(default_factory=dict)
    states:dict=field(default_factory=dict)


def _number(client,name):
    values=client.response(name)[1] or []
    first=values[0] if values else b''
    return int(first) if first and first.isdigit() else 0


def _last(client,title):
    status,result=client.uid('SEARCH',None,'UNDELETED','SUBJECT','"'+title+'"')
    if status!='OK' or not result or not isinstance(result[0],bytes):
        raise RuntimeError('Не удалось проверить задачи.')
    uids=result[0].split()
    if any(not uid.isdigit() or not (0<int(uid)<=0xffffffff) for uid in uids):
        raise RuntimeError('Неверные номера записей задач.')
    return max(uids,key=int) if uids else b''


def exchange(client, account, code, local, previous=None):
    """Pure network step. Attach the returned cache only after a successful local merge."""
    key=secret(account,code)
    tag=subject(key,'pc')
    folder=quote(TASK_FOLDER)
    status,count=client.select(folder,readonly=True)
    if status!='OK':
        # No writes to any regular mail folder. Concurrent creation is fine.
        client.create(folder)
        status,count=client.select(folder,readonly=True)
        if status!='OK':raise RuntimeError('Не удалось открыть папку синхронизации задач.')
    validity=_number(client,'UIDVALIDITY')
    if not validity:raise RuntimeError('Не удалось проверить папку задач.')
    cursor=Cache(tag,validity,_number(client,'UIDNEXT'),int(count[0]))
    if not previous or previous.validity!=validity or previous.channel!=tag:
        previous=Cache()
    for role in ROLES:
        title=subject(key,role)
        if cursor.next_uid and (cursor.next_uid,cursor.count)==(previous.next_uid,previous.count):
            uid=previous.latest.get(role,b'')
        else:
            uid=_last(client,title)
        cursor.latest[role]=uid
        if not uid:
            cursor.states[role]={}
        elif previous.latest.get(role)==uid:
            cursor.states[role]=previous.states[role]
        else:
            status,parts=client.uid('FETCH',uid,'(UID BODY.PEEK[]<0.'+str(MAX_MAIL+1)+'>)')
            if status!='OK':raise RuntimeError('Не удалось прочитать изменения задач.')
            raw=message_fetch_literals(parts,{uid})[uid][0]
            cursor.states[role]=unpack(key,role,raw)
    remote=combine(*cursor.states.values())
    combined=combine(remote,local)
    # A phone-only change already has a durable copy. Avoid a second IMAP
    # message just to acknowledge it. Pairing always requires one PC record.
    if not cursor.latest['pc'] or remote!=combined:
        result=client.append(folder,r'(\Seen)',None,message(key,'pc',combined))
        if result[0]!='OK':raise RuntimeError('Не удалось записать изменения задач.')
        # Do not speculate on the next UID. A concurrent phone append may precede ours.
        cursor.next_uid=0
    return cursor,combined
