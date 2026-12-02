#!/usr/bin/env python3
import os, json, time, threading, webbrowser, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import date
import notion_local, planning, intelligence
ROOT=Path(__file__).resolve().parent
CACHE={}; LOCK=threading.Lock()
JOURNALS={'NEJM':'N Engl J Med','JAMA':'JAMA','Annals':'Ann Intern Med','JAMA IM':'JAMA Intern Med','JHM':'J Hosp Med','BMJ':'BMJ','Lancet':'Lancet','Medical Ethics':'J Med Ethics','Journal of Physiology':'J Physiol','Journal of Applied Physiology':'J Appl Physiol (1985)','Chest':'Chest','AJRCCM':'Am J Respir Crit Care Med','Nature Communications':'Nat Commun','Science':'Science','Cell':'Cell','Journal of Experimental Biology':'J Exp Biol'}
DEFAULT_JOURNALS=list(JOURNALS)[:8]
TOPICS={'Air hunger':'(dyspnea OR "air hunger") AND (hypoxia OR hypercapnia)','Capacity & surrogates':'("decision making capacity" OR "surrogate decision making") AND (medicine OR ethics)','IV iron':'intravenous iron AND hypophosphatemia','Ferritin':'glycosylated ferritin','Food coma':'postprandial somnolence','Resilience':'human physiology AND (adaptation OR resilience)'}
BASE='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
def get(endpoint,params):
    params={'tool':'curiosity_dashboard','db':'pubmed',**params}
    req=urllib.request.Request(BASE+endpoint+'?'+urllib.parse.urlencode(params),headers={'User-Agent':'CuriosityDashboard/0.4'})
    with urllib.request.urlopen(req,timeout=25) as f:return f.read()
def papers(q,days,limit=100,publication=False):
    key=(q,days,limit,publication)
    with LOCK:
        if key in CACHE and time.time()-CACHE[key][0]<900:return CACHE[key][1]
        params={'term':q,'retmode':'json','sort':'pub date' if days else 'relevance','retmax':limit}
        if days is not None:params.update(reldate=days,datetype='pdat' if publication else 'edat')
        ids=json.loads(get('esearch.fcgi',params))['esearchresult']['idlist']
        if not ids:return []
        time.sleep(.4)
        out=parse_papers(get('efetch.fcgi',{'id':','.join(ids),'retmode':'xml'}))
        CACHE[key]=(time.time(),out);return out

def parse_papers(xml):
    root=ET.fromstring(xml);out=[]

    for p in root.findall('PubmedArticle'):
        a=p.find('MedlineCitation/Article'); pmid=p.findtext('MedlineCitation/PMID');
        if a is None:continue
        title=''.join(a.find('ArticleTitle').itertext()) if a.find('ArticleTitle') is not None else '(Untitled)'
        abstract='\n'.join((x.attrib.get('Label','')+': ' if x.attrib.get('Label') else '')+''.join(x.itertext()) for x in a.findall('Abstract/AbstractText'))
        dt=a.find('ArticleDate'); dt=dt if dt is not None else a.find('Journal/JournalIssue/PubDate')
        published=' '.join(v for v in [dt.findtext('Year'),dt.findtext('Month'),dt.findtext('Day'),dt.findtext('MedlineDate')] if v) if dt is not None else ''
        issue_node=a.find('Journal/JournalIssue'); issue_date=issue_node.find('PubDate') if issue_node is not None else None
        issue_parts={k:issue_date.findtext(k) or '' for k in ('Year','Month','Day','MedlineDate','Season')} if issue_date is not None else {}
        issue_info={'volume':a.findtext('Journal/JournalIssue/Volume') or '', 'number':a.findtext('Journal/JournalIssue/Issue') or '', 'date':' '.join(v for v in issue_parts.values() if v), 'year':issue_parts.get('Year','') or (issue_parts.get('MedlineDate','')[:4] if issue_parts.get('MedlineDate','')[:4].isdigit() else '')}
        out.append({'id':pmid,'doi':next((x.text for x in p.findall('PubmedData/ArticleIdList/ArticleId') if x.get('IdType')=='doi'),''),'authors':[(', '.join(filter(None,[x.findtext('LastName'),x.findtext('ForeName')])) or x.findtext('CollectiveName') or '') for x in a.findall('AuthorList/Author')],'title':title,'journal':a.findtext('Journal/ISOAbbreviation') or a.findtext('Journal/Title'),'date':published,'abstract':abstract,'issue':issue_info,'pages':a.findtext('Pagination/MedlinePgn') or '','types':[x.text for x in a.findall('PublicationTypeList/PublicationType')]})
    return out

