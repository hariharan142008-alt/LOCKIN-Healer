import datetime
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'desktop'))
from analytics import Ledger
from study import EARLY_SENTENCE, active, can_exit, drift_due, remaining

class StudyTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.ledger=Ledger(self.tmp.name)
    def tearDown(self): self.ledger.close(); self.tmp.cleanup()
    def test_commitment_persists_expires_and_can_stop_in_emergency(self):
        end=self.ledger.start_commitment(1000)
        self.assertEqual(end,1000+21*86400)
        with self.assertRaises(ValueError): self.ledger.start_commitment(1001)
        self.ledger.close(); self.ledger=Ledger(self.tmp.name)
        self.assertEqual(self.ledger.policy(1001)['commitmentEnd'],int(end*1000))
        self.assertEqual(self.ledger.commitment_end(end),0)
        self.ledger.emergency_end_commitment(); self.assertEqual(self.ledger.commitment_end(1001),0)
    def test_restart_and_suspend_use_absolute_end(self):
        session=self.ledger.start_study(25,1000); self.assertEqual(session['ends_at'],2500)
        self.ledger.close(); self.ledger=Ledger(self.tmp.name)
        self.assertEqual(remaining(self.ledger.study_current(1800)['ends_at'],1800),700)
        self.assertIsNone(self.ledger.study_current(2600))
        self.assertEqual(self.ledger.db.execute('SELECT status,ended_at FROM study_sessions').fetchone(),('completed',2500))
    def test_midnight_crossing(self):
        now=datetime.datetime(2026,12,10,23,55).timestamp()
        session=self.ledger.start_study(25,now)
        self.assertTrue(active(self.ledger.study_current(now+900),now+900))
        self.assertEqual(remaining(session['ends_at'],now+900),600)
        self.assertIsNone(self.ledger.study_current(now+1501))
    def test_early_exit_persisted_and_sentence_exact(self):
        self.ledger.start_study(50,1000); self.assertFalse(self.ledger.finish_early(EARLY_SENTENCE,1100))
        self.ledger.request_exit(1100); self.ledger.close(); self.ledger=Ledger(self.tmp.name)
        self.assertFalse(self.ledger.finish_early(EARLY_SENTENCE,1159)); self.assertFalse(self.ledger.finish_early('wrong',1161))
        self.assertTrue(self.ledger.finish_early(EARLY_SENTENCE,1161))
        self.assertEqual(self.ledger.db.execute('SELECT status,ended_at FROM study_sessions').fetchone(),('early',1161))
    def test_early_exit_clock_backward(self):
        self.assertFalse(can_exit(1000,EARLY_SENTENCE,900)); self.assertTrue(can_exit(1000,EARLY_SENTENCE,1060))
    def test_drift_threshold_rising_and_snooze(self):
        self.assertFalse(drift_due(5399,90,{'Leisure':600,'Study':300},{},1000))
        self.assertTrue(drift_due(5400,90,{'Leisure':600,'Study':300},{},1000))
        self.assertTrue(drift_due(5400,90,{'Leisure':300,'Study':700},{'Leisure':100,'Study':900},1000))
        self.assertFalse(drift_due(5400,90,{'Leisure':600,'Study':300},{},1000,1001))
        self.assertFalse(drift_due(5400,90,{'Unclassified':500},{},1000))
    def test_drift_gap_and_snooze_persist(self):
        a=self.ledger.drift_record('Leisure',5,1000); b=self.ledger.drift_record('Study',5,1299); self.assertEqual(a['id'],b['id'])
        self.ledger.drift_snooze(b['id'],1300); self.ledger.close(); self.ledger=Ledger(self.tmp.name)
        self.assertEqual(self.ledger.drift_current()['snooze_until'],1900)
        c=self.ledger.drift_record('Study',5,1600); self.assertNotEqual(b['id'],c['id'])
    def test_labels_override_defaults_and_firefox(self):
        self.assertIn('firefox.desktop',self.ledger.blocked_apps()); self.ledger.set('allow_firefox_in_study',True); self.assertNotIn('firefox.desktop',self.ledger.blocked_apps())
        self.assertEqual(self.ledger.label_for('app','steam.desktop'),'Leisure'); self.ledger.category('app','steam.desktop','Study'); self.assertNotIn('steam.desktop',self.ledger.blocked_apps())
    def test_reflection_crossing_boundary(self):
        self.ledger.start_study(25,1000); self.ledger.study_current(2501); self.ledger.log_urge('social',1100)
        a=self.ledger.reflection(900,1200); b=self.ledger.reflection(1200,2600)
        self.assertEqual(a['study_seconds'],200); self.assertEqual(b['study_seconds'],1300); self.assertEqual(a['urges'],1);self.assertEqual(b['completed'],1)
    def test_invalid_domain_keeps_existing_list(self):
        old=self.ledger.entertainment()
        with self.assertRaises(ValueError): self.ledger.set_entertainment(['https://example.com/path'])
        self.assertEqual(old,self.ledger.entertainment())

class MigrationTests(unittest.TestCase):
    def test_existing_data_is_preserved(self):
        with tempfile.TemporaryDirectory() as p:
            db=sqlite3.connect(pathlib.Path(p)/'activity.sqlite3')
            db.executescript("""CREATE TABLE totals(day TEXT,kind TEXT,name TEXT,seconds INTEGER,PRIMARY KEY(day,kind,name)); CREATE TABLE categories(kind TEXT,name TEXT,category TEXT,PRIMARY KEY(kind,name)); CREATE TABLE preferences(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE journal(day TEXT PRIMARY KEY,content TEXT,updated TEXT); INSERT INTO totals VALUES('2026-12-10','app','reader',40); INSERT INTO categories VALUES('app','reader','Study'); INSERT INTO preferences VALUES('voice','true'); INSERT INTO journal VALUES('2026-12-10','private text','now');""");db.commit();db.close()
            ledger=Ledger(p);self.assertEqual(ledger.rows('2026-12-10')[0][2:],(40,'Study'));self.assertTrue(ledger.get('voice'));self.assertEqual(ledger.journal_get('2026-12-10'),'private text');self.assertTrue(ledger.entertainment());ledger.close()

if __name__=='__main__': unittest.main()
