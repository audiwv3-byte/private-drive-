from datetime import datetime, timezone
from contextlib import contextmanager
from unittest.mock import patch
from werkzeug.security import generate_password_hash
from pd_dispatcher_staging_wsgi import create_app
import pd_dispatch_transfer_qa as view
import re
import uuid
import unittest

class TransferEntryTest(unittest.TestCase):
    def test_existing_auth_guards_readonly_view(self):
        env={'PD_DISPATCH_STAGING_ONLY':'1','PD_DISPATCH_ADMIN_ID':'999','PD_DISPATCH_SESSION_SECRET':'synthetic-staging-secret-at-least-32-chars',
             'PD_DISPATCH_PASSWORD_HASH':generate_password_hash('synthetic-staging-password')}
        marker=uuid.uuid4()
        oid=uuid.uuid4()
        class DB:
            def execute(self, query):
                self.data = ((view.DB,view.ROLE) if 'current_database' in query else
                    (marker,) if 'marker' in query else
                    [(oid,'QA A','QA B','requested',datetime(2026,12,9,14,29,tzinfo=timezone.utc))])
                return self
            def fetchone(self): return self.data
            def fetchall(self): return self.data
        @contextmanager
        def read_only(_): yield DB()
        with patch.dict('os.environ',env,clear=True):
            client=create_app().test_client()
            path='/dispatch/transfer-qa'
            self.assertEqual(client.get(path).status_code,401)
            self.assertEqual(client.post(path).status_code,405)
            page=client.get('/dispatch/login')
            csrf=re.search(r'name="csrf"\s+value="([^"]+)"',page.text).group(1)
            self.assertEqual(client.post('/dispatch/login',data={'csrf':csrf,'password':'synthetic-staging-password'}).status_code,302)
            self.assertEqual(client.get(path).status_code,404)
            with patch.object(view,'settings',return_value=('fixture',marker)),patch.object(view,'connection',read_only):
                result=client.get(path)
                self.assertEqual(result.status_code,200)
                self.assertIn(str(oid),result.text)
                self.assertIn('09.12.2026 16:29',result.text)
                self.assertIn('Новая',result.text)
                self.assertEqual(result.headers['Cache-Control'],'private, no-store')
