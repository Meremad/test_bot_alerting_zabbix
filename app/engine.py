import json, urllib.request, time, random, logging
from datetime import datetime, timezone, timedelta
from . import config as cfg, db, mattermost as mm
log=logging.getLogger('uvicorn.error')
UTC=timezone.utc

def record(source, rows, baseline=False):
    with db.tx() as c:
        for r in rows:
            eid,tid,host,problem,sev,started,recovered=r
            c.execute('''INSERT INTO ca_events VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(source,event_id) DO NOTHING RETURNING event_id''',(source,eid,tid,host,problem,sev,started,recovered))
            new=c.fetchone()
            if new and not baseline and sev>=4 and recovered is None:
                c.execute("INSERT INTO ca_queue(source,event_id,kind) VALUES(%s,%s,'problem') ON CONFLICT DO NOTHING",(source,eid))
            if recovered:
                c.execute('UPDATE ca_events SET recovered=%s WHERE source=%s AND event_id=%s AND recovered IS NULL RETURNING event_id',(recovered,source,eid))
                if c.fetchone():
                    c.execute("INSERT INTO ca_queue(source,event_id,kind) SELECT %s,%s,'recovery' WHERE EXISTS(SELECT 1 FROM ca_queue WHERE source=%s AND event_id=%s AND kind='problem') ON CONFLICT DO NOTHING",(source,eid,source,eid))
        c.execute("INSERT INTO ca_sources VALUES(%s,'online',now(),now()) ON CONFLICT(name) DO UPDATE SET status='online',checked=now(),last_ok=now()",(source,))

def mock_seed():
    if db.state('mock_seed'): return
    now=datetime.now(UTC)
    for s in range(1,5):
        rows=[]
        for i in range(1, (13 if s==4 else 3)):
            sev=2 if s==4 else (5 if s==1 and i==1 else 4 if s<=2 else 3)
            rows.append((str(i),str(i),f'SW-ACCESS-{i:02}' if s==4 else f'SRV-{s}-{i}', 'Interface errors' if s==4 else 'Service unavailable',sev,now-timedelta(minutes=10+i),None))
        record(f'Zabbix-{s:02}',rows,True)
    db.put('mock_seed','1')
def simulate(kind='random'):
    now=datetime.now(UTC)
    if kind=='recovery' or (kind=='random' and random.random()<0.35):
        with db.tx() as c:
            c.execute('SELECT * FROM ca_events WHERE recovered IS NULL ORDER BY random() LIMIT 1'); r=c.fetchone()
        if r: record(r['source'],[(r['event_id'],r['trigger_id'],r['host'],r['problem'],r['severity'],r['started'],now)])
    else:
        sev={'high':4,'disaster':5,'warning':2}.get(kind,random.choice([2,2,3,4,5]))
        i=random.randint(1,12); record('Zabbix-04',[(str(time.time_ns()),str(i),f'SW-ACCESS-{i:02}','Interface errors',sev,now,None)])

def rpc(s,method,params,auth=True):
    # Explicit auth mode per source; no automatic downgrade or TLS bypass.
    payload={'jsonrpc':'2.0','method':method,'params':params,'id':1}; headers={'Content-Type':'application/json-rpc'}
    if auth:
        token=cfg.env(s['token_env'])
        if not token: raise ValueError('missing token')
        if s.get('auth_mode','bearer')=='body': payload['auth']=token
        else: headers['Authorization']='Bearer '+token
    req=urllib.request.Request(s['url'],json.dumps(payload).encode(),headers)
    with urllib.request.urlopen(req,timeout=10) as response: result=json.load(response)
    if 'error' in result: raise RuntimeError('Zabbix RPC error '+str(result['error'].get('code')))
    return result['result']