# Issue browser: metadata only; no OpenAI calls. All requests use configured journals.
import re
from calendar import month_abbr
ISSUE_CACHE={}
ISSUE_LOCK=LOCK
ISSUE_TTL=3600

def journal_term(name):
    if name not in JOURNALS: raise ValueError('Unknown journal')
    return '"'+JOURNALS[name]+'"[ta]'

def issue_key(a):
    i=a.get('issue',{})
    if not i.get('volume') or not i.get('number') or not i.get('year'):return None
    return (i['year'],i['volume'],i['number'])

def issue_sort(i):
    # Issue dates, not electronic-first dates. Numeric volume/issue breaks ties.
    parts=re.findall(r'[A-Za-z]+|\d+',i.get('date',''))
    months={m.lower():n for n,m in enumerate(month_abbr) if m}
    month=next((months[p[:3].lower()] for p in parts if p[:3].lower() in months),0)
    day=next((int(p) for p in parts[1:] if p.isdigit() and 1<=int(p)<=31),0)
    num=lambda x:int(re.match(r'\d+',x).group()) if re.match(r'\d+',x) else 0
    return (int(i['year']) if i['year'].isdigit() else 0,month,day,num(i['volume']),num(i['number']),i['number'])

def issue_list(name):
    term=journal_term(name); key=('issues',name)
    with ISSUE_LOCK:
        if key in ISSUE_CACHE and time.time()-ISSUE_CACHE[key][0]<ISSUE_TTL:return ISSUE_CACHE[key][1]
        # Use publication-date window rather than the Entrez indexing date. Sample enough recent records for weekly journals.
        ids=json.loads(get('esearch.fcgi',{'term':term,'reldate':180,'datetype':'pdat','sort':'pub date','retmode':'json','retmax':400}))['esearchresult']['idlist']
        groups={}
        for offset in range(0,len(ids),100):
            time.sleep(.4);batch=parse_papers(get('efetch.fcgi',{'id':','.join(ids[offset:offset+100]),'retmode':'xml'}))
            for a in batch:
                k=issue_key(a)
                if k and k not in groups:groups[k]=a['issue']
        value={'issues':sorted(groups.values(),key=issue_sort,reverse=True)[:12],'sampled':len(ids),'window_days':180,'sample_limit':400}
        ISSUE_CACHE[key]=(time.time(),value);return value

def issue_contents(name,year,volume,number):
    term=journal_term(name)
    if not re.fullmatch(r'[0-9]{4}',year) or not all(re.fullmatch(r'[A-Za-z0-9 .()/+-]{1,40}',v) for v in (volume,number)):raise ValueError('Invalid issue')
    key=('toc',name,year,volume,number)
    with ISSUE_LOCK:
        if key in ISSUE_CACHE and time.time()-ISSUE_CACHE[key][0]<ISSUE_TTL:return ISSUE_CACHE[key][1]
        # PubMed has volume and issue search fields. Filter by authoritative issue-year metadata after retrieval.
        query=f'{term} AND "{volume}"[vi] AND "{number}"[ip]'
        r=json.loads(get('esearch.fcgi',{'term':query,'retmode':'json','retmax':300}))['esearchresult'];ids=r['idlist'];out=[]
        for offset in range(0,len(ids),100):
            time.sleep(.4);out.extend(a for a in parse_papers(get('efetch.fcgi',{'id':','.join(ids[offset:offset+100]),'retmode':'xml'})) if issue_key(a)==(year,volume,number))
        def page_order(a):
            m=re.search(r'\d+',a.get('pages',''));return (not bool(m),int(m.group()) if m else 0,a['title'])
        value={'papers':sorted(out,key=page_order),'query':query,'truncated':int(r.get('count',len(ids)))>len(ids),'limit':300}
        ISSUE_CACHE[key]=(time.time(),value);return value

