"""Windows per-user DPAPI; no plaintext fallback."""
import ctypes, hashlib, os
from ctypes import wintypes
from pathlib import Path

class Blob(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_byte))]

def protect(data, decrypt=False):
    if os.name!='nt':raise RuntimeError('Защищённое сохранение пароля доступно на Windows')
    buffer=ctypes.create_string_buffer(data);src=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_byte)));out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    func=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    func.restype=wintypes.BOOL
    func.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    if not func(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):
        raise RuntimeError('Windows не смогла защитить или прочитать сохранённые данные')
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.LocalFree.argtypes=[ctypes.c_void_p]
    try:return ctypes.string_at(out.data,out.size)
    finally:kernel.LocalFree(out.data)

class Credentials:
    def __init__(self,root):self.root=Path(root)/'credentials';self.root.mkdir(parents=True,exist_ok=True)
    def path(self,account,kind='password'):
        return self.root/(hashlib.sha256((account.strip().lower()+'|'+kind).encode()).hexdigest()+'.dpapi')
    def save(self,account,value,kind='password'):
        path=self.path(account,kind);encrypted=protect(value.encode());tmp=path.with_suffix('.tmp');tmp.write_bytes(encrypted);tmp.replace(path)
    def load(self,account,kind='password'):
        path=self.path(account,kind)
        return protect(path.read_bytes(),True).decode() if path.exists() else ''
    def forget(self,account,kind='password'):self.path(account,kind).unlink(missing_ok=True)
