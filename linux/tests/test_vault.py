import json,pathlib,sqlite3,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'desktop'))
from analytics import Ledger
from vault import Vault,new_material

class VaultTests(unittest.TestCase):
 def test_create_unlock_recovery_and_tamper(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=pathlib.Path(tmp)/'vault'/'journal.json'; vault=Vault(path)
   doc,key,recovery=new_material('a-test-password')
   vault.create(doc,key,{'2026-12-10':'private words'}); self.assertNotIn('private words',path.read_text());self.assertNotIn('a-test-password',path.read_text());self.assertNotIn(recovery,path.read_text())
   vault.lock()
   with self.assertRaises(ValueError):vault.unlock('wrong-password')
   vault.unlock('a-test-password');self.assertEqual(vault.get('2026-12-10'),'private words')
   vault.put('2026-12-11','another note');self.assertEqual(vault.days(),['2026-12-11','2026-12-10']);vault.lock();vault.unlock(recovery,True);self.assertEqual(vault.get('2026-12-11'),'another note')
   raw=json.loads(path.read_text()); data=raw['entries']['2026-12-10']['ciphertext']; raw['entries']['2026-12-10']['ciphertext']=('A' if data[0]!='A' else 'B')+data[1:];path.write_text(json.dumps(raw))
   with self.assertRaises(ValueError):vault.get('2026-12-10')
 def test_password_change_preserves_recovery_and_entries(self):
  with tempfile.TemporaryDirectory() as tmp:
   vault=Vault(pathlib.Path(tmp)/'vault');doc,key,recovery=new_material('original-password');vault.create(doc,key,{'2026-12-10':'private'})
   vault.change_password('replacement-password');vault.lock()
   with self.assertRaises(ValueError):vault.unlock('original-password')
   vault.unlock('replacement-password');self.assertEqual(vault.get('2026-12-10'),'private')
   vault.lock();vault.unlock(recovery,True);self.assertEqual(vault.get('2026-12-10'),'private')
 def test_migration_retains_other_data(self):
  with tempfile.TemporaryDirectory() as tmp:
   ledger=Ledger(pathlib.Path(tmp)/'data');ledger.journal_save('2026-12-10','private entry');ledger.set('voice',True);ledger.category('app','reader','Study')
   vault=Vault(pathlib.Path(tmp)/'vault'/'file');doc,key,_=new_material('a-test-password');self.assertEqual(ledger.migrate_journal_to_vault(vault,doc,key),1)
   self.assertEqual(vault.get('2026-12-10'),'private entry');self.assertEqual(ledger.journal_get('2026-12-10'),'');self.assertTrue(ledger.get('voice'));self.assertEqual(ledger.label_for('app','reader'),'Study');ledger.close()
 def test_resume_interrupted_migration_only_deletes_matching_entries(self):
  with tempfile.TemporaryDirectory() as tmp:
   ledger=Ledger(pathlib.Path(tmp)/'data');ledger.journal_save('2026-12-10','original')
   vault=Vault(pathlib.Path(tmp)/'vault'/'file');doc,key,_=new_material('test-password-12');vault.create(doc,key,{'2026-12-10':'original'})
   self.assertEqual(ledger.finish_interrupted_journal_migration(vault),1);self.assertEqual(ledger.journal_get('2026-12-10'),'')
   ledger.journal_save('2026-12-10','newer change')
   with self.assertRaises(ValueError):ledger.finish_interrupted_journal_migration(vault)
   self.assertEqual(ledger.journal_get('2026-12-10'),'newer change');ledger.close()
 def test_failed_migration_never_deletes_plaintext(self):
  with tempfile.TemporaryDirectory() as tmp:
   ledger=Ledger(pathlib.Path(tmp)/'data');ledger.journal_save('2026-12-10','keep me')
   path=pathlib.Path(tmp)/'vault';path.write_text('existing file');vault=Vault(path);doc,key,_=new_material('a-test-password')
   with self.assertRaises(FileExistsError):ledger.migrate_journal_to_vault(vault,doc,key)
   self.assertEqual(ledger.journal_get('2026-12-10'),'keep me');ledger.close()
 def test_creation_refuses_existing(self):
  with tempfile.TemporaryDirectory() as tmp:
   vault=Vault(pathlib.Path(tmp)/'file');doc,key,_=new_material('a-test-password');vault.create(doc,key,{'2026-12-10':'first'})
   second,key2,_=new_material('another-password')
   with self.assertRaises(FileExistsError):vault.create(second,key2,{})
   self.assertEqual(vault.get('2026-12-10'),'first')
if __name__=='__main__':unittest.main()
