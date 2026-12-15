import json
import re
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime,date,timedelta,timezone
from fastapi import HTTPException
from .db import next_id

KST=timezone(timedelta(hours=9))
KEYS=['done','progress','next','other','issues']
LABELS=['이번 주 수행 업무','진행 중인 업무','다음 주 계획','기타 업무','이슈사항']
TEAMS=['SI팀','AI개발팀']
DEFAULT_GUIDELINES='프로젝트에서 본인이 수행한 업무를 개조식으로 작성합니다.\n• 업무 제목 아래에 세부 내용을 들여씁니다.\n• 완료와 진행 중을 구분하고 결과, 확인된 수치, 예정일을 적습니다.\n• 내용이 없는 항목은 저장 시 자동으로 「해당 없음」으로 처리합니다.\n• 이슈는 상황, 영향, 필요한 지원을 구분합니다.\n• 확인되지 않은 내용은 만들어 넣지 않고 질문합니다.\n• 최종 내용을 확인한 후 제출합니다.'
def now(): return datetime.now(KST).isoformat(timespec='seconds')
def current_week():
    d=datetime.now(KST).date(); return (d-timedelta(days=d.weekday())).isoformat()
def week_value(w):
    try:
        d=date.fromisoformat(w)
        if d.weekday()!=0 or d.isoformat()!=w: raise ValueError()
        return w
    except (TypeError,ValueError): raise HTTPException(422,'보고 주차는 월요일 날짜로 선택해 주세요.')
def text_value(body,key,default='',maximum=2000,required=False):
    value=body.get(key,default)
    if not isinstance(value,str) or len(value)>maximum or (required and not value.strip()):
        raise HTTPException(422,f'{key} 입력을 확인해 주세요.')
    if any(ord(ch)<32 and ch not in '\n\t\r' for ch in value): raise HTTPException(422,'사용할 수 없는 제어 문자가 포함되어 있어요.')
    return value.strip()
def empty_sections(): return [{'key':k,'none':False,'items':[]} for k in KEYS]
def validate_sections(sections,complete=False,summary=False,c=None):
    if not isinstance(sections,list) or len(sections)!=5: raise HTTPException(422,'다섯 개 보고 항목이 필요해요.')
    clean=[]
    people={r['id']:r['name'] for r in c.execute('SELECT id,name FROM users')} if c is not None else None
    for expected,s in zip(KEYS,sections):
        if not isinstance(s,dict) or s.get('key')!=expected or type(s.get('none')) is not bool or not isinstance(s.get('items'),list) or len(s['items'])>(10000 if summary else 100):
            raise HTTPException(422,'보고 항목 형식을 확인해 주세요.')
        items=[]
        for item in s['items']:
            if not isinstance(item,dict): raise HTTPException(422,'업무 형식을 확인해 주세요.')
            title=text_value(item,'title',maximum=300)
            details=item.get('details',[])
            if not isinstance(details,list) or len(details)>50 or not all(isinstance(v,str) and len(v)<=2000 for v in details): raise HTTPException(422,'세부 내용이 너무 길거나 형식이 올바르지 않아요.')
            details=[text_value({'v':v},'v') for v in details if v.strip()]
            dates=item.get('dates',[])
            if not isinstance(dates,list) or len(dates)>366:
                raise HTTPException(422,'업무 날짜는 YYYY-MM-DD 형식의 목록으로 입력해 주세요.')
            try:
                if any(not isinstance(d,str) or date.fromisoformat(d).isoformat()!=d for d in dates): raise ValueError()
            except (ValueError,TypeError):
                raise HTTPException(422,'업무 날짜는 실제 존재하는 YYYY-MM-DD 날짜로 입력해 주세요.')
            dates=sorted(set(dates))
            author=text_value(item,'author',maximum=300) if summary else ''
            selected=item.get('collaborators',[])
            if not isinstance(selected,list) or len(selected)>100: raise HTTPException(422,'협업 인원을 확인해 주세요.')
            collaborators=[]; seen=set()
            for person in selected:
                uid=person.get('id') if isinstance(person,dict) else person
                if type(uid) is not int or uid<=0: raise HTTPException(422,'협업 인원을 확인해 주세요.')
                if uid in seen: continue
                seen.add(uid)
                if people is not None:
                    if uid not in people: raise HTTPException(422,'선택한 협업 직원을 찾을 수 없어요.')
                    name=people[uid]
                else:
                    if not isinstance(person,dict): raise HTTPException(422,'협업 인원의 이름을 확인해 주세요.')
                    name=text_value(person,'name',maximum=60,required=True)
                collaborators.append({'id':uid,'name':name})
            if not title:
                if details or author or collaborators or dates: raise HTTPException(422,'내용·날짜·협업 인원이 있는 업무의 제목을 입력해 주세요.')
                continue
            entry={'title':title,'details':details}
            if summary: entry['author']=author
            if collaborators: entry['collaborators']=collaborators
            if dates: entry['dates']=dates
            items.append(entry)
        if s['none'] and items: raise HTTPException(422,'해당 없음과 업무 내용은 동시에 선택할 수 없어요.')
        clean.append({'key':expected,'none':not bool(items),'items':items})
    if len(json.dumps(clean,ensure_ascii=False).encode('utf-8'))>(10_000_000 if summary else 150000): raise HTTPException(422,'보고서가 너무 커요.')
    return clean
