import json, os, pathlib, select, sqlite3, struct, subprocess, tempfile, unittest

class NativeBridgeTests(unittest.TestCase):
 def test_policy_and_no_url_saved(self):
  with tempfile.TemporaryDirectory() as tmp:
   env=dict(os.environ, XDG_DATA_HOME=tmp)
   p=subprocess.Popen(['python3','desktop/native_host.py'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
   try:
    def receive():
     ready,_,_=select.select([p.stdout],[],[],5); self.assertTrue(ready,'host response timed out')
     head=os.read(p.stdout.fileno(),4); self.assertEqual(len(head),4)
     size=struct.unpack('=I',head)[0]; data=b''
     while len(data)<size: data+=os.read(p.stdout.fileno(),size-len(data))
     return json.loads(data)
    def send(obj):
     data=json.dumps(obj).encode(); p.stdin.write(struct.pack('=I',len(data))+data);p.stdin.flush()
    self.assertEqual(receive()['type'],'policy')
    send({'type':'state','day':'2026-12-10','active':'Netflix','url':'https://private.test/item','requestId':1})
    reply=receive(); self.assertTrue(reply['ok'])
    state=json.loads((pathlib.Path(tmp)/'lockin-focus/state.json').read_text()); self.assertNotIn('url',state)
    send({'type':'study_start','requestId':2}); reply=receive(); self.assertTrue(reply['ok']); policy=receive()['policy']; self.assertGreater(policy['studyEnd'],0)
    helper=json.loads((pathlib.Path(tmp)/'lockin-focus/helper-policy.json').read_text()); self.assertEqual(helper['studyEnd'],policy['studyEnd'])
    send({'type':'open_support','requestId':3,'text':'Do not persist this input'})
    self.assertTrue(receive()['ok'])
    with sqlite3.connect(pathlib.Path(tmp)/'lockin-focus/activity.sqlite3') as db:
     self.assertEqual(db.execute('SELECT kind FROM requests').fetchall(), [('open_support',)])
   finally:
    p.stdin.close();p.wait(timeout=5);p.stdout.close();p.stderr.close()

if __name__=='__main__': unittest.main()
