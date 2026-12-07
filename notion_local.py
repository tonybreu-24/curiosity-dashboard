import json, os, urllib.request, urllib.error, urllib.parse, uuid, re, time, tempfile
from pathlib import Path
from book_highlights import BookSync
BOOKS = BookSync()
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
            props=p['properties'];out.append({'id':p['id'],'last_edited_time':p.get('last_edited_time'),'url':p['url'],'title':plain(props,'Page'),'finding':plain(props,'Key finding'),'done':props.get('Done',{}).get('checkbox',False) or (props.get('Status',{}).get('status') or {}).get('name')=='Done','link':props.get('Link',{}).get('url'),'status':(props.get('Status',{}).get('status') or {}).get('name'),'researched':(props.get('Last researched',{}).get('date') or {}).get('start'),'posted':(props.get('Date Posted',{}).get('date') or {}).get('start'),'literature_update':plain(props,'Literature update'),'research_notes':props.get('Research Notes',{}).get('url'),'idea':plain(props,'Idea'),'active_research':props.get('Active Research',{}).get('checkbox',False),'published_excerpt':plain(props,'Published excerpt'),'excerpt_source':props.get('Excerpt source',{}).get('url')})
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
    if action=='books':
        token=TOKEN.read_text().strip() if TOKEN.exists() else ''
        if not token:raise ValueError('Connect Notion in Settings first.')
        return BOOKS.status(token)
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
    path=TOKEN.parent/'research-reference-index-v2.json'
    try: cache=json.loads(path.read_text())
    except (OSError,ValueError): cache={}
    live={r['id']:r for r in rows}; cache={k:v for k,v in cache.items() if k in live}
    def stale(r):
        entry=cache.get(r['id'],{})
        return not entry or entry.get('edited')!=r.get('last_edited_time') or time.time()-entry.get('scanned',0)>7*86400
    pending=sorted((r for r in rows if stale(r)),key=lambda r:(r['id'] in cache,not r.get('active_research'),not r.get('done')))
    checked=errors=0; requests=0
    for r in pending[:40]:
        if requests>=80: break
        try:
            queue=[str(uuid.UUID(r['id']))]; pmids=set(); dois=set(); titles=set()
            while queue:
                bid=queue.pop(); cursor=None
                while True:
                    if requests>=80: raise RuntimeError('scan limit')
                    requests+=1; time.sleep(.35)
                    data=api('blocks/'+bid+'/children?page_size=100'+('&start_cursor='+urllib.parse.quote(cursor) if cursor else ''))
                    for b in data.get('results',[]):
                        typ=b.get('type'); d=b.get(typ,{})
                        parts=d.get('rich_text',[]); plain=''.join(t.get('plain_text','') for t in parts)
                        text=' '.join([plain,str(d.get('url') or ''),*(str(t.get('href') or '') for t in parts)])
                        p,ds=rec.references(text); pmids.update(p); dois.update(ds)
                        if p or ds:
                            for line in plain.splitlines():
                                if line.lower().startswith('title:'): titles.add(line[6:].strip())
                        if b.get('has_children') and typ not in ('child_page','child_database'): queue.append(b['id'])
                    if not data.get('has_more'): break
                    cursor=data['next_cursor']
            cache[r['id']]={'edited':r.get('last_edited_time'),'scanned':time.time(),'pmids':sorted(pmids),'dois':sorted(dois),'titles':sorted(titles)}; checked+=1
        except Exception: errors+=1
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='reference-')
    try:
        with os.fdopen(fd,'w') as f: json.dump(cache,f)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return {**{k:sorted({x for v in cache.values() for x in v.get(k,[])}) for k in ('pmids','dois','titles')},'checked':checked,'errors':errors,'cached_pages':len(cache),'total_pages':len(rows)}
