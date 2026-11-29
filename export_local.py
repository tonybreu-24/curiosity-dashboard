"""Temporary loopback page with the same origin as version 1.4; reads only browser storage."""
from http.server import HTTPServer,BaseHTTPRequestHandler
import webbrowser,threading
PAGE=b'''<!doctype html><meta charset="utf-8"><title>Curiosity backup</title><h1>Export local reading data</h1><p>Use the same browser/profile as your local dashboard. This exports reading history and preferences, not integration credentials.</p><button id="export">Download backup</button><p id="status"></p><script>document.getElementById('export').onclick=()=>{let keys=['saved','seen','readMeta','feedback','journals','calendars','dailyFive','library','libraryDate','todoAdded'];let values={};try{for(let k of keys){let key='curiosity.'+k;let v=localStorage.getItem(key);if(v!==null)values[key]=JSON.parse(v)}let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify({format:'curiosity-state-v1',values},null,2)],{type:'application/json'}));a.download='curiosity-local-backup.json';a.click();document.getElementById('status').textContent='Exported '+Object.keys(values).length+' settings. Keep backup private.'}catch(e){document.getElementById('status').textContent=e.message}}</script>'''
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get('Host')!='127.0.0.1:8765' or self.path!='/':self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('X-Frame-Options','DENY');self.end_headers();self.wfile.write(PAGE)
if __name__=='__main__':
    s=HTTPServer(('127.0.0.1',8765),H);print('Open http://127.0.0.1:8765 in your usual browser. Control+C after export.');threading.Timer(.5,lambda:webbrowser.open('http://127.0.0.1:8765')).start();s.serve_forever()
