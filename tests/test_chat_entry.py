"""대화 입구 정리(docs/ux-improvement.md 2순위 D): 찾기, 내 PC 진단, 지금 보는 화면, 실행 카드의 바뀐 값·되돌리기."""
from test_app import env
from test_chat_sessions import worker, ask, done


def test_search_finds_projects_tasks_records_and_forms(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '수질 관제'})
    for tid, name, owner in [('WBS-1', '관제 화면 설계', 'alice'), ('WBS-2', '수집 서버', 'bob')]:
        assert e.post('/automation/api/task-add', json={'p': '수질 관제', 'id': tid, 'name': name, 'owner': owner, 'by': 'alice'}).status_code == 200
    from pathlib import Path
    src = Path(app.state.automation.root) / 'vault' / '수질 관제' / 'sources'; src.mkdir(parents=True, exist_ok=True)
    (src / 'm1.md').write_text("---\ntype: source\nkind: mail\nsubject: 관제 화면 검토 의견\nreceived: '2026-12-01T09:00:00'\n---\n본문\n", encoding='utf-8')
    items = e.get('/api/search', params={'q': '관제'}).json()['items']
    kinds = [x['kind'] for x in items]
    assert kinds == sorted(kinds, key=['project', 'task', 'record', 'form'].index)   # 프로젝트 → 작업 → 기록 → 양식
    assert {'project', 'task', 'record'} <= set(kinds)
    task = next(x for x in items if x['kind'] == 'task')
    assert task['id'] == 'WBS-1' and task['project'] == '수질 관제' and '담당 alice' in task['sub']
    assert next(x for x in items if x['kind'] == 'record')['title'] == '관제 화면 검토 의견'
    # 여러 낱말은 모두 들어간 것만, 담당 이름으로도 찾는다
    assert [x['id'] for x in e.get('/api/search', params={'q': '수집 bob'}).json()['items'] if x['kind'] == 'task'] == ['WBS-2']
    assert e.get('/api/search', params={'q': '   '}).json()['items'] == []
    from test_app import client
    assert client(app).get('/api/search', params={'q': '관제'}).status_code == 401


def test_my_pc_status_and_screen_context(env):
    app, a, e, *_ = env
    assert e.get('/api/me/pc').json()['online'] is False
    e.post('/automation/api/project/create', json={'name': '세션 시험'})
    w = worker(app, e, version='2.8.1', engines={'claude': False, 'codex': False, 'gemini': False})
    w.post('/api/automation/worker/poll', json={'ready': False, 'engines': {'claude': False, 'codex': False, 'gemini': False}, 'notes': {'claude': 'Claude Code에 로그인하세요.'}})
    pc = e.get('/api/me/pc').json()
    assert pc['online'] and pc['notes']['claude'] == 'Claude Code에 로그인하세요.'
    w = worker(app, e, version='2.8.1')
    _, job = ask(e, w, '이거 언제까지야?', screen='「세션 시험」 일정과 업무 · WBS-2 고치는 중')
    assert '지금 사용자가 보고 있는 화면: 「세션 시험」 일정과 업무 · WBS-2 고치는 중' in job['system_prompt']
    done(w, job, '네.')
    _, job2 = ask(e, w, '그냥 질문')
    assert '지금 사용자가 보고 있는 화면' not in job2['system_prompt']


def test_action_card_changes_and_undo(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '카드 시험'})
    assert e.post('/automation/api/task-add', json={'p': '카드 시험', 'id': 'WBS-1', 'name': '설계', 'owner': 'alice', 'start': '2026-12-01', 'due': '2026-12-10', 'by': 'alice'}).status_code == 200
    assert e.post('/automation/api/task-progress', json={'p': '카드 시험', 'id': 'WBS-1', 'progress': 40, 'by': 'alice'}).status_code == 200
    w = app.state.automation.activate()
    from gailab_automation.assistant import actions
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(app.state.automation.root / 'config/config.yaml'))
        p = app.state.automation.project(w, '카드 시험')
        r = actions.prepare(w.CFG, p, 'set_status', {'id': 'WBS-1', 'status': '완료'})
        assert r['changes'] == [{'item': '상태', 'before': '진행 중', 'after': '완료'}, {'item': '진행률', 'before': '40%', 'after': '100%'}]
        assert r['undo'] == [{'action': 'set_status', 'params': {'id': 'WBS-1', 'status': 'in_progress'}}, {'action': 'set_progress', 'params': {'id': 'WBS-1', 'percent': 40}}]
        d = actions.prepare(w.CFG, p, 'set_dates', {'id': 'WBS-1', 'due': '2026-12-20'})
        assert d['changes'] == [{'item': '기한', 'before': '2026-12-10', 'after': '2026-12-20'}] and d['undo'][0]['params'] == {'id': 'WBS-1', 'start': '2026-12-01', 'due': '2026-12-10'}
        o = actions.prepare(w.CFG, p, 'set_owner', {'id': 'WBS-1', 'owner': 'bob'})
        assert o['changes'][0]['before'] == 'alice' and o['undo'] == [{'action': 'set_owner', 'params': {'id': 'WBS-1', 'owner': 'alice'}}]
        assert actions.prepare(w.CFG, p, 'add_task', {'name': '새 일'})['undo'] == []
    # 화면이 실행 → 되돌리기 순서로 부르는 것과 같게: 완료로 바꾼 뒤 undo 단계를 차례로 실행하면 원래대로
    run = lambda action, params: e.post('/automation/api/chat/execute', json={'p': '카드 시험', 'action': action, 'params': params, 'by': 'alice'})
    assert run('set_status', {'id': 'WBS-1', 'status': '완료'}).status_code == 200
    for step in r['undo']:
        assert run(step['action'], step['params']).status_code == 200, step
    t = next(x for x in e.get('/automation/api/state', params={'p': '카드 시험'}).json()['tasks'] if x['id'] == 'WBS-1')
    assert t['status'] == 'in_progress' and t['progress'] == 40
