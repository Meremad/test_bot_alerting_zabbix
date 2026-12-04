import json, urllib.request, urllib.error
from .config import env, CHANNEL

def api(path, method='GET', data=None):
    req=urllib.request.Request(env('MM_URL').rstrip('/')+'/api/v4'+path, data=None if data is None else json.dumps(data).encode(),headers={'Authorization':'Bearer '+env('MM_TOKEN'),'Content-Type':'application/json'},method=method)
    with urllib.request.urlopen(req,timeout=10) as r: return json.load(r)
def post(payload): return api('/posts','POST',dict(payload,channel_id=CHANNEL))['id']
def delete(pid):
    try: api('/posts/'+pid,'DELETE')
    except urllib.error.HTTPError as e:
        if e.code!=404: raise
if __name__=='__main__':
    from .engine import report
    print('Created post:',report())
