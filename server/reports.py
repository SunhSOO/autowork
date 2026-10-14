import json
import re
from datetime import datetime,date,timedelta,timezone
from fastapi import HTTPException

KST=timezone(timedelta(hours=9))
KEYS=['done','progress','next','other','issues']
LABELS=['이번 주 수행 업무','진행 중인 업무','다음 주 계획','기타 업무','이슈사항']
DEFAULT_GUIDELINES='프로젝트에서 본인이 수행한 업무를 개조식으로 작성합니다.\n• 업무 제목 아래에 세부 내용을 들여씁니다.\n• 완료와 진행 중을 구분하고 결과, 확인된 수치, 예정일을 적습니다.\n• 기타 업무와 이슈가 없으면 직접 「해당 없음」을 선택합니다.\n• 이슈는 상황, 영향, 필요한 지원을 구분합니다.\n• 확인되지 않은 내용은 만들어 넣지 않고 질문합니다.\n• 최종 내용을 확인한 후 제출합니다.'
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
    if any(ord(ch)<32 and ch not in '\n\t\r' for ch in value): raise HTTPException(422,'사용할 수 없는 제어 문자가 포함되어 있습니다.')
    return value.strip()
def empty_sections(): return [{'key':k,'none':False,'items':[]} for k in KEYS]
def validate_sections(sections,complete=False,summary=False):
    if not isinstance(sections,list) or len(sections)!=5: raise HTTPException(422,'다섯 개 보고 항목이 필요합니다.')
    clean=[]
    for expected,s in zip(KEYS,sections):
        if not isinstance(s,dict) or s.get('key')!=expected or type(s.get('none')) is not bool or not isinstance(s.get('items'),list) or len(s['items'])>(10000 if summary else 100):
            raise HTTPException(422,'보고 항목 형식을 확인해 주세요.')
        items=[]
        if s['none'] and s['items']: raise HTTPException(422,'해당 없음과 업무 내용은 동시에 선택할 수 없습니다.')
        for item in s['items']:
            if not isinstance(item,dict): raise HTTPException(422,'업무 형식을 확인해 주세요.')
            title=text_value(item,'title',maximum=300,required=True)
            details=item.get('details',[])
            if not isinstance(details,list) or len(details)>50 or not all(isinstance(v,str) and len(v)<=2000 for v in details): raise HTTPException(422,'세부 내용이 너무 길거나 형식이 올바르지 않습니다.')
            details=[text_value({'v':v},'v') for v in details if v.strip()]
            entry={'title':title,'details':details}
            if summary: entry['author']=text_value(item,'author',maximum=300)
            items.append(entry)
        if complete and not items and not s['none']: raise HTTPException(422,f'{LABELS[KEYS.index(expected)]}에 내용을 입력하거나 해당 없음을 선택해 주세요.')
        clean.append({'key':expected,'none':s['none'],'items':items})
    if len(json.dumps(clean,ensure_ascii=False).encode('utf-8'))>(10_000_000 if summary else 150000): raise HTTPException(422,'보고서가 너무 큽니다.')
    return clean
def project_for(c,pid,user,writer=False):
    p=c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
    if not p: raise HTTPException(404,'프로젝트를 찾을 수 없습니다.')
    member=c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(pid,user['id'])).fetchone()
    if not member and (user['role']!='admin' or writer): raise HTTPException(403,'배정된 프로젝트에서만 사용할 수 있습니다.')
    return dict(p)
def period_for(c,pid,week):
    week_value(week)
    r=c.execute('SELECT * FROM periods WHERE project_id=? AND week=?',(pid,week)).fetchone()
    if not r:
        ids=[x[0] for x in c.execute('SELECT m.user_id FROM members m JOIN users u ON m.user_id=u.id WHERE project_id=? AND u.active=1 ORDER BY m.user_id',(pid,))]
        c.execute('INSERT INTO periods(project_id,week,targets) VALUES(?,?,?)',(pid,week,json.dumps(ids)))
        r=c.execute('SELECT * FROM periods WHERE project_id=? AND week=?',(pid,week)).fetchone()
    return dict(r)
def report_dict(r):
    d=dict(r); d['sections']=json.loads(d['sections']); return d
def get_report(c,pid,user,week):
    p=project_for(c,pid,user,writer=True); week_value(week)
    r=c.execute('SELECT * FROM reports WHERE project_id=? AND user_id=? AND week=?',(pid,user['id'],week)).fetchone()
    return report_dict(r) if r else {'id':None,'project_id':pid,'user_id':user['id'],'week':week,'state':'draft','version':0,'guideline_version':p['guideline_version'],'sections':empty_sections(),'reason':''}
def writable(c,pid,user,week):
    p=project_for(c,pid,user,writer=True)
    period=period_for(c,pid,week)
    if p['status']!='active' or period['closed']: raise HTTPException(409,'종료된 프로젝트 또는 확정된 보고 기간입니다. 관리자에게 재개를 요청해 주세요.')
    if user['id'] not in json.loads(period['targets']): raise HTTPException(403,'이번 주 보고 대상자가 아닙니다. 관리자에게 대상자 추가를 요청해 주세요.')
    return p
