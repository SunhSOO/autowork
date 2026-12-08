"""회사 서비스다운 바깥 화면(server/site_pages.py)과 「로그인 상태 유지」 30일 로그인."""
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

PASSWORD = 'correct-horse-2026!'
HEADERS = {'X-Requested-With': 'Weeknote'}
PAGE = {'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8', 'Sec-Fetch-Mode': 'navigate'}


def client(app, **kw):
    return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234), headers=HEADERS, **kw)


@pytest.fixture
def made(tmp_path):
    from server.app import create_app
    db = tmp_path / 'test.sqlite3'
    app = create_app(db)
    a = client(app)
    assert a.post('/api/setup', json={'username': 'admin', 'name': '관리자', 'password': PASSWORD}).status_code == 200
    return app, db


def max_age(response):
    cookie = response.headers['set-cookie']
    return int(cookie.split('Max-Age=')[1].split(';')[0])


def expires_in(db):
    with sqlite3.connect(db) as c:
        return max(r[0] for r in c.execute('SELECT expires FROM sessions')) - time.time()


def test_login_default_lasts_12_hours(made):
    app, db = made
    with sqlite3.connect(db) as c: c.execute('DELETE FROM sessions')
    r = client(app).post('/api/login', json={'username': 'admin', 'password': PASSWORD})
    assert r.status_code == 200 and max_age(r) == 43200
    assert 43000 < expires_in(db) <= 43200


def test_keep_login_lasts_30_days(made):
    app, db = made
    with sqlite3.connect(db) as c: c.execute('DELETE FROM sessions')
    f = client(app)
    r = f.post('/api/login', json={'username': 'admin', 'password': PASSWORD, 'keep': '1'})
    assert r.status_code == 200 and max_age(r) == 30 * 86400
    assert 30 * 86400 - 300 < expires_in(db) <= 30 * 86400
    assert f.get('/api/me').json()['user']['username'] == 'admin'
    # 13시간 뒤에도(기본 로그인이면 끝났을 때) 그대로 로그인돼 있다
    with sqlite3.connect(db) as c: c.execute('UPDATE sessions SET expires=expires-13*3600')
    assert f.get('/api/me').json()['user']['username'] == 'admin'
    # 로그아웃하면 바로 끝난다
    assert f.post('/api/logout').status_code == 200
    with sqlite3.connect(db) as c: assert c.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 0


def test_expired_sessions_are_cleaned_and_rejected(made):
    app, db = made
    f = client(app)
    assert f.post('/api/login', json={'username': 'admin', 'password': PASSWORD, 'keep': True}).status_code == 200
    with sqlite3.connect(db) as c: c.execute('UPDATE sessions SET expires=?', (time.time() - 1,))
    assert f.get('/api/me').json()['user'] is None
    assert client(app).post('/api/login', json={'username': 'admin', 'password': PASSWORD}).status_code == 200
    with sqlite3.connect(db) as c: assert c.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 1


def test_browser_gets_friendly_404_but_api_keeps_json(made):
    app, _ = made
    c = client(app)
    page = c.get('/no-such-page', headers=PAGE)
    assert page.status_code == 404 and page.headers['content-type'].startswith('text/html')
    assert '페이지를 찾을 수 없어요' in page.text and 'href="/"' in page.text and '<script' not in page.text
    api = c.get('/api/no-such-thing', headers=PAGE)
    assert api.status_code == 404 and api.json() == {'detail': '찾을 수 없어요.'}
    fetched = c.get('/no-such-page')   # fetch 요청(Accept */*)은 JSON
    assert fetched.status_code == 404 and fetched.json()['detail'] == '찾을 수 없어요.'
    assert c.get('/static/none.js', headers=PAGE).headers['content-type'].startswith('application/json')


def test_automation_unknown_page(made):
    app, _ = made
    anon = client(app)
    r = anon.get('/automation/no-such', headers=PAGE, follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/#/'
    a = client(app)
    assert a.post('/api/login', json={'username': 'admin', 'password': PASSWORD}).status_code == 200
    page = a.get('/automation/no-such', headers=PAGE)
    assert page.status_code == 404 and '페이지를 찾을 수 없어요' in page.text
    assert a.get('/automation/api/no-such').headers['content-type'].startswith('application/json')


def test_server_error_page(made):
    app, _ = made

    @app.get('/boom-page')
    def boom():
        raise RuntimeError('internal detail')
    c = client(app, raise_server_exceptions=False)
    page = c.get('/boom-page', headers=PAGE)
    assert page.status_code == 500 and '잠시 문제가 생겼어요' in page.text and 'internal detail' not in page.text
    api = c.get('/boom-page')
    assert api.status_code == 500 and api.json()['detail'].startswith('잠시 문제가 생겼어요')


def test_terms_privacy_manifest(made):
    app, _ = made
    c = client(app)
    for path, title in (('/terms', '이용약관'), ('/privacy', '개인정보 처리방침')):
        r = c.get(path)
        assert r.status_code == 200 and title in r.text and '㈜지아이랩' in r.text and '【' in r.text
    privacy = c.get('/privacy').text
    for word in ('계정 정보', '업무 자료', 'AI 대화 기록', '접속 기록', '개인정보 보호책임자'):
        assert word in privacy
    m = c.get('/manifest.webmanifest')
    assert m.status_code == 200 and m.headers['content-type'].startswith('application/manifest+json')
    data = m.json()
    assert data['short_name'] == '일봄' and data['display'] == 'standalone' and data['theme_color'] == '#57458a'
    for icon in data['icons']:
        assert c.get(icon['src']).status_code == 200
    assert c.get('/robots.txt').text.startswith('User-agent: *')
    assert c.get('/favicon.ico').status_code == 200


def test_pages_link_manifest():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for f in ('static/index.html', 'automation/gailab_automation/server/web/index.html'):
        text = (root / f).read_text(encoding='utf-8')
        assert 'rel="manifest"' in text and 'apple-touch-icon' in text and 'name="description"' in text
