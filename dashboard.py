#!/usr/bin/env python3
import os, json, time, threading, webbrowser, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import date
import notion_local, planning, intelligence
ROOT=Path(__file__).resolve().parent
CACHE={}; LOCK=threading.Lock()
JOURNALS={'NEJM':'N Engl J Med','JAMA':'JAMA','Annals':'Ann Intern Med','JAMA IM':'JAMA Intern Med','JHM':'J Hosp Med','BMJ':'BMJ','Lancet':'Lancet','Medical Ethics':'J Med Ethics'}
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
        root=ET.fromstring(get('efetch.fcgi',{'id':','.join(ids),'retmode':'xml'})); out=[]
        for p in root.findall('PubmedArticle'):
            a=p.find('MedlineCitation/Article'); pmid=p.findtext('MedlineCitation/PMID');
            if a is None:continue
            title=''.join(a.find('ArticleTitle').itertext()) if a.find('ArticleTitle') is not None else '(Untitled)'
            abstract='\n'.join((x.attrib.get('Label','')+': ' if x.attrib.get('Label') else '')+''.join(x.itertext()) for x in a.findall('Abstract/AbstractText'))
            dt=a.find('ArticleDate'); dt=dt if dt is not None else a.find('Journal/JournalIssue/PubDate')
            published=' '.join(v for v in [dt.findtext('Year'),dt.findtext('Month'),dt.findtext('Day'),dt.findtext('MedlineDate')] if v) if dt is not None else ''
            out.append({'id':pmid,'doi':next((x.text for x in p.findall('PubmedData/ArticleIdList/ArticleId') if x.get('IdType')=='doi'),''),'authors':[(', '.join(filter(None,[x.findtext('LastName'),x.findtext('ForeName')])) or x.findtext('CollectiveName') or '') for x in a.findall('AuthorList/Author')],'title':title,'journal':a.findtext('Journal/ISOAbbreviation') or a.findtext('Journal/Title'),'date':published,'abstract':abstract,'types':[x.text for x in a.findall('PublicationTypeList/PublicationType')]})
        CACHE[key]=(time.time(),out);return out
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
        if u.path=='/api/config':self.reply(200,{'journals':JOURNALS,'topics':TOPICS,'date':__import__('datetime').datetime.now(planning.TZ).date().isoformat()});return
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
