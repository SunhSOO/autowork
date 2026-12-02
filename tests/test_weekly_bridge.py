"""주간보고 → 일봄 프로젝트 기록 (server/weekly_bridge.py): 처음 옮기기와 제출할 때마다 남기기."""
from test_app import env, save, submit, sections, WEEK
from server.db import connection
from server.weekly_bridge import migrate, wait


def records(e, project):
    state = e.get('/automation/api/state', params={'p': project}).json()
    return [r for r in state['records'] if r['kind'] == 'weekly']


def test_migrate_and_sync_on_submit(env):
    app, a, e, f, p, ids = env
    db = app.state.automation.root.parent / 'test.sqlite3'
    # 이미 있는 일봄 프로젝트와 같은 일(이름만 다름) → 거기로 넣는다
    e.post('/automation/api/project/create', json={'name': '정수장'})
    b = a.post('/api/projects', json={'name': '지능형 수도관제', 'description': 'AI 정수장', 'members': [ids['alice']]}).json()
    save(e, p)   # 임시 저장만 한 보고도 옮긴다
    with connection(db) as c:
        done = migrate(c, app.state.automation, {'지능형 수도관제': '정수장'})
    assert {d['weekly']: d['ilbom'] for d in done} == {'프로젝트 A': '프로젝트 A', '지능형 수도관제': '정수장'}
    names = {x['name'] for x in e.get('/automation/api/projects').json()['projects']}
    assert {'프로젝트 A', '정수장'} <= names and '지능형 수도관제' not in names
    got = records(e, '프로젝트 A')
    assert {r['subject'] for r in got} == {'프로젝트 정보(주간보고에서 옮김)', f'{WEEK} 주 · alice'}
    note = e.get('/automation/api/note', params={'p': '프로젝트 A', 'kind': 'sources', 'name': f'weekly-{WEEK}-{ids["alice"]}'}).json()
    assert '이번 주 수행 업무' in note['body'] and '인증 개발' in note['body'] and '임시 저장' in note['body']
    assert not e.get('/automation/api/state', params={'p': '프로젝트 A'}).json().get('pending')   # 검토 대기에 쌓지 않는다
    # 다시 옮겨도 같은 결과(노트가 늘지 않음)
    with connection(db) as c: migrate(c, app.state.automation)
    assert len(records(e, '프로젝트 A')) == 2
    # 제출하면 같은 노트가 제출본으로 바뀐다. 정수장으로 묶인 프로젝트도 그쪽으로.
    v = save(e, p, sections('배포 준비'), version=1).json()['version']
    assert submit(e, p, v).status_code == 200
    wait()
    note = e.get('/automation/api/note', params={'p': '프로젝트 A', 'kind': 'sources', 'name': f'weekly-{WEEK}-{ids["alice"]}'}).json()
    assert '배포 준비' in note['body'] and '· 제출' in note['body'] and len(records(e, '프로젝트 A')) == 2
    w = e.put(f"/api/projects/{b['id']}/report", json={'week': WEEK, 'version': 0, 'guideline_version': b['guideline_version'], 'sections': sections('정수장 점검')}).json()
    assert e.post(f"/api/projects/{b['id']}/submit", json={'week': WEEK, 'version': w['version'], 'confirmed': True, 'request_key': 'k2'}).status_code == 200
    wait()
    assert any('정수장 점검' in r['preview'] or r['subject'].endswith('alice') for r in records(e, '정수장'))
