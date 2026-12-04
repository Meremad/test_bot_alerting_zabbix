import psycopg2, os
from psycopg2.extras import RealDictCursor
from contextlib import contextmanager
from .config import RETENTION
@contextmanager
def tx():
    c=psycopg2.connect(host='db',dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD'],connect_timeout=5)
    try:
        with c:
            with c.cursor(cursor_factory=RealDictCursor) as cur: yield cur
    finally: c.close()
def init():
    with tx() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS ca_events(source text,event_id text,trigger_id text,host text,problem text,severity integer,started timestamptz,recovered timestamptz,PRIMARY KEY(source,event_id));
        CREATE TABLE IF NOT EXISTS ca_rules(source text,trigger_id text,host text,problem text,reason text,actor text,created timestamptz DEFAULT now(),expires timestamptz,PRIMARY KEY(source,trigger_id));
        CREATE TABLE IF NOT EXISTS ca_audit(id bigserial PRIMARY KEY,created timestamptz DEFAULT now(),actor text,operation text,target text);
        CREATE TABLE IF NOT EXISTS ca_sources(name text PRIMARY KEY,status text,checked timestamptz,last_ok timestamptz);
        CREATE TABLE IF NOT EXISTS ca_state(key text PRIMARY KEY,value text);
        CREATE TABLE IF NOT EXISTS ca_queue(id bigserial PRIMARY KEY,source text,event_id text,kind text,created timestamptz DEFAULT now(),sent timestamptz,post_id text,UNIQUE(source,event_id,kind));
        CREATE INDEX IF NOT EXISTS ca_events_recovered ON ca_events(recovered);''')
def state(key):
    with tx() as c:
        c.execute('SELECT value FROM ca_state WHERE key=%s',(key,)); r=c.fetchone(); return r['value'] if r else None
def put(key,value):
    with tx() as c: c.execute('INSERT INTO ca_state VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))
def cleanup():
    with tx() as c:
        c.execute('DELETE FROM ca_rules WHERE expires<=now()')
        c.execute('DELETE FROM ca_events e WHERE recovered<now()-%s*interval \'1 day\' AND NOT EXISTS(SELECT 1 FROM ca_queue q WHERE q.source=e.source AND q.event_id=e.event_id AND q.sent IS NULL)',(RETENTION,))
        c.execute('DELETE FROM ca_audit WHERE created<now()-%s*interval \'1 day\'',(RETENTION,))
        c.execute('DELETE FROM ca_queue WHERE sent<now()-%s*interval \'1 day\' AND NOT EXISTS(SELECT 1 FROM ca_events e WHERE e.source=ca_queue.source AND e.event_id=ca_queue.event_id)',(RETENTION,))