class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if self.path.startswith("/oauth/google"): return
        return
    def do_POST(self):
        if self.headers.get('Host')!=urllib.parse.urlsplit(os.environ['CURIOSITY_ORIGIN']).netloc or self.headers.get('Origin')!=os.environ['CURIOSITY_ORIGIN'] or self.headers.get('Content-Type')!='application/json':
            self.reply(403,{'error':'Same-origin dashboard requests only'});return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=50000:raise ValueError('Invalid request size')
            body=json.loads(self.rfile.read(n))
            if self.path.startswith('/api/planning/'): self.reply(200,planning.dispatch(self.path.removeprefix('/api/planning/'),body))
            elif self.path.startswith('/api/intelligence/'): self.reply(200,intelligence.dispatch(self.path.removeprefix('/api/intelligence/'),body))
            elif self.path.startswith('/api/notion/'): self.reply(200,notion_local.dispatch(self.path.removeprefix('/api/notion/'),body))
            else: self.reply(404,{'error':'Not found'})
        except Exception as e:self.reply(400,{'error':str(e)})
    def do_GET(self):
        u=urllib.parse.urlsplit(self.path)
        if self.headers.get('Host')!=urllib.parse.urlsplit(os.environ['CURIOSITY_ORIGIN']).netloc:self.reply(403,{'error':'Unexpected host'});return
        if u.path=='/oauth/google':
            try:planning.callback(urllib.parse.parse_qs(u.query));message='Google Calendar connected. Return to the dashboard and refresh.'
            except Exception:message='Google authorization failed or expired. Retry in Settings.'
            self.reply(200,('<html><meta charset=utf-8><p>'+message+'</p><a href="/">Open dashboard</a></html>').encode(),'text/html; charset=utf-8');return
        if u.path=='/':self.reply(200,(ROOT/'index.html').read_bytes(),'text/html; charset=utf-8');return
        if u.path=='/api/config':self.reply(200,{'journals':JOURNALS,'default_journals':DEFAULT_JOURNALS,'topics':TOPICS,'date':__import__('datetime').datetime.now(planning.TZ).date().isoformat()});return
        if u.path in ('/api/journals/issues','/api/journals/toc'):
            try:
                p=urllib.parse.parse_qs(u.query); name=p.get('journal',[''])[0]
                result=issue_list(name) if u.path.endswith('/issues') else issue_contents(name,*[p.get(k,[''])[0] for k in ('year','volume','number')]);self.reply(200,result)
            except ValueError as e:self.reply(400,{'error':str(e)})
            except Exception:self.reply(502,{'error':'PubMed issue data unavailable. Please retry later.'})
            return
        if u.path=='/api/papers':
            p=urllib.parse.parse_qs(u.query);q=p.get('q',[''])[0].strip()
            try:
                days=int(p.get('days',['7'])[0]); assert 1<=days<=365 and 0<len(q)<=1000
                self.reply(200,{'papers':papers(q,days),'retrieved':time.strftime('%Y-%m-%d %H:%M')})
            except Exception as e:self.reply(502,{'error':str(e)})
            return
        self.reply(404,{'error':'Not found'})
    def reply(self,status,data,kind='application/json; charset=utf-8'):
        if not isinstance(data,bytes):data=json.dumps(data).encode()
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");self.end_headers();self.wfile.write(data)
