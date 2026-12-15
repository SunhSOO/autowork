"""대표 계정(server/roles.py)과 회사 전체 현황판(server/company_board.py) — 3.2.0.

대표는 모든 프로젝트·직원의 보고와 현황을 보지만, 직원 관리·연결 설정·종합보고 만들기·표시 켜고 끄기는 관리자만 한다.
"""
import datetime as dt

from server.reports import current_week
from test_app import env


def _sections(issue=''):
    return [{'key': k, 'none': not ((k == 'done') or (k == 'issues' and issue)),
             'items': ([{'title': '인증 개발', 'details': ['완료']}] if k == 'done' else [{'title': issue, 'details': ['영향: 일정']}] if k == 'issues' and issue else [])}
            for k in ['done', 'progress', 'next', 'other', 'issues']]


def _submit(c, p, week, issue=''):
    r = c.put(f"/api/projects/{p['id']}/report", json={'week': week, 'version': 0, 'guideline_version': p['guideline_version'], 'sections': _sections(issue)})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/projects/{p['id']}/submit", json={'week': week, 'version': r.json()['version'], 'confirmed': True, 'request_key': 'k-' + week})
    assert r.status_code == 200, r.text


def test_admin_assigns_ceo_and_ceo_sees_everyone(env):
    app, a, e, f, p, ids = env   # e=alice(직원), f=bob(대표로 지정)
    week = current_week()
    # 지정은 관리자만, 대표·직원만, 관리자 계정은 바꾸지 않는다
    assert e.put(f"/api/users/{ids['bob']}/role", json={'role': 'ceo'}).status_code == 403
    assert a.put(f"/api/users/{ids['bob']}/role", json={'role': 'admin'}).status_code == 422
    assert a.put(f"/api/users/{ids['admin']}/role", json={'role': 'ceo'}).status_code == 409
    r = a.put(f"/api/users/{ids['bob']}/role", json={'role': 'ceo'})
    assert r.status_code == 200 and '대표로' in r.json()['message']
    assert f.get('/api/me').json()['user']['role'] == 'ceo'
    assert {u['username']: u['role'] for u in a.get('/api/users').json()}['bob'] == 'ceo'

    _submit(e, p, week, issue='발주처 자료 늦음')
    # 보고 모아 보기·내려받기: 대표는 다른 직원 것도, 직원은 본인 것만
    assert f.get('/api/reporting', params={'week': week, 'user_id': ids['alice']}).status_code == 200
    assert e.get('/api/reporting', params={'week': week, 'user_id': ids['bob']}).status_code == 403
    assert f.get('/api/reporting/export', params={'week': week, 'format': 'integrated'}).status_code == 200
    assert e.get('/api/reporting/export', params={'week': week, 'format': 'integrated'}).status_code == 403
    # 프로젝트 보고 원문은 읽고, 종합보고 만들기는 못 한다
    rv = f.get(f"/api/projects/{p['id']}/review", params={'week': week})
    assert rv.status_code == 200 and any(x['state'] == 'submitted' for x in rv.json()['reports'])
    assert e.get(f"/api/projects/{p['id']}/review", params={'week': week}).status_code == 403
    assert f.post(f"/api/projects/{p['id']}/summaries", json={'week': week}).status_code == 403
    # 관리 기능은 관리자만
    assert f.get('/api/users').status_code == 403
    assert f.put('/api/reporting/visibility', json={'week': week, 'user_id': ids['alice'], 'project_id': p['id'], 'visible': False}).status_code == 403
    assert f.get('/automation/api/settings').status_code == 403

    # 직원으로 되돌리면 다시 본인 것만
    assert a.put(f"/api/users/{ids['bob']}/role", json={'role': 'employee'}).status_code == 200
    assert f.get('/api/reporting', params={'week': week, 'user_id': ids['alice']}).status_code == 403
    assert f.get('/api/company-board').status_code == 403


