import io
import zipfile
from urllib.parse import quote
from test_app import env, client, save, submit, WEEK


def body():
    items = {
        'done': [{'title': '로그인 | 화면 개발', 'details': ['API 연동 완료', '**테스트** 통과']}],
        'progress': [{'title': '관리자 화면', 'details': ['목록 70%']}],
        'next': [{'title': '배포 준비', 'details': [], 'dates': ['2026-10-21', '2026-10-23']}],
        'other': [],
        'issues': [{'title': '발주처 자료 미수령', 'details': ['설계 3일 지연'], 'dates': ['2026-10-16']}],
    }
    return [{'key': k, 'none': not v, 'items': v} for k, v in items.items()]


def test_form_catalog_and_downloads(env):
    app, a, e, *_ = env
    assert client(app).get('/api/forms').status_code == 401
    data = e.get('/api/forms').json()
    forms = {f['code']: f for f in data['forms']}
    assert len(forms) == 86 and data['stages']['05'] == '개발·수행'
    assert forms['05-1']['files']['hwp'] == '한글/05-1_주간보고.hwp' and forms['05-1']['use'] == '공통'
    assert forms['03-6']['files']['xlsx'].endswith('03-6_산출내역서.xlsx') and 'hwp' not in forms['03-6']['files']
    assert forms['02-1']['extra'] == '별지'
    r = e.get('/forms/' + quote(forms['05-1']['files']['hwp']))
    assert r.status_code == 200 and r.content[:4] == b'\xd0\xcf\x11\xe0' and 'attachment' in r.headers['content-disposition']
    guide = e.get('/forms/')
    assert guide.status_code == 200 and 'unsafe-inline' in guide.headers['content-security-policy']
    for bad in ['../server/app.py', '..%2Fserver%2Fapp.py', '한글/../../server/app.py', '.git/config', 'README.md/x', 'md']:
        assert e.get('/forms/' + bad).status_code == 404, bad
    assert client(app).get('/forms/' + quote(forms['05-1']['files']['pdf'])).status_code == 401


def test_summary_exports_weekly_standard_form(env):
    app, a, e, f, p, ids = env
    r = save(e, p, body()).json(); assert submit(e, p, r['version']).status_code == 200
    s = a.post(f"/api/projects/{p['id']}/summaries", json={'week': WEEK}).json()
    assert e.get(f"/api/summaries/{s['id']}/standard").status_code == 403
    res = a.get(f"/api/summaries/{s['id']}/standard")
    assert res.status_code == 200
    assert quote('프로젝트 A-05-WKR_20261016_초안.hwpx') in res.headers['content-disposition']
    z = zipfile.ZipFile(io.BytesIO(res.content))
    assert z.read('mimetype') == b'application/hwp+zip'
    xml = z.read('Contents/section0.xml').decode('utf-8')
    for text in ['프로젝트 A', '2026. 10. 12. ~ 10. 16.', '로그인 ｜ 화면 개발', 'API 연동 완료', '관리자 화면', '진행 중',
                 '배포 준비', '10. 23.', 'I-01', '발주처 자료 미수령', '설계 3일 지연', 'alice']:
        assert text in xml, text
    assert '작성 예시' not in xml and '가람공사' not in xml