def project_for(c,pid,user,writer=False):
    p=c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
    if not p: raise HTTPException(404,'프로젝트를 찾을 수 없어요.')
    member=c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(pid,user['id'])).fetchone()
    if not member and writer: raise HTTPException(403,'프로젝트 참여를 선택한 뒤 작성해 주세요.')
    return {**dict(p),'is_member':bool(member)}
def period_for(c,pid,week):
    week_value(week)
    r=c.execute('SELECT * FROM periods WHERE project_id=? AND week=?',(pid,week)).fetchone()
    if not r:
        ids=[x[0] for x in c.execute('SELECT m.user_id FROM members m JOIN users u ON m.user_id=u.id WHERE project_id=? AND u.active=1 ORDER BY m.user_id',(pid,))]
        c.execute('INSERT INTO periods(project_id,week,targets) VALUES(?,?,?)',(pid,week,json.dumps(ids)))
        r=c.execute('SELECT * FROM periods WHERE project_id=? AND week=?',(pid,week)).fetchone()
    return dict(r)
def report_dict(r):
    d=dict(r); d['sections']=json.loads(d['sections'])
    # Retain the version after deletion so an old browser/Claude cannot recreate
    # the report using a stale version. Deleted content is no longer current.
    if d['state']=='deleted': d.update(state='draft',deleted=True)
    return d
def get_report(c,pid,user,week):
    p=project_for(c,pid,user,writer=True); week_value(week)
    r=c.execute('SELECT * FROM reports WHERE project_id=? AND user_id=? AND week=?',(pid,user['id'],week)).fetchone()
    return report_dict(r) if r else {'id':None,'project_id':pid,'user_id':user['id'],'week':week,'state':'draft','version':0,'guideline_version':p['guideline_version'],'sections':empty_sections(),'reason':''}
def writable(c,pid,user,week):
    p=project_for(c,pid,user,writer=True)
    if user.get('team') not in TEAMS or not user.get('position'):
        raise HTTPException(422,'내 정보에서 소속 팀과 직책을 먼저 입력해 주세요.')
    period=period_for(c,pid,week)
    if p['status']!='active': raise HTTPException(409,'종료된 프로젝트예요. 관리자에게 재개를 요청해 주세요.')
    previously_submitted=c.execute('SELECT 1 FROM reports r JOIN report_versions v ON v.report_id=r.id WHERE r.project_id=? AND r.user_id=? AND r.week=? LIMIT 1',(pid,user['id'],week)).fetchone()
    if period['closed'] and not previously_submitted:
        raise HTTPException(409,'확정된 보고 기간이에요. 기존 제출 보고의 수정·삭제만 가능해요. 신규 작성은 관리자에게 기간 재개를 요청해 주세요.')
    if user['id'] not in json.loads(period['targets']): raise HTTPException(403,'이번 주 보고 대상자가 아니에요. 관리자에게 대상자 추가를 요청해 주세요.')
    return p
