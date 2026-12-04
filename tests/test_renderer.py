import unittest, os
from unittest.mock import patch
from contextlib import contextmanager
from datetime import datetime, timezone
from app import renderer, config
class Cursor:
    def execute(self,sql,*args): self.sql=sql
    def fetchall(self):
        if 'FROM ca_events e LEFT' in self.sql:
            return [dict(source='z',event_id=str(i),trigger_id=str(i),host='sw'+str(i),problem='test',severity=2,started=datetime.now(timezone.utc),recovered=None,muted=False) for i in range(12)]
        if 'FROM ca_sources' in self.sql: return [dict(name='z',status='online',last_ok=None)]
        return []
    def fetchone(self): return {'new':12,'recovered':0}
@contextmanager
def fake(): yield Cursor()
class Test(unittest.TestCase):
    def test_signature(self):
        with patch.object(config,'SECRET','a'*32):
            c=renderer.signed({'view':'2'}); self.assertTrue(renderer.valid(c)); c['view']='3'; self.assertFalse(renderer.valid(c))
    def test_pages(self):
        with patch.object(renderer.db,'tx',fake):
            a=renderer.build('2',1,5)['props']['attachments']; self.assertIn('Page 2/3',a[1]['text']); self.assertIn('sw5',a[2]['text']); self.assertNotIn('sw10',a[2]['text']); ids=[x['id'] for t in a for x in t['actions']]; self.assertEqual(len(ids),len(set(ids)))
    def test_clamp(self):
        with patch.object(renderer.db,'tx',fake): self.assertIn('Page 3/3',renderer.build('2',99,5)['props']['attachments'][1]['text'])
if __name__=='__main__': unittest.main()
