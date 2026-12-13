#!/usr/bin/python3
"""Local Chrome bridge: aggregate usage and policy, never page URLs."""
import json
import os
import pathlib
import select
import struct
import sys
import time
from analytics import Ledger, BASE

BASE.mkdir(mode=0o700,parents=True,exist_ok=True)
ledger=Ledger()
last_policy=None

def send(message):
    raw=json.dumps(message,separators=(',',':')).encode()
    sys.stdout.buffer.write(struct.pack('=I',len(raw))+raw); sys.stdout.buffer.flush()

def write_state(message):
    state={key:message.get(key) for key in ('day','used','socialUsed','netflixUsed','active','started','updated','limit','netflixLimit')}
    temp=BASE / ('state.'+str(os.getpid())+'.tmp')
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f: json.dump(state,f)
    os.replace(temp,BASE/'state.json')

def read_exact(n):
    chunks=[]
    while n:
        data=os.read(sys.stdin.fileno(),n)
        if not data:return None
        chunks.append(data); n-=len(data)
    return b''.join(chunks)

try:
    while True:
        policy=ledger.policy()
        if policy != last_policy:
            ledger.write_helper_policy(); send({'type':'policy','policy':policy}); last_policy=policy
        ready,_,_=select.select([sys.stdin.fileno()],[],[],1)
        if not ready: continue
        header=read_exact(4)
        if header is None: break
        length=struct.unpack('=I',header)[0]
        if length>16384: break
        raw=read_exact(length)
        if raw is None: break
        msg=json.loads(raw)
        if not isinstance(msg,dict): continue
        kind=msg.get('type','state')
        try:
            if kind=='state': write_state(msg)
            elif kind=='urge': ledger.log_urge(msg.get('category','entertainment'))
            elif kind=='study_start': ledger.start_study(25)
            elif kind in ('breathe60', 'open_support'): ledger.request_action(kind)
            elif kind=='policy': pass
            else: continue
            if msg.get('requestId') is not None: send({'type':'ack','requestId':msg['requestId'],'ok':True})
        except (ValueError, OSError) as e:
            if msg.get('requestId') is not None: send({'type':'ack','requestId':msg['requestId'],'ok':False,'error':str(e)})
except (EOFError, BrokenPipeError, OSError, ValueError, json.JSONDecodeError):
    pass
finally:
    ledger.close()
