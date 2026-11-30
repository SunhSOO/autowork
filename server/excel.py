from .excel_style import (Sheet, dashboard, source_info, tasks, task_chunks, item_details, workbook,
                          submission_sheet, save_workbook)


def export_workbook(summary):
    wb=workbook(); sources=summary['sources']; project=summary['project_snapshot']
    supplied={r['user_id']:r for r in sources}
    targets=[]
    for person in summary['targets']:
        source=supplied.get(person['id'])
        targets.append({**person,**({k:source.get(k,'') for k in ('name','team','rank','position')} if source else {}),
                        'project_name':project['name'],'state':'submitted' if source else 'empty',
                        'submitted':source.get('submitted') if source else None})
    meta=f"{project['name']} | {'확정' if summary['state']=='final' else '초안'} v{summary['number']} | 제출 {len(supplied)}명 / 대상 {len(targets)}명"
    dashboard(wb,summary['week'],[summary['sections']],meta+' | 관리자 종합 내용 기준')
    s=Sheet(wb,'종합 주간보고','지아이랩 프로젝트 주간보고',summary['week'],meta=meta)
    s.text(f"{project.get('department','')} · 담당 {project.get('owner_name','미지정')}")
    s.section('종합 업무 보고'); tasks(s,summary['sections'],with_author=True)
    s.space(); s.text('※ 종합본 생성 당시의 제출 내용과 관리자 편집 내용을 보관한 보고입니다.',size=9); s.finish()
    s=Sheet(wb,'직원별 상세','직원별 제출 상세',summary['week'],meta=meta)
    for source in sources:
        source_info(s,{**source,'project_name':project['name']})
        tasks(s,source['sections']); s.space(18)
    if not sources: s.text('제출된 보고가 없습니다.')
    s.finish()
    s=Sheet(wb,'이슈사항','주간 이슈사항',summary['week'],meta=meta)
    issue_sources=[('관리자 종합',summary['sections'][4],True)]
    issue_sources.extend((f"직원 제출 원문 · {r['name']}",r['sections'][4],False) for r in sources)
    any_issue=False
    for label,section,with_author in issue_sources:
        if not section['items']: continue
        any_issue=True; s.section(label)
        s.header(['No','업무 항목','세부 내용','담당자' if with_author else '비고'])
        for index,item in enumerate(section['items'],1):
            for part,chunk in enumerate(task_chunks(item_details(item))):
                s.record([f'{index:02d}' if not part else '계속',item['title']+(' (계속)' if part else ''),chunk,item.get('author','') if with_author else ''],bold_cols=(2,),muted_cols=(1,))
    if not any_issue: s.text('제출된 이슈 없음')
    s.finish()
    submission_sheet(wb,summary['week'],targets,meta+' | 종합본 생성 당시 기준')
    return save_workbook(wb)
