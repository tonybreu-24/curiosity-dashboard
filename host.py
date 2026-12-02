"""Single-user HTTPS reverse-proxy hosted dashboard. No secrets in repository."""
import os, json, secrets, base64, threading, time, subprocess, tempfile
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer
ORIGIN=os.environ.get('CURIOSITY_ORIGIN') or os.environ.get('RENDER_EXTERNAL_URL','')
USER=os.environ.get('CURIOSITY_USER','curiosity')
PASSWORD=os.environ.get('CURIOSITY_PASSWORD','')
DATA=Path(os.environ.get('CURIOSITY_DATA','/var/data/curiosity'))
if not ORIGIN.startswith('https://') or urlsplit(ORIGIN).path or urlsplit(ORIGIN).query or urlsplit(ORIGIN).fragment or urlsplit(ORIGIN).username or len(PASSWORD)<24 or ':' in USER or not USER.isascii() or not PASSWORD.isascii():
    raise SystemExit('Set HTTPS CURIOSITY_ORIGIN (no trailing slash) and unique ASCII password >=24 characters.')
os.environ['CURIOSITY_ORIGIN']=ORIGIN;os.environ['CURIOSITY_DATA']=str(DATA)
DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
os.chmod(DATA,0o700)
os.umask(0o077)
import dashboard, planning, notion_local, recommendations, research_agent
KEYS={'curiosity.saved','curiosity.seen','curiosity.readMeta','curiosity.feedback','curiosity.journals','curiosity.calendars','curiosity.dailyFive','curiosity.library','curiosity.libraryDate','curiosity.todoAdded','curiosity.fiveConfig','curiosity.fiveRatings','curiosity.fiveHistory','curiosity.fiveExcluded'}
STATE=DATA/'state.json'; STATE_LOCK=threading.RLock(); LIMIT=32*1024*1024
EXPECTED='Basic '+base64.b64encode((USER+':'+PASSWORD).encode()).decode()
def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {'values':{},'revs':{}}
def store(s):
    raw=json.dumps(s,ensure_ascii=False,allow_nan=False).encode()
    if len(raw)>LIMIT:raise ValueError('Storage limit exceeded (32 MB).')
    fd,tmp=tempfile.mkstemp(dir=DATA,prefix='state-')
    try:
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,STATE)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def valid(k,v):
    if k not in KEYS:raise ValueError('Unknown setting')
    if k in {'curiosity.journals','curiosity.calendars','curiosity.library'}:
        if not isinstance(v,list) and not (k=='curiosity.journals' and v is None):raise ValueError('Invalid list')
    elif k=='curiosity.libraryDate':
        if not isinstance(v,str):raise ValueError('Invalid date')
    elif not isinstance(v,dict) and not (k=='curiosity.dailyFive' and v is None):raise ValueError('Invalid object')
