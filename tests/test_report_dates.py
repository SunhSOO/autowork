import io
import pytest
from openpyxl import load_workbook
from test_app import env, save, submit, sections, WEEK


def test_dates_survive_web_mcp_submission_summary_and_excel(env):
    app,a,e,_,p,_=env
    body=sections('날짜 있는 완료 업무')
    body[0]['items'][0]['dates']=['2026-10-14','2026-10-12','2026-10-14']
    body[0]['items'].append({'title':'예전 날짜 없는 업무','details':[]})
    body[1].update(none=False,items=[{'title':'진행 업무','details':[],'dates':['2026-10-16']}])
    saved=save(e,p,body).json()
    assert saved['sections'][0]['items'][0]['dates']==['2026-10-12','2026-10-14']
    from fastapi.testclient import TestClient
    token=e.post('/api/connections',json={'app':'code','label':'날짜 검증'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    result=m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':saved['version'],'guideline_version':p['guideline_version'],'sections':saved['sections']})
    assert result.status_code==200
    current=e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()
    assert current['sections']==saved['sections']
    assert submit(e,p,current['version']).status_code==200
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert summary['sections'][0]['items'][0]['dates']==['2026-10-12','2026-10-14']
    for format in ['individual','both']:
        response=a.get(f'/api/reporting/export?week={WEEK}&format={format}')
        assert response.status_code==200
        w=load_workbook(io.BytesIO(response.content))
        s=w['개별_alice']
        first=next(c for row in s for c in row if c.value=='10/12')
        colors=lambda offset:[s.cell(first.row+offset,first.column+i).fill.fgColor.rgb[-6:] for i in range(7)]
        assert [i for i,color in enumerate(colors(1)) if color=='16876F']==[0,2]
        assert not any(color in ['16876F','C17A00'] for color in colors(2))
        assert [i for i,color in enumerate(colors(3)) if color=='C17A00']==[4]
        assert '날짜 미입력' in [c.value for row in s for c in row]


@pytest.mark.parametrize('dates',[None,'2026-10-12',['2026-02-30'],['20261012'],[42],['2026-10-12']*367])
def test_invalid_dates_rejected_without_writing(env,dates):
    _,_,e,_,p,_=env
    body=sections(); body[0]['items'][0]['dates']=dates
    assert save(e,p,body).status_code==422
    assert e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['id'] is None


def test_dates_without_title_not_discarded(env):
    _,_,e,_,p,_=env
    body=sections(''); body[0]['items'][0].update(details=[],dates=[WEEK])
    assert save(e,p,body).status_code==422
