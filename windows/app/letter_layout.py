"""Recover rows in plain text, including old previews with lost HTML cell boundaries."""
from html import escape
import re

_WORD = r'[А-ЯЁ][а-яё]{1,39}(?:-[А-ЯЁ][а-яё]{1,39})?'
_NAME = rf'{_WORD}\s+{_WORD}\s+{_WORD}'
_POSITION = (r'(?:Рук\.|Руководитель|Нач\.|Начальник|Зам\.|Заместитель|Старший|Младший|'
             r'Ведущий|Главный|Инженер|Директор|Специалист|Прораб|Куратор|Менеджер|Геодезист|Мастер|Представитель)')
_PERSON = re.compile(rf'(?P<role>{_POSITION}(?:[ \t\u00a0-]+[а-яё.-]+){{0,9}})[ \t\u00a0:—–-]*(?P<name>{_NAME})')
_SIGN_NAME = re.compile(_NAME)
_SIGN_ROLE = re.compile(_POSITION+r'(?:\s|$)',re.I)


def people(text):
    """Only reconstruct a complete roster. Do not guess missing names or split ordinary sentences."""
    if not text or len(text)>8000:
        return []
    flat=' '.join(text.split())
    rows=[]
    pos=0
    while pos<len(flat):
        part=_PERSON.match(flat,pos)
        if not part:
            return []
        rows.append((part['role'],part['name']))
        pos=part.end()
        while pos<len(flat) and flat[pos] in ' ;,•':
            pos+=1
    return rows if len(rows)>1 else []


def formatted_rows(rows):
    return '\n'.join(f'{role} — {name}' for role,name in rows)


def roster_html(rows,theme):
    body=[]
    for role, name in rows:
        body.append(f'<tr><td valign="top" width="38%" style="color:{theme.muted}">{escape(role)}</td>'
                    f'<td valign="top"><b>{escape(name)}</b></td></tr>')
    return '<table cellspacing="0" cellpadding="6" width="100%">'+''.join(body)+'</table>'


def before_contact_block(text):
    """A signed footer can start directly with a name, without a greeting or dash."""
    parts=text.splitlines()
    for i,line in enumerate(parts):
        if not i or not _SIGN_NAME.fullmatch(line.strip(' \t*_\u00a0')):continue
        rest=[s.strip(' \t*_\u00a0') for s in parts[i+1:i+18] if s.strip(' \t*_\u00a0')]
        if (rest and _SIGN_ROLE.match(rest[0]) and
                any(re.search(r'@|(?:тел|моб|факс)\s*[.:]|\+7\s*\d',v,re.I) for v in rest[1:])):
            return '\n'.join(parts[:i]).strip()
    return text