class Handler(dashboard.Handler):
    def authorized(self):
        if self.headers.get('Host')!=urlsplit(ORIGIN).netloc:
            self.reply(403,{'error':'Unexpected host'});return False
        if not secrets.compare_digest(self.headers.get('Authorization','').encode(),EXPECTED.encode()):
            self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Private Curiosity", charset="UTF-8"');self.send_header('Cache-Control','no-store');self.send_header('Content-Length','0');self.end_headers();time.sleep(.25);return False
        return True
    def do_GET(self):
        if self.path=='/healthz':self.reply(200,{'ok':True});return
        if not self.authorized():return
        if self.path=='/api/five/status':
            with STATE_LOCK:
                state=load();job=dict(JOB)
                if not job.get('report') and can_resume(state):
                    c=research_agent.read_checkpoint();job['report']={'categories':[v['report'] for v in c['categories'].values() if v.get('report')],'usage':c.get('usage',{})}
                self.reply(200,{'job':job,'resumable':can_resume(state),'edition':state['values'].get('curiosity.dailyFive'),'history':sorted(state['values'].get('curiosity.fiveHistory',{}),reverse=True),'revision':state['revs'].get('curiosity.dailyFive',0)})
            return
        if self.path=='/api/state':
            with STATE_LOCK:self.reply(200,load())
            return
        super().do_GET()
    def do_POST(self):
        if not self.authorized():return
        if self.headers.get('Origin')!=ORIGIN or self.headers.get('Content-Type')!='application/json':self.reply(403,{'error':'Same-origin JSON required'});return
        if self.path=='/api/five/generate':
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=2048:raise ValueError('Invalid request.')
                b=json.loads(self.rfile.read(n))
                if b.get('consent') is not True:raise ValueError('Explicit consent required for billed API calls and selected Notion excerpts.')
                start_job(b.get('replace'),engine=b.get('engine','research'),resume=b.get('resume') is True,preview=b.get('preview') is True);self.reply(202,{'ok':True})
            except (ValueError,TypeError,KeyError) as e:
                allowed={'No resumable research today.','Already generating.','Invalid replacement.','Connect Notion first.','Connect OpenAI first.','Explicit consent required for billed API calls and selected Notion excerpts.'}
                self.reply(400,{'error':str(e) if str(e) in allowed else 'Cannot start generation: invalid request.'})
            return
        if self.path not in {'/api/state/write','/api/state/import'}:return super().do_POST()
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=LIMIT:raise ValueError('Invalid backup size')
            b=json.loads(self.rfile.read(n))
            with STATE_LOCK:
                s=load()
                if self.path.endswith('/import'):
                    if set(s['values'])-{'curiosity.dailyFive'}:self.reply(409,{'error':'Cloud storage already contains preferences or reading history; import refused to avoid overwriting it.'});return
                    if b.get('format')!='curiosity-state-v1' or not isinstance(b.get('values'),dict):raise ValueError('Invalid backup format')
                    for k,v in b['values'].items():valid(k,v)
                    s={'values':b['values'],'revs':{k:1 for k in b['values']}};store(s);self.reply(200,{'ok':True});return
                k=b['key'];v=b['value'];valid(k,v);rev=s['revs'].get(k,0)
                if b['rev']!=rev:self.reply(409,{'error':'Conflicting change'});return
                s['values'][k]=v;s['revs'][k]=rev+1;store(s);self.reply(200,{'rev':rev+1})
        except (ValueError,KeyError,TypeError):self.reply(400,{'error':'Invalid or oversized state update'})
        except Exception:self.reply(500,{'error':'Storage unavailable'})
    def reply(self,*a,**kw):return super().reply(*a,**kw)
JOB={'running':False,'message':'','error':''}
def put(s,k,v):
    s['values'][k]=v;s['revs'][k]=s['revs'].get(k,0)+1
def edition_marker(s):
    return s['revs'].get('curiosity.dailyFive',0)
def can_resume(s):
    try:
        c=research_agent.read_checkpoint()
        return bool(c and c.get('version')==1 and c.get('day')==datetime.now(planning.TZ).date().isoformat() and c.get('edition_revision')==edition_marker(s) and len(c.get('picks',{}))<5 and any(x.get('candidates') for x in c.get('categories',{}).values()))
    except Exception: return False