def collect(s):
    name=s['name']; now=datetime.now(UTC); baseline=db.state('cursor:'+name) is None
    # Fetch active problems plus recent problem events (including short-lived ones).
    since=int(db.state('cursor:'+name) or (now.timestamp()-3600))-60
    fields=['eventid','objectid','name','severity','clock','r_eventid']
    active=rpc(s,'problem.get',{'output':fields,'source':0,'object':0})
    recent=rpc(s,'event.get',{'output':fields,'source':0,'object':0,'value':1,'time_from':since,'time_till':int(now.timestamp())})
    events={r['eventid']:r for r in active+recent}
    with db.tx() as c:
        c.execute('SELECT event_id FROM ca_events WHERE source=%s AND recovered IS NULL',(name,)); old=[r['event_id'] for r in c.fetchall() if r['event_id'] not in events]
    for i in range(0,len(old),200):
        for r in rpc(s,'event.get',{'output':fields,'eventids':old[i:i+200]}): events[r['eventid']]=r
    tids=list({r['objectid'] for r in events.values()}); hosts={}
    for i in range(0,len(tids),200):
        for t in rpc(s,'trigger.get',{'output':['triggerid'],'triggerids':tids[i:i+200],'selectHosts':['host']}): hosts[t['triggerid']]=', '.join(h['host'] for h in t.get('hosts',[]))
    recovery_ids=list({r['r_eventid'] for r in events.values() if r.get('r_eventid','0')!='0'}); recovery={}
    for i in range(0,len(recovery_ids),200):
        for r in rpc(s,'event.get',{'output':['eventid','clock'],'eventids':recovery_ids[i:i+200]}): recovery[r['eventid']]=datetime.fromtimestamp(int(r['clock']),UTC)
    rows=[(r['eventid'],r['objectid'],hosts.get(r['objectid'],'Unknown'),r['name'],int(r['severity']),datetime.fromtimestamp(int(r['clock']),UTC),recovery.get(r.get('r_eventid'))) for r in events.values()]
    record(name,rows,baseline); db.put('cursor:'+name,int(now.timestamp()))

def poll():
    if cfg.MOCK: mock_seed(); simulate(); return
    for s in cfg.SOURCES:
        try: collect(s)
        except Exception as e:
            log.warning('Source %s failed: %s',s['name'],type(e).__name__)
            with db.tx() as c: c.execute("INSERT INTO ca_sources(name,status,checked) VALUES(%s,'error',now()) ON CONFLICT(name) DO UPDATE SET status='error',checked=now()",(s['name'],))

def dispatch():
    with db.tx() as c:
        c.execute('SELECT q.*,e.host,e.problem,e.severity,e.started,e.recovered FROM ca_queue q JOIN ca_events e USING(source,event_id) WHERE q.sent IS NULL ORDER BY q.id LIMIT 30'); rows=c.fetchall()
    for r in rows:
        label='DISASTER' if r['severity']==5 else 'HIGH'; recovered=r['kind']=='recovery'
        text=f"### {'🟢 RECOVERED' if recovered else '🚨 '+label}\n**{r['host']}** — {r['problem']}\nSource: {r['source']} · Event: {r['event_id']}\nStarted: {r['started']:%Y-%m-%d %H:%M UTC}"
        if recovered:
            with db.tx() as c:
                c.execute("SELECT post_id FROM ca_queue WHERE source=%s AND event_id=%s AND kind='problem'",(r['source'],r['event_id'])); prev=c.fetchone()
            if prev and prev['post_id']:
                pid=prev['post_id']; mm.api('/posts/'+pid,'PUT',{'id':pid,'message':text})
            else: pid=mm.post({'message':text})
        else: pid=mm.post({'message':text})
        with db.tx() as c: c.execute('UPDATE ca_queue SET sent=now(),post_id=%s WHERE id=%s',(pid,r['id']))

def report():
    from .renderer import build
    old=db.state('report_id'); pid=mm.post(build()); db.put('report_id',pid)
    if old and old!=pid:
        try: mm.delete(old)
        except Exception: log.warning('Previous report could not be removed')
    return pid