def test_company_board_collects_projects_people_and_reports(env):
    app, a, e, f, p, ids = env
    week = current_week()
    a.put(f"/api/users/{ids['bob']}/role", json={'role': 'ceo'})
    # 주간보고 프로젝트와 같은 이름의 일봄 프로젝트(작업 둘), 그리고 순조로운 프로젝트 하나
    for name in ('프로젝트 A', '순조 프로젝트'):
        assert e.post('/automation/api/project/create', json={'name': name}).status_code == 200
    today = dt.date.today(); old = (today - dt.timedelta(days=3)).isoformat()
    for tid, name, owner, due in [('WBS-1', '늦은 일', 'alice', old), ('WBS-2', '오늘 마감', 'bob', today.isoformat())]:
        r = e.post('/automation/api/task-add', json={'p': '프로젝트 A', 'id': tid, 'name': name, 'owner': owner, 'start': old, 'due': due, 'by': 'alice'})
        assert r.status_code == 200, r.text
    _submit(e, p, week, issue='발주처 자료 늦음')
    # 볼트의 프로젝트가 아닌 폴더(자동 갱신되는 00_현황 등)는 프로젝트로 세지 않는다 — 운영 점검에서 19곳으로 셌던 고장
    from pathlib import Path
    extra = Path(app.state.automation.root) / 'vault' / '00_현황'; extra.mkdir(parents=True, exist_ok=True)
    (extra / '전체 현황.md').write_text('# 현황\n', encoding='utf-8')

    assert e.get('/api/company-board').status_code == 403   # 직원은 못 본다
    for c in (a, f):   # 관리자·대표
        d = c.get('/api/company-board').json()
        assert d['week'] == week and d['totals']['active'] == 2
        first = d['projects'][0]
        assert first['name'] == '프로젝트 A' and first['risk'] == 'high'   # 주의할 곳이 맨 위
        assert first['overdue_n'] == 1 and first['overdue'][0]['name'] == '늦은 일' and first['overdue'][0]['owner'] == 'alice'
        assert first['soon_n'] == 1
        assert first['weekly']['submitted'] == 1 and first['weekly']['targets'] == 2 and first['weekly']['missing'] == ['bob']
        assert first['weekly']['issues'] == [{'text': '발주처 자료 늦음', 'by': 'alice'}]
        assert d['projects'][1]['name'] == '순조 프로젝트' and d['projects'][1]['risk'] == 'ok'
        people = {x['name']: x for x in d['people']}
        assert people['alice']['overdue'] == 1 and people['bob']['soon'] == 1 and people['bob']['missing'] == 1
        assert d['totals']['overdue'] == 1 and d['totals']['issues'] == 1 and d['totals']['submitted'] == 1


def test_company_board_hides_deleted_project_even_with_weekly_reports(env):
    """일봄에서 지운 프로젝트가 주간보고 쪽 이름으로 「진행 중」에 다시 나오던 고장(운영 점검에서 찾음)."""
    app, a, e, f, p, ids = env
    a.put(f"/api/users/{ids['bob']}/role", json={'role': 'ceo'})
    assert e.post('/automation/api/project/create', json={'name': '프로젝트 A'}).status_code == 200
    _submit(e, p, current_week())
    assert [x['name'] for x in f.get('/api/company-board').json()['projects']] == ['프로젝트 A']
    r = a.post('/automation/api/project/delete', json={'name': '프로젝트 A', 'by': 'admin', 'confirm': '프로젝트 A'})
    assert r.status_code == 200, r.text
    d = f.get('/api/company-board').json()
    assert d['projects'] == [] and d['others'] == [] and d['totals']['active'] == 0 and d['totals']['targets'] == 0

def test_ceo_features_tools_and_screen(env):
    app, a, e, f, p, ids = env
    a.put(f"/api/users/{ids['bob']}/role", json={'role': 'ceo'})
    from server import features, automation_tools
    from server.chat_scope import LABELS
    ceo, staff, admin = {'role': 'ceo'}, {'role': 'employee'}, {'role': 'admin'}
    seen = lambda u: {x['id'] for x in features.visible(u)}
    assert {'company-board', 'weekly-collect'} <= seen(ceo) and not ({'users', 'settings', 'weekly-history'} & seen(ceo))
    assert 'company-board' in seen(admin) and 'company-board' not in seen(staff) and 'weekly-history' in seen(staff)
    assert features.find(ceo, '전체 현황')[0]['id'] == 'company-board'
    runtime = app.state.automation
    names = lambda u: {t['name'] for t in automation_tools.listing(runtime, u)}
    assert 'work_company_board' in names(ceo) and 'work_company_board' not in names(staff)
    assert LABELS['work_company_board'] == '회사 전체 현황'
    # 화면: 현황판 모듈과 대표 홈 자리, 직원 관리의 대표 지정 단추
    html = f.get('/automation/').text
    assert 'V.board=function' in html and 'id="homeBoard"' in html and 'cbHomeDraw' in html
    app_js = f.get('/static/app.js').text
    assert "'set-role'" in app_js and '대표로 지정' in app_js
