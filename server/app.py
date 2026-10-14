import json
import os
import re
import secrets
import time
from pathlib import Path
from collections import defaultdict,deque
from urllib.parse import urlsplit,quote
from fastapi import FastAPI,Request,Response,HTTPException,Depends
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from .db import initialize,connection
from .security import authenticate,admin,public_user,hasher,check_password,new_session,revoke,digest
from .reports import *
from .excel import export_workbook

ROOT=Path(__file__).resolve().parent.parent
def create_app(db_path=None):
    db_path=Path(db_path or os.environ.get('WEEKNOTE_DB',ROOT/'data'/'weeknote.sqlite3'))
    initialize(db_path)
    app=FastAPI(title='Weeknote',docs_url=None,redoc_url=None,openapi_url=None)
    attempts=defaultdict(deque)
    @app.middleware('http')
    async def guard(request,call_next):
        if request.url.path.startswith('/api/') and request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            if origin and urlsplit(origin).netloc.lower()!=request.url.netloc.lower(): return JSONResponse({'detail':'다른 사이트에서의 요청은 허용하지 않습니다.'},status_code=403)
            if not request.headers.get('authorization','').startswith('Bearer ') and request.headers.get('x-requested-with')!='Weeknote': return JSONResponse({'detail':'올바른 보고 사이트에서 요청해 주세요.'},status_code=403)
            size=request.headers.get('content-length','0')
            limit=20_000_000 if request.url.path.startswith('/api/summaries/') or request.url.path=='/api/mcp/save_summary' else 1_000_000
            if size.isdigit() and int(size)>limit: return JSONResponse({'detail':'요청이 너무 큽니다.'},status_code=413)
        if request.url.path in ['/api/login','/api/signup','/api/setup'] and request.method=='POST':
            key=(request.client.host,request.url.path); q=attempts[key]; t=time.time()
            while q and q[0]<t-60: q.popleft()
            if len(q)>=20: return JSONResponse({'detail':'잠시 후 다시 시도해 주세요.'},status_code=429)
            q.append(t)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if request.url.path.startswith('/api/'): response.headers['Cache-Control']='no-store'
        return response
    def db():
        with connection(db_path) as c: yield c
    def user(request:Request,c=Depends(db)): return authenticate(c,request)
    def audit(c,u,action,target): c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)',(u['id'],action,str(target),now()))
    def credentials(body,bootstrap=False):
        username=text_value(body,'username',maximum=40,required=True).lower()
        if not re.fullmatch(r'[a-z0-9_.-]{3,40}',username): raise HTTPException(422,'아이디는 영문, 숫자, 점, 밑줄, 하이픈 3~40자로 입력해 주세요.')
        password=body.get('password','')
        if not isinstance(password,str) or len(password)>128 or (len(password)<10 and not (bootstrap and username=='admin' and password=='admin')): raise HTTPException(422,'비밀번호는 10~128자로 입력해 주세요.')
        return username,password
    @app.get('/api/me')
    def me(request:Request,c=Depends(db)):
        setup=c.execute('SELECT COUNT(*) FROM users WHERE role=\'admin\'').fetchone()[0]==0
        try: u=public_user(authenticate(c,request,allow_reset=True))
        except HTTPException: u=None
        return {'user':u,'setup_required':setup,'week':current_week()}
    @app.post('/api/setup')
    def setup(body:dict,request:Request,response:Response,c=Depends(db)):
        if request.client.host not in ('127.0.0.1','::1') or request.url.hostname not in ('127.0.0.1','localhost','::1'): raise HTTPException(403,'서버 PC의 localhost에서 초기 설정해 주세요.')
        if c.execute('SELECT 1 FROM users WHERE role=\'admin\'').fetchone(): raise HTTPException(409,'초기 관리자 설정이 완료되었습니다.')
        name=text_value(body,'name',maximum=60,required=True); username,password=credentials(body,True)
        uid=c.execute('INSERT INTO users(username,name,password,role,created) VALUES(?,?,?,\'admin\',?)',(username,name,hasher.hash(password),now())).lastrowid
        new_session(c,uid,response,request.url.scheme=='https'); return {'ok':True}
    @app.post('/api/signup')
    def signup(body:dict,request:Request,response:Response,c=Depends(db)):
        if not c.execute('SELECT 1 FROM users WHERE role=\'admin\'').fetchone(): raise HTTPException(409,'관리자 초기 설정 후 가입할 수 있습니다.')
        username,password=credentials(body); name=text_value(body,'name',maximum=60,required=True)
        if c.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone(): raise HTTPException(409,'이미 사용 중인 아이디입니다.')
        uid=c.execute('INSERT INTO users(username,name,password,created) VALUES(?,?,?,?)',(username,name,hasher.hash(password),now())).lastrowid
        new_session(c,uid,response,request.url.scheme=='https'); return {'ok':True}
    @app.post('/api/login')
    def login(body:dict,request:Request,response:Response,c=Depends(db)):
        username=text_value(body,'username',maximum=40).lower(); password=body.get('password','')
        row=c.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
        if not isinstance(password,str) or len(password)>128 or not row or not row['active'] or not check_password(row['password'],password): raise HTTPException(401,'아이디 또는 비밀번호를 확인해 주세요.')
        new_session(c,row['id'],response,request.url.scheme=='https'); return {'ok':True}
    @app.post('/api/logout')
    def logout(request:Request,response:Response,c=Depends(db)):
        c.execute('DELETE FROM sessions WHERE token=?',(digest(request.cookies.get('weeknote_session','')),)); response.delete_cookie('weeknote_session'); return {'ok':True}
    @app.post('/api/password')
    def password(body:dict,request:Request,response:Response,c=Depends(db)):
        u=authenticate(c,request,allow_reset=True)
        if not check_password(u['password'],str(body.get('current',''))): raise HTTPException(400,'현재 비밀번호를 확인해 주세요.')
        _,raw=credentials({'username':u['username'],'password':body.get('password','')})
        c.execute('UPDATE users SET password=?,must_change=0 WHERE id=?',(hasher.hash(raw),u['id'])); revoke(c,u['id']); new_session(c,u['id'],response,request.url.scheme=='https'); audit(c,u,'password_changed',u['id']); return {'ok':True}
    @app.get('/api/users')
    def users(u=Depends(user),c=Depends(db)):
        admin(u); return [public_user(dict(r)) for r in c.execute('SELECT * FROM users ORDER BY name')]
    @app.put('/api/users/{uid}')
    def set_user(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u)
        if uid==u['id']: raise HTTPException(422,'본인 관리자 계정은 비활성화할 수 없습니다.')
        if type(body.get('active')) is not bool: raise HTTPException(422,'활성 상태를 선택해 주세요.')
        if not c.execute('SELECT 1 FROM users WHERE id=?',(uid,)).fetchone(): raise HTTPException(404,'직원을 찾을 수 없습니다.')
        c.execute('UPDATE users SET active=? WHERE id=?',(int(body['active']),uid))
        if not body['active']: revoke(c,uid)
        audit(c,u,'user_active_changed',uid); return {'ok':True}
    @app.post('/api/users/{uid}/reset')
    def reset(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); row=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
        if not row: raise HTTPException(404,'직원을 찾을 수 없습니다.')
        _,raw=credentials({'username':row['username'],'password':body.get('password')})
        c.execute('UPDATE users SET password=?,must_change=1 WHERE id=?',(hasher.hash(raw),uid)); revoke(c,uid); audit(c,u,'password_reset',uid); return {'ok':True}
    def project_out(c,pid,u):
        p=project_for(c,pid,u); p['members']=[dict(r) for r in c.execute('SELECT u.id,u.name,u.username,u.active FROM users u JOIN members m ON u.id=m.user_id WHERE m.project_id=? ORDER BY u.name',(pid,))]; return p
    def set_members(c,pid,ids):
        if not isinstance(ids,list) or not all(type(i) is int for i in ids) or len(ids)>1000: raise HTTPException(422,'참여 직원 목록을 확인해 주세요.')
        for uid in ids:
            if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(uid,)).fetchone(): raise HTTPException(422,'사용할 수 없는 직원 계정입니다.')
        c.execute('DELETE FROM members WHERE project_id=?',(pid,)); c.executemany('INSERT INTO members VALUES(?,?)',[(pid,i) for i in set(ids)])
    @app.get('/api/projects')
    def projects(u=Depends(user),c=Depends(db)):
        rows=c.execute('SELECT p.* FROM projects p WHERE ?=\'admin\' OR EXISTS(SELECT 1 FROM members m WHERE m.project_id=p.id AND m.user_id=?) ORDER BY p.status,p.id DESC',(u['role'],u['id'])).fetchall()
        out=[]
        for r in rows:
            p=dict(r); p['member_count']=c.execute('SELECT COUNT(*) FROM members WHERE project_id=?',(p['id'],)).fetchone()[0]
            p['submitted_count']=c.execute('SELECT COUNT(*) FROM reports WHERE project_id=? AND week=? AND state=\'submitted\'',(p['id'],current_week())).fetchone()[0]
            own=c.execute('SELECT state FROM reports WHERE project_id=? AND user_id=? AND week=?',(p['id'],u['id'],current_week())).fetchone(); p['my_state']=own[0] if own else 'empty'; out.append(p)
        return out
    @app.post('/api/projects')
    def add_project(body:dict,u=Depends(user),c=Depends(db)):
        admin(u)
        pid=c.execute('INSERT INTO projects(name,description,department,owner_name,start_date,end_date,guidelines,created) VALUES(?,?,?,?,?,?,?,?)',(text_value(body,'name',maximum=100,required=True),text_value(body,'description'),text_value(body,'department',maximum=100),text_value(body,'owner_name',u['name'],100),text_value(body,'start_date',maximum=10),text_value(body,'end_date',maximum=10),text_value(body,'guidelines',DEFAULT_GUIDELINES,20000,True),now())).lastrowid
        set_members(c,pid,body.get('members',[])); p=project_out(c,pid,u)
        c.execute('INSERT INTO guidelines VALUES(?,?,?,?)',(pid,1,p['guidelines'],now())); audit(c,u,'project_created',pid); return p
    @app.get('/api/projects/{pid}')
    def get_project(pid:int,u=Depends(user),c=Depends(db)): return project_out(c,pid,u)
    @app.put('/api/projects/{pid}')
    def update_project(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); p=project_for(c,pid,u)
        for key,maximum in [('name',100),('description',2000),('department',100),('owner_name',100),('start_date',10),('end_date',10),('guidelines',20000)]:
            if key in body:
                value=text_value(body,key,maximum=maximum,required=key in ['name','guidelines']); c.execute(f'UPDATE projects SET {key}=? WHERE id=?',(value,pid))
                if key=='guidelines' and value!=p['guidelines']:
                    c.execute('UPDATE projects SET guideline_version=guideline_version+1 WHERE id=?',(pid,)); c.execute('INSERT INTO guidelines VALUES(?,?,?,?)',(pid,p['guideline_version']+1,value,now()))
        if 'status' in body:
            if body['status'] not in ['active','closed']: raise HTTPException(422,'프로젝트 상태를 확인해 주세요.')
            c.execute('UPDATE projects SET status=? WHERE id=?',(body['status'],pid))
        if 'deadline_day' in body:
            day=body['deadline_day']; tm=body.get('deadline_time','18:00')
            if day is not None and (type(day) is not int or not 0<=day<=6 or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',str(tm))): raise HTTPException(422,'마감 시각을 확인해 주세요.')
            c.execute('UPDATE projects SET deadline_day=?,deadline_time=? WHERE id=?',(day,tm,pid))
        if 'members' in body: set_members(c,pid,body['members'])
        audit(c,u,'project_updated',pid); return project_out(c,pid,u)
    @app.get('/api/projects/{pid}/report')
    def report(pid:int,week:str,u=Depends(user),c=Depends(db)): return get_report(c,pid,u,week)
    @app.put('/api/projects/{pid}/report')
    def save(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=save_report(c,pid,u,body); audit(c,u,'report_saved',r['id']); return r
    @app.post('/api/projects/{pid}/submit')
    def submit(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=submit_report(c,pid,u,body); audit(c,u,'report_submitted',r['id']); return r
    @app.get('/api/projects/{pid}/review')
    def get_review(pid:int,week:str,u=Depends(user),c=Depends(db)): return review(c,pid,u,week)
    @app.put('/api/projects/{pid}/targets')
    def targets(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); project_for(c,pid,u); period=period_for(c,pid,body.get('week'))
        if period['closed']: raise HTTPException(409,'보고 기간을 먼저 다시 열어 주세요.')
        ids=body.get('targets'); members={x[0] for x in c.execute('SELECT user_id FROM members WHERE project_id=?',(pid,))}; old=set(json.loads(period['targets']))
        if not isinstance(ids,list) or not all(type(i) is int and i in members|old for i in ids): raise HTTPException(422,'보고 대상자를 확인해 주세요.')
        c.execute('UPDATE periods SET targets=? WHERE project_id=? AND week=?',(json.dumps(sorted(set(ids))),pid,body['week'])); audit(c,u,'targets_updated',str(pid)+body['week']); return {'ok':True}
    @app.post('/api/projects/{pid}/reopen')
    def reopen(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); project_for(c,pid,u); period_for(c,pid,body.get('week'))
        c.execute('UPDATE periods SET closed=0 WHERE project_id=? AND week=?',(pid,body['week'])); audit(c,u,'period_reopened',pid); return {'ok':True}
    @app.post('/api/reports/{rid}/request-changes')
    def changes(rid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); r=c.execute('SELECT * FROM reports WHERE id=?',(rid,)).fetchone()
        if not r: raise HTTPException(404,'보고를 찾을 수 없습니다.')
        period=period_for(c,r['project_id'],r['week'])
        if period['closed'] or r['state']!='submitted': raise HTTPException(409,'기간을 다시 열고 제출 완료된 보고를 선택해 주세요.')
        reason=text_value(body,'reason',maximum=1000,required=True)
        c.execute('UPDATE reports SET state=\'changes\',reason=?,version=version+1,updated=? WHERE id=?',(reason,now(),rid)); audit(c,u,'changes_requested',rid); return {'ok':True}
    def summary_for(c,sid,u):
        admin(u); r=c.execute('SELECT * FROM summaries WHERE id=?',(sid,)).fetchone()
        if not r: raise HTTPException(404,'종합본을 찾을 수 없습니다.')
        return summary_dict(c,r)
    @app.post('/api/projects/{pid}/summaries')
    def make_summary(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        s=create_summary(c,pid,u,body.get('week')); audit(c,u,'summary_created',s['id']); return s
    @app.get('/api/summaries/{sid}')
    def get_summary(sid:int,u=Depends(user),c=Depends(db)): return summary_for(c,sid,u)
    def update_summary(c,sid,u,body):
        s=summary_for(c,sid,u)
        if s['state']=='final' or body.get('version')!=s['version']: raise HTTPException(409,'확정본이거나 다른 창에서 수정되었습니다. 새 종합본을 만들거나 다시 불러와 주세요.')
        sections=validate_sections(body.get('sections'),summary=True)
        c.execute('UPDATE summaries SET sections=?,version=version+1,updated=?,editor_id=? WHERE id=?',(json.dumps(sections,ensure_ascii=False),now(),u['id'],sid)); audit(c,u,'summary_updated',sid); return summary_for(c,sid,u)
    @app.put('/api/summaries/{sid}')
    def edit_summary(sid:int,body:dict,u=Depends(user),c=Depends(db)): return update_summary(c,sid,u,body)
    @app.post('/api/summaries/{sid}/finalize')
    def finalize(sid:int,body:dict,u=Depends(user),c=Depends(db)):
        s=summary_for(c,sid,u)
        if s['state']=='final' or s['version']!=body.get('version'): raise HTTPException(409,'최신 종합 초안을 확인해 주세요.')
        if s['stale']: raise HTTPException(409,'직원 보고 또는 보고 대상자가 변경되었습니다. 최신 제출본으로 새 종합본을 생성해 주세요.')
        targets={x['id'] for x in s['targets']}; supplied={x['user_id'] for x in s['sources']}
        if targets-supplied and body.get('allow_missing') is not True: raise HTTPException(409,'미제출 직원이 있습니다. 미포함 대상자를 확인하고 확정해 주세요.')
        validate_sections(s['sections'],complete=True,summary=True)
        c.execute('UPDATE summaries SET state=\'final\',version=version+1,updated=? WHERE id=?',(now(),sid)); c.execute('UPDATE periods SET closed=1 WHERE project_id=? AND week=?',(s['project_id'],s['week'])); audit(c,u,'summary_finalized',sid); return summary_for(c,sid,u)
    @app.get('/api/summaries/{sid}/export')
    def export(sid:int,u=Depends(user),c=Depends(db)):
        s=summary_for(c,sid,u); name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s['project_snapshot']['name'])[:80]
        filename=f"{name}_주간보고_{s['week']}{'_초안' if s['state']!='final' else ''}.xlsx"
        return Response(export_workbook(s),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)})
    @app.get('/api/connections')
    def list_conn(u=Depends(user),c=Depends(db)):
        return [dict(r) for r in c.execute('SELECT id,app,label,created,expires,revoked,last_seen FROM connections WHERE user_id=? ORDER BY id DESC',(u['id'],))]
    @app.post('/api/connections')
    def add_conn(body:dict,u=Depends(user),c=Depends(db)):
        kind=body.get('app'); label=text_value(body,'label',maximum=80,required=True)
        if kind not in ['code','desktop']: raise HTTPException(422,'Claude 앱 종류를 선택해 주세요.')
        raw=secrets.token_urlsafe(40); exp=time.time()+90*86400
        cid=c.execute('INSERT INTO connections(user_id,app,label,token,created,expires) VALUES(?,?,?,?,?,?)',(u['id'],kind,label,digest(raw),now(),exp)).lastrowid
        audit(c,u,'connection_created',cid); return {'id':cid,'token':raw,'expires':exp}
    @app.delete('/api/connections/{cid}')
    def del_conn(cid:int,u=Depends(user),c=Depends(db)):
        row=c.execute('SELECT id FROM connections WHERE id=? AND user_id=?',(cid,u['id'])).fetchone()
        if not row: raise HTTPException(404,'본인 연결을 찾을 수 없습니다.')
        c.execute('UPDATE connections SET revoked=1 WHERE id=?',(cid,)); audit(c,u,'connection_revoked',cid); return {'ok':True}
    @app.post('/api/mcp/{tool}')
    def mcp(tool:str,body:dict,request:Request,u=Depends(user),c=Depends(db)):
        if not request.headers.get('authorization','').startswith('Bearer '): raise HTTPException(401,'본인 연결 인증이 필요합니다.')
        if tool=='whoami': return {'user':public_user(u),'week':current_week(),'message':'보고 계정 연결 확인 완료'}
        if tool=='list_projects': return projects(u,c)
        if tool=='get_guidelines':
            p=project_for(c,body.get('project_id'),u); return {'project_id':p['id'],'name':p['name'],'guidelines':p['guidelines'],'guideline_version':p['guideline_version'],'section_keys':KEYS,'section_labels':LABELS}
        if tool=='get_my_report': return get_report(c,body.get('project_id'),u,body.get('week'))
        if tool=='save_my_report': return save(body.get('project_id'),body,u,c)
        if tool=='submit_my_report': return submit(body.get('project_id'),body,u,c)
        if tool=='get_project_reports': return review(c,body.get('project_id'),u,body.get('week'))
        if tool=='create_summary': return make_summary(body.get('project_id'),body,u,c)
        if tool=='save_summary': return update_summary(c,body.get('summary_id'),u,body)
        raise HTTPException(404,'지원하지 않는 연결 기능입니다.')
    @app.get('/api/downloads/{name}')
    def download(name:str,u=Depends(user)):
        if name not in ['weeknote-desktop.mcpb','weeknote-code.zip']: raise HTTPException(404)
        path=ROOT/'downloads'/name
        if not path.is_file(): raise HTTPException(404,'연결 패키지가 아직 준비되지 않았습니다.')
        return FileResponse(path,filename=name)
    static=ROOT/'static'; static.mkdir(exist_ok=True)
    app.mount('/static',StaticFiles(directory=static),name='static')
    @app.get('/')
    def home(): return FileResponse(static/'index.html')
    return app
