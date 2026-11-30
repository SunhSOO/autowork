from test_app import env, client


def test_automation_uses_existing_login_and_separate_projects(env):
    app,a,e,_,_,_=env
    assert client(app).get('/automation/api/projects').status_code==401
    response=e.get('/automation/')
    assert response.status_code==200
    assert '/automation/api/' in response.text
    created=e.post('/automation/api/project/create',json={'name':'별도 업무 프로젝트'})
    assert created.status_code==200,created.text
    projects=e.get('/automation/api/projects').json()['projects']
    assert any(p['name']=='별도 업무 프로젝트' for p in projects)
    assert not any(p['name']=='별도 업무 프로젝트' for p in e.get('/api/projects').json())
    state=e.get('/automation/api/state',params={'p':'별도 업무 프로젝트'})
    assert state.status_code==200,state.text


def test_employee_cannot_change_shared_settings_or_delete_projects(env):
    _,a,e,_,_,_=env
    for path in ['settings/mail','settings/ai','settings/readonly','settings/weekly','project/delete','confirm','reject','contrib']:
        assert e.post('/automation/api/'+path,json={}).status_code==403,path
    assert e.get('/automation/api/state?p=../../private').status_code in (400,404)
    assert e.post('/automation/api/project/create',json={'name':'../../private'}).status_code==400
    assert e.post('/automation/api/project/create',json={'name':'blocked'},headers={'Origin':'http://untrusted.test'}).status_code==403


def test_tasks_track_authenticated_author_and_downloads_stay_in_project(env):
    _,a,e,_,_,_=env
    e.post('/automation/api/project/create',json={'name':'업무 테스트'})
    result=e.post('/automation/api/task-add',json={'p':'업무 테스트','name':'문서 작성','owner':'alice','by':'가짜 관리자','today':'2026-10-23'})
    assert result.status_code==200,result.text
    state=e.get('/automation/api/state?p=업무 테스트').json()
    assert any(t['name']=='문서 작성' for t in state['tasks'])
    assert e.get('/automation/download?p=업무 테스트&rel=../../config/local_settings.yaml').status_code==400


def test_migrated_mail_attachment_download_preserves_original_note(env):
    _,a,e,_,_,_=env
    e.post('/automation/api/project/create',json={'name':'P'})
    from pathlib import Path
    from gailab_automation.server import webapp as w
    p=w.core.project(w.CFG,'P')
    folder=Path(w.CFG['files_dir'])/'P'/'01_mail';folder.mkdir(parents=True)
    (folder/'attachment.txt').write_text('original attachment',encoding='utf-8')
    original='[attachment](file://C:/Users/employee/Desktop/업무자동화/files/P/01_mail/attachment.txt)'
    p.put('sources','mail',{'attachments':[original]},'Mail body')
    response=e.get('/automation/api/note?p=P&kind=sources&name=mail').json()
    link=response['meta']['attachments'][0].split('](',1)[1][:-1]
    assert link.startswith('/automation/download?')
    assert e.get(link).text=='original attachment'
    assert p.get('sources','mail')[0]['attachments']==[original]
