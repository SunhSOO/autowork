import copy
import io
from openpyxl import load_workbook
from test_app import env, client, save, submit, sections, WEEK


def meeting(title='전체 회의', dates=None, details=None):
    body=sections(title)
    body[0]['items'][0].update(dates=dates if dates is not None else ['2026-10-14'], details=details or ['진행 상황 공유'])
    return body


def test_combines_same_meeting_without_changing_personal_reports(env):
    app,a,e,f,p,ids=env
    left=meeting(details=['진행 상황 공유','API 일정 확인'])
    left[0]['items'][0]['collaborators']=[{'id':ids['admin']}]
    right=meeting('  전체   회의 ',details=['진행 상황 공유','화면 일정 확인'])
    assert submit(e,p,save(e,p,left).json()['version']).status_code==200
    assert submit(f,p,save(f,p,right).json()['version']).status_code==200
    before=[c.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['sections'] for c in [e,f]]
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    items=summary['sections'][0]['items']
    assert len(items)==1
    assert items[0]['author']=='alice, bob'
    assert items[0]['details']==['진행 상황 공유','API 일정 확인','화면 일정 확인']
    assert items[0]['dates']==['2026-10-14']
    assert {x['id'] for x in items[0]['collaborators']}==set(ids.values())
    assert len(summary['sources'])==2
    assert [r['sections'] for r in summary['sources']]==before
    result=a.get(f'/api/reporting/export?week={WEEK}&format=both')
    assert result.status_code==200
    wb=load_workbook(io.BytesIO(result.content))
    cells=[v for row in wb['프로젝트 전체 보고'].values for v in row if isinstance(v,str)]
    assert cells.count('전체 회의')==1
    assert 'alice, bob' in cells
    for name in ['alice','bob']:
        sheet=next(s for s in wb if s.title.startswith('개별') and name in s.title)
        assert any('회의' in str(v) for row in sheet.values for v in row)
    assert [c.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['sections'] for c in [e,f]]==before


def test_auto_merge_is_conservative_and_does_not_mutate_sources():
    from server.reports import combine_submitted_sections
    def source(uid=1,pid=1,title='전체 회의',dates=None):
        return {'user_id':uid,'project_id':pid,'name':'동명이인','username':f'user{uid}','sections':meeting(title,dates)}
    good=[source(),source(2)]
    original=copy.deepcopy(good)
    combined=combine_submitted_sections(good)
    assert len(combined[0]['items'])==1
    assert combined[0]['items'][0]['author']=='동명이인 (user1), 동명이인 (user2)'
    assert good==original
    for sources in [
        [source(),source(2,dates=['2026-10-15'])],
        [source(dates=[]),source(2,dates=[])],
        [source(title='개발'),source(2,title='개발')],
        [source(),source(2,pid=2)],
        [source(),source()],
        [source(),source(2,title='다른 회의')],
    ]:
        assert len(combine_submitted_sections(sources)[0]['items'])==2
    categories=[source(),source(2)]
    categories[1]['sections'][1]['items']=categories[1]['sections'][0]['items']
    categories[1]['sections'][0]['items']=[]
    assert len(combine_submitted_sections(categories)[0]['items'])==1
    assert len(combine_submitted_sections(categories)[1]['items'])==1
    # Ambiguous duplicate entries by one employee are preserved, not silently removed.
    ambiguous=[source(),source(2)]
    ambiguous[0]['sections'][0]['items']*=2
    assert len(combine_submitted_sections(ambiguous)[0]['items'])==3
    # Combining must not exceed the summary editor limits or lose detail lines.
    large=[source(),source(2)]
    for n,r in enumerate(large):r['sections'][0]['items'][0]['details']=[f'{n}-{i}' for i in range(30)]
    assert len(combine_submitted_sections(large)[0]['items'])==2


def test_individual_filter_never_adds_other_reporters_and_summary_is_frozen(env):
    _,a,e,f,p,ids=env
    for c in [e,f]:submit(c,p,save(c,p,meeting()).json()['version'])
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    final=a.post(f"/api/summaries/{summary['id']}/finalize",json={'version':summary['version'],'allow_missing':True}).json()
    assert len(final['sections'][0]['items'])==1
    data=a.get(f"/api/reporting/export?week={WEEK}&format=integrated&user_id={ids['alice']}")
    wb=load_workbook(io.BytesIO(data.content));text=' '.join(str(v) for row in wb['프로젝트 전체 보고'].values for v in row if v is not None)
    assert 'bob' not in text
    report=f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()
    revised=f.post(f"/api/projects/{p['id']}/report/revise",json={'week':WEEK,'version':report['version'],'confirmed':True}).json()
    submit(f,p,save(f,p,meeting(dates=['2026-10-15']),revised['version']).json()['version'])
    kept=a.get(f"/api/summaries/{final['id']}").json()
    assert kept['sections']==final['sections'] and kept['stale']
    newer=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert len(newer['sections'][0]['items'])==2
