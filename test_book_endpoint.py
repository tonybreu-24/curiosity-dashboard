"""Offline HTTP integration test of the actual authenticated hosted route."""
import http.client, json, threading, time, unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import test_recommendations  # sets isolated test-only environment before host import
import host, notion_local
from book_highlights import BookSync

class EndpointTests(unittest.TestCase):
    def test_endpoint_auth_and_pending(self):
        release=threading.Event(); calls=[]
        class Adapter:
            def snapshot(self, token):
                calls.append(token)
                if not release.wait(5):raise RuntimeError('test timeout')
                return {'highlights':[{'id':'fixture'}],'synced_at':'fixture','stale':False}
        with TemporaryDirectory() as d:
            token=Path(d)/'token'; token.write_text('test-only-token')
            svc=BookSync(factory=Adapter)
            with patch.object(notion_local,'TOKEN',token),patch.object(notion_local,'BOOKS',svc):
                server=host.ThreadingHTTPServer(('127.0.0.1',0),host.Handler)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                def post(auth=True,origin=host.ORIGIN):
                    conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
                    headers={'Host':'example.invalid','Origin':origin,'Content-Type':'application/json'}
                    if auth:headers['Authorization']=host.EXPECTED
                    try:
                        conn.request('POST','/api/notion/books','{}',headers);r=conn.getresponse();raw=r.read()
                        return r.status,json.loads(raw) if raw else {},r.getheader('Cache-Control')
                    finally:conn.close()
                try:
                    self.assertEqual(post(False)[0],401)
                    self.assertEqual(post(origin='https://other.invalid')[0],403)
                    self.assertEqual(calls,[])
                    code,body,cache=post();self.assertEqual(code,200);self.assertTrue(body['pending']);self.assertEqual(cache,'no-store')
                    self.assertTrue(post()[1]['pending']);release.set()
                    for _ in range(100):
                        code,body,_=post()
                        if not body.get('pending'):break
                        time.sleep(.01)
                    self.assertEqual(code,200);self.assertEqual(body['highlights'],[{'id':'fixture'}]);self.assertEqual(calls,['test-only-token'])
                    token.unlink();self.assertEqual(post()[0],400)
                finally:
                    release.set();server.shutdown();server.server_close();thread.join()

    def test_token_change_does_not_leak_old_snapshot(self):
        class Adapter:
            def snapshot(self,token):return {'highlights':[{'id':token}]}
        svc=BookSync(factory=Adapter)
        for token in ['first','second']:
            response=svc.status(token)
            self.assertTrue(response['pending']);self.assertNotIn('highlights',response)
            for _ in range(100):
                response=svc.status(token)
                if not response.get('pending'):break
                time.sleep(.01)
            self.assertEqual(response['highlights'],[{'id':token}])

if __name__=='__main__':unittest.main()
