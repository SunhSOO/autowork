"""Weekly employee and team exports from submitted personal reports."""
import json
from fastapi import HTTPException
from datetime import date, timedelta
from .reports import TEAMS, week_value, report_dict, combine_submitted_sections, now
from .roles import sees_all
from .excel_style import Sheet, tasks, task_chunks, item_details, workbook, save_workbook, named_sheet, STATES
from .excel_cards import build_overview, build_person, table_sheet, rank_key, frame_sheet, paper
from .excel_status import status_sheets
from .status_report import status_model
from .status_pdf import status_pdf


def hidden_projects(c, week):
    """(user_id, project_id) pairs switched off as of this week; the latest choice carries forward."""
    rows = c.execute('SELECT user_id,project_id,visible FROM project_visibility v WHERE week=(SELECT MAX(week) FROM project_visibility '
                     'WHERE user_id=v.user_id AND project_id=v.project_id AND week<=?)', (week,))
    return {(r['user_id'], r['project_id']) for r in rows if not r['visible']}


def set_visibility(c, user, body):
    """Show or hide one project in a person's weekly report without touching the report itself."""
    week = week_value(body.get('week'))
    uid, pid, visible = body.get('user_id', user['id']), body.get('project_id'), body.get('visible')
    if type(uid) is not int or type(pid) is not int or type(visible) is not bool:
        raise HTTPException(422, '표시할 프로젝트를 확인해 주세요.')
    if user['role'] != 'admin' and uid != user['id']:
        raise HTTPException(403, '본인 보고의 프로젝트 표시만 변경할 수 있습니다.')
    if not c.execute('SELECT 1 FROM users WHERE id=?', (uid,)).fetchone():
        raise HTTPException(404, '직원을 찾을 수 없습니다.')
    if not c.execute('SELECT 1 FROM projects WHERE id=?', (pid,)).fetchone():
        raise HTTPException(404, '프로젝트를 찾을 수 없습니다.')
    # A submitted report is evidence of work this week, so it always stays in the report.
    if not visible and c.execute("SELECT 1 FROM reports WHERE project_id=? AND user_id=? AND week=? AND state='submitted'", (pid, uid, week)).fetchone():
        raise HTTPException(409, '제출한 보고가 있는 프로젝트는 숨길 수 없습니다.')
    c.execute('INSERT INTO project_visibility VALUES(?,?,?,?,?) ON CONFLICT(user_id,project_id,week) DO UPDATE SET visible=excluded.visible,updated=excluded.updated',
              (uid, pid, week, int(visible), now()))
    return {'user_id': uid, 'project_id': pid, 'week': week, 'visible': visible}


def reporting_data(c, user, week, team='', user_id=None):
    week_value(week)
    if team not in ['', *TEAMS]:
        raise HTTPException(422, '팀을 확인해 주세요.')
    if not sees_all(user):   # 관리자·대표는 모든 직원, 직원은 본인 것만
        if user_id is not None and user_id != user['id']:
            raise HTTPException(403, '본인의 보고만 조회할 수 있습니다.')
        user_id = user['id']
    if user_id is not None and not c.execute('SELECT 1 FROM users WHERE id=?', (user_id,)).fetchone():
        raise HTTPException(404, '직원을 찾을 수 없습니다.')
    users = {r['id']: dict(r) for r in c.execute('SELECT id,name,username,team,rank,position FROM users')}
    targets, reports = [], []
    hidden = hidden_projects(c, week)
    for project in c.execute('SELECT id,name,status FROM projects ORDER BY name,id').fetchall():
        period = c.execute('SELECT targets FROM periods WHERE project_id=? AND week=?', (project['id'], week)).fetchone()
        rows = {r['user_id']: r for r in c.execute("SELECT * FROM reports WHERE project_id=? AND week=? AND state!='deleted'", (project['id'], week))}
        # Existing period targets remain authoritative, including explicit exclusions.
        ids = json.loads(period['targets']) if period else [r[0] for r in c.execute('SELECT m.user_id FROM members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.active=1', (project['id'],))] if project['status']=='active' else []
        for uid in ids:
            if uid not in users or (user_id is not None and user_id != uid):
                continue
            person = dict(users[uid]); row = rows.get(uid)
            if row and row['state']=='submitted':
                # Pre-migration reports have no reliable historical team/title.
                person.update({'rank':'', **(json.loads(row['author_snapshot']) if row['author_snapshot'] else {'team':'', 'position':''})})
            if team and person['team'] != team:
                continue
            state = row['state'] if row else 'empty'
            target = {**person, 'user_id':uid, 'project_id':project['id'], 'project_name':project['name'], 'state':state, 'submitted':row['submitted'] if row else None,
                      'visible':state=='submitted' or (uid, project['id']) not in hidden}
            targets.append(target)
            if row and row['state']=='submitted':
                reports.append({**report_dict(row), **{k:target[k] for k in ['name','username','team','rank','position','project_name']}})
    targets.sort(key=lambda r:(r['team'], r['name'], r['user_id'], r['project_name']))
    reports.sort(key=lambda r:(r['team'], r['project_name'], r['name'], r['user_id']))
    return {'week':week, 'team':team, 'user_id':user_id, 'targets':targets, 'reports':reports}


