"""Local drafts only. Atomic writes; no automatic sending."""
import json,os,uuid
from pathlib import Path

class Drafts:
 def __init__(self,folder):self.folder=Path(folder)
 def path(self,identifier):
  if len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier):raise ValueError('Неверный идентификатор черновика')
  return self.folder/(identifier+'.json')
 def save(self,value,identifier=None):
  identifier=identifier or uuid.uuid4().hex;path=self.path(identifier);self.folder.mkdir(parents=True,exist_ok=True)
  from datetime import datetime,timezone
  value={**value,'updated_at':datetime.now(timezone.utc).isoformat()}
  temporary=path.with_suffix('.tmp')
  with temporary.open('w',encoding='utf-8') as stream:
   json.dump(value,stream,ensure_ascii=False);stream.flush();os.fsync(stream.fileno())
  os.replace(temporary,path);return identifier
 def load(self,identifier):return json.loads(self.path(identifier).read_text(encoding='utf-8'))
 def remove(self,identifier):self.path(identifier).unlink(missing_ok=True)
 def list(self):
  rows=[]
  for path in self.folder.glob('*.json'):
   try:rows.append((path.stem,self.load(path.stem)))
   except (ValueError,OSError):continue
  return sorted(rows,key=lambda r:r[1].get('updated_at',''),reverse=True)
