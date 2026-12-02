"""주간보고 쓰기 후보(server/weekly_hints.py): 지난주 계획·이번 주 일봄 작업 변경·들어온 기록."""
import datetime as dt
from pathlib import Path
from test_app import env
from server.reports import current_week


def sec(next_items):
    return [{'key': k, 'none': not (k == 'next' and next_items) and k != 'done',
             'items': ([{'title': '지난주 한 일', 'details': ['정리']}] if k == 'done' else next_items if k == 'next' else [])} for k in ['done', 'progress', 'next', 'other', 'issues']]


def test_hints_collect_plan_tasks_and_records(env):
    app, a, e, f, p, ids = env
    WEEK = current_week()
    prev = (dt.date.fromisoformat(WEEK) - dt.timedelta(days=7)).isoformat()
    r = e.put(f"/api/projects/{p['id']}/report", json={'week': prev, 'version': 0, 'guideline_version': p['guideline_version'],
                                                      'sections': sec([{'title': '로그인 화면 마무리', 'details': ['오류 문구']}])})
    assert r.status_code == 200, r.text
    # 같은 이름의 일봄 프로젝트: 내 작업 둘(하나는 완료), 남의 작업 하나
    e.post('/automation/api/project/create', json={'name': '프로젝트 A'})
    today = dt.date.today().isoformat()
    for tid, name, owner in [('WBS-1', '로그인 화면', 'alice'), ('WBS-2', '권한 설계', 'alice'), ('WBS-3', '남의 일', 'bob')]:
        assert e.post('/automation/api/task-add', json={'p': '프로젝트 A', 'id': tid, 'name': name, 'owner': owner, 'due': today, 'by': 'alice'}).status_code == 200
    assert e.post('/automation/api/task-progress', json={'p': '프로젝트 A', 'id': 'WBS-1', 'progress': 100, 'by': 'alice'}).status_code == 200
    assert e.post('/automation/api/task-progress', json={'p': '프로젝트 A', 'id': 'WBS-2', 'progress': 40, 'by': 'alice'}).status_code == 200
    assert f.post('/automation/api/task-progress', json={'p': '프로젝트 A', 'id': 'WBS-3', 'progress': 40, 'by': 'bob'}).status_code == 200
    src = Path(app.state.automation.root) / 'vault' / '프로젝트 A' / 'sources'
    src.mkdir(parents=True, exist_ok=True)
    (src / 'mail-1.md').write_text(f"---\ntype: source\nkind: mail\nsubject: 화면 검토 의견\nreceived: '{today}T09:00:00'\n---\n본문\n", encoding='utf-8')
    (src / 'old.md').write_text("---\ntype: source\nkind: mail\nsubject: 예전 메일\nreceived: '2020-01-01T09:00:00'\n---\n본문\n", encoding='utf-8')
    h = e.get(f"/api/projects/{p['id']}/hints", params={'week': WEEK}).json()
    assert h['prev_week'] == prev and h['ilbom'] == '프로젝트 A'
    assert [x['title'] for x in h['plan']] == ['로그인 화면 마무리'] and h['plan'][0]['section'] == 'done'
    by = {x['task']: x for x in h['tasks']}
    assert set(by) == {'WBS-1', 'WBS-2'} and by['WBS-1']['section'] == 'done' and by['WBS-2']['section'] == 'progress'
    assert any('100%' in d for d in by['WBS-1']['details']) and by['WBS-1']['dates'] == [today]
    assert [x['title'] for x in h['records']] == ['메일 · 화면 검토 의견'] and h['records'][0]['section'] == 'other'
    # 다른 주차에는 이번 주 변경이 안 나온다
    other = (dt.date.fromisoformat(WEEK) - dt.timedelta(days=14)).isoformat()
    h2 = e.get(f"/api/projects/{p['id']}/hints", params={'week': other}).json()
    assert h2['tasks'] == [] and h2['records'] == [] and h2['plan'] == []
    assert e.get(f"/api/projects/{p['id']}/hints", params={'week': '2026-12-03'}).status_code == 422
