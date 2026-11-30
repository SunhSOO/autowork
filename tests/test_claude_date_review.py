import io
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from test_app import env, save, submit, sections, WEEK


def test_claude_prefills_dates_employee_changes_them_and_excel_uses_correction(env):
    app,_,e,_,p,_=env
    token=e.post('/api/connections',json={'app':'code','label':'날짜 검토'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    request=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK}).json()
    assert 'dates 배열' in request['prompt'] and '내가 수정한 날짜는 보존' in request['prompt']
    context=m.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).json()
    guidelines=m.post('/api/mcp/get_guidelines',json={'project_id':p['id']}).json()
    assert guidelines['date_guidance'] in context['workflow']
    assert 'dates=[]' in guidelines['date_guidance']
    body=sections('Claude 작성 업무');body[0]['items'][0]['dates']=[WEEK,'2026-10-13']
    response=m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':0,'guideline_version':p['guideline_version'],'sections':body})
    assert response.status_code==200
    draft=e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()
    assert draft['sections'][0]['items'][0]['dates']==[WEEK,'2026-10-13']
    draft['sections'][0]['items'][0]['dates']=['2026-10-14']
    edited=save(e,p,draft['sections'],draft['version']).json()
    latest=m.post('/api/mcp/get_my_report',json={'project_id':p['id'],'week':WEEK}).json()
    assert latest['sections'][0]['items'][0]['dates']==['2026-10-14']
    assert m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':draft['version'],'guideline_version':p['guideline_version'],'sections':body}).status_code==409
    assert submit(e,p,edited['version']).status_code==200
    w=load_workbook(io.BytesIO(e.get(f'/api/reporting/export?week={WEEK}&format=individual').content))
    s=w['개별_alice']; first=next(c for row in s for c in row if c.value=='10/12')
    colored=[i for i in range(7) if s.cell(first.row+1,first.column+i).fill.fgColor.rgb[-6:]=='16876F']
    assert colored==[2]
