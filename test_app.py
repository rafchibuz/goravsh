import hashlib
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(ADMIN_USER='testadmin', ADMIN_PASSWORD_HASH='00$'+hashlib.pbkdf2_hmac('sha256', b'test-password', b'\0', 600_000).hex(), SESSION_SECRET='x'*64, LINK_ENCRYPTION_KEY='12'*32, LINK_DB=str(Path(TMP.name)/'links.db'), COOKIE_SECURE='0', PUBLIC_ORIGIN='https://go.ravshan.tv')
from app import app

class FlowTest(unittest.TestCase):
    def test_flow(self):
        with TestClient(app, follow_redirects=False) as c:
            def token(path):
                return re.search(r'name="token" value="([^"]+)"', c.get(path).text)[1]
            self.assertEqual(c.get('/admin').status_code, 303)
            self.assertEqual(c.get('/healthz').text, 'ok')
            self.assertNotIn('openapi', c.get('/healthz').text.lower())
            self.assertEqual(c.get('/missing').status_code, 404)
            self.assertEqual(c.post('/admin/create', data={'target':'https://example.org','token':'x'}).status_code,303)
            t = token('/login')
            self.assertEqual(c.post('/login', data={'username':'testadmin','password':'wrong','token':t}).status_code,401)
            self.assertEqual(c.post('/login', data={'username':'testadmin','password':'test-password','token':t}).status_code,303)
            t = token('/admin')
            self.assertEqual(c.post('/admin/create',data={'target':'https://example.org/a?x=1&y=2','slug':'vote','token':'bad'}).status_code,403)
            self.assertEqual(c.post('/admin/create',data={'target':'javascript:alert(1)','slug':'bad','token':t}).status_code,303)
            self.assertEqual(c.get('/bad').status_code,404)
            for bad_target in ('https://user:pass@example.org/', 'https://go.ravshan.tv/loop', 'https://example.org/a b'):
                self.assertEqual(c.post('/admin/create',data={'target':bad_target,'slug':'bad','token':t}).status_code,303)
                self.assertEqual(c.get('/bad').status_code,404)
            for bad_slug in ('admin', 'Upper', '-bad', 'a'*65):
                self.assertEqual(c.post('/admin/create',data={'target':'https://example.org','slug':bad_slug,'token':t}).status_code,303)
            self.assertEqual(c.post('/admin/create',data={'target':'https://example.org/a?x=1&y=2','slug':'vote','token':t}).status_code,303)
            with ThreadPoolExecutor(max_workers=16) as pool:
                def req(_):
                    return c.get('/vote').status_code
                self.assertEqual(list(pool.map(req,range(1000))),[302]*1000)
            self.assertEqual(c.head('/vote').status_code,302)
            with sqlite3.connect(os.environ['LINK_DB']) as con:
                stored = con.execute('SELECT target FROM links WHERE slug=?', ('vote',)).fetchone()[0]
                self.assertTrue(stored.startswith('v1:'))
                self.assertNotIn('example.org', stored)
            self.assertIn('1000 переходов', c.get('/admin').text)
            self.assertIn('Копировать', c.get('/admin').text)
            self.assertIn('создана ', c.get('/admin').text)
            self.assertEqual(c.post('/admin/update',data={'slug':'vote','target':'https://example.net','action':'save','token':t}).status_code,303)
            self.assertEqual(c.get('/vote').headers['location'],'https://example.net')
            self.assertEqual(c.post('/admin/update',data={'slug':'vote','target':'https://example.net','action':'toggle','token':t}).status_code,303)
            self.assertEqual(c.get('/vote').status_code,404)
            c.post('/admin/create', data={'target':'https://example.org/another', 'token':t})
            with sqlite3.connect(os.environ['LINK_DB']) as con:
                random_slug=con.execute("SELECT slug FROM links WHERE slug!='vote'").fetchone()[0]
            self.assertRegex(random_slug, r'^[0-9a-f]{12}$')
            self.assertEqual(c.head('/'+random_slug).headers['location'], 'https://example.org/another')
            self.assertEqual(c.post('/logout',data={'token':t}).status_code,303)
            self.assertEqual(c.get('/admin').status_code,303)
            self.assertEqual(c.post('/admin/create', data={'target':'https://example.org','slug':'after-logout','token':t}).status_code,303)
            self.assertEqual(c.get('/after-logout').status_code,404)
        with TestClient(app,follow_redirects=False) as c:
            t=token('/login')
            c.post('/login',data={'username':'testadmin','password':'test-password','token':t})
            self.assertIn('1001 переходов',c.get('/admin').text)
            self.assertEqual(c.get('/vote').status_code,404)

if __name__ == '__main__':
    unittest.main()
