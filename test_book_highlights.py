import unittest
from book_highlights import BookHighlights, extract_highlight

def run(text,href=None): return {'plain_text':text,'href':href}
def p(id,stamp='1'):
    return {'id':id,'last_edited_time':stamp,'url':'https://www.notion.so/'+id,'properties':{'Title':{'type':'title','title':[run('Example Book')]},'Author':{'type':'rich_text','rich_text':[run('Example Author')]},'Reading History':{'relation':[{'id':'history'}]}}}
def block(id='b'):
    return {'id':id,'type':'paragraph','paragraph':{'rich_text':[run('A verified highlight. ('),run('Location 12','https://readwise.io/to_kindle?location=12'),run(')')]}}
class Tests(unittest.TestCase):
    def test_extract(self):
        x=extract_highlight(p('a'),block());self.assertEqual(x['text'],'A verified highlight.');self.assertEqual(x['location'],'Location 12');self.assertEqual(x['reading_url'],'https://www.notion.so/history')
        self.assertIsNone(extract_highlight(p('a'),{'type':'paragraph','paragraph':{'rich_text':[run('Personal note')]}}))
    def test_marker_variants(self):
        for runs in ([run('A quote. (Location 575)')],
                     [run('A quote. ('),run('Location '),run('575', 'https://readwise.io/to_kindle?location=575'),run(')')],
                     [run('A quote. (Page 12)', 'https://read.amazon.com/notebook')]):
            b=block(); b['paragraph']['rich_text']=runs
            x=extract_highlight(p('a'),b)
            self.assertEqual(x['text'],'A quote.')
            self.assertTrue(x['source_url'].startswith('https://'))
        b=block(); b['paragraph']['rich_text']=[run('A note with no source marker.')]
        self.assertIsNone(extract_highlight(p('a'),b))
    def test_empty_sync_diagnostics(self):
        svc=BookHighlights(lambda *args: {'results':[], 'has_more':False})
        self.assertEqual(svc.snapshot('token')['diagnostics'],{'books':0,'blocks':0,'highlights':0,'block_types':{}})
    def test_pages_cache_and_stale(self):
        calls=[]; failing=[False]
        def transport(token,method,path,body=None):
            calls.append(path)
            if failing[0]: raise ValueError('fixture error')
            if method=='POST': return {'results':[p('a' if not body.get('start_cursor') else 'c')], 'has_more':not body.get('start_cursor'), 'next_cursor':'next' if not body.get('start_cursor') else None}
            return {'results':[block(path.split('/')[2])],'has_more':False}
        svc=BookHighlights(transport,ttl=900);self.assertEqual(len(svc.snapshot('token')['highlights']),2);self.assertEqual(len(calls),4);svc.snapshot('token');self.assertEqual(len(calls),4)
        svc.ttl=0;svc.snapshot('token');self.assertEqual(len(calls),6)
        failing[0]=True;self.assertTrue(svc.snapshot('token')['stale']);self.assertRaises(RuntimeError,svc.snapshot,'different-token')
if __name__=='__main__':unittest.main()
