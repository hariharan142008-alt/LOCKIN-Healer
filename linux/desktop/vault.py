"""H² local journal vault. Password and recovery key are never written to disk."""
import base64
import fcntl
import json
import os
import pathlib
import secrets
import tempfile
from contextlib import contextmanager
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

DEFAULT_PATH=pathlib.Path.home()/'Documents'/'H2 Vault'/'H2-vault.json'
AAD_MASTER=b'H2 vault master key v1'

def enc(b):return base64.urlsafe_b64encode(b).decode('ascii')
def dec(s):return base64.urlsafe_b64decode(s.encode('ascii'))
def passkey(password,salt):
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode('utf-8'))
def rec_key(recovery,salt):
    cleaned=recovery.replace('-','').strip().upper()
    try: raw=base64.b32decode(cleaned+'='*((8-len(cleaned)%8)%8),casefold=True)
    except Exception as exc:raise ValueError('Invalid recovery key.') from exc
    if len(raw)!=32:raise ValueError('Invalid recovery key.')
    return HKDF(algorithm=hashes.SHA256(),length=32,salt=salt,info=b'H2 vault recovery v1').derive(raw)
def seal(key,plaintext,aad):
    nonce=secrets.token_bytes(12); return {'nonce':enc(nonce),'ciphertext':enc(AESGCM(key).encrypt(nonce,plaintext,aad))}
def unseal(key,item,aad):return AESGCM(key).decrypt(dec(item['nonce']),dec(item['ciphertext']),aad)
def new_material(password):
    if len(password)<8:raise ValueError('Use at least 8 characters for the vault password.')
    master=secrets.token_bytes(32);salt=secrets.token_bytes(16); recovery_salt=secrets.token_bytes(16)
    raw=secrets.token_bytes(32); recovery=base64.b32encode(raw).decode('ascii').rstrip('=')
    shown='-'.join(recovery[i:i+4] for i in range(0,len(recovery),4))
    doc={'version':1,'passwordSalt':enc(salt),'recoverySalt':enc(recovery_salt),
         'passwordWrap':seal(passkey(password,salt),master,AAD_MASTER),
         'recoveryWrap':seal(rec_key(shown,recovery_salt),master,AAD_MASTER),
         'keyCheck':seal(master,b'H2 vault verified',b'H2 vault check v1'),'entries':{}}
    return doc,master,shown

class Vault:
    def __init__(self,path=DEFAULT_PATH): self.path=pathlib.Path(path);self.key=None
    def exists(self):return self.path.is_file()
    @contextmanager
    def locked_file(self):
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        lock=self.path.parent/'.h2-vault.lock';fd=os.open(lock,os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def read(self):
        with self.path.open(encoding='utf-8') as f: doc=json.load(f)
        if doc.get('version')!=1 or not isinstance(doc.get('entries'),dict):raise ValueError('Unsupported or damaged vault.')
        return doc
    def atomic_write(self,doc,create=False):
        data=json.dumps(doc,ensure_ascii=True,separators=(',',':')).encode()
        fd,tmp=tempfile.mkstemp(prefix='.h2-vault-',dir=str(self.path.parent))
        try:
            os.fchmod(fd,0o600)
            with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            if create:os.link(tmp,self.path);os.unlink(tmp)
            else:os.replace(tmp,self.path)
            dirfd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(dirfd)
            finally:os.close(dirfd)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    def create(self,doc,key,entries):
        with self.locked_file():
            if self.path.exists():raise FileExistsError('A vault already exists.')
            for day,text in entries.items():doc['entries'][day]=seal(key,text.encode('utf-8'),('H2 journal '+day).encode())
            self.atomic_write(doc,create=True)
            check=self.read()
            for day,text in entries.items():
                if unseal(key,check['entries'][day],('H2 journal '+day).encode()).decode()!=text:raise ValueError('Could not verify migrated journal.')
            self.key=key
    def unlock(self,secret,recovery=False):
        try:
            with self.locked_file():
                doc=self.read();key=rec_key(secret,dec(doc['recoverySalt'])) if recovery else passkey(secret,dec(doc['passwordSalt']))
                master=unseal(key,doc['recoveryWrap' if recovery else 'passwordWrap'],AAD_MASTER)
                if len(master)!=32:raise ValueError('Invalid vault key')
                self.key=master
        except (InvalidTag,KeyError,ValueError,TypeError) as e:
            self.key=None;raise ValueError('Could not unlock the vault. Check your password or recovery key.') from e
    def days(self):
        if self.key is None:raise PermissionError('Vault is locked.')
        with self.locked_file():
            doc=self.read();self.verify_key(doc);return sorted(doc['entries'].keys(),reverse=True)
    def verify_key(self,doc):
        try:
            if unseal(self.key,doc['keyCheck'],b'H2 vault check v1') != b'H2 vault verified':raise ValueError()
        except (InvalidTag,KeyError,ValueError,TypeError) as e:raise ValueError('Vault identity could not be verified.') from e
    def get(self,day):
        if self.key is None:raise PermissionError('Vault is locked.')
        with self.locked_file():
            doc=self.read();self.verify_key(doc);item=doc['entries'].get(day)
            if item is None:return ''
            try:return unseal(self.key,item,('H2 journal '+day).encode()).decode('utf-8')
            except (InvalidTag,KeyError,ValueError) as e:raise ValueError('Journal entry could not be authenticated.') from e
    def put(self,day,text):
        if self.key is None:raise PermissionError('Vault is locked.')
        with self.locked_file():
            doc=self.read();self.verify_key(doc);doc['entries'][day]=seal(self.key,text.encode('utf-8'),('H2 journal '+day).encode());self.atomic_write(doc)
    def change_password(self,password):
        if self.key is None:raise PermissionError('Vault is locked.')
        if len(password)<8:raise ValueError('Use at least 8 characters for the vault password.')
        with self.locked_file():
            doc=self.read();self.verify_key(doc)
            salt=secrets.token_bytes(16);derived=passkey(password,salt)
            wrapped=seal(derived,self.key,AAD_MASTER)
            if unseal(derived,wrapped,AAD_MASTER)!=self.key:raise ValueError('Password change could not be verified.')
            doc['passwordSalt']=enc(salt);doc['passwordWrap']=wrapped
            self.atomic_write(doc)
    def lock(self):self.key=None
