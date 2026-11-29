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
import dashboard, planning, notion_local
KEYS={'curiosity.saved','curiosity.seen','curiosity.readMeta','curiosity.feedback','curiosity.journals','curiosity.calendars','curiosity.dailyFive','curiosity.library','curiosity.libraryDate','curiosity.todoAdded'}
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
        if self.path=='/api/state':
            with STATE_LOCK:self.reply(200,load())
            return
        super().do_GET()
    def do_POST(self):
        if not self.authorized():return
        if self.headers.get('Origin')!=ORIGIN or self.headers.get('Content-Type')!='application/json':self.reply(403,{'error':'Same-origin JSON required'});return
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
SPECS=[
 '(randomized controlled trial[pt] OR practice guideline[pt] OR systematic review[pt]) AND (hospital OR inpatient OR acute care OR sepsis OR thrombosis OR heart failure OR pneumonia)',
 '(physiology OR homeostasis OR physiological adaptation OR dyspnea OR hypercapnia) AND humans[mh]',
 '(clinical ethics OR medical ethics OR decision making capacity OR surrogate decision making OR informed consent)',None,
 '(comparative physiology OR evolutionary biology OR neuroscience OR animal adaptation OR extreme environments) AND (journal article[pt])']
def prepare():
    now=datetime.now(planning.TZ);day=now.date().isoformat()
    if (now.hour,now.minute)<(4,45):return
    with STATE_LOCK:s=load()
    v=s['values']; old=v.get('curiosity.dailyFive') or {}
    # no automated writes on pristine account, allowing import before connecting
    if not v or old.get('day')==day or not notion_local.TOKEN.exists():return
    portfolio=notion_local.rows(); subs=v.get('curiosity.journals') or list(dashboard.JOURNALS)
    jq=' OR '.join('"'+j+'"[jour]' for k,j in dashboard.JOURNALS.items() if k in subs)
    q4='('+jq+') OR ('+' OR '.join('('+t+')' for t in dashboard.TOPICS.values())+')'
    pools=[dashboard.papers(q or q4,7) for q in SPECS]
    # warm the journal feed too; an error here should not block five
    try:dashboard.papers(jq,7)
    except Exception:pass
    payload={'portfolio':portfolio,'seen':v.get('curiosity.seen',{}),'feedback':v.get('curiosity.feedback',{}),'pools':pools}
    picks=json.loads(subprocess.run(['node',str(dashboard.ROOT/'select-five.js')],input=json.dumps(payload),text=True,capture_output=True,check=True,timeout=45).stdout)
    next={'day':day,'time':now.strftime('%I:%M %p ET'),'errors':[],'picks':picks,'shown':[p['a']['id'] for p in picks if p['a']],'refreshNote':'Prepared automatically on server'}
    with STATE_LOCK:
        current=load()
        if current['revs']!=s['revs']:return # retry, never overwrite new feedback or a manual selection
        current['values']['curiosity.dailyFive']=next;current['revs']['curiosity.dailyFive']=current['revs'].get('curiosity.dailyFive',0)+1;store(current)
    print('Daily Five prepared for '+day,flush=True)
def worker():
    while True:
        try:prepare()
        except Exception:print('Daily Five preparation incomplete; will retry.',flush=True)
        time.sleep(900)
if __name__=='__main__':
    threading.Thread(target=worker,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','10000'))),Handler).serve_forever()
