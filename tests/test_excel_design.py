import io
from openpyxl import load_workbook
from test_app import env, save, submit, sections, WEEK


def test_all_exports_use_readable_design_without_usage_sections(env):
    _,a,e,_,p,_=env
    body=sections('업무 제목 분리')
    body[0]['items'][0]['details']=['세부 내용 첫째','세부 내용 둘째','세부 내용 셋째','세부 내용 넷째','세부 내용 다섯째']
    r=save(e,p,body).json(); submit(e,p,r['version'])
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    urls=[f'/api/reporting/export?week={WEEK}&format={k}' for k in ['individual','integrated','both']]
    urls.append(f"/api/summaries/{summary['id']}/export")
    for url in urls:
        wb=load_workbook(io.BytesIO(a.get(url).content))
        legacy='/summaries/' in url
        assert wb.sheetnames[0]==('요약 대시보드' if legacy else '전체 현황' if 'individual' in url else '통합 현황')
        all_text=' '.join(str(c.value or '') for sh in wb for row in sh for c in row)
        for forbidden in ['Claude 사용','Claude 세션','입력 토큰','출력 토큰','활성 세션','시간대별 활동']:
            assert forbidden not in all_text
        assert '2026-10-18' in all_text
        for sh in wb:
            assert not sh.sheet_view.showGridLines
            assert sh.sheet_view.view=='normal'
            assert sh.sheet_properties.pageSetUpPr.autoPageBreaks is False
            assert str(sh.page_setup.paperSize)==sh.PAPERSIZE_A4
            assert sh.print_options.horizontalCentered
            assert sh.page_setup.orientation=='landscape' and sh.page_setup.fitToHeight==0
            if not legacy:
                assert sh.sheet_view.showRowColHeaders is False
                assert sh.column_dimensions['A'].fill.fgColor.rgb[-6:]=='D6D3D1'
            assert sh.print_area
            panes=[selection.pane for selection in sh.sheet_view.selection]
            assert len(panes)==len(set(panes)), 'Duplicate pane selections cause Excel to reject the workbook'
            for row in sh:
                for c in row:
                    assert c.data_type!='f'
        assert '세부 내용 다섯째' in all_text
        assert '제출 현황' in wb.sheetnames


def test_very_long_task_keeps_tail_and_uses_printable_continuations(env):
    _,a,e,_,p,_=env
    body=sections('=SUM(1,2)')
    body[0]['items'][0]['details']=['가나다라마바사아자차'*150+f' 끝표시{i}' for i in range(30)]
    r=save(e,p,body).json(); submit(e,p,r['version'])
    wb=load_workbook(io.BytesIO(e.get(f'/api/reporting/export?week={WEEK}&format=individual').content))
    sh=next(s for s in wb if s.title.startswith('개별_'))
    text=''.join(str(c.value or '') for row in sh for c in row)
    for i in range(30): assert f'끝표시{i}' in text
    assert '계속' in text
    assert all((d.height or 0)<=360 for d in sh.row_dimensions.values())
    assert not any(c.data_type=='f' for row in sh for c in row)


def test_empty_exports_have_zero_counts_and_no_invented_tasks(env):
    _,a,_,_,_,_=env
    wb=load_workbook(io.BytesIO(a.get(f'/api/reporting/export?week={WEEK}&format=both').content))
    assert wb.sheetnames[:4]==['통합 현황','프로젝트별 현황','참여 일정','전체 현황']
    values=' '.join(str(c.value or '') for row in wb['전체 현황'] for c in row)
    assert '0 / 1건 제출' in values
    assert '제출된 보고가 없습니다.' in ' '.join(str(c.value or '') for sh in wb for row in sh for c in row)


def test_combined_export_collects_all_projects_and_separates_people(env):
    _,a,e,f,p,ids=env
    full_name='지능형 수도관제 시스템 개발 용역(EPS-EnE)'
    q=a.post('/api/projects',json={'name':full_name,'members':[ids['alice'],ids['bob']]}).json()
    for person,project,title in [(e,p,'A의 alice 업무'),(f,p,'A의 bob 업무'),(e,q,'B의 alice 업무')]:
        r=save(person,project,sections(title)).json(); assert submit(person,project,r['version']).status_code==200
    wb=load_workbook(io.BytesIO(a.get(f'/api/reporting/export?week={WEEK}&format=both').content))
    assert '통합 주간보고' not in wb.sheetnames
    assert wb.sheetnames[:5]==['통합 현황','프로젝트별 현황','참여 일정','전체 현황','프로젝트 전체 보고']
    projects=[s for s in wb if s.title=='프로젝트 전체 보고']
    people=[s for s in wb if s.title.startswith('개별_')]
    assert len(projects)==1 and len(people)==2
    assert wb.active.title=='통합 현황'
    assert not any(s.title.startswith('프로젝트_') for s in wb)
    def text(sheet): return ' '.join(str(c.value or '') for row in sheet for c in row)
    pa=projects[0]
    assert all(value in text(pa) for value in ['A의 alice 업무','A의 bob 업무','B의 alice 업무',full_name])
    assert sum(c.value=='이번 주 수행 업무' for row in pa for c in row)==2
    alice=next(s for s in people if 'alice' in s.title)
    bob=next(s for s in people if 'bob' in s.title)
    assert 'A의 alice 업무' in text(alice) and 'B의 alice 업무' in text(alice)
    assert 'A의 bob 업무' not in text(alice) and 'A의 alice 업무' not in text(bob)
    links=[c.hyperlink.location for row in wb['전체 현황'] for c in row if c.hyperlink]
    assert all(f"'{s.title}'!A1" in links for s in people)


