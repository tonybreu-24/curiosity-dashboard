import json, os, time, secrets, hashlib, base64, urllib.request, urllib.parse, urllib.error, threading
from pathlib import Path
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
HOME=Path(os.environ['CURIOSITY_DATA']); TODO=HOME/'.curiosity-todoist-token'; GOOGLE=HOME/'.curiosity-google.json'; REDIRECT=os.environ['CURIOSITY_ORIGIN']+'/oauth/google'; PENDING={}; LOCK=threading.RLock()
TZ=ZoneInfo('America/New_York')
def store(path,value):
    tmp=path.with_name(path.name+'.tmp'); fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f:f.write(value)
    os.chmod(tmp,0o600); os.replace(tmp,path)
def request(url,token=None,body=None,form=None,method=None):
    headers={'Accept':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    data=None
    if body is not None:headers['Content-Type']='application/json';data=json.dumps(body).encode()
    if form is not None:headers['Content-Type']='application/x-www-form-urlencoded';data=urllib.parse.urlencode(form).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers,method=method),timeout=25) as r:
            raw=r.read();return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:raise ValueError('Provider returned HTTP '+str(e.code)+'; check authorization and permissions.') from None

def todo(path,token=None,**kw):
    token=token or (TODO.read_text().strip() if TODO.exists() else '')
    if not token:raise ValueError('Connect Todoist in Settings.')
    return request('https://api.todoist.com/api/v1/'+path,token,**kw)
def todo_pages(path):
    rows=[];cursor=None
    while True:
        r=todo(path+'?'+urllib.parse.urlencode({'limit':100,**({'cursor':cursor} if cursor else {})}));rows+=r['results'];cursor=r.get('next_cursor')
        if not cursor:return rows

def google_config():
    if not GOOGLE.exists():raise ValueError('Connect Google Calendar in Settings.')
    return json.loads(GOOGLE.read_text())
def begin(b):
    c=b['credentials'].get('web',{}); cid=c.get('client_id','');secret=c.get('client_secret','')
    if not cid.endswith('.apps.googleusercontent.com') or not secret:raise ValueError('Upload the Google Web application OAuth JSON file.')
    state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    with LOCK:
        PENDING.clear();PENDING[state]=(time.time(),cid,secret,verifier)
    return {'url':'https://accounts.google.com/o/oauth2/v2/auth?'+urllib.parse.urlencode(dict(client_id=cid,redirect_uri=REDIRECT,response_type='code',scope='https://www.googleapis.com/auth/calendar.readonly',access_type='offline',prompt='consent',state=state,code_challenge=challenge,code_challenge_method='S256'))}
def callback(q):
    with LOCK:pending=PENDING.pop(q.get('state',[''])[0],None)
    if not pending or time.time()-pending[0]>600 or 'code' not in q:raise ValueError('Authorization cancelled or expired. Retry in Settings.')
    _,cid,secret,verifier=pending
    r=request('https://oauth2.googleapis.com/token',form=dict(client_id=cid,client_secret=secret,code=q['code'][0],code_verifier=verifier,redirect_uri=REDIRECT,grant_type='authorization_code'))
    if not r.get('refresh_token'):raise ValueError('No refresh token returned. Retry authorization.')
    store(GOOGLE,json.dumps(dict(client_id=cid,client_secret=secret,refresh_token=r['refresh_token'],access_token=r['access_token'],expires=time.time()+r.get('expires_in',3600))))
def access():
    with LOCK:
        c=google_config()
        if c.get('expires',0)<time.time()+60:
            r=request('https://oauth2.googleapis.com/token',form=dict(client_id=c['client_id'],client_secret=c['client_secret'],refresh_token=c['refresh_token'],grant_type='refresh_token'));c.update(access_token=r['access_token'],expires=time.time()+r.get('expires_in',3600));store(GOOGLE,json.dumps(c))
        return c['access_token']
def gpages(path,params):
    out=[];token=access();page=None
    while True:
        r=request('https://www.googleapis.com/calendar/v3/'+path+'?'+urllib.parse.urlencode({**params,**({'pageToken':page} if page else {})}),token);out+=r.get('items',[]);page=r.get('nextPageToken')
        if not page:return out

READ_PROJECT='6gFRGFmR2vfxH6v7'
def article_task(b):
    pmid=str(b.get('id',''))
    if not pmid.isascii() or not pmid.isdigit():raise ValueError('Invalid PMID.')
    title=str(b.get('title','')).strip()
    if not title:raise ValueError('Article title required.')
    url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/'
    description='\n'.join(filter(None,[', '.join(b.get('authors') or []),str(b.get('journal') or ''),str(b.get('date') or '')]))[:4500]+'\n'+url
    import re
    with LOCK:
        for task in todo_pages('tasks'):
            if task.get('project_id')==READ_PROJECT and re.search(r'pubmed\.ncbi\.nlm\.nih\.gov/'+pmid+r'(?![0-9])',task.get('description') or '',re.I):
                return {'duplicate':True,'id':task.get('id')}
        task=todo('tasks',body={'content':title[:500],'description':description,'project_id':READ_PROJECT,'priority':1})
        return {'duplicate':False,'id':task.get('id')}

def dispatch(action,b):
    if action=='article-task':return article_task(b)
    if action=='status':return {'todoist':TODO.exists(),'google':GOOGLE.exists()}
    if action=='todo-connect':
        token=b['token'].strip();todo('projects?limit=1',token);store(TODO,token);return {'ok':True}
    if action=='tasks':
        rows=todo_pages('tasks'); projects=todo_pages('projects');return {'tasks':rows,'projects':projects}
    if action=='task-create':
        title=b['content'].strip();due=b.get('due_date','');project=b.get('project_id','');priority=int(b.get('priority',1))
        if not title or len(title)>500 or priority not in range(1,5):raise ValueError('Invalid task.')
        data={'content':title,'priority':priority,'description':b.get('description','')[:5000]}
        if due:date.fromisoformat(due);data['due_date']=due
        if project:data['project_id']=project
        return todo('tasks',body=data)
    if action=='task-close':return todo('tasks/'+urllib.parse.quote(str(b['id']),safe='')+'/close',method='POST')
    if action=='google-begin':return begin(b)
    if action=='calendars':return {'calendars':gpages('users/me/calendarList',{'maxResults':250})}
    if action=='events':
        now=datetime.now(TZ);start=now.replace(hour=0,minute=0,second=0,microsecond=0);end=start+timedelta(days=1);ids=b.get('ids',['primary']);out=[]
        if not isinstance(ids,list) or len(ids)>30:raise ValueError('Choose up to 30 calendars.')
        for cid in ids:
            rows=gpages('calendars/'+urllib.parse.quote(cid,safe='')+'/events',dict(timeMin=start.isoformat(),timeMax=end.isoformat(),singleEvents='true',orderBy='startTime',maxResults=250,timeZone='America/New_York'))
            out.extend(dict(e,calendar_id=cid) for e in rows if e.get('status')!='cancelled')
        return {'events':sorted(out,key=lambda e:e['start'].get('dateTime',e['start'].get('date','')))}
    if action=='disconnect':
        path={'google':GOOGLE,'todoist':TODO}[b['service']];path.unlink(missing_ok=True);return {'ok':True}
    raise ValueError('Unknown planning action')
