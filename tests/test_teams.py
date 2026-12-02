import io
import sqlite3
from openpyxl import load_workbook
from test_app import env, client, save, submit, sections, WEEK, PASSWORD


def test_signup_profile_validation_and_self_update(env):
    app,a,e,f,p,ids=env
    c=client(app)
    base={'username':'newworker','name':'신입','password':PASSWORD}
    assert c.post('/api/signup',json=base).status_code==422
    assert c.post('/api/signup',json={**base,'team':'외부팀','position':'사원'}).status_code==422
    from test_app import join
    join(a,c,{**base,'team':'SI팀','position':'사원'})
    assert c.get('/api/me').json()['user']['team']=='SI팀'
    assert c.put('/api/profile',json={'name':'수정 이름','position':'대리','team':'AI개발팀','role':'admin','id':ids['bob']}).status_code==200
    me=c.get('/api/me').json()['user']
    assert me['name']=='수정 이름' and me['position']=='대리' and me['role']=='employee'
    assert f.get('/api/me').json()['user']['name']=='bob'


def test_all_projects_visible_self_join_and_closed_period_unchanged(env,monkeypatch):
    monkeypatch.setattr("server.app.current_week",lambda:WEEK)
    app,a,e,f,p,ids=env
    q=a.post('/api/projects',json={'name':'공용 프로젝트','members':[ids['bob']]}).json()
    assert e.get(f"/api/projects/{q['id']}").status_code==200
    projects=e.get('/api/projects').json()
    assert next(x for x in projects if x['id']==q['id'])['is_member'] is False
    assert save(e,q).status_code==403
    a.get(f"/api/projects/{q['id']}/review?week={WEEK}")
    assert e.post(f"/api/projects/{q['id']}/join",json={'user_id':ids['alice']}).status_code==200
    assert save(e,q).status_code==200
    targets=a.get(f"/api/projects/{q['id']}/review?week={WEEK}").json()['targets']
    assert {x['id'] for x in targets}=={ids['alice'],ids['bob']}
    # An idempotent join cannot undo an administrator's explicit target exclusion.
    a.put(f"/api/projects/{q['id']}/targets",json={'week':WEEK,'targets':[ids['bob']]})
    e.post(f"/api/projects/{q['id']}/join",json={})
    assert save(e,q,version=1).status_code==403
    # A closed reporting period is not reopened or changed by a new participant.
    r=save(f,q).json(); submit(f,q,r['version'])
    s=a.post(f"/api/projects/{q['id']}/summaries",json={'week':WEEK}).json()
    a.post(f"/api/summaries/{s['id']}/finalize",json={'version':s['version']})
    a.put('/api/profile',json={'name':'관리자','team':'SI팀','position':'팀장'})
    a.post(f"/api/projects/{q['id']}/join",json={})
    review=a.get(f"/api/projects/{q['id']}/review?week={WEEK}").json()
    assert review['closed'] and {t['id'] for t in review['targets']}=={ids['bob']}
    a.put(f"/api/projects/{q['id']}",json={'status':'closed'})
    from test_app import join
    c=client(app); join(a,c,{'username':'third','name':'third','password':PASSWORD,'team':'SI팀','position':'사원'})
    assert c.post(f"/api/projects/{q['id']}/join",json={}).status_code==409