def start_job(replace=None,automatic=False,engine='research',resume=False,preview=False):
    with STATE_LOCK:
        if engine not in ('research','legacy'):raise ValueError('Invalid engine.')
        if JOB['running']:raise ValueError('Already generating.')
        s=load();v=s['values'];old=v.get('curiosity.dailyFive') or {};day=datetime.now(planning.TZ).date().isoformat()
        if replace is not None and (type(replace) is not int or not 0<=replace<5 or old.get('engine') not in ('v3','v4','v5') or old.get('day')!=day):raise ValueError('Invalid replacement.')
        if preview and (resume or replace is not None or engine!='research'):raise ValueError('Invalid preview.')
        if resume and (replace is not None or engine!='research' or not can_resume(s)):raise ValueError('No resumable research today.')
        if not notion_local.TOKEN.exists():raise ValueError('Connect Notion first.')
        if not dashboard.intelligence.dispatch('status',{})['connected']:raise ValueError('Connect OpenAI first.')
        if automatic:
            config=v.get('curiosity.fiveConfig') or {}
            if config.get('digestConsent') is not True or config.get('cadence') not in ('weekly','twice') or datetime.now(planning.TZ).weekday() not in ([0] if config['cadence']=='weekly' else [0,3]) or config.get('attemptDay')==day or old.get('day')==day:return
            put(s,'curiosity.fiveConfig',{**config,'attemptDay':day});store(s)
        prior_checkpoint=research_agent.read_checkpoint() if resume else None
        JOB.update(running=True,message='Reading Notion research',error='',report=None)
    def progress(msg):
        with STATE_LOCK:JOB['message']=msg
    def run():
        try:
            rows=notion_local.rows();progress('Checking prior research references');refs=notion_local.reference_index(rows,day);result=research_agent.generate(rows,v,day,replace,progress,known_refs=refs,resume=resume,checkpoint=replace is None,edition_revision=edition_marker(s),preview=preview) if engine=='research' else recommendations.generate(rows,v,day,replace,progress,known_refs=refs)
            with STATE_LOCK:JOB['report']=result.get('report')
            if preview:
                with STATE_LOCK:JOB.update(message='Discovery and verification test finished; existing edition preserved.',error='; '.join(result['errors']))
                return
            progress('Saving edition')
            result['time']=datetime.now(planning.TZ).strftime('%I:%M %p ET')
            with STATE_LOCK:
                latest=load()
                if latest['revs'].get('curiosity.dailyFive',0)!=s['revs'].get('curiosity.dailyFive',0):raise ValueError('Edition changed during generation; no overwrite.')
                if replace is not None and not result['picks'][replace].get('a'):
                    JOB.update(message='; '.join(result['errors']) or 'No stronger replacement found; retained existing article.');return
                if not result['shown']:
                    JOB.update(error=('; '.join(result['errors']) if result['errors'] else 'No candidate cleared the quality threshold')+'; existing edition preserved.',message='');return
                if resume and result['shown']==old.get('shown'):
                    JOB.update(message='No additional qualifying articles; existing edition preserved.');return
                history=latest['values'].get('curiosity.fiveHistory') or {}
                if old.get('day') and old.get('picks') and replace is None and (not resume or not set(old.get('shown',[])).issubset({p['a']['id'] for p in (prior_checkpoint or {}).get('picks',{}).values()})):
                    key=old['day']; suffix=1
                    while key in history:
                        key=old['day']+'#'+str(suffix).zfill(3);suffix+=1
                    history[key]=old
                history={k:history[k] for k in sorted(history,reverse=True)[:30]}
                excluded=latest['values'].get('curiosity.fiveExcluded') or {}
                for snap in (old,result):
                    for p in snap.get('picks',[]):
                        if p and p.get('a'):excluded[p['a']['id']]=day
                put(latest,'curiosity.fiveExcluded',excluded);put(latest,'curiosity.fiveHistory',history);put(latest,'curiosity.dailyFive',result);store(latest)
                if engine=='research' and replace is None:
                    try:
                        c=research_agent.read_checkpoint();c['edition_revision']=edition_marker(latest);research_agent.save_checkpoint(c)
                    except Exception: pass  # edition already safely committed; resume disabled if revision differs
                JOB.update(message=('Partial edition saved · '+ '; '.join(result['errors'])) if result['errors'] else 'Edition ready')
        except Exception as e:
            with STATE_LOCK:
                stage=JOB['message']
                JOB.update(error=f'{stage}: {research_agent.diagnostic(e)}; existing edition preserved.',message='')
        finally:
            with STATE_LOCK:JOB['running']=False
    threading.Thread(target=run,daemon=True).start()
def worker():
    while True:
        now=datetime.now(planning.TZ)
        if (now.hour,now.minute)>=(4,45):
            try:start_job(automatic=True)
            except Exception:pass
        time.sleep(60)
if __name__=='__main__':
    threading.Thread(target=worker,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','10000'))),Handler).serve_forever()
