"""Presentation helpers. No network requests or remote HTML execution."""
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit
from datetime import date,datetime,timedelta
from email import policy
from email.parser import BytesParser
from deadlines import status,workday
from mail_client import matches,normal_search
from core import MSK
from original_mail import sender_source, displayed_sender


def mail_timestamp(value, *, with_year=True):
    """Display a stored ISO mail timestamp in Moscow time without inventing time."""
    if not isinstance(value, str) or not value.strip():
        return ''
    value = value.strip()
    date_format = '%d.%m.%Y' if with_year else '%d.%m'
    try:
        return date.fromisoformat(value).strftime(date_format)
    except ValueError:
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone(MSK)
            return stamp.strftime(date_format + ' %H:%M')
        except (ValueError, OverflowError):
            return ''

URL=re.compile(r'https?://[^\s<>"\x00-\x1f]+',re.I)
def safe_url(value):
 try:
  p=urlsplit(value)
  return p.scheme.lower() in ('https','http') and bool(p.hostname) and not p.username and not p.password and not any(ord(c)<32 for c in value)
 except ValueError:return False

def linked_text(text):
 # Visual wrapping is handled by Qt; literal newlines remain boundaries to avoid joining unrelated URLs.
 out=[];start=0
 for match in URL.finditer(text):
  token=match.group().rstrip('.,;!?')
  while token.endswith(')') and token.count(')')>token.count('('):token=token[:-1]
  while token.endswith(']') and token.count(']')>token.count('['):token=token[:-1]
  out.append(escape(text[start:match.start()]))
  out.append('<a href="'+escape(token,quote=True)+'">'+escape(token)+'</a>' if safe_url(token) else escape(token))
  start=match.start()+len(token)
 out.append(escape(text[start:]))
 return ''.join(out).replace('\n','<br>')

class LinkReader(HTMLParser):
 def __init__(self):super().__init__();self.links=[];self.href=None;self.label=[]
 def handle_starttag(self,tag,attrs):
  if tag=='a':self.href=dict(attrs).get('href');self.label=[]
 def handle_data(self,value):
  if self.href:self.label.append(value)
 def handle_endtag(self,tag):
  if tag=='a' and self.href:
   if safe_url(self.href):self.links.append((''.join(self.label).strip(),self.href))
   self.href=None

def message_html(raw,body):
 reader=LinkReader();m=BytesParser(policy=policy.default).parsebytes(raw)
 for part in m.walk():
  if part.get_content_type()=='text/html' and not part.get_filename():
   try:reader.feed(part.get_content())
   except (LookupError,UnicodeError,TypeError):pass
 result='<div style="font-family:Segoe UI;font-size:14px;line-height:1.5">'+linked_text(body)+'</div>'
 extra=[];seen=set()
 for label,href in reader.links:
  if href not in body and href not in seen:extra.append('<p><a href="'+escape(href,quote=True)+'">'+escape(label or href)+'</a> · '+escape(href)+'</p>');seen.add(href)
 if extra:result+='<h3>Ссылки из письма</h3>'+''.join(extra)
 return result

def deadline_view(record,today=None):
 today=today or date.today();due=record.get('due','');state=record.get('state','')
 text=status(due,state,today);color='#246b7a';urgent=False;overdue=False
 if state=='Завершено':color='#368269'
 elif due:
  d=date.fromisoformat(due);overdue=d<today
  if overdue or d==today:color='#b23a32';urgent=True
  else:
   try:urgent=sum(workday(today+timedelta(days=i)) for i in range(1,(d-today).days+1))<=2
   except ValueError:urgent=(d-today).days<=2
   if urgent:color='#a96010'
  if overdue:
   try:n=sum(workday(d+timedelta(days=i)) for i in range(1,(today-d).days+1));text=f'Просрочено на {n} раб. дн.'
   except ValueError:text='Просрочено'
 kind=record.get('due_kind','')
 detail=('Проверить до '+date.fromisoformat(due).strftime('%d.%m.%Y')+' · '+text+'\n'+kind) if due else text
 return dict(text=text,color=color,urgent=urgent,overdue=overdue,detail=detail)

def query_match(record,query):
 """Deterministic transparent query rules, never claim semantic AI matching."""
 query=query.strip();sender=''
 m=re.search(r'(?i)\s+от\s+(.+)$',query)
 if m:sender=m[1].strip();query=query[:m.start()]
 tokens=re.findall(r'[\w@.\-]+',query.casefold())
 stop={'все','письма','письмо','по','с','об','о','поводу','информацией','информация','общей','хочу','отсортировать','пожалуйста'}
 tokens=[t for t in tokens if t not in stop]
 reasons=[]
 for token in tokens:
  # Limited Russian endings, explained in preview. Sender must match sender only.
  stem=re.sub(r'(?:аниях|ания|аний|иях|ами|ого|ому|ах|ях|ов|ей|ия|ий|ие|ую|ой|а|у|е|ы|и)$','',token) if len(token)>5 and '@' not in token else token
  if not matches(record,stem):return False,''
  reasons.append(stem)
 if sender:
  hay=normal_search(' '.join([sender_source(record),displayed_sender(record),record.get('sender') or '']))
  for token in sender.split():
   stem=re.sub(r'(?i)(?:ича|ичу|ого|ому|а|у)$','',token) if len(token)>5 and '@' not in token else token
   if normal_search(stem) not in hay:return False,''
  reasons.append('отправитель: '+sender)
 return bool(tokens or sender),'Совпадения: '+', '.join(reasons)