def test_team_exports_individual_and_integrated_are_scoped_and_snapshot_based(env):
    app,a,e,f,p,ids=env
    for c,team,title in [(e,'SI팀','SI 수행'),(f,'AI개발팀','AI 수행')]:
        assert c.put('/api/profile',json={'name':c.get('/api/me').json()['user']['name'],'team':team,'position':'책임'}).status_code==200
        r=save(c,p,sections(title)).json(); assert submit(c,p,r['version']).status_code==200
    # New profile does not silently reclassify a past submitted report.
    e.put('/api/profile',json={'name':'변경 이름','team':'AI개발팀','position':'수석'})
    si=a.get('/api/reporting',params={'week':WEEK,'team':'SI팀'}).json()
    assert len(si['reports'])==1 and si['reports'][0]['name']=='alice'
    assert si['reports'][0]['position']=='책임' and si['reports'][0]['team']=='SI팀'
    assert e.get('/api/reporting',params={'week':WEEK,'user_id':ids['bob']}).status_code==403
    assert len(e.get('/api/reporting',params={'week':WEEK}).json()['reports'])==1
    assert e.get('/api/reporting/export',params={'week':WEEK,'format':'integrated'}).status_code==403
    assert e.get('/api/reporting/export',params={'week':WEEK,'format':'individual'}).status_code==200
    for kind in ['integrated','individual','both']:
        out=a.get('/api/reporting/export',params={'week':WEEK,'team':'SI팀','format':kind})
        assert out.status_code==200
        wb=load_workbook(io.BytesIO(out.content))
        values=' '.join(str(c.value) for sh in wb for row in sh for c in row)
        assert 'SI 수행' in values and 'AI 수행' not in values
        assert ('프로젝트 전체 보고' in wb.sheetnames)==(kind!='individual')
        assert any(n.startswith('개별_') for n in wb.sheetnames)==(kind!='integrated')
        assert '책임' in values and 'SI팀' in values
        assert not any(c.data_type=='f' for sh in wb for row in sh for c in row)
    assert a.get('/api/reporting',params={'week':WEEK,'team':'unknown'}).status_code==422


def test_existing_database_migration_preserves_users_and_reports(tmp_path):
    from server.db import initialize
    path=tmp_path/'old.sqlite3'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,name TEXT,password TEXT,role TEXT,active INTEGER,must_change INTEGER,created TEXT)')
        c.execute("INSERT INTO users VALUES(1,'old','기존','hash','employee',1,0,'2026-01-01')")
    initialize(path); initialize(path)
    with sqlite3.connect(path) as c:
        assert c.execute('SELECT name,team,position FROM users').fetchone()==('기존','','')


def test_individual_export_keeps_each_project_author_snapshot(env):
    _,a,e,f,p,ids=env
    q=a.post('/api/projects',json={'name':'두번째 프로젝트','members':[ids['alice']]}).json()
    r=save(e,p).json(); submit(e,p,r['version'])
    e.put('/api/profile',json={'name':'새 이름','position':'팀장','team':'AI개발팀'})
    r=save(e,q,sections('두번째 수행')).json(); submit(e,q,r['version'])
    out=a.get('/api/reporting/export',params={'week':WEEK,'user_id':ids['alice'],'format':'individual'})
    wb=load_workbook(io.BytesIO(out.content))
    sh=next(sh for sh in wb if sh.title.startswith('개별_'))
    # Author snapshots now appear once in each project's information block.
    def info(project):
        start=next(c.row for row in sh for c in row if c.column==3 and project in str(c.value or ''))
        return list(sh.iter_rows(min_row=start-2,max_row=start,values_only=True))
    first=info('프로젝트 A')
    second=info('두번째 프로젝트')
    assert first and second
    assert 'alice' in str(first) and 'SI팀' in str(first) and '사원' in str(first)
    assert '새 이름' in str(second) and 'AI개발팀' in str(second) and '팀장' in str(second)


def test_request_connection_can_move_between_worker_threads(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from server.db import connection, initialize
    path=tmp_path/'workers.sqlite3'; initialize(path)
    # FastAPI may enter a sync dependency and execute its endpoint on different workers.
    with ThreadPoolExecutor(max_workers=1) as worker:
        cm=connection(path); c=worker.submit(cm.__enter__).result()
        try:
            c.execute("INSERT INTO audit(action) VALUES('thread-switch')")
        except Exception:
            worker.submit(cm.__exit__,None,None,None).result()
            raise
        cm.__exit__(None,None,None)
    with connection(path) as c:
        assert c.execute('SELECT action FROM audit').fetchone()[0]=='thread-switch'
