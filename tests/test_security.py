"""Run with: python -m unittest discover tests. Uses a temporary database and made-up credentials."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from werkzeug.security import generate_password_hash

PASSWORD = 'only-for-the-tests'
FOLDER = tempfile.mkdtemp()
os.environ.update(
    FLASK_SECRET='only-for-the-tests-only-for-the-tests', ADMIN_USERNAME='tester',
    ADMIN_PASSWORD_HASH=generate_password_hash(PASSWORD), SESSION_COOKIE_SECURE='1',
    DATABASE_URL=os.environ.get('TEST_DATABASE_URL', f'sqlite:///{FOLDER}/test.db'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as module  # noqa: E402
from app import PUBLIC_ENDPOINTS, Student, app, db  # noqa: E402

URL = 'https://localhost'
FORM = dict(firstname='Sara', lastname='Test', birth='2000-01-01', city='X', cin='A1',
            cne='N1', email='a@example.com', phone='0', option='IT')


class Security(unittest.TestCase):
    def setUp(self):
        with app.app_context():
            db.drop_all()
            db.create_all()
            db.session.add(Student(**FORM))
            db.session.commit()
        self.c = app.test_client()

    def token(self, page='/'):
        html = self.c.get(page, base_url=URL).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, path, data=None, token=None):
        body = dict(data or {})
        if token:
            body['csrf_token'] = token
        return self.c.post(path, data=body, base_url=URL, headers={'Referer': URL + '/'})

    def login(self, password=PASSWORD, user='tester'):
        return self.post('/', dict(username=user, password=password), self.token())

    def students(self):
        with app.app_context():
            return [s.firstname for s in Student.query.all()]

    def test_every_route_is_closed_to_visitors(self):
        checked = 0
        for rule in app.url_map.iter_rules():
            if rule.endpoint in PUBLIC_ENDPOINTS:
                continue
            path = rule.rule.replace('<int:id>', '1')
            for method in rule.methods - {'OPTIONS', 'HEAD'}:
                headers = {'Referer': URL + '/'}
                data = {**FORM, 'firstname': 'Hacked', 'csrf_token': self.token()} if method == 'POST' else None
                r = self.c.open(path, method=method, data=data, base_url=URL, headers=headers)
                self.assertEqual((r.status_code, r.location), (302, '/'), f'{method} {path}')
                self.assertNotIn(b'Sara', r.data)
                checked += 1
        self.assertGreaterEqual(checked, 8)
        self.assertEqual(self.students(), ['Sara'])

    def test_wrong_logins_fail(self):
        for user, password in (('tester', 'no'), ('nobody', PASSWORD), ('é', 'ü'), ('tester', os.environ['ADMIN_PASSWORD_HASH'])):
            self.assertIn(b'Invalid', self.login(password, user).data)
            self.assertEqual(self.c.get('/dashboard', base_url=URL).status_code, 302)

    def test_admin_can_do_everything(self):
        self.assertEqual(self.login().location, '/dashboard')
        self.assertIn(b'Sara', self.c.get('/dashboard', base_url=URL).data)
        self.post('/add', {**FORM, 'firstname': 'Omar', 'cne': 'N2'}, self.token('/add'))
        self.post('/edit/1', {**FORM, 'firstname': 'Lina'}, self.token('/edit/1'))
        self.assertEqual(sorted(self.students()), ['Lina', 'Omar'])
        self.assertEqual(self.c.get('/export_excel', base_url=URL).data[:2], b'PK')
        self.post('/delete/1', token=self.token('/dashboard'))
        self.assertEqual(self.students(), ['Omar'])
        self.assertEqual(self.c.get('/edit/99', base_url=URL).status_code, 404)

    def test_csrf_is_required(self):
        self.assertEqual(self.post('/', dict(username='tester', password=PASSWORD)).status_code, 400)
        self.login()
        for path in ('/add', '/edit/1', '/delete/1', '/logout'):
            self.assertEqual(self.post(path, FORM).status_code, 400, path)
            self.assertEqual(self.post(path, FORM, 'forged').status_code, 400, path)
        self.assertEqual(self.students(), ['Sara'])

    def test_links_cannot_delete(self):
        self.login()
        self.assertEqual(self.c.get('/delete/1', base_url=URL).status_code, 405)
        self.assertEqual(self.students(), ['Sara'])

    def test_cookie_and_headers(self):
        r = self.login()
        cookie = r.headers['Set-Cookie']
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Expires='):
            self.assertIn(flag, cookie)
        page = self.c.get('/dashboard', base_url=URL)
        self.assertEqual(page.headers['Cache-Control'], 'no-store')
        self.assertEqual(page.headers['X-Frame-Options'], 'DENY')

    def test_logout_and_password_change_end_the_session(self):
        self.login()
        self.post('/logout', token=self.token('/dashboard'))
        self.assertEqual(self.c.get('/dashboard', base_url=URL).status_code, 302)
        self.login()
        old = module.ADMIN_PASSWORD_HASH
        module.ADMIN_PASSWORD_HASH = generate_password_hash('another-password')
        try:
            self.assertEqual(self.c.get('/dashboard', base_url=URL).status_code, 302)
        finally:
            module.ADMIN_PASSWORD_HASH = old

    def test_old_style_and_forged_sessions_fail(self):
        with self.c.session_transaction(base_url=URL) as s:
            s['logged_in'] = True
            s['admin'] = 'forged'
        self.assertEqual(self.c.get('/dashboard', base_url=URL).status_code, 302)

    def test_no_private_files_are_tracked(self):
        root = Path(__file__).resolve().parent.parent
        files = subprocess.run(['git', 'ls-files'], cwd=root, capture_output=True, text=True).stdout.split('\n')
        own = [f for f in files if not f.startswith('venv/')]
        bad = [f for f in own if f.endswith('.pyc') or (Path(f).name.startswith('.env') and Path(f).name != '.env.example')]
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
