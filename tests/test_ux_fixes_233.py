"""2.33.0 점검 목록 고침: 상태 값 검사, 상위 작업 계산, 직원 검토 화면, 대시보드 높이."""
from test_app import env, client


def _task(e, p, name, tid, parent='', due='2026-11-01'):
    r = e.post('/automation/api/task-add', json={'p': p, 'name': name, 'id': tid, 'parent': parent, 'start': '2026-10-01', 'due': due, 'owner': '담당'})
    assert r.status_code == 200, r.text


def test_task_status_is_validated_and_parents_follow_children(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '상위 계산'})
    _task(e, '상위 계산', '설계', 'WBS-1')
    _task(e, '상위 계산', '화면 설계', 'WBS-1.1', parent='WBS-1')
    _task(e, '상위 계산', 'API 설계', 'WBS-1.2', parent='WBS-1')
    # 웹 API: 한글 상태는 코드로 바꿔 저장하고, 모르는 값은 거절
    assert e.post('/automation/api/task-status', json={'p': '상위 계산', 'id': 'WBS-1.1', 'status': '완료'}).status_code == 200
    bad = e.post('/automation/api/task-status', json={'p': '상위 계산', 'id': 'WBS-1.2', 'status': '거의 끝'})
    assert bad.status_code == 400 and '시작 전' in bad.text
    note = (app.state.automation.root / 'vault/상위 계산/tasks/WBS-1.1.md').read_text(encoding='utf-8')
    assert 'status: done' in note
    st = e.get('/automation/api/state', params={'p': '상위 계산', 'today': '2026-12-04'}).json()
    row = {t['id']: t for t in st['tasks']}
    assert row['WBS-1']['status'] == 'in_progress' and row['WBS-1']['progress'] == 50   # 하위 하나만 끝남
    assert st['kpi']['overdue'] == 2   # 상위(진행 중·기한 지남) + 남은 하위
    e.post('/automation/api/task-status', json={'p': '상위 계산', 'id': 'WBS-1.2', 'status': '완료'})
    st = e.get('/automation/api/state', params={'p': '상위 계산', 'today': '2026-12-04'}).json()
    row = {t['id']: t for t in st['tasks']}
    assert row['WBS-1']['status'] == 'done' and row['WBS-1']['progress'] == 100 and st['kpi']['overdue'] == 0   # 끝난 일이 기한 지남에 남지 않는다
    raw = (app.state.automation.root / 'vault/상위 계산/tasks/WBS-1.md').read_text(encoding='utf-8')
    assert 'rolled' not in raw and 'status_own' not in raw   # 계산 값은 노트에 저장하지 않는다


def test_employee_review_is_read_only_and_dashboard_reports_height(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '화면 시험'})
    page = e.get('/automation/').text
    assert "AUTH.user?.role==='admin'){ try{ SET = await" in page            # 직원은 관리자 전용 설정을 부르지 않는다
    assert 'const canDecide' in page and '확정·반려는 <b>관리자</b>가 해요' in page
    assert '새로 정해짐' in page and "parts.join('. ')" in page             # 이전 값 없음·바뀌는 것만 말하기
    d = e.get('/automation/dashboard', params={'p': '화면 시험', 'embed': 1})
    assert d.status_code == 200 and 'dashH' in d.text and 'sandbox' in d.headers['content-security-policy']
    assert "e.data?.dashH" in page
