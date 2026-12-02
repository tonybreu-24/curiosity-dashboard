import test_recommendations as fixtures
import unittest
from unittest.mock import patch
import research_agent as agent
import host
class ResearchTests(unittest.TestCase):
    def test_known(self):
        ids,dois=agent.known([{'finding':'PMID: 12345 doi:10.1000/abc'}],{'curiosity.seen':{'99':True}},None)
        self.assertTrue({'12345','99'}<=ids);self.assertIn('10.1000/abc',dois)
    def test_verified_and_reject_mismatch(self):
        def run(mismatch):
            a=fixtures.article()
            def request(data,instructions,budget,search=False):
                if search:return {'candidates':[{'pmid':a['id'],'title':'Wrong title' if mismatch else a['title']}]}
                return {'ranked':[fixtures.result()]}
            with patch.object(agent,'request',request),patch.object(agent.dashboard,'papers',return_value=[a]),patch.object(agent.time,'sleep'):
                return agent.generate([],{},'2026-12-02')
        self.assertEqual(run(False)['shown'],['123456']);self.assertEqual(run(True)['shown'],[])
    def test_budget(self):
        b=agent.Budget();b.cost=3
        with self.assertRaises(ValueError):b.begin({},True)
    def test_legacy_automatic_not_authorized(self):
        # Old opt-in is not sufficient for more expensive research.
        with patch.object(host,'load',return_value={'values':{'curiosity.fiveConfig':{'automatic':True}},'revs':{}}),patch.object(host.notion_local,'TOKEN',__import__('pathlib').Path(fixtures.TMP.name)),patch.object(host.dashboard.intelligence,'dispatch',return_value={'connected':True}):
            host.start_job(automatic=True);self.assertFalse(host.JOB['running'])
if __name__=='__main__':unittest.main()