def export_people(data):
    """Adapt authorized report rows to the layout, keeping per-project snapshots."""
    people={}
    sources={(r['user_id'],r['project_id']):r for r in data['reports']}
    for target in data['targets']:
        uid=target['user_id']; source=sources.get((uid,target['project_id']))
        row=source or target
        block={k:row.get(k,'') for k in ('name','team','rank')}
        block.update(account=row['username'],role=row.get('position',''),project=row['project_name'],
                     submitted_at=(row.get('submitted') or '').replace('T',' ')[:16] if source else None,
                     state=row.get('state','empty'),tasks=[])
        if source:
            for section,label in zip(source['sections'],['이번 주 수행 업무','진행 중인 업무','다음 주 계획','기타 업무','이슈사항']):
                block['tasks'].extend({**item,'category':label} for item in section['items'])
        if uid not in people:
            # Prefer submitted identity for the tab/card; each block retains its own identity.
            author=next((r for r in data['reports'] if r['user_id']==uid),target)
            people[uid]={'user_id':uid,'name':author['name'],'account':author['username'],
                         'team':author.get('team',''),'rank':author.get('rank',''),
                         'role':author.get('position',''),'tasks':[],'blocks':[]}
        people[uid]['blocks'].append(block); people[uid]['tasks'].extend(block['tasks'])
    for person in people.values():
        blocks=person['blocks']; count=sum(bool(b['submitted_at']) for b in blocks)
        person.update(project=' / '.join(b['project'] for b in blocks),
                      complete=count==len(blocks),submitted_at=max((b['submitted_at'] for b in blocks if b['submitted_at']),default=None),
                      status_label=f'{count} / {len(blocks)}건 제출')
    return sorted(people.values(),key=lambda p:(*rank_key(p),p['user_id']))


def export_reporting(data, kind='both'):
    # Projects switched off for the week are left out of every sheet; their history stays in the database.
    data={**data,'targets':[t for t in data['targets'] if t.get('visible',True)]}
    if kind=='pdf': return status_pdf(status_model(data))
    wb=workbook(); reports=data['reports']; targets=data['targets']; people=export_people(data)
    # 통합 보고는 PDF와 같은 통합 현황 3개 시트로 시작한다.
    if kind in ('both','integrated'): status_sheets(wb,status_model(data))
    overview=wb.create_sheet('전체 현황')
    layout={'report_title':'지아이랩 주간보고','period':{'start':data['week'],
            'end':(date.fromisoformat(data['week'])+timedelta(days=6)).isoformat(),'scope':data['team'] or '전체 팀'}}
    meta=f"{data['team'] or '전체 팀'} | 제출 {len(reports)}건 / 대상 {len(targets)}건 | 제출 당시 정보 기준"
    if kind in ('both','integrated'):
        s=Sheet(wb,'프로젝트 전체 보고','지아이랩 프로젝트 전체 보고',data['week'],meta=meta)
        projects={t['project_id']:t['project_name'] for t in targets}
        order={p['user_id']:i for i,p in enumerate(people)}
        for pid,name in sorted(projects.items(),key=lambda item:(item[1],item[0])):
            sources=sorted((r for r in reports if r['project_id']==pid),key=lambda r:order[r['user_id']])
            members=[t for t in targets if t['project_id']==pid]
            s.project_heading(name); s.text(f'제출 {len(sources)}명 / 대상 {len(members)}명')
            if sources:
                s.text(' / '.join(' · '.join(r.get(k) or '미지정' for k in ('name','team','rank','position')) for r in sources),size=9)
                combined=combine_submitted_sections(sources)
                tasks(s,combined,with_author=True)
            else: s.text('제출된 보고가 없습니다.')
            s.space(18)
        if not projects: s.text('해당 주차의 보고 대상 프로젝트가 없습니다.')
        s.text('※ 선택한 팀·직원 범위의 제출 보고만 포함합니다. 같은 제목·날짜의 회의는 합쳐 표시하며 개인 보고는 원문을 유지합니다.',size=9)
        s.finish(); frame_sheet(s.ws,s.widths,s.row); s.ws.sheet_properties.tabColor='172B45'
    if kind in ('individual','both'):
        for person in people:
            name=named_sheet(wb,'개별',person['name']); person['sheet']=name
            ws=wb.create_sheet(name); start=3
            for block in person['blocks']:
                end,last_col=build_person(ws,layout,block,overview.title,start_row=start,finalize=False)
                start=end+3
            paper(ws,last_col,end); ws.sheet_properties.tabColor='172B45'
        if not people:
            s=Sheet(wb,'개별_보고양식','지아이랩 개별 주간보고',data['week'])
            s.text('해당 주차의 보고 대상자가 없습니다.'); s.finish(); frame_sheet(s.ws,s.widths,s.row)
        # Preserve the full original text of categories omitted by the compact personal template.
        extras=[(p,b,t) for p in people for b in p['blocks'] for t in b['tasks'] if t['category'] in ('기타 업무','이슈사항')]
        if extras:
            s=Sheet(wb,'기타 업무·이슈','기타 업무 · 이슈사항',data['week'],meta=meta)
            for person,block,item in extras:
                s.section(f"{person['name']} · {block['project']} · {item['category']}")
                # A compact detail block, without five empty category bands.
                s.header(['No','업무 항목','세부 내용','담당자'])
                for part,chunk in enumerate(task_chunks(item_details(item))):
                    s.record(['01' if not part else '계속',item['title'],chunk,person['name']],bold_cols=(2,))
            s.finish(); frame_sheet(s.ws,s.widths,s.row)
    else:
        for person in people: person['sheet']='프로젝트 전체 보고'
    build_overview(overview,layout,people)
    rows=[([b['name'],b['team'],b['rank'],b['role'],b['project'],
            STATES.get(b['state'],'미제출'),b['submitted_at'] or '—'],set(),p.get('sheet'))
          for p in people for b in p['blocks']]
    table_sheet(wb.create_sheet('제출 현황'),layout,'제출 현황',
                [('이름',12),('팀',14),('직급',12),('직책',10),('프로젝트',42),('상태',14),('제출 시각',20)],
                rows,'대상 없음',status_col=5,link_col=0)
    wb.active=0
    return save_workbook(wb)

