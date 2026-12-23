"""Forward the original body and MIME attachments, rather than wrapping the mail."""
import re,mimetypes
from pathlib import Path
from html import escape
from email import policy
from email.parser import BytesParser

def prepare_forward(raw,folder):
    m=BytesParser(policy=policy.default).parsebytes(raw)
    subject=str(m.get('Subject',''))
    if not re.match(r'(?i)^\s*(?:fwd|fw)\s*:',subject):subject='Fwd: '+subject
    headers=[(label,str(m.get(key,''))) for key,label in [('From','От'),('Date','Дата'),('To','Кому'),('Cc','Копия'),('Subject','Тема')] if m.get(key)]
    heading='---------- Пересылаемое сообщение ----------\n'+'\n'.join(label+': '+value for label,value in headers)
    plain=m.get_body(preferencelist=('plain',));html=m.get_body(preferencelist=('html',))
    def content(part):
        if not part:return ''
        try:return part.get_content()
        except (LookupError,UnicodeError):return (part.get_payload(decode=True) or b'').decode('utf-8','replace')
    original_html=content(html)
    original_text=content(plain)
    if not original_text and original_html:
        from core import HtmlText
        parser=HtmlText();parser.feed(original_html);original_text=''.join(parser.result)
    body='\n\n'+heading+'\n\n'+original_text
    body_html=''
    if original_html:
        prefix='<p><br></p><div>'+escape(heading).replace('\n','<br>')+'</div><hr>'
        match=re.search(r'<body\b[^>]*>',original_html,re.I)
        if match:body_html=original_html[:match.end()]+prefix+original_html[match.end():]
        else:body_html=prefix+original_html
    folder=Path(folder);files=[];metadata={};used=set()
    def visit(part):
        filename=part.get_filename();cid=str(part.get('Content-ID',''))
        attached=part.get_content_disposition()=='attachment' or filename or (cid and part.get_content_type() not in ('text/plain','text/html'))
        if attached:
            data=part.get_payload(decode=True)
            if part.get_content_type()=='message/rfc822' and isinstance(part.get_payload(),list):
                data=b'\r\n'.join(p.as_bytes(policy=policy.SMTP) for p in part.get_payload())
            if data is None:raise ValueError('Не удалось прочитать вложение: '+str(filename or part.get_content_type()))
            name=re.split(r'[\\/]',filename or ('attachment'+(mimetypes.guess_extension(part.get_content_type()) or '.bin')))[-1]
            name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).strip(' .')[:180] or 'attachment.bin'
            if re.match(r'(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)',name):name='_'+name
            unique=name;number=2
            while unique.casefold() in used:
                unique=Path(name).stem+' ('+str(number)+')'+Path(name).suffix;number+=1
            used.add(unique.casefold());folder.mkdir(parents=True,exist_ok=True);path=folder/unique;path.write_bytes(data)
            files.append(str(path));metadata[str(path)]=dict(content_type=part.get_content_type(),cid=cid,inline=part.get_content_disposition()=='inline' or bool(cid))
            return # An attached message's children belong to that attachment.
        if part.is_multipart():
            for child in part.iter_parts():visit(child)
    for part in m.iter_parts() if m.is_multipart() else ():
        visit(part)
    return dict(subject=subject,body=body,body_html=body_html,files=files,attachment_meta=metadata)
