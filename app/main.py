import asyncio, logging, json, time, hmac, shutil
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
from fastapi import FastAPI, Request, HTTPException
from . import config as cfg, db, engine, renderer, mattermost
log=logging.getLogger('uvicorn.error')
def cycle():
    engine.poll(); db.put('last_poll',datetime.now(timezone.utc).isoformat()); db.cleanup(); engine.dispatch()
    slot=int(time.time())//cfg.INTERVAL
    if cfg.AUTO and db.state('report_slot')!=str(slot):
        engine.report(); db.put('report_slot',slot); db.put('last_report',datetime.now(timezone.utc).isoformat())
async def loop():
    while True:
        try: await asyncio.to_thread(cycle)
        except Exception as e: log.warning('Cycle failed: %s',type(e).__name__)
        await asyncio.sleep(cfg.POLL)
@asynccontextmanager
async def lifespan(app):
    if len(cfg.SECRET)<24 or cfg.SECRET=='CHANGE_ME': raise RuntimeError('Set CALLBACK_SECRET (at least 24 characters)')
    if not cfg.MOCK and not cfg.SOURCES: raise RuntimeError('Configure ZABBIX_SOURCES')
    db.init()
    if cfg.MOCK: engine.mock_seed()
    task=asyncio.create_task(loop())
    yield
    task.cancel()
app=FastAPI(title='Central Alerting',version='1.0.0-lab',lifespan=lifespan)
@app.get('/health')
def health():
    try:
        with db.tx() as c: c.execute('SELECT 1')
    except Exception: raise HTTPException(503,'Database unavailable')
    return {'status':'ok','database':'ok','version':'1.0.0-lab'}
@app.post('/action')
def action(data:dict):
    ctx=data.get('context',{}); uid=data.get('user_id','')
    if data.get('channel_id')!=cfg.CHANNEL or not isinstance(ctx,dict) or not renderer.valid(ctx): raise HTTPException(403,'Invalid callback')
    # Verify the callback belongs to the current bot report and a channel member.
    pid=data.get('post_id','')
    if not pid or pid!=db.state('report_id'): return {'ephemeral_text':'This report is stale. Open the latest report.'}
    try: mattermost.api('/channels/'+cfg.CHANNEL+'/members/'+uid)
    except Exception: raise HTTPException(403,'Not a channel member')
    op=ctx.get('op'); view=ctx.get('view','home'); target=ctx.get('target',''); duration=ctx.get('duration','24h'); reason=ctx.get('reason','')
    if op in ('mute','unmute'):
        if uid not in cfg.ENGINEERS and not (cfg.MOCK and not cfg.ENGINEERS): raise HTTPException(403,'Engineer permission required')
        source,tid=json.loads(target)
        with db.tx() as c:
            if op=='mute':
                c.execute('SELECT * FROM ca_events WHERE source=%s AND trigger_id=%s AND recovered IS NULL ORDER BY severity DESC LIMIT 1',(source,tid)); r=c.fetchone()
                if not r or r['severity']>=4: return {'ephemeral_text':'Critical or unavailable trigger cannot be muted.'}
                periods={'1h':1,'8h':8,'24h':24,'7d':168,'permanent':None}
                if duration not in periods or not reason.strip(): raise HTTPException(400,'Invalid rule')
                expires=datetime.now(timezone.utc)+timedelta(hours=periods[duration]) if periods[duration] else None
                c.execute('INSERT INTO ca_rules(source,trigger_id,host,problem,reason,actor,expires) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(source,trigger_id) DO UPDATE SET reason=excluded.reason,actor=excluded.actor,expires=excluded.expires,created=now()',(source,tid,r['host'],r['problem'],reason,uid,expires))
            else: c.execute('DELETE FROM ca_rules WHERE source=%s AND trigger_id=%s',(source,tid))
            c.execute('INSERT INTO ca_audit(actor,operation,target) VALUES(%s,%s,%s)',(uid,op,target))
    return {'update':renderer.build(view,int(ctx.get('page',0)),int(ctx.get('size',5)),target,duration,reason,ctx.get('query',''))}
@app.post('/command')
async def command(request:Request):
    from urllib.parse import parse_qs
    data={k:v[0] for k,v in parse_qs((await request.body()).decode()).items()}
    token=cfg.env('SLASH_TOKEN')
    if not token or not hmac.compare_digest(data.get('token',''),token) or data.get('channel_id')!=cfg.CHANNEL: raise HTTPException(403)
    parts=data.get('text','').split(maxsplit=1); cmd=parts[0] if parts else 'help'; query=parts[1] if len(parts)>1 else ''
    views={'status':'health','sources':'sources','muted':'rules','noise':'noise','history':'history','search':'search','report':'home'}
    if cmd not in views: return {'response_type':'ephemeral','text':'/monitor status | sources | muted | noise | history | search HOST | report'}
    result=await asyncio.to_thread(renderer.build,views[cmd],0,10,'','24h','',query)
    return {'response_type':'ephemeral','text':'\n\n'.join(a['text'] for a in result['props']['attachments'])}