def save_report(c,pid,user,body):
    week=week_value(body.get('week')); p=writable(c,pid,user,week)
    if body.get('guideline_version')!=p['guideline_version']: raise HTTPException(409,'가이드라인이 변경되었습니다. 최신 기준을 확인해 주세요.')
    sections=validate_sections(body.get('sections'))
    r=get_report(c,pid,user,week)
    if body.get('version')!=r['version']: raise HTTPException(409,'다른 창이나 Claude에서 수정했습니다. 다시 불러온 후 변경 내용을 확인해 주세요.')
    if r['state']=='submitted': raise HTTPException(409,'제출한 보고는 관리자의 수정 요청 후 변경할 수 있습니다.')
    if r['id']:
        c.execute('UPDATE reports SET sections=?,version=version+1,guideline_version=?,updated=? WHERE id=?',(json.dumps(sections,ensure_ascii=False),p['guideline_version'],now(),r['id']))
    else:
        c.execute('INSERT INTO reports(project_id,user_id,week,state,version,guideline_version,sections,updated) VALUES(?,?,?,\'draft\',1,?,?,?)',(pid,user['id'],week,p['guideline_version'],json.dumps(sections,ensure_ascii=False),now()))
    return get_report(c,pid,user,week)
def submit_report(c,pid,user,body):
    week=week_value(body.get('week')); project_for(c,pid,user,writer=True)
    r=get_report(c,pid,user,week)
    key=text_value(body,'request_key',maximum=100,required=True)
    if body.get('confirmed') is not True: raise HTTPException(422,'직원이 최종 내용을 확인해야 제출할 수 있습니다.')
    if r['state']=='submitted' and r.get('submit_key')==key and body.get('version')==r['version']-1: return r
    p=writable(c,pid,user,week)
    if not r['id'] or r['version']!=body.get('version') or r['state']=='submitted': raise HTTPException(409,'최신 초안을 저장한 후 제출해 주세요.')
    if r['guideline_version']!=p['guideline_version']: raise HTTPException(409,'최신 가이드라인으로 초안을 다시 저장해 주세요.')
    validate_sections(r['sections'],complete=True)
    ts=now(); version=r['version']+1
    c.execute('UPDATE reports SET state=\'submitted\',version=?,submitted=?,updated=?,reason=\'\',submit_key=? WHERE id=?',(version,ts,ts,key,r['id']))
    c.execute('INSERT INTO report_versions VALUES(?,?,?,?,?)',(r['id'],version,json.dumps(r['sections'],ensure_ascii=False),r['guideline_version'],ts))
    return get_report(c,pid,user,week)
def review(c,pid,user,week):
    from .security import admin
    admin(user); p=project_for(c,pid,user); period=period_for(c,pid,week)
    ids=json.loads(period['targets']); users=[dict(u) for u in c.execute('SELECT id,name,username,active FROM users') if u['id'] in ids]
    reports=[]
    for r in c.execute('SELECT r.*,u.name,u.username FROM reports r JOIN users u ON r.user_id=u.id WHERE r.project_id=? AND r.week=? ORDER BY u.name',(pid,week)):
        d=report_dict(r)
        if d['state']!='submitted': d['sections']=[]
        reports.append(d)
    summaries=[{'id':s['id'],'number':s['number'],'state':s['state'],'updated':s['updated']} for s in c.execute('SELECT * FROM summaries WHERE project_id=? AND week=? ORDER BY number DESC',(pid,week))]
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
def create_summary(c,pid,user,week):
    from .security import admin
    admin(user); data=review(c,pid,user,week)
    target_ids={t['id'] for t in data['targets']}
    sources=[r for r in data['reports'] if r['state']=='submitted' and r['user_id'] in target_ids]
    if not sources: raise HTTPException(422,'제출된 보고가 없습니다.')
    out=empty_sections()
    for i,s in enumerate(out):
        for r in sources:
            for item in r['sections'][i]['items']: s['items'].append({**item,'author':r['name']})
        s['none']=not bool(s['items'])
    validate_sections(out,complete=True,summary=True)
    number=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM summaries WHERE project_id=? AND week=?',(pid,week)).fetchone()[0]
    ts=now()
    rid=c.execute('INSERT INTO summaries(project_id,week,number,sections,sources,targets,project_snapshot,created,updated,editor_id) VALUES(?,?,?,?,?,?,?,?,?,?)',(pid,week,number,json.dumps(out,ensure_ascii=False),json.dumps(sources,ensure_ascii=False),json.dumps(data['targets'],ensure_ascii=False),json.dumps(data['project'],ensure_ascii=False),ts,ts,user['id'])).lastrowid
    return summary_dict(c,c.execute('SELECT * FROM summaries WHERE id=?',(rid,)).fetchone())
