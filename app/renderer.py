import hashlib,hmac,json,math
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from . import config as cfg, db
LABELS={5:'Disaster',4:'High',3:'Average',2:'Warning',1:'Information',0:'Not classified'}
ICONS={5:'🔴',4:'🟠',3:'🟡',2:'🔵',1:'⚪',0:'⚫'}
COLORS={5:'#e53935',4:'#ff9800',3:'#eab308',2:'#3498db'}
def signed(context):
    context=dict(context); context['sig']=hmac.new(cfg.SECRET.encode(),json.dumps(context,sort_keys=True,separators=(',',':')).encode(),hashlib.sha256).hexdigest(); return context
def valid(context):
    c=dict(context); sig=c.pop('sig',''); return isinstance(sig,str) and hmac.compare_digest(sig,signed(c)['sig'])
def clean(s): return str(s).replace('@','＠').replace('\n',' ').replace('|','¦').replace('`','ʼ')[:250]
def action(id_,name,**ctx):
    return {'id':id_,'name':name,'type':'button','style':'danger' if id_=='sev5' else 'default','integration':{'url':cfg.BASE+'/action','context':signed(ctx)}}
def build(view='home',page=0,size=5,target='',duration='24h',reason='',query=''):
    size=size if size in (5,10,20) else 5
    with db.tx() as c:
        c.execute('''SELECT e.*,r.reason,r.expires,r.actor, (r.trigger_id IS NOT NULL AND e.severity<4) AS muted FROM ca_events e LEFT JOIN ca_rules r ON e.source=r.source AND e.trigger_id=r.trigger_id AND (r.expires IS NULL OR r.expires>now()) WHERE e.recovered IS NULL ORDER BY e.severity DESC,e.started'''); active=c.fetchall()
        c.execute('SELECT * FROM ca_rules WHERE expires IS NULL OR expires>now() ORDER BY created DESC'); rules=c.fetchall()
        c.execute('SELECT * FROM ca_sources ORDER BY name'); sources=c.fetchall()
        c.execute("SELECT count(*) FILTER(WHERE started>=now()-interval '1 hour') AS new,count(*) FILTER(WHERE recovered>=now()-interval '1 hour') AS recovered FROM ca_events"); stats=c.fetchone()
        if view in ('noise','history','search'):
            if view=='noise': c.execute("SELECT source,trigger_id,max(host) host,max(problem) problem,count(*) n,count(recovered) recoveries FROM ca_events WHERE started>=now()-interval '24 hours' GROUP BY source,trigger_id ORDER BY n DESC LIMIT 100")
            elif view=='history': c.execute('SELECT * FROM ca_events ORDER BY started DESC LIMIT 200')
            else: c.execute('SELECT * FROM ca_events WHERE host ILIKE %s ORDER BY started DESC LIMIT 200',('%'+query+'%',))
            extra=c.fetchall()
    groups={s:[r for r in active if r['severity']==s and not r['muted']] for s in LABELS}
    filtered=[r for r in active if r['muted']]; now=datetime.now(ZoneInfo(cfg.env('TIMEZONE','Asia/Almaty')))
    online=sum(s['status']=='online' for s in sources); expected=4 if cfg.MOCK else len(cfg.SOURCES)
    text=f"**{'TEST MODE — simulated data' if cfg.MOCK else 'Monitoring report'}**\n\nPeriod (rolling): {(now-timedelta(hours=1)):%H:%M} — {now:%H:%M}\n\n{'🟢' if expected and online==expected else '🟠'} Sources: {online}/{expected} online\n\n**Active:** {sum(map(len,groups.values()))} | **New / 1h:** {stats['new']} | **Recovered / 1h:** {stats['recovered']}\n\n| Severity | Problems |\n| :--- | ---: |\n"
    for s in LABELS: text+=f'| {ICONS[s]} {LABELS[s]} | {len(groups[s])} |\n'
    text+=f'| 🔇 Filtered | {len(filtered)} |\n'
    if online!=expected: text+='\n⚠️ Partial data; last known problems retained.\n'
    buttons=[action('sev'+str(s),f'{LABELS[s]} ({len(groups[s])})',view=str(s),size=size) for s in LABELS]
    buttons+=[action('filtered',f'Filtered ({len(filtered)})',view='filtered'),action('sources','Sources',view='sources'),action('tools','Tools',view='tools'),action('collapse','Collapse',view='home')]
    attachments=[{'color':'#3498db','text':text,'actions':buttons}]
    def add(text,actions=None,color='#888888'): attachments.append({'color':color,'text':text,'actions':actions or []})
    def paginated(rows,heading,format_row,can_mute=False):
        nonlocal page
        pages=max(1,math.ceil(len(rows)/size)); page=max(0,min(page,pages-1)); visible=rows[page*size:(page+1)*size]
        def nav(prefix):
            opts=[]
            for key,label,p,ok in [('first','« First',0,page>0),('prev','‹ Previous',page-1,page>0),('next','Next ›',page+1,page+1<pages),('last','Last »',pages-1,page+1<pages)]:
                if ok: opts.append(action(prefix+key,label,view=view,page=p,size=size,query=query))
            return opts
        add(f'**{heading}** · Page {page+1}/{pages}',nav('top')+[action('size'+str(n),str(n)+'/page',view=view,size=n,query=query) for n in (5,10,20)],COLORS.get(int(view) if view.isdigit() else -1,'#888888'))
        add('\n\n'.join(format_row(r) for r in visible) or 'No alerts.',nav('bottom'))
        if can_mute:
            for i,r in enumerate(visible):
                add(f'**{clean(r["host"])}** · {clean(r["problem"])}',[action('mute'+str(i),'Mute…',view='confirm',target=json.dumps([r['source'],r['trigger_id']]),duration='24h',reason='Repeated noise')])
        if view=='rules':
            for i,r in enumerate(visible): add(f'{clean(r["host"])} · {clean(r["problem"])}',[action('unmute'+str(i),'Unmute',op='unmute',view='rules',target=json.dumps([r['source'],r['trigger_id']]))])
    def fmt(r):
        age=int(((r['recovered'] or datetime.now(timezone.utc))-r['started']).total_seconds()/60)
        stale=next((s['status']!='online' for s in sources if s['name']==r['source']),True)
        return f'**{clean(r["host"])}** — {clean(r["problem"])}\nSource: `{clean(r["source"])}` · {age}m · {"RECOVERED" if r["recovered"] else "STALE" if stale else "PROBLEM"}'
    if view.isdigit() and int(view) in groups: paginated(groups[int(view)],LABELS[int(view)].upper()+' ALERTS',fmt,int(view)<4)
    elif view=='filtered': paginated(filtered,'FILTERED ALERTS',fmt); add('Manage active mute rules',[action('rules','Mute rules',view='rules')])
    elif view=='rules': paginated(rules,'MUTE RULES',lambda r:f'**{clean(r["host"])}** — {clean(r["problem"])}\n{clean(r["reason"])} · expires: {r["expires"] or "Permanent"}')
    elif view=='sources': add('**Sources**\n\n'+'\n'.join(f'{"🟢" if s["status"]=="online" else "🔴"} {clean(s["name"])} — {s["status"]} · Last OK: {s["last_ok"]}' for s in sources))
    elif view=='tools': add('**Monitoring tools**',[action(x,label,view=x) for x,label in [('rules','Mute rules'),('noise','Top Noise'),('history','History'),('health','Service Health'),('search','Search')]])
    elif view=='noise': paginated(extra,'TOP NOISE / 24h',lambda r:f'**{clean(r["host"])}** — {clean(r["problem"])} · {r["n"]} events / {r["recoveries"]} recoveries'+(' · possible flapping' if r['recoveries']>=5 else ''))
    elif view in ('history','search'): paginated(extra,'HISTORY / SEARCH',fmt); add('Search by host: use configured slash command `/monitor search HOST`.')
    elif view=='health': add(f'**Service health**\nDatabase: OK · Sources: {online}/{expected}\nRetention: {cfg.RETENTION} days · Last poll: {db.state("last_poll") or "not yet"}\nLast report: {db.state("last_report") or "not yet"}')
    elif view=='confirm':
        add(f'**Confirm mute**\nTrigger: `{clean(target)}`\nDuration: {duration}\nReason: {clean(reason)}',[action('dur'+str(i),d,view='confirm',target=target,duration=d,reason=reason) for i,d in enumerate(['1h','8h','24h','7d','permanent'])]+[action('reason'+str(i),r,view='confirm',target=target,duration=duration,reason=r) for i,r in enumerate(['Repeated noise','Unused port','Maintenance'])]+[action('confirm','Confirm mute',op='mute',view='home',target=target,duration=duration,reason=reason),action('cancel','Cancel',view='home')])
    return {'message':'### Central Alerting | Hourly Report'+(' (test)' if cfg.MOCK else ''),'props':{'attachments':attachments}}