def save_report(c,pid,user,body):
    week=week_value(body.get('week')); p=writable(c,pid,user,week)
    if body.get('guideline_version')!=p['guideline_version']: raise HTTPException(409,'가이드라인이 변경됐어요. 최신 기준을 확인해 주세요.')
    sections=validate_sections(body.get('sections'),c=c)
    r=get_report(c,pid,user,week)
    if body.get('version')!=r['version']: raise HTTPException(409,'다른 창이나 Claude에서 수정했어요. 다시 불러온 후 변경 내용을 확인해 주세요.')
    if r['state']=='submitted': raise HTTPException(409,'웹에서 본인 보고의 수정하기를 누른 후 변경해 주세요.')
    if r['id']:
        c.execute("UPDATE reports SET sections=?,state=CASE WHEN state='deleted' THEN 'draft' ELSE state END,version=version+1,guideline_version=?,updated=? WHERE id=?",(json.dumps(sections,ensure_ascii=False),p['guideline_version'],now(),r['id']))
    else:
        c.execute('INSERT INTO reports(id,project_id,user_id,week,state,version,guideline_version,sections,updated) VALUES(?,?,?,?,\'draft\',1,?,?,?)',(next_id(c,'reports'),pid,user['id'],week,p['guideline_version'],json.dumps(sections,ensure_ascii=False),now()))
    return get_report(c,pid,user,week)

def change_own_report(c,pid,user,body,delete=False):
    week=week_value(body.get('week')); writable(c,pid,user,week)
    r=get_report(c,pid,user,week)
    if not r['id'] or r.get('deleted'): raise HTTPException(404,'저장된 본인 보고가 없어요.')
    if body.get('version')!=r['version']: raise HTTPException(409,'보고가 변경됐어요. 최신 보고를 불러온 뒤 다시 시도해 주세요.')
    if body.get('confirmed') is not True: raise HTTPException(422,'수정 또는 삭제 내용을 확인해 주세요.')
    if not delete and r['state']!='submitted': raise HTTPException(409,'이미 수정할 수 있는 보고예요. 최신 보고를 불러와 주세요.')
    # Submission history and frozen compilation snapshots remain available for
    # auditing; only the employee's current report is withdrawn/cleared.
    c.execute("UPDATE reports SET state=?,sections=?,version=version+1,submitted=NULL,submit_key=NULL,author_snapshot=NULL,reason='',updated=? WHERE id=?",
              ('deleted' if delete else 'draft',json.dumps(empty_sections() if delete else r['sections'],ensure_ascii=False),now(),r['id']))
    c.execute('DELETE FROM writing_requests WHERE project_id=? AND user_id=? AND week=?',(pid,user['id'],week))
    return get_report(c,pid,user,week)
def submit_report(c,pid,user,body):
    week=week_value(body.get('week')); project_for(c,pid,user,writer=True)
    r=get_report(c,pid,user,week)
    key=text_value(body,'request_key',maximum=100,required=True)
    if body.get('confirmed') is not True: raise HTTPException(422,'직원이 최종 내용을 확인해야 제출할 수 있어요.')
    if r['state']=='submitted' and r.get('submit_key')==key and body.get('version')==r['version']-1: return r
    p=writable(c,pid,user,week)
    if not r['id'] or r.get('deleted') or r['version']!=body.get('version') or r['state']=='submitted': raise HTTPException(409,'최신 초안을 저장한 후 제출해 주세요.')
    if r['guideline_version']!=p['guideline_version']: raise HTTPException(409,'최신 가이드라인으로 초안을 다시 저장해 주세요.')
    sections=validate_sections(r['sections'],complete=True)
    ts=now(); version=r['version']+1
    author=json.dumps({k:user[k] for k in ['name','team','rank','position']},ensure_ascii=False)
    c.execute('UPDATE reports SET state=\'submitted\',version=?,submitted=?,updated=?,reason=\'\',submit_key=?,author_snapshot=?,sections=? WHERE id=?',(version,ts,ts,key,author,json.dumps(sections,ensure_ascii=False),r['id']))
    c.execute('INSERT INTO report_versions(report_id,version,sections,guideline_version,submitted,author_snapshot) VALUES(?,?,?,?,?,?)',(r['id'],version,json.dumps(sections,ensure_ascii=False),r['guideline_version'],ts,author))
    return get_report(c,pid,user,week)
def review(c,pid,user,week):
    from .roles import sees_all
    if not sees_all(user): raise HTTPException(403,'관리자와 대표만 볼 수 있어요.')   # 대표는 읽기만(종합보고 만들기·확정은 관리자)
    p=project_for(c,pid,user); period=period_for(c,pid,week)
    ids=json.loads(period['targets']); users=[dict(u) for u in c.execute('SELECT id,name,username,active,team,rank,position FROM users') if u['id'] in ids]
    reports=[]
    for r in c.execute('SELECT r.*,u.name,u.username,u.team,u.rank,u.position FROM reports r JOIN users u ON r.user_id=u.id WHERE r.project_id=? AND r.week=? ORDER BY u.name',(pid,week)):
        if r['state']=='deleted': continue
        d=report_dict(r)
        if d['state']=='submitted' and d.get('author_snapshot'): d.update({'rank':'', **json.loads(d['author_snapshot'])})
        if d['state']!='submitted': d['sections']=[]
        reports.append(d)
    summaries=[{'id':s['id'],'number':s['number'],'state':s['state'],'updated':s['updated'],'stale':summary_dict(c,s)['stale']} for s in c.execute('SELECT * FROM summaries WHERE project_id=? AND week=? ORDER BY number DESC',(pid,week))]
    return {'project':p,'targets':users,'reports':reports,'closed':bool(period['closed']),'summaries':summaries}
