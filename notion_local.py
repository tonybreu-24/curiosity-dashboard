import json, os, urllib.request, urllib.error, uuid, re, time
from pathlib import Path
DATA='134dd2d1-3880-4513-8ad4-dfd07171ba19'
TOKEN=Path(os.environ['CURIOSITY_DATA'])/'.curiosity-notion-token'
def api(path,body=None,method=None):
    token=TOKEN.read_text().strip() if TOKEN.exists() else ''
    if not token: raise ValueError('Connect Notion in Settings first.')
    req=urllib.request.Request('https://api.notion.com/v1/'+path,data=json.dumps(body).encode() if body is not None else None,method=method,headers={'Authorization':'Bearer '+token,'Notion-Version':'2025-09-03','Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=30) as f:return json.load(f)
    except urllib.error.HTTPError as e: raise ValueError('Notion returned HTTP '+str(e.code)+'. Check integration access and permissions.') from None

def rt(s):return [{'type':'text','text':{'content':s[i:i+1900]}} for i in range(0,len(s),1900)]
def plain(p,k):return ''.join(x.get('plain_text','') for x in p.get(k,{}).get('title' if k=='Page' else 'rich_text',[]))
def rows():
    out=[]; cursor=None
    while True:
        b={'page_size':100};
        if cursor:b['start_cursor']=cursor
        r=api('data_sources/'+DATA+'/query',b)
        for p in r['results']:
            props=p['properties'];out.append({'id':p['id'],'url':p['url'],'title':plain(props,'Page'),'finding':plain(props,'Key finding'),'done':props.get('Done',{}).get('checkbox',False) or (props.get('Status',{}).get('status') or {}).get('name')=='Done','link':props.get('Link',{}).get('url'),'status':(props.get('Status',{}).get('status') or {}).get('name'),'researched':(props.get('Last researched',{}).get('date') or {}).get('start'),'posted':(props.get('Date Posted',{}).get('date') or {}).get('start'),'literature_update':plain(props,'Literature update'),'research_notes':props.get('Research Notes',{}).get('url'),'idea':plain(props,'Idea'),'active_research':props.get('Active Research',{}).get('checkbox',False),'published_excerpt':plain(props,'Published excerpt'),'excerpt_source':props.get('Excerpt source',{}).get('url')})
        if not r.get('has_more'):return out
        cursor=r['next_cursor'];time.sleep(.35)
def dispatch(action,b):
    if action=='connect':
        token=b['token'].strip()
        if not re.fullmatch(r'(ntn_|secret_)[A-Za-z0-9_-]+',token):raise ValueError('Invalid token format.')
        fd=os.open(TOKEN,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as f:f.write(token)
        os.chmod(TOKEN,0o600)
        return {'name':api('data_sources/'+DATA).get('object')}
    if action=='ideas':return {'ideas':rows()}
    if action not in ('create','update'):raise ValueError('Unknown action')
    pmid=str(b['pmid']);title=b['title'].strip();note=b.get('note','').strip()
    if not re.fullmatch(r'\d{1,12}',pmid) or not title or len(title)>1900 or len(note)>10000:raise ValueError('Invalid article or note.')
    url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/'
    if action=='create':
        existing=api('data_sources/'+DATA+'/query',{'filter':{'property':'Link','url':{'equals':url}},'page_size':1})['results']
        if existing:return {'url':existing[0]['url'],'duplicate':True}
        props={'Page':{'title':rt(title)},'Link':{'url':url},'Status':{'status':{'name':'Not started'}}}
        if note:props['Idea']={'rich_text':rt(note)}
        p=api('pages',{'parent':{'type':'data_source_id','data_source_id':DATA},'properties':props});return {'url':p['url']}
    pid=str(uuid.UUID(b['id']));p=api('pages/'+pid)
    if p.get('parent',{}).get('data_source_id')!=DATA:raise ValueError('Selected page is not in Ideas.')
    content='Literature update: '+title+'\n'+url+('\n'+note if note else '')
    api('blocks/'+pid+'/children',{'children':[{'object':'block','type':'paragraph','paragraph':{'rich_text':rt(content)}}]},'PATCH')
    return {'url':p['url']}

# Bounded local-only reference scan; raw research block text never sent to the AI.
def reference_index(rows,day):
    import recommendations as rec
    active,completed=rec.contexts(rows,day)
    ids=list(dict.fromkeys(x['id'] for x in active[:4]+completed[:8]))
    pmids=set();dois=set();checked=errors=0
    for pid in ids:
        try:
            blocks=api('blocks/'+str(uuid.UUID(pid))+'/children?page_size=100').get('results',[])
            for b in blocks:
                data=b.get(b.get('type',''),{}); text=[]
                for t in data.get('rich_text',[]):
                    text.extend([t.get('plain_text',''),t.get('href') or ''])
                text.append(data.get('url') or '')
                p,d=rec.references(' '.join(str(x) for x in text));pmids.update(p);dois.update(d)
            checked+=1
        except Exception:errors+=1
        time.sleep(.35)
    return {'pmids':sorted(pmids),'dois':sorted(dois),'checked':checked,'errors':errors}
