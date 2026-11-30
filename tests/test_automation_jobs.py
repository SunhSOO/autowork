from test_app import env,client

def test_worker_jobs_are_owned_and_project_scoped(env):
    app,a,e,f,_,ids=env
    e.post('/automation/api/project/create',json={'name':'업무 A'})
    e.post('/automation/api/project/create',json={'name':'업무 B'})
    def worker(c):
        token=c.post('/api/connections',json={'app':'code','label':'worker'}).json()['token']
        w=client(app);w.headers['Authorization']='Bearer '+token
        return w
    ew,fw=worker(e),worker(f)
    assert e.post('/api/automation/worker/poll',json={'ready':True}).status_code==401
    assert ew.post('/api/automation/worker/poll',json={'ready':True}).status_code==200
    assert fw.post('/api/automation/worker/poll',json={'ready':True}).status_code==200
    job=e.post('/api/automation/jobs',json={'project':'업무 A','message':'현재 작업 목록을 알려줘','by':'가짜'}).json()
    assert 'id' in job,job
    assert fw.post('/api/automation/worker/poll',json={'ready':True}).json()['job'] is None
    claim=ew.post('/api/automation/worker/poll',json={'ready':True}).json()['job']
    assert claim['id']==job['id']
    assert f.get('/api/automation/jobs/'+job['id']).status_code==404
    assert fw.post('/api/automation/worker/event',json={'id':job['id'],'event':{'t':'done','text':'fake'}}).status_code==404
    tools=ew.post('/api/automation/worker/tools',json={'id':job['id']})
    assert tools.status_code==200,tools.text
    assert any(t['name']=='list_tasks' for t in tools.json()['tools'])
    result=ew.post('/api/automation/worker/call',json={'id':job['id'],'name':'list_projects','arguments':{'project':'업무 B'}})
    assert result.status_code==200,result.text
    assert result.json()==[{'name':'업무 A','status':None}]
    assert ew.post('/api/automation/worker/event',json={'id':job['id'],'event':{'t':'done','text':'finished'}}).status_code==200
    assert e.get('/api/automation/jobs/'+job['id']).json()['status']=='done'
    assert ew.post('/api/automation/worker/call',json={'id':job['id'],'name':'list_tasks','arguments':{}}).status_code==409

def test_offline_worker_does_not_start_a_shared_server_claude(env):
    _,a,e,_,_,_=env
    e.post('/automation/api/project/create',json={'name':'업무 A'})
    response=e.post('/api/automation/jobs',json={'project':'업무 A','message':'test'})
    assert response.status_code==409