def summary_dict(c,row):
    d=dict(row)
    for k in ['sections','sources','targets','project_snapshot']: d[k]=json.loads(d[k])
    d['source_count']=len(d['sources']); d['target_count']=len(d['targets'])
    current_targets=set(json.loads(period_for(c,d['project_id'],d['week'])['targets']))
    present={r['user_id']:r['version'] for r in c.execute('SELECT * FROM reports WHERE project_id=? AND week=? AND state=\'submitted\'',(d['project_id'],d['week'])) if r['user_id'] in current_targets}
    used={r['user_id']:r['version'] for r in d['sources']}
    d['stale']=present!=used or current_targets!={t['id'] for t in d['targets']}
    return d
def combine_submitted_sections(sources):
    """Merge matching dated meetings across reporters; never edit source reports."""
    out=empty_sections()
    identities={r['user_id']:r['name'] for r in sources}
    names=Counter(identities.values())
    def label(r):
        return r['name']+(f" ({r.get('username',r['user_id'])})" if names[r['name']]>1 else '')
    for index,section in enumerate(out):
        records=[(r,item) for r in sources for item in r['sections'][index]['items']]
        groups=defaultdict(list)
        for position,(r,item) in enumerate(records):
            title=' '.join(item['title'].split()).casefold()
            dates=tuple(sorted(set(item.get('dates',[]))))
            if dates and re.search(r'회의|미팅|\bmeetings?\b',title):
                groups[(r.get('project_id'),r.get('week'),title,dates)].append(position)
        replacements={}; skipped=set()
        for positions in groups.values():
            entries=[records[p] for p in positions]
            # Multiple matching entries from one author may be separate meetings.
            if len(entries)<2 or len({r['user_id'] for r,item in entries})!=len(entries): continue
            merged=deepcopy(entries[0][1])
            merged['author']=', '.join(label(r) for r,item in entries)
            merged['details']=list(dict.fromkeys(line.strip() for r,item in entries for line in item['details'] if line.strip()))
            participants={r['user_id']:{'id':r['user_id'],'name':r['name']} for r,item in entries}
            for r,item in entries:
                for person in item.get('collaborators',[]): participants.setdefault(person['id'],deepcopy(person))
            merged['collaborators']=list(participants.values())
            merged['dates']=sorted(set(merged['dates']))
            # Keep complete original entries when a merged item exceeds editor limits.
            if len(merged['details'])>50 or len(merged['collaborators'])>100 or len(merged['author'])>300: continue
            replacements[positions[0]]=merged; skipped.update(positions[1:])
        section['items']=[replacements.get(p) or {**deepcopy(item),'author':label(r)}
                          for p,(r,item) in enumerate(records) if p not in skipped]
        section['none']=not bool(section['items'])
    return out

def create_summary(c,pid,user,week):
    from .security import admin
    admin(user); data=review(c,pid,user,week)
    target_ids={t['id'] for t in data['targets']}
    sources=[r for r in data['reports'] if r['state']=='submitted' and r['user_id'] in target_ids]
    if not sources: raise HTTPException(422,'제출된 보고가 없어요.')
    out=combine_submitted_sections(sources)
    validate_sections(out,complete=True,summary=True)
    number=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM summaries WHERE project_id=? AND week=?',(pid,week)).fetchone()[0]
    ts=now()
    rid=c.execute('INSERT INTO summaries(id,project_id,week,number,sections,sources,targets,project_snapshot,created,updated,editor_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(next_id(c,'summaries'),pid,week,number,json.dumps(out,ensure_ascii=False),json.dumps(sources,ensure_ascii=False),json.dumps(data['targets'],ensure_ascii=False),json.dumps(data['project'],ensure_ascii=False),ts,ts,user['id'])).lastrowid
    return summary_dict(c,c.execute('SELECT * FROM summaries WHERE id=?',(rid,)).fetchone())
