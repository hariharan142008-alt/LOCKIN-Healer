"""Local activity ledger. No window titles, URLs, or contents are stored."""
import datetime
import json
import os
import pathlib
import sqlite3
import time
from study import DEFAULT_DOMAINS, DEFAULT_LEISURE_APPS, DEFAULT_LABELS, can_exit

BASE = pathlib.Path(os.environ.get('XDG_DATA_HOME', pathlib.Path.home() / '.local/share')) / 'lockin-focus'
CATEGORIES = ('Unclassified', 'Study', 'Leisure', 'Neutral')
class Ledger:
    def __init__(self, base=BASE):
        self.base = pathlib.Path(base); self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.base / 'activity.sqlite3')
        os.chmod(self.base / 'activity.sqlite3', 0o600)
        self.db.executescript('''CREATE TABLE IF NOT EXISTS totals (day TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, seconds INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day,kind,name));
        CREATE TABLE IF NOT EXISTS categories (kind TEXT NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL, PRIMARY KEY(kind,name));
        CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS journal (day TEXT PRIMARY KEY, content TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS entertainment_domains (domain TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS study_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL, ends_at REAL NOT NULL, status TEXT NOT NULL, ended_at REAL, early_requested_at REAL);
        CREATE TABLE IF NOT EXISTS urges (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, category TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS drift_samples (at REAL NOT NULL, seconds INTEGER NOT NULL, category TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS drift_samples_at ON drift_samples(at);
        CREATE TABLE IF NOT EXISTS drift_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL, last_active REAL NOT NULL, active_seconds INTEGER NOT NULL DEFAULT 0, snooze_until REAL NOT NULL DEFAULT 0, snoozes INTEGER NOT NULL DEFAULT 0, notified INTEGER NOT NULL DEFAULT 0);
        ''')
        if not self.get('entertainment_initialized',False):
            with self.db:
                self.db.executemany('INSERT OR IGNORE INTO entertainment_domains VALUES(?)',[(x,) for x in DEFAULT_DOMAINS])
                self.db.execute('INSERT OR REPLACE INTO preferences VALUES(?,?)',('entertainment_initialized','true'))
    def add(self, day, kind, name, seconds):
        if kind not in ('app','site') or not name or not 0 < seconds <= 10: return
        with self.db:
            self.db.execute('INSERT INTO totals VALUES(?,?,?,?) ON CONFLICT(day,kind,name) DO UPDATE SET seconds=seconds+excluded.seconds', (day,kind,name[:160],int(seconds)))
    def rows(self, day):
        return self.db.execute('SELECT t.kind,t.name,t.seconds,coalesce(c.category,?) FROM totals t LEFT JOIN categories c ON c.kind=t.kind AND c.name=t.name WHERE t.day=? ORDER BY t.seconds DESC', ('Unclassified',day)).fetchall()
    def days(self):
        return [row[0] for row in self.db.execute('SELECT DISTINCT day FROM totals ORDER BY day DESC LIMIT 90')]
    def category(self, kind, name, value):
        if value not in CATEGORIES: raise ValueError('Unknown category')
        with self.db: self.db.execute('INSERT OR REPLACE INTO categories VALUES(?,?,?)',(kind,name,value))
    def get(self, key, default=None):
        row=self.db.execute('SELECT value FROM preferences WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default
    def set(self, key, value):
        with self.db: self.db.execute('INSERT OR REPLACE INTO preferences VALUES(?,?)',(key,json.dumps(value)))
    def clear_history(self):
        with self.db: self.db.execute('DELETE FROM totals')
    def migrate_journal_to_vault(self,vault,document,key):
        # Lock writers while capturing and verifying encrypted entries. On failure the
        # existing journal table remains untouched; a successfully created vault stays intact.
        self.db.execute('PRAGMA secure_delete=ON')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            entries=dict(self.db.execute('SELECT day,content FROM journal').fetchall())
            vault.create(document,key,entries)
            self.db.execute('DELETE FROM journal')
        return len(entries)
    def finish_interrupted_journal_migration(self,vault):
        # A crash can leave both the verified vault and the original rows. Never
        # remove a row unless its encrypted copy matches byte-for-byte.
        self.db.execute('PRAGMA secure_delete=ON')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            entries=dict(self.db.execute('SELECT day,content FROM journal').fetchall())
            if not entries:return 0
            for day,text in entries.items():
                if vault.get(day)!=text:
                    raise ValueError('An older journal entry differs from the encrypted copy. Original entries were retained; resolve the conflict before continuing.')
            self.db.execute('DELETE FROM journal')
        return len(entries)
    def journal_get(self, day):
        row = self.db.execute('SELECT content FROM journal WHERE day=?', (day,)).fetchone()
        return row[0] if row else ''
    def journal_save(self, day, content):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO journal VALUES(?,?,?)', (day, content, datetime.datetime.now().isoformat(timespec='seconds')))
    def request_action(self, kind, now=None):
        if kind not in ('breathe60','open_dashboard','open_support'): raise ValueError('Unknown request')
        with self.db:self.db.execute('INSERT INTO requests(kind,created) VALUES(?,?)',(kind,time.time() if now is None else now))
    def take_requests(self):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            rows=self.db.execute('SELECT id,kind,created FROM requests ORDER BY id').fetchall()
            self.db.execute('DELETE FROM requests')
        return rows
    def entertainment(self):
        return [r[0] for r in self.db.execute('SELECT domain FROM entertainment_domains ORDER BY domain')]
    def set_entertainment(self, domains):
        import re
        values=sorted(set(x.lower().strip().rstrip('.') for x in domains if x.strip()))
        if len(values)>200: raise ValueError('Use at most 200 domains.')
        if any(not re.fullmatch(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',v) for v in values):
            raise ValueError('Enter domain names only, one per line.')
        with self.db:
            self.db.execute('DELETE FROM entertainment_domains')
            self.db.executemany('INSERT INTO entertainment_domains VALUES(?)',[(x,) for x in values])
    def commitment_end(self, now=None):
        now=time.time() if now is None else now
        end=float(self.get('commitment_end',0))
        return end if end>now else 0
    def start_commitment(self, now=None):
        now=time.time() if now is None else now
        if self.commitment_end(now): raise ValueError('A 21-day commitment is already active.')
        self.set('commitment_end',now+21*24*60*60)
        return self.commitment_end(now)
    def emergency_end_commitment(self):
        self.set('commitment_end',0)
    def study_current(self, now=None):
        now=time.time() if now is None else now
        with self.db:
            self.db.execute("UPDATE study_sessions SET status='completed', ended_at=ends_at WHERE status='active' AND ends_at<=?",(now,))
        row=self.db.execute("SELECT id,started_at,ends_at,status,ended_at,early_requested_at FROM study_sessions WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
        return dict(zip(('id','started_at','ends_at','status','ended_at','early_requested_at'),row)) if row else None
    def start_study(self, minutes, now=None):
        now=time.time() if now is None else now
        if not 10 <= int(minutes) <= 180: raise ValueError('Choose 10–180 minutes.')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute("UPDATE study_sessions SET status='completed',ended_at=ends_at WHERE status='active' AND ends_at<=?",(now,))
            if self.db.execute("SELECT 1 FROM study_sessions WHERE status='active' LIMIT 1").fetchone():
                raise ValueError('A study session is already active.')
            self.db.execute("INSERT INTO study_sessions(started_at,ends_at,status) VALUES(?,?,'active')",(now,now+int(minutes)*60))
        return self.study_current(now)
    def request_exit(self, now=None):
        now=time.time() if now is None else now
        current=self.study_current(now)
        if not current: return None
        if current['early_requested_at'] is None:
            with self.db: self.db.execute('UPDATE study_sessions SET early_requested_at=coalesce(early_requested_at,?) WHERE id=?',(now,current['id']))
        return self.study_current(now)
    def finish_early(self, phrase, now=None):
        now=time.time() if now is None else now
        current=self.study_current(now)
        if not current or not can_exit(current['early_requested_at'],phrase,now): return False
        with self.db: self.db.execute("UPDATE study_sessions SET status='early', ended_at=? WHERE id=? AND status='active'",(now,current['id']))
        return True
    def log_urge(self, category='entertainment', now=None):
        now=time.time() if now is None else now
        if category not in ('social','netflix','entertainment'): category='entertainment'
        with self.db: self.db.execute('INSERT INTO urges(at,category) VALUES(?,?)',(now,category))
    def label_for(self, kind, name):
        row=self.db.execute('SELECT category FROM categories WHERE kind=? AND name=?',(kind,name)).fetchone()
        if row: return row[0]
        if kind=='site': return 'Leisure'
        return DEFAULT_LABELS.get(name,'Unclassified')
    def blocked_apps(self):
        apps=set(DEFAULT_LEISURE_APPS)
        # Explicit user labels override defaults in either direction.
        for name,cat in self.db.execute("SELECT name,category FROM categories WHERE kind='app'"):
            if cat=='Leisure': apps.add(name)
            else: apps.discard(name)
        firefox={'firefox.desktop','org.mozilla.firefox.desktop','firefox_firefox.desktop'}
        if self.get('allow_firefox_in_study',False): apps.difference_update(firefox)
        else: apps.update(firefox)
        return sorted(apps)
    def policy(self, now=None):
        session=self.study_current(now)
        drift=self.drift_current()
        active_minutes=int(drift['active_seconds']/60) if drift and (time.time() if now is None else now)-drift['last_active']<300 else 0
        return {'commitmentEnd':int(self.commitment_end(now)*1000), 'activeMinutes':active_minutes, 'studyEnd': int(session['ends_at']*1000) if session else 0, 'domains':self.entertainment(), 'blockedApps':self.blocked_apps(), 'friction':self.get('friction_enabled',True), 'lateHour':self.get('friction_late_hour',22), 'driftMinutes':self.get('drift_threshold',90)}
    def write_helper_policy(self, now=None):
        policy=self.policy(now)
        document={'studyEnd':policy['studyEnd'], 'blockedApps':policy['blockedApps']}
        target=self.base/'helper-policy.json'
        temp=self.base/('helper-policy.'+str(os.getpid())+'.tmp')
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as f:json.dump(document,f)
        os.replace(temp,target)
    def drift_record(self, category, seconds, now=None):
        now=time.time() if now is None else now
        if category not in CATEGORIES or not 0 < seconds <= 10: return None
        with self.db:
            row=self.db.execute('SELECT id,started_at,last_active,active_seconds,snooze_until,snoozes,notified FROM drift_sessions ORDER BY id DESC LIMIT 1').fetchone()
            if not row or now-row[2]>=300:
                cur=self.db.execute('INSERT INTO drift_sessions(started_at,last_active,active_seconds) VALUES(?,?,0)',(now,now)); sid=cur.lastrowid
            else: sid=row[0]
            self.db.execute('UPDATE drift_sessions SET last_active=?,active_seconds=active_seconds+? WHERE id=?',(now,int(seconds),sid))
            self.db.execute('INSERT INTO drift_samples VALUES(?,?,?)',(now,int(seconds),category))
            self.db.execute('DELETE FROM drift_samples WHERE at<?',(now-7200,))
        return self.drift_current()
    def drift_current(self):
        r=self.db.execute('SELECT id,started_at,last_active,active_seconds,snooze_until,snoozes,notified FROM drift_sessions ORDER BY id DESC LIMIT 1').fetchone()
        return dict(zip(('id','started_at','last_active','active_seconds','snooze_until','snoozes','notified'),r)) if r else None
    def drift_mix(self,start,end):
        return dict(self.db.execute('SELECT category,sum(seconds) FROM drift_samples WHERE at>? AND at<=? GROUP BY category',(start,end)))
    def drift_snooze(self, sid, now=None):
        now=time.time() if now is None else now
        with self.db:self.db.execute('UPDATE drift_sessions SET snooze_until=?,snoozes=snoozes+1,notified=0 WHERE id=?',(now+600,sid))
    def drift_mark(self,sid):
        with self.db:self.db.execute('UPDATE drift_sessions SET notified=1 WHERE id=?',(sid,))
    def reflection(self,start,end):
        rows=self.db.execute('SELECT started_at,coalesce(ended_at,ends_at),status FROM study_sessions WHERE started_at<? AND coalesce(ended_at,ends_at)>?',(end,start)).fetchall()
        seconds=sum(max(0,min(b,end,time.time())-max(a,start)) for a,b,_ in rows)
        completed=sum(1 for _,b,status in rows if status=='completed' and start<=b<end)
        early=sum(1 for _,b,status in rows if status=='early' and start<=b<end)
        urges=self.db.execute('SELECT count(*) FROM urges WHERE at>=? AND at<?',(start,end)).fetchone()[0]
        longest=self.db.execute('SELECT coalesce(max(active_seconds),0) FROM drift_sessions WHERE started_at<? AND last_active>=?',(end,start)).fetchone()[0]
        return {'study_seconds':int(seconds),'completed':completed,'early':early,'urges':urges,'longest_drift_seconds':longest}
    def close(self): self.db.close()