def test_combined_sheet_names_are_safe_unique_and_filter_scoped(env):
    _,a,e,f,p,ids=env
    name="'매우 긴 / 프로젝트 이름 [검증] "*3
    a.put(f"/api/projects/{p['id']}",json={'name':name})
    q=a.post('/api/projects',json={'name':name,'members':[ids['alice']]}).json()
    for person,team,title in [(e,'SI팀','허용된 업무'),(f,'AI개발팀','다른팀 비공개 업무')]:
        person.put('/api/profile',json={'name':'동명이인','team':team,'position':'팀원'})
        r=save(person,p,sections(title)).json(); submit(person,p,r['version'])
    r=save(e,q).json(); submit(e,q,r['version'])
    for team in ['', 'SI팀']:
        wb=load_workbook(io.BytesIO(a.get(f'/api/reporting/export?week={WEEK}&format=both&team={team}').content))
        names=wb.sheetnames
        assert len(names)==len(set(n.lower() for n in names))
        assert all(len(n)<=31 and not any(c in n for c in '[]:*?/\\') for n in names)
        assert '프로젝트 전체 보고' in names
        assert sum(c.value==name.strip() for row in wb['프로젝트 전체 보고'] for c in row)==2
        assert '개별_동명이인' in names
        assert ('개별_동명이인_2' in names)==(not team)
        if team:
            assert '다른팀 비공개 업무' not in ' '.join(str(c.value or '') for s in wb for row in s for c in row)
    own=load_workbook(io.BytesIO(e.get(f'/api/reporting/export?week={WEEK}&format=individual').content))
    assert [n for n in own.sheetnames if n.startswith('개별_')]==['개별_동명이인']


def test_cards_scale_sort_and_link_without_inventing_dates():
    from server.reporting import export_reporting
    targets=[]; reports=[]
    for i in range(11):
        target=dict(user_id=i+1,project_id=1,project_name='공용 프로젝트',name=f"직원'{i}",
                    username=f'account{i}',team='SI팀',rank='책임' if i==10 else '연구원',position='팀원',
                    state='submitted',submitted='2026-10-15T12:00:00+09:00')
        targets.append(target); reports.append({**target,'sections':sections(f'업무{i}')})
    w=load_workbook(io.BytesIO(export_reporting(dict(week=WEEK,team='',targets=targets,reports=reports),'both')))
    people=[s for s in w if s.title.startswith('개별_')]
    assert len(people)==11 and people[0].title=="개별_직원'10"
    locations={c.hyperlink.location for row in w['전체 현황'] for c in row if c.hyperlink}
    assert locations=={"'"+s.title.replace("'","''")+"'!A1" for s in people}
    assert not any(str(c.value or '').endswith("'!A1") for row in w['전체 현황'] for c in row)
    assert w['전체 현황'].max_row>40  # fourth card row, no fixed ten-person limit
    for s in people:
        header=next(c for row in s for c in row if c.value=='10/12')
        assert all(s.cell(header.row+1,col).fill.fgColor.rgb[-6:] not in ('16876F','C17A00')
                   for col in range(header.column,header.column+7))
    assert all(c.hyperlink.target is None for s in w for row in s for c in row if c.hyperlink)


def test_personal_export_preserves_other_issues_and_partial_submission(env):
    _,a,e,_,p,ids=env
    q=a.post('/api/projects',json={'name':'미제출 프로젝트','members':[ids['alice']]}).json()
    body=sections('일반 업무')
    body[3]={'key':'other','none':False,'items':[{'title':'기타 업무 원문','details':['원문 상세 기타']}]} 
    body[4]={'key':'issues','none':False,'items':[{'title':'이슈 원문','details':['원문 상세 이슈']}]} 
    r=save(e,p,body).json(); submit(e,p,r['version'])
    w=load_workbook(io.BytesIO(e.get(f'/api/reporting/export?week={WEEK}&format=individual').content))
    text=' '.join(str(c.value or '') for s in w for row in s for c in row)
    assert all(t in text for t in ['기타 업무 원문','원문 상세 기타','이슈 원문','원문 상세 이슈','1 / 2건 제출'])
    assert '기타 업무·이슈' in w.sheetnames
