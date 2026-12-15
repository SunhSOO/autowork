import json
import mimetypes
import os
import re
import secrets
import time
from pathlib import Path
from collections import defaultdict,deque
from urllib.parse import urlsplit,quote
from fastapi import FastAPI,Request,Response,HTTPException,Depends
from fastapi.responses import FileResponse,JSONResponse,HTMLResponse
from html import escape
from fastapi.staticfiles import StaticFiles
from .db import initialize,connection,next_id
from .security import authenticate,admin,public_user,hasher,check_password,new_session,revoke,digest
from .roles import sees_all, ASSIGNABLE as ROLE_ASSIGNABLE
from .reports import *
from .excel import export_workbook
from . import agents, pc_device
from .claude_requests import create_request,request_context,DATE_GUIDANCE
from .reporting import reporting_data, export_reporting, set_visibility
from .setup_packages import personal_package, windows_installer, CONNECTOR_VERSION, connector_outdated
from .standard_forms import catalog as form_catalog, form_path, weekly_hwpx, GUIDE_CSP
from . import automation_tools, chat_tools, chat_links, form_tools, person_orders, company_info, connector_update, features   # features: 기능 목록·work_find_feature 등록
from . import company_board   # 회사 전체 현황(대표·관리자) — work_company_board 등록
from . import messenger   # 직원 메신저(3.3.0) — work_list_chat_rooms·work_send_chat_message 등록

ROOT=Path(__file__).resolve().parent.parent
def create_app(db_path=None):
    db_path=Path(db_path or os.environ.get('WEEKNOTE_DB',ROOT/'data'/'weeknote.sqlite3'))
    initialize(db_path)
    with connection(db_path) as c: link_key=chat_links.secret(c)
    app=FastAPI(title='일봄',docs_url=None,redoc_url=None,openapi_url=None)
    attempts=defaultdict(deque)
    @app.middleware('http')
    async def guard(request,call_next):
        # 이 브라우저가 놓인 PC를 알아보는 데 쓰는 값(server/pc_device.py). 요청마다 새로.
        pc_device.REQ.set((request.client.host if request.client else '',request.cookies.get(pc_device.COOKIE,''),link_key,request.cookies.get('weeknote_session','')))
        if request.url.path.startswith(('/api/','/automation/')) and request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            if origin and urlsplit(origin).netloc.lower()!=request.url.netloc.lower(): return JSONResponse({'detail':'다른 사이트에서의 요청은 허용하지 않아요.'},status_code=403)
            if not request.headers.get('authorization','').startswith('Bearer ') and request.headers.get('x-requested-with')!='Weeknote': return JSONResponse({'detail':'올바른 보고 사이트에서 요청해 주세요.'},status_code=403)
            size=request.headers.get('content-length','0')
            limit=3*1024**3 if request.url.path=='/api/upload-file' else 150_000_000 if request.url.path.startswith('/automation/') else 20_000_000 if request.url.path.startswith('/api/summaries/') or request.url.path=='/api/mcp/save_summary' else 80_000_000 if request.url.path in ('/api/mcp/work_add_files','/api/mcp/work_attach_upload','/api/chat-attach') or request.url.path.startswith('/api/chat-upload/') else 5_000_000 if request.url.path.startswith('/api/mcp/work_') else 1_000_000
            if size.isdigit() and int(size)>limit: return JSONResponse({'detail':'요청이 너무 커요.'},status_code=413)
        if request.url.path in ['/api/login','/api/signup','/api/setup','/api/recovery/username','/api/recovery/password'] and request.method=='POST':
            key=(request.client.host,request.url.path); q=attempts[key]; t=time.time()
            while q and q[0]<t-60: q.popleft()
            if len(q)>=20: return JSONResponse({'detail':'잠시 후 다시 시도해 주세요.'},status_code=429)
            q.append(t)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        if 'Content-Security-Policy' not in response.headers:
            response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'"
        if request.url.path.startswith('/api/'): response.headers['Cache-Control']='no-store, no-transform' if 'no-transform' in response.headers.get('Cache-Control','') else 'no-store'
        # https(ilbomi.com 앞단 nginx가 X-Forwarded-Proto로 알려 줌)로 들어온 브라우저는 다음부터 http로 오지 않게 한다.
        if request.url.scheme=='https': response.headers['Strict-Transport-Security']='max-age=31536000'
        if request.url.path=='/': response.headers['Cache-Control']='no-cache'
        return response
    def db():
        with connection(db_path) as c: yield c
    def user(request:Request,c=Depends(db)): return authenticate(c,request)
    def audit(c,u,action,target): c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)',(u['id'],action,str(target),now()))
    def profile_fields(body):
        name=text_value(body,'name',maximum=60,required=True)
        position=text_value(body,'position',maximum=40,required=True)
        team=text_value(body,'team',maximum=20,required=True)
        if team not in TEAMS: raise HTTPException(422,'SI팀 또는 AI개발팀을 선택해 주세요.')
        return name,position,team
    # 삭제한 계정의 번호를 새 가입자에게 다시 주지 않는다. 작업 기록(audit)이 번호로 사람을 가리키기 때문이다.
    def next_user_id(c):
        return max(c.execute('SELECT COALESCE(MAX(id),0) FROM users').fetchone()[0],c.execute('SELECT COALESCE(MAX(user_id),0) FROM audit').fetchone()[0])+1
    def username_value(body):
        username=text_value(body,'username',maximum=40,required=True).lower()
        if not re.fullmatch(r'[a-z0-9_.-]{3,40}',username): raise HTTPException(422,'아이디는 영문, 숫자, 점, 밑줄, 하이픈 3~40자로 입력해 주세요.')
        return username
    def rank_value(body,existing=''):
        rank=text_value(body,'rank',existing,40)
        if rank and rank not in ('연구원','주임','선임','책임') and rank!=existing:
            raise HTTPException(422,'직급은 연구원, 주임, 선임, 책임 중 선택해 주세요.')
        return rank
    def credentials(body,bootstrap=False):
        username=username_value(body)
        password=body.get('password','')
        if not isinstance(password,str) or not 4<=len(password)<=128: raise HTTPException(422,'비밀번호는 4~128자로 입력해 주세요.')
        return username,password
    @app.get('/api/username-availability')
    def username_availability(username:str,c=Depends(db)):
        username=username_value({'username':username})
        return {'username':username,'available':not bool(c.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone())}
    @app.get('/api/version')
    def app_version():
        from .automation import VERSION
        return JSONResponse({'version':VERSION},headers={'Cache-Control':'no-store'})

    @app.get('/api/me')
    def me(request:Request,c=Depends(db)):
        setup=c.execute('SELECT COUNT(*) FROM users WHERE role=\'admin\'').fetchone()[0]==0
        try: u=public_user(authenticate(c,request,allow_reset=True))
        except HTTPException: u=None
        return {'user':u,'setup_required':setup,'week':current_week()}
    def internal(request):
        import ipaddress
        try: ip=ipaddress.ip_address(request.client.host)
        except (ValueError,TypeError,AttributeError): return False
        if ip.is_loopback: return True
        nets=[ipaddress.ip_network(x.strip()) for x in os.environ.get('WEEKNOTE_INTERNAL_NETS','192.168.0.0/24').split(',') if x.strip()]
        gateways={x.strip() for x in os.environ.get('WEEKNOTE_GATEWAY_IPS','192.168.0.1').split(',') if x.strip()}
        return any(ip in n for n in nets) and str(ip) not in gateways
    def internal_only(request):
        # 아이디 찾기·비밀번호 재설정은 아이디와 이름만으로 되므로, 인터넷에 열린 뒤로는 회사 안에서만 받는다.
        if not internal(request): raise HTTPException(403,'아이디 찾기와 비밀번호 재설정은 회사 안에서만 할 수 있어요. 회사 밖이면 관리자에게 비밀번호 초기화를 요청해 주세요.')
    def recovery_identity(body):
        name=text_value(body,'name',maximum=60,required=True)
        team=text_value(body,'team',maximum=20,required=True)
        if team not in TEAMS: raise HTTPException(422,'소속 팀을 선택해 주세요.')
        return name,team
    @app.post('/api/recovery/username')
    def find_username(body:dict,request:Request,c=Depends(db)):
        internal_only(request); name,team=recovery_identity(body)
        rows=c.execute('SELECT username,rank,position FROM users WHERE name=? AND team=? AND active=1 ORDER BY username',(name,team))
        return {'accounts':[dict(r) for r in rows]}
    @app.post('/api/recovery/password')
    def self_password_reset(body:dict,request:Request,c=Depends(db)):
        internal_only(request); name=text_value(body,'name',maximum=60,required=True)
        username,raw=credentials(body)
        if body.get('confirm')!=raw: raise HTTPException(422,'비밀번호 확인이 일치하지 않아요.')
        # The internal site's owner explicitly chose username/name-only recovery.
        row=c.execute('SELECT id FROM users WHERE username=? AND name=? AND active=1',(username,name)).fetchone()
        if not row: raise HTTPException(400,'아이디와 이름을 확인해 주세요.')
        c.execute('UPDATE users SET password=?,must_change=0 WHERE id=?',(hasher.hash(raw),row['id']))
        revoke(c,row['id'])
        c.execute('DELETE FROM recovery_requests WHERE user_id=?',(row['id'],))
        audit(c,row,'password_self_reset',row['id'])
        return {'message':'비밀번호를 변경했어요. 새 비밀번호로 로그인해 주세요. 기존 AI 연결은 내 정보에서 다시 연결해 주세요.'}
    @app.post('/api/setup')
    def setup(body:dict,request:Request,response:Response,c=Depends(db)):
        if request.client.host not in ('127.0.0.1','::1') or request.url.hostname not in ('127.0.0.1','localhost','::1'): raise HTTPException(403,'서버 PC의 localhost에서 초기 설정해 주세요.')
        if c.execute('SELECT 1 FROM users WHERE role=\'admin\'').fetchone(): raise HTTPException(409,'초기 관리자 설정이 완료됐어요.')
        name=text_value(body,'name',maximum=60,required=True); username,password=credentials(body,True)
        uid=c.execute('INSERT INTO users(id,username,name,password,role,created) VALUES(?,?,?,?,\'admin\',?)',(next_user_id(c),username,name,hasher.hash(password),now())).lastrowid
        new_session(c,uid,response,request.url.scheme=='https'); return {'ok':True}
    @app.post('/api/signup')
    def signup(body:dict,request:Request,response:Response,c=Depends(db)):
        if not c.execute('SELECT 1 FROM users WHERE role=\'admin\'').fetchone(): raise HTTPException(409,'관리자 초기 설정 후 가입할 수 있어요.')
        username,password=credentials(body); name,position,team=profile_fields(body)
        rank=rank_value(body)
        if c.execute('SELECT 1 FROM users WHERE username=?',(username,)).fetchone(): raise HTTPException(409,'이미 사용 중인 아이디예요.')
        uid=c.execute('INSERT INTO users(id,username,name,password,created,position,team,rank,active,pending) VALUES(?,?,?,?,?,?,?,?,0,1)',(next_user_id(c),username,name,hasher.hash(password),now(),position,team,rank)).lastrowid
        c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)',(uid,'signup_requested',str(uid),now()))
        return {'ok':True,'pending':True,'message':'가입 신청을 받았어요. 관리자가 직원 관리에서 승인하면 로그인할 수 있어요.'}
    @app.get('/api/colleagues')
    def colleagues(u=Depends(user),c=Depends(db)):
        return [dict(r) for r in c.execute('SELECT id,name,team,rank,position FROM users WHERE active=1 ORDER BY team,name,id')]
    @app.put('/api/profile')
    def set_profile(body:dict,u=Depends(user),c=Depends(db)):
        name,position,team=profile_fields(body)
        rank=rank_value(body,u['rank'])
        c.execute('UPDATE users SET name=?,position=?,team=?,rank=? WHERE id=?',(name,position,team,rank,u['id']))
        audit(c,u,'profile_updated',u['id'])
        return public_user(dict(c.execute('SELECT * FROM users WHERE id=?',(u['id'],)).fetchone()))
    @app.post('/api/login')
    def login(body:dict,request:Request,response:Response,c=Depends(db)):
        username=text_value(body,'username',maximum=40).lower(); password=body.get('password','')
        row=c.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
        if not isinstance(password,str) or len(password)>128 or not row or not check_password(row['password'],password): raise HTTPException(401,'아이디 또는 비밀번호를 확인해 주세요.')
        if row['pending']: raise HTTPException(403,'가입 승인을 기다리고 있어요. 관리자에게 승인을 요청해 주세요.')
        if not row['active']: raise HTTPException(401,'아이디 또는 비밀번호를 확인해 주세요.')
        # 「로그인 상태 유지」를 켜면 30일, 아니면 12시간
        new_session(c,row['id'],response,request.url.scheme=='https',keep=body.get('keep') in (True,1,'1','on','true')); return {'ok':True}
    @app.post('/api/logout')
    def logout(request:Request,response:Response,c=Depends(db)):
        c.execute('DELETE FROM sessions WHERE token=?',(digest(request.cookies.get('weeknote_session','')),)); response.delete_cookie('weeknote_session'); return {'ok':True}
    @app.post('/api/password')
    def password(body:dict,request:Request,response:Response,c=Depends(db)):
        u=authenticate(c,request,allow_reset=True)
        if not check_password(u['password'],str(body.get('current',''))): raise HTTPException(400,'현재 비밀번호를 확인해 주세요.')
        _,raw=credentials({'username':u['username'],'password':body.get('password','')})
        c.execute('UPDATE users SET password=?,must_change=0 WHERE id=?',(hasher.hash(raw),u['id'])); revoke(c,u['id']); c.execute('DELETE FROM recovery_requests WHERE user_id=?',(u['id'],)); new_session(c,u['id'],response,request.url.scheme=='https'); audit(c,u,'password_changed',u['id']); return {'ok':True}
    @app.get('/api/users')
    def users(u=Depends(user),c=Depends(db)):
        admin(u); return [{**public_user(dict(r)),'pc':pc_status(c,r['id'],False)} for r in c.execute('SELECT * FROM users ORDER BY name')]
    def pc_status(c,uid,device=True):
        # 직원 관리의 「PC 연결」 칸: 연결 프로그램 버전·마지막 접속, 대화 준비 여부와 AI마다 안 되는 까닭, 마지막 설치 결과.
        # 버전은 PC 연결(--worker)이 알려 온 값을 먼저 본다. Claude가 띄운 예전 연결이 같은 키로 요청하면 client_version이 잠깐 낮아지기 때문이다.
        k=c.execute("SELECT k.id,k.auto_update,COALESCE(w.version,k.client_version) client_version,k.last_seen FROM connections k LEFT JOIN automation_workers w ON w.connection_id=k.id WHERE k.user_id=? AND k.revoked=0 AND k.label LIKE 'Windows 통합 연결%' AND k.app='code' ORDER BY k.id DESC LIMIT 1",(uid,)).fetchone()
        role=c.execute('SELECT role FROM users WHERE id=?',(uid,)).fetchone()
        w=agents.best_worker(c,uid,device)   # PC가 여러 대면 켜져 있고 준비된 PC 기준(본인 화면이면 이 자리 PC 먼저)
        r=c.execute('SELECT created,stage,ok,text,notes FROM connector_reports WHERE user_id=? ORDER BY id DESC LIMIT 1',(uid,)).fetchone()
        loads=lambda v:(json.loads(v) if v else {})
        return {'version':k['client_version'] if k else None,'last_seen':k['last_seen'] if k else None,
                'outdated':bool(k and connector_outdated(k['client_version'])),'latest':CONNECTOR_VERSION,
                'update':connector_update.state(c,role['role'],k,k['client_version']) if k and role else None,   # 자동 업데이트 상태(server/connector_update.py)
                'online':bool(w and w['seen']>time.time()-60),'engines':loads(w['engines']) if w else {},'notes':loads(w['notes']) if w else {},
                'report':{'created':r['created'],'stage':r['stage'],'ok':bool(r['ok']),'text':r['text'],'notes':loads(r['notes'])} if r else None}
    @app.get('/api/users/pending-count')
    def pending_count(u=Depends(user),c=Depends(db)):
        # 일봄 왼쪽 메뉴 「직원 관리」의 숫자 배지(가입 승인 대기)
        if u['role']!='admin': return {'count':0}
        return {'count':c.execute('SELECT COUNT(*) FROM users WHERE pending=1').fetchone()[0]}
    @app.post('/api/users/{uid}/notice')
    def send_notice(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        # 관리자가 직원에게 안내를 보낸다(지금은 연결 프로그램 업데이트 안내). 직원의 동그라미·종 알림에 뜬다.
        admin(u)
        if body.get('kind')!='update': raise HTTPException(422,'보낼 안내를 고르세요.')
        if not c.execute('SELECT 1 FROM users WHERE id=?',(uid,)).fetchone(): raise HTTPException(404,'직원을 찾을 수 없어요.')
        from .notices import add_admin_notice
        add_admin_notice(c,uid,'update','연결 프로그램 업데이트',f'새 연결 프로그램({CONNECTOR_VERSION})을 받아 설치해 주세요 — 내 정보 · AI 연결')
        audit(c,u,'notice_sent',uid); return {'ok':True}
    @app.get('/api/me/pc')
    def my_pc(u=Depends(user),c=Depends(db)):
        # 대화창이 「내 PC 연결이 켜지면 답해요」에서 멈출 때 원인을 보여 준다(본인 것만).
        return {**pc_status(c,u['id']),'here':pc_here(c,u),'now':time.time()}
    # ---- 이 자리 PC의 AI 쓰기 (server/pc_device.py) ----
    def pc_here(c,u):
        cid,how=pc_device.here(c)
        if not cid: return None
        k=c.execute('SELECT k.user_id,u.name FROM connections k JOIN users u ON u.id=k.user_id WHERE k.id=?',(cid,)).fetchone()
        w=c.execute('SELECT seen,ready,engines,notes FROM automation_workers WHERE connection_id=?',(cid,)).fetchone()
        live=bool(w and w['seen']>time.time()-30)
        return {'how':how,'owner':k['name'] if k else '','mine':bool(k and k['user_id']==u['id']),'pc':pc_device.pc_name(w['notes'] if w else ''),
                'online':live,'ready':bool(live and w['ready']),'engines':agents.engines_of(w) if w else {}}
    @app.get('/api/pc/here')
    def pc_here_api(u=Depends(user),c=Depends(db)): return {'here':pc_here(c,u)}
    @app.get('/api/pc/code')
    def pc_code(u=Depends(user),c=Depends(db)):
        # 이 PC 위의 창(「일봄 대화」 창이나 같은 주소로 알아본 브라우저)에서만: 다른 브라우저에 넣을 6자리 코드(3분).
        cid,how=pc_device.here(c)
        if not cid: raise HTTPException(409,'이 창이 어느 PC인지 몰라요. 그 PC의 「일봄 대화」 창(바탕 화면 동그라미)에서 코드를 보세요.')
        return {'code':pc_device.issue_code(cid),'seconds':pc_device.CODE_SECONDS}
    @app.post('/api/pc/pair')
    def pc_pair(body:dict,request:Request,response:Response,u=Depends(user),c=Depends(db)):
        cid=pc_device.take_code(u['id'],str(body.get('code','')).strip())
        if not cid: raise HTTPException(400,'코드가 맞지 않거나 시간이 지났어요. 그 PC의 「일봄 대화」 창에서 새 코드를 받아 주세요.')
        response.set_cookie(pc_device.COOKIE,pc_device.sign(link_key,cid),max_age=pc_device.COOKIE_AGE,httponly=True,samesite='lax',secure=request.url.scheme=='https')
        audit(c,u,'pc_pair',cid)
        pc_device.REQ.set((request.client.host if request.client else '',pc_device.sign(link_key,cid),link_key,request.cookies.get('weeknote_session','')))
        return {'here':pc_here(c,u)}
    @app.post('/api/pc/forget')
    def pc_forget(response:Response,u=Depends(user)):
        response.delete_cookie(pc_device.COOKIE); return {'ok':True}
    @app.post('/api/connector/report')
    def connector_report(body:dict,request:Request):
        # 연결 프로그램 2.8.1: 설치 결과와 이 PC의 AI 상태. 본인 연결 키로만 받는다.
        if not request.headers.get('authorization','').startswith('Bearer '): raise HTTPException(401,'본인 연결 인증이 필요해요.')
        with connection(db_path) as c:
            u=authenticate(c,request); cid=c.execute('SELECT id FROM connections WHERE token=?',(digest(request.headers['authorization'][7:]),)).fetchone()
            notes={str(k)[:20]:str(v)[:300] for k,v in (body.get('notes') or {}).items()} if isinstance(body.get('notes'),dict) else {}
            c.execute('INSERT INTO connector_reports(user_id,connection_id,created,stage,ok,text,os,notes) VALUES(?,?,?,?,?,?,?,?)',
                      (u['id'],cid['id'] if cid else None,time.time(),str(body.get('stage') or '')[:20],int(bool(body.get('ok'))),str(body.get('text') or '')[:3000],str(body.get('os') or '')[:100],json.dumps(notes,ensure_ascii=False)))
            c.execute('DELETE FROM connector_reports WHERE user_id=? AND id NOT IN (SELECT id FROM connector_reports WHERE user_id=? ORDER BY id DESC LIMIT 20)',(u['id'],u['id']))
        return {'ok':True}
    @app.put('/api/users/{uid}')
    def set_user(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u)
        if uid==u['id']: raise HTTPException(422,'본인 관리자 계정은 비활성화할 수 없어요.')
        if type(body.get('active')) is not bool: raise HTTPException(422,'활성 상태를 선택해 주세요.')
        if not c.execute('SELECT 1 FROM users WHERE id=?',(uid,)).fetchone(): raise HTTPException(404,'직원을 찾을 수 없어요.')
        c.execute('UPDATE users SET active=?,pending=0 WHERE id=?',(int(body['active']),uid))   # 활성화 = 가입 승인
        if not body['active']: revoke(c,uid)
        audit(c,u,'user_active_changed',uid); return {'ok':True}
    # 대표 지정·해제(server/roles.py): 대표는 모든 프로젝트를 보지만 관리 기능은 없다. 관리자 계정의 역할은 여기서 바꾸지 않는다.
    @app.put('/api/users/{uid}/role')
    def set_user_role(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u)
        r=body.get('role')
        if r not in ROLE_ASSIGNABLE: raise HTTPException(422,'대표 또는 직원을 선택해 주세요.')
        row=c.execute('SELECT id,name,role,pending FROM users WHERE id=?',(uid,)).fetchone()
        if not row: raise HTTPException(404,'직원을 찾을 수 없어요.')
        if row['role']=='admin': raise HTTPException(409,'관리자 계정의 권한은 여기서 바꾸지 않아요.')
        if row['pending']: raise HTTPException(409,'가입 승인을 먼저 해 주세요.')
        if row['role']!=r:
            c.execute('UPDATE users SET role=? WHERE id=?',(r,uid))
            audit(c,u,'user_role_changed',json.dumps({'user_id':uid,'role':r}))
        return {'ok':True,'role':r,'message':f"{row['name']}님을 {'대표로' if r=='ceo' else '직원으로'} 바꿨어요."+(' 모든 프로젝트의 보고와 현황을 볼 수 있어요.' if r=='ceo' else '')}
    # 계정 삭제: 비활성화와 달리 계정과 그 직원의 보고·수정 이력·연결·작성 요청·프로젝트 참여를 모두 지운다.
    # 같은 아이디로 다시 가입할 수 있다. 확정된 종합보고 안의 사본과 관리자 작업 기록(audit)은 남는다.
    @app.delete('/api/users/{uid}')
    def delete_user(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u)
        if uid==u['id']: raise HTTPException(422,'본인 관리자 계정은 삭제할 수 없어요.')
        row=c.execute('SELECT id,username,name,role FROM users WHERE id=?',(uid,)).fetchone()
        if not row: raise HTTPException(404,'직원을 찾을 수 없어요.')
        if not isinstance(body.get('confirm_username'),str) or body['confirm_username'].strip().lower()!=row['username'].lower():
            raise HTTPException(422,'삭제할 계정의 아이디를 정확히 입력해 주세요.')
        counts={'reports':c.execute('SELECT COUNT(*) FROM reports WHERE user_id=?',(uid,)).fetchone()[0]}
        c.execute('DELETE FROM report_versions WHERE report_id IN (SELECT id FROM reports WHERE user_id=?)',(uid,))
        for table in ('reports','writing_requests','members','project_visibility','connections','sessions','recovery_requests','automation_jobs','automation_workers','automation_oauth'):
            c.execute(f'DELETE FROM {table} WHERE user_id=?',(uid,))
        c.execute('DELETE FROM users WHERE id=?',(uid,))
        audit(c,u,'user_deleted',json.dumps({'id':uid,'username':row['username'],'name':row['name'],**counts},ensure_ascii=False))
        return {'ok':True,**counts}
    @app.post('/api/users/{uid}/reset')
    def reset(uid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); row=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
        if not row: raise HTTPException(404,'직원을 찾을 수 없어요.')
        _,raw=credentials({'username':row['username'],'password':body.get('password')})
        c.execute('UPDATE users SET password=?,must_change=1 WHERE id=?',(hasher.hash(raw),uid)); revoke(c,uid); c.execute('DELETE FROM recovery_requests WHERE user_id=?',(uid,)); audit(c,u,'password_reset',uid); return {'ok':True}
    def project_out(c,pid,u):
        p=project_for(c,pid,u); p['members']=[dict(r) for r in c.execute('SELECT u.id,u.name,u.username,u.active,u.team,u.rank,u.position FROM users u JOIN members m ON u.id=m.user_id WHERE m.project_id=? ORDER BY u.name',(pid,))]; return p
    def set_members(c,pid,ids):
        if not isinstance(ids,list) or not all(type(i) is int for i in ids) or len(ids)>1000: raise HTTPException(422,'참여 직원 목록을 확인해 주세요.')
        for uid in ids:
            if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(uid,)).fetchone(): raise HTTPException(422,'사용할 수 없는 직원 계정이에요.')
        c.execute('DELETE FROM members WHERE project_id=?',(pid,)); c.executemany('INSERT INTO members VALUES(?,?)',[(pid,i) for i in set(ids)])
    @app.get('/api/projects')
    def projects(u=Depends(user),c=Depends(db)):
        rows=c.execute('SELECT p.* FROM projects p ORDER BY p.status,p.id DESC').fetchall()
        out=[]
        for r in rows:
            p=dict(r); p['member_count']=c.execute('SELECT COUNT(*) FROM members WHERE project_id=?',(p['id'],)).fetchone()[0]
            p['is_member']=bool(c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(p['id'],u['id'])).fetchone())
            p['submitted_count']=c.execute('SELECT COUNT(*) FROM reports WHERE project_id=? AND week=? AND state=\'submitted\'',(p['id'],current_week())).fetchone()[0]
            own=c.execute('SELECT state FROM reports WHERE project_id=? AND user_id=? AND week=?',(p['id'],u['id'],current_week())).fetchone(); p['my_state']=own[0] if own and own[0]!='deleted' else 'empty'; out.append(p)
        return out
    @app.post('/api/projects')
    def add_project(body:dict,u=Depends(user),c=Depends(db)):
        if u['role']!='admin':
            if u.get('team') not in TEAMS or not u.get('position'):
                raise HTTPException(422,'내 정보에서 소속 팀과 직책을 먼저 입력해 주세요.')
            body={**body,'members':[u['id']],'owner_name':u['name'],'guidelines':DEFAULT_GUIDELINES}
            body.setdefault('department',u['team'])
        pid=c.execute('INSERT INTO projects(id,name,description,department,owner_name,start_date,end_date,guidelines,created) VALUES(?,?,?,?,?,?,?,?,?)',(next_id(c,'projects'),text_value(body,'name',maximum=100,required=True),text_value(body,'description'),text_value(body,'department',maximum=100),text_value(body,'owner_name',u['name'],100),text_value(body,'start_date',maximum=10),text_value(body,'end_date',maximum=10),text_value(body,'guidelines',DEFAULT_GUIDELINES,20000,True),now())).lastrowid
        set_members(c,pid,body.get('members',[])); p=project_out(c,pid,u)
        c.execute('INSERT INTO guidelines VALUES(?,?,?,?)',(pid,1,p['guidelines'],now())); audit(c,u,'project_created',pid); return p
    @app.get('/api/projects/{pid}')
    def get_project(pid:int,u=Depends(user),c=Depends(db)): return project_out(c,pid,u)
    @app.delete('/api/projects/{pid}')
    def delete_project(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        admin(u); p=project_for(c,pid,u)
        if body.get('confirm_name') != p['name']:
            raise HTTPException(422,'삭제할 프로젝트명을 정확히 입력해 주세요.')
        c.execute('DELETE FROM report_versions WHERE report_id IN (SELECT id FROM reports WHERE project_id=?)',(pid,))
        for table in ('writing_requests','summaries','reports','periods','guidelines','members','project_visibility'):
            c.execute(f'DELETE FROM {table} WHERE project_id=?',(pid,))
        c.execute('DELETE FROM projects WHERE id=?',(pid,))
        audit(c,u,'project_deleted',json.dumps({'id':pid,'name':p['name']},ensure_ascii=False))
        return {'ok':True}
    @app.post('/api/projects/{pid}/join')
    def join_project(pid:int,u=Depends(user),c=Depends(db)):
        p=project_for(c,pid,u)
        if p['status']!='active': raise HTTPException(409,'종료된 프로젝트에는 새로 참여할 수 없어요.')
        if u.get('team') not in TEAMS or not u.get('position'): raise HTTPException(422,'내 정보에서 소속 팀과 직책을 먼저 입력해 주세요.')
        if not p['is_member']:
            c.execute('INSERT INTO members(project_id,user_id) VALUES(?,?)',(pid,u['id']))
            week=current_week(); period=period_for(c,pid,week)
            if not period['closed']:
                ids=set(json.loads(period['targets'])); ids.add(u['id'])
                c.execute('UPDATE periods SET targets=? WHERE project_id=? AND week=?',(json.dumps(sorted(ids)),pid,week))
            audit(c,u,'project_joined',pid)
        return project_out(c,pid,u)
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
    @app.post('/api/projects/{pid}/claude-request')
    def claude_request(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        result=create_request(c,pid,u,body.get('week')); audit(c,u,'claude_requested',result['id']); return result
    @app.put('/api/projects/{pid}/report')
    def save(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=save_report(c,pid,u,body); audit(c,u,'report_saved',r['id']); return r
    @app.post('/api/projects/{pid}/report/revise')
    def revise_own(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=change_own_report(c,pid,u,body); audit(c,u,'report_revision_started',r['id']); return r
    @app.delete('/api/projects/{pid}/report')
    def delete_own(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=change_own_report(c,pid,u,body,delete=True); audit(c,u,'report_deleted',r['id']); return r
    @app.post('/api/projects/{pid}/submit')
    def submit(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        r=submit_report(c,pid,u,body); audit(c,u,'report_submitted',r['id'])
        # 제출한 보고를 일봄 프로젝트 기록에도 남긴다(값만 읽고, 쓰기는 따로 — server/weekly_bridge.py)
        if getattr(app.state,'automation',None) is not None:
            from .weekly_bridge import sync_later
            sync_later(c,app.state.automation,r['id'])
        return r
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
        if not r: raise HTTPException(404,'보고를 찾을 수 없어요.')
        period=period_for(c,r['project_id'],r['week'])
        if period['closed'] or r['state']!='submitted': raise HTTPException(409,'기간을 다시 열고 제출 완료된 보고를 선택해 주세요.')
        reason=text_value(body,'reason',maximum=1000,required=True)
        c.execute('UPDATE reports SET state=\'changes\',reason=?,version=version+1,updated=? WHERE id=?',(reason,now(),rid)); audit(c,u,'changes_requested',rid); return {'ok':True}
    def summary_for(c,sid,u):
        admin(u); r=c.execute('SELECT * FROM summaries WHERE id=?',(sid,)).fetchone()
        if not r: raise HTTPException(404,'종합보고를 찾을 수 없어요.')
        return summary_dict(c,r)
    @app.post('/api/projects/{pid}/summaries')
    def make_summary(pid:int,body:dict,u=Depends(user),c=Depends(db)):
        s=create_summary(c,pid,u,body.get('week')); audit(c,u,'summary_created',s['id']); return s
    @app.get('/api/summaries/{sid}')
    def get_summary(sid:int,u=Depends(user),c=Depends(db)): return summary_for(c,sid,u)
    def update_summary(c,sid,u,body):
        s=summary_for(c,sid,u)
        if s['state']=='final' or body.get('version')!=s['version']: raise HTTPException(409,'확정본이거나 다른 창에서 수정됐어요. 새 종합보고를 만들거나 다시 불러와 주세요.')
        sections=validate_sections(body.get('sections'),summary=True)
        c.execute('UPDATE summaries SET sections=?,version=version+1,updated=?,editor_id=? WHERE id=?',(json.dumps(sections,ensure_ascii=False),now(),u['id'],sid)); audit(c,u,'summary_updated',sid); return summary_for(c,sid,u)
    @app.put('/api/summaries/{sid}')
    def edit_summary(sid:int,body:dict,u=Depends(user),c=Depends(db)): return update_summary(c,sid,u,body)
    @app.post('/api/summaries/{sid}/finalize')
    def finalize(sid:int,body:dict,u=Depends(user),c=Depends(db)):
        s=summary_for(c,sid,u)
        if s['state']=='final' or s['version']!=body.get('version'): raise HTTPException(409,'최신 종합보고 초안을 확인해 주세요.')
        if s['stale']: raise HTTPException(409,'직원 보고 또는 보고 대상자가 변경됐어요. 최신 제출본으로 새 종합보고를 만들어 주세요.')
        targets={x['id'] for x in s['targets']}; supplied={x['user_id'] for x in s['sources']}
        if targets-supplied and body.get('allow_missing') is not True: raise HTTPException(409,'미제출 직원이 있어요. 미포함 대상자를 확인하고 확정해 주세요.')
        sections=validate_sections(s['sections'],complete=True,summary=True)
        c.execute('UPDATE summaries SET state=\'final\',version=version+1,updated=?,sections=? WHERE id=?',(now(),json.dumps(sections,ensure_ascii=False),sid)); c.execute('UPDATE periods SET closed=1 WHERE project_id=? AND week=?',(s['project_id'],s['week'])); audit(c,u,'summary_finalized',sid); return summary_for(c,sid,u)
    @app.get('/api/summaries/{sid}/export')
    def export(sid:int,u=Depends(user),c=Depends(db)):
        s=summary_for(c,sid,u); name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s['project_snapshot']['name'])[:80]
        filename=f"{name}_주간보고_{s['week']}{'_초안' if s['state']!='final' else ''}.xlsx"
        return Response(export_workbook(s),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)})
    @app.get('/api/summaries/{sid}/standard')
    def export_standard(sid:int,u=Depends(user),c=Depends(db)):
        s=summary_for(c,sid,u); name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s['project_snapshot']['name'])[:80]
        data,friday=weekly_hwpx(s)
        filename=f"{name}-05-WKR_{friday:%Y%m%d}{'_초안' if s['state']!='final' else ''}.hwpx"
        audit(c,u,'standard_form_exported',sid)
        return Response(data,media_type='application/hwp+zip',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)})
    @app.get('/api/forms')
    def forms(u=Depends(user)): return form_catalog()
    @app.get('/forms/')
    def forms_guide(u=Depends(user)): return forms_file('index.html',u)
    @app.get('/forms/{rel:path}')
    def forms_file(rel:str,u=Depends(user)):
        path=form_path(rel)
        if path.suffix=='.html': return FileResponse(path,media_type='text/html; charset=utf-8',headers={'Content-Security-Policy':GUIDE_CSP,'Cache-Control':'no-cache'})
        inline=path.suffix in ('.pdf','.md')
        media={'.pdf':'application/pdf','.md':'text/plain; charset=utf-8','.hwpx':'application/hwp+zip','.hwp':'application/x-hwp'}.get(path.suffix)
        return FileResponse(path,media_type=media,filename=path.name,content_disposition_type='inline' if inline else 'attachment',headers={'Cache-Control':'private, max-age=300'})
    @app.get('/api/connections')
    def list_conn(u=Depends(user),c=Depends(db)):
        # 해제·만료된 연결은 화면에 보이지 않는다(기록은 DB와 작업 기록에 남는다).
        return [dict(r) for r in c.execute('SELECT id,app,label,created,expires,revoked,last_seen FROM connections WHERE user_id=? AND revoked=0 AND expires>? ORDER BY id DESC',(u['id'],time.time()))]
    @app.get('/api/reporting')
    def reporting(week:str,team:str='',user_id:int|None=None,u=Depends(user),c=Depends(db)):
        return reporting_data(c,u,week,team,user_id)
    @app.put('/api/reporting/visibility')
    def reporting_visibility(body:dict,u=Depends(user),c=Depends(db)):
        result=set_visibility(c,u,body); audit(c,u,'project_visibility_changed',json.dumps(result,ensure_ascii=False)); return result
    @app.get('/api/reporting/export')
    def reporting_export(week:str,team:str='',user_id:int|None=None,format:str='both',u=Depends(user),c=Depends(db)):
        if format not in ['individual','integrated','both','pdf']: raise HTTPException(422,'보고서 양식을 확인해 주세요.')
        if not sees_all(u) and format!='individual': raise HTTPException(403,'직원은 본인의 개별 보고만 내려받을 수 있어요.')
        data=reporting_data(c,u,week,team,user_id)
        filename=f"지아이랩_{team or '전체'}_{'개별보고' if format=='individual' else '통합보고' if format=='integrated' else '통합현황' if format=='pdf' else '주간보고'}_{week}.{'pdf' if format=='pdf' else 'xlsx'}"
        return Response(export_reporting(data,format),media_type='application/pdf' if format=='pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)})
    @app.post('/api/connections')
    def add_conn(body:dict,u=Depends(user),c=Depends(db)):
        kind=body.get('app'); label=text_value(body,'label',maximum=80,required=True)
        if kind not in ['code','desktop','codex']: raise HTTPException(422,'연결할 앱 종류를 선택해 주세요.')
        raw=secrets.token_urlsafe(40); exp=time.time()+90*86400
        cid=c.execute('INSERT INTO connections(user_id,app,label,token,created,expires) VALUES(?,?,?,?,?,?)',(u['id'],kind,label,digest(raw),now(),exp)).lastrowid
        audit(c,u,'connection_created',cid); return {'id':cid,'token':raw,'expires':exp}
    @app.delete('/api/connections/{cid}')
    def del_conn(cid:int,u=Depends(user),c=Depends(db)):
        row=c.execute('SELECT id FROM connections WHERE id=? AND user_id=?',(cid,u['id'])).fetchone()
        if not row: raise HTTPException(404,'본인 연결을 찾을 수 없어요.')
        c.execute('UPDATE connections SET revoked=1 WHERE id=?',(cid,)); audit(c,u,'connection_revoked',cid); return {'ok':True}
    @app.post('/api/connections/windows')
    def windows_setup(request:Request,u=Depends(user),c=Depends(db)):
        # 받기만 하고 한 번도 쓰지 않은 이전 Windows 연결은 버려진 다운로드이므로 새로 받을 때 정리한다.
        # 쓰던 연결(다른 PC일 수 있음)은 새 프로그램이 그 PC에서 설치를 마칠 때 /api/connector/retire로 해제한다.
        # Desktop·Code 두 키는 한 번에 연달아 만들어지므로(Code id = Desktop id + 1) 둘 다 쓰인 적이 없을 때만 버려진 것으로 본다.
        rows={r['id']:r for r in c.execute("SELECT id,app,revoked,last_seen FROM connections WHERE user_id=? AND label LIKE 'Windows 통합 연결%'",(u['id'],))}
        for cid,r in rows.items():
            partner=rows.get(cid+1 if r['app']=='desktop' else cid-1)
            if not r['revoked'] and not r['last_seen'] and not (partner and partner['last_seen']):
                c.execute('UPDATE connections SET revoked=1 WHERE id=?',(cid,)); audit(c,u,'connection_revoked',cid)
        desktop=add_conn({'app':'desktop','label':'Windows 통합 연결 · Desktop'},u,c)
        code=add_conn({'app':'code','label':'Windows 통합 연결 · Code'},u,c)
        # 한 번의 설치로 만든 두 연결을 묶는다: PC 연결이 스스로 새 버전이 되면 Claude가 띄운 쪽에는 「다시 설치」를 안내하지 않는다.
        c.execute('UPDATE connections SET install=? WHERE id IN (?,?)',(secrets.token_hex(8),desktop['id'],code['id']))
        url=os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url).rstrip('/')
        content=windows_installer(ROOT,url,u['username'],desktop,code)
        return Response(content,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="Gailab-Claude-Setup.exe"'})
    @app.post('/api/connections/package')
    def setup_package(body:dict,request:Request,u=Depends(user),c=Depends(db)):
        kind=body.get('app')
        if kind not in ('desktop','code','codex'): raise HTTPException(422,'연결할 앱 종류를 선택해 주세요.')
        conn=add_conn({'app':kind,'label':{'desktop':'수동 연결 · Desktop','code':'수동 연결 · Code','codex':'연결 프로그램 · Codex'}[kind]},u,c)
        server_url=os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url).rstrip('/')
        content,extension=personal_package(ROOT,kind,server_url,conn['token'])
        filename=f'gailab-{kind}-{u["username"]}.{extension}'
        return Response(content,media_type='application/octet-stream',headers={'Content-Disposition':f'attachment; filename="{filename}"','X-Connection-Id':str(conn['id'])})
    def connected(request):
        if not request.headers.get('authorization','').startswith('Bearer '): raise HTTPException(401,'본인 연결 인증이 필요해요.')
        with connection(db_path) as c: return authenticate(c,request)
    # Windows 연결 프로그램이 설치를 마친 뒤, 그 PC에서 바꿔 끼운 이전 연결 키를 해제한다. 본인 연결만 해제된다.
    @app.post('/api/connector/retire')
    def connector_retire(body:dict,request:Request):
        u=connected(request); tokens=body.get('tokens')
        if not isinstance(tokens,list) or len(tokens)>20 or not all(isinstance(t,str) and 0<len(t)<200 for t in tokens): raise HTTPException(422,'해제할 연결 키 목록이 올바르지 않아요.')
        current=digest(request.headers['authorization'][7:]); retired=[]
        with connection(db_path) as c:
            for t in tokens:
                row=c.execute('SELECT id FROM connections WHERE token=? AND user_id=? AND revoked=0',(digest(t),u['id'])).fetchone()
                if row and digest(t)!=current:
                    c.execute('UPDATE connections SET revoked=1 WHERE id=?',(row['id'],)); audit(c,u,'connection_revoked',row['id']); retired.append(row['id'])
        return {'retired':len(retired)}
    # 연결 프로그램이 주간보고 도구 뒤에 붙여 Claude·Codex에 알려 줄 일봄 도구 목록.
    @app.post('/api/connector/tools')
    def connector_tools(request:Request):
        return {'tools':automation_tools.listing(app.state.automation,connected(request))}
    # 일봄 도구는 파일 변환·GitHub 조회로 오래 걸릴 수 있어 DB 트랜잭션을 잡지 않고 실행한다.
    @app.post('/api/mcp/work_{name}')
    def work_tool(name:str,body:dict,request:Request):
        u=connected(request); tool='work_'+name
        result=automation_tools.call(app.state.automation,tool,body,u,public_url(request),{'key':link_key,'db_path':db_path})
        if tool=='work_list_projects' and isinstance(result,dict): result.update(update_notice(request))
        if automation_tools.changed(tool,result):
            with connection(db_path) as c: audit(c,u,'automation_action','mcp:'+tool)
        return result
    # 예전 연결 프로그램으로 대화하는 직원에게 Claude가 다시 설치하라고 알려 주도록 결과에 붙이는 안내.
    # 이미 DB를 잡고 있는 처리기는 그 연결(c)을 넘긴다(한 요청이 DB를 두 번 잡으면 잠금을 기다리다 멈춘다).
    def update_notice(request,c=None):
        if not connector_outdated(request.headers.get('x-gailab-connector')): return {}
        if c is not None: return connector_update.notice(c,request,public_url(request))
        with connection(db_path) as own: return connector_update.notice(own,request,public_url(request))
    # 웹에 로그인한 직원의 연결 중 예전 연결 프로그램을 쓰는 것. 화면이 팝업으로 다시 설치를 안내한다.
    @app.get('/api/connector-status')
    def connector_status(u=Depends(user),c=Depends(db)):
        rows=c.execute('SELECT * FROM connections WHERE user_id=? AND revoked=0 AND expires>? AND last_seen IS NOT NULL ORDER BY id DESC',(u['id'],time.time())).fetchall()
        # 다시 설치해야 하는 연결만 팝업에 올린다. 곧 저절로 바뀌거나 Claude만 다시 열면 되는 연결은 빼고 따로 알려 준다.
        old=[(r,connector_update.need(c,r,r['client_version'])) for r in rows if connector_outdated(r['client_version'])]
        outdated=[{**{k:r[k] for k in ('id','app','label','last_seen','client_version')},'windows':r['label'].startswith('Windows 통합 연결')} for r,what in old if what=='reinstall']
        return {'latest':CONNECTOR_VERSION,'outdated':outdated,'restart':[r['app'] for r,what in old if what=='restart'],'auto':any(what=='auto' for r,what in old),
                'changes':['이번에 한 번만 다시 설치하면, 다음부터는 새 버전이 나와도 저절로 바뀌어요','화면 오른쪽 아래 「봄」 동그라미·Ctrl+Alt+B로 대화창을 바로 열고, 새 메일·맡긴 일 알림이 빨간 숫자로 떠요','내 PC의 Claude Code·Codex를 더 잘 찾고, 안 될 때 이유를 대화창에 알려 줘요','대화창에서 모델과 노력(생각 깊이)을 고르고 파일을 첨부해요']}
    # 대화창에 그릴 화면(MCP Apps). 연결 프로그램이 받아 resources/list·read 로 넘긴다.
    @app.post('/api/connector/ui')
    def connector_ui(request:Request):
        connected(request); return {'resources':chat_tools.ui_resources()}
    def public_url(request): return (os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url)).rstrip('/')
    # 대화에서 받은 서명 링크: 로그인 없이 열리되, 열 때마다 그 직원의 계정·권한을 다시 확인한다.
    def link_user(c,data):
        row=c.execute('SELECT * FROM users WHERE id=?',(data['u'],)).fetchone()
        if not row or not row['active']: raise HTTPException(403,'이 링크를 만든 계정을 쓸 수 없어요.')
        return dict(row)
    @app.get('/dl/{token}')
    def chat_download(token:str):
        try:
            data=chat_links.verify(link_key,token); t=data['t']
            with connection(db_path) as c:
                u=link_user(c,data)
                if data['k']=='weekly':
                    s=summary_for(c,int(t['sid']),u); name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s['project_snapshot']['name'])[:80]
                    content,friday=weekly_hwpx(s); audit(c,u,'standard_form_exported',t['sid'])
                    filename=f"{name}-05-WKR_{friday:%Y%m%d}{'_초안' if s['state']!='final' else ''}.hwpx"
                    return Response(content,media_type='application/hwp+zip',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(filename)})
            if data['k']=='form':
                path=form_path(t['rel'])
                return FileResponse(path,filename=path.name,headers={'Content-Security-Policy':"sandbox; default-src 'none'"})
            if data['k']=='file':
                result=app.state.automation.dispatch('GET','download',{'p':t['p'],'rel':t['rel']},{},u)
                if isinstance(result,Response): return result
            raise HTTPException(404,'링크가 올바르지 않아요.')
        except HTTPException as e:
            return chat_links.page('파일을 받을 수 없어요',e.detail if isinstance(e.detail,str) else '파일을 찾을 수 없어요.',e.status_code)
        except (SystemExit,ValueError,KeyError) as e:
            return chat_links.page('파일을 받을 수 없어요',str(e) or '파일을 찾을 수 없어요.',400)
    @app.get('/up/{token}')
    def chat_upload_page(token:str):
        try:
            data=chat_links.verify(link_key,token,'upload')
            with connection(db_path) as c: link_user(c,data)
        except HTTPException as e:
            return chat_links.page('자료를 올릴 수 없어요',e.detail,e.status_code)
        html=(ROOT/'connectors/ui/upload.html').read_text(encoding='utf-8').replace('{{PROJECT}}',escape(data['t']['p'])).replace('{{TOKEN}}',escape(token))
        return HTMLResponse(html,headers={'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",'Cache-Control':'no-store'})
    @app.post('/api/chat-upload/{token}')
    def chat_upload(token:str,body:dict,request:Request):
        data=chat_links.verify(link_key,token,'upload')
        with connection(db_path) as c: u=link_user(c,data)
        args={'project':data['t']['p'],'files':body.get('files'),**{k:body[k] for k in ('kind','date') if body.get(k)}}
        result=automation_tools.call(app.state.automation,'work_attach_upload',args,u,public_url(request),{'key':link_key,'db_path':db_path})
        if result.get('added'):
            with connection(db_path) as c: audit(c,u,'automation_action','chat-upload')
        return result
    @app.post('/api/mcp/{tool}')
    def mcp(tool:str,body:dict,request:Request,u=Depends(user),c=Depends(db)):
        if not request.headers.get('authorization','').startswith('Bearer '): raise HTTPException(401,'본인 연결 인증이 필요해요.')
        if tool=='whoami': return {'user':public_user(u),'week':current_week(),'message':'보고 계정 연결 확인 완료',**update_notice(request,c)}
        if tool=='get_writing_request': return request_context(c,body.get('request_id'),u)
        return weekly_tool(c,u,tool,body)
    # 주간보고 도구. 연결 대화(/api/mcp/...)와 일봄 화면 대화창(server/chat_scope.py)이 같이 쓴다.
    def weekly_tool(c,u,tool,body):
        if tool=='whoami': return {'user':public_user(u),'week':current_week()}
        if tool=='list_projects': return projects(u,c)
        if tool=='get_guidelines':
            p=project_for(c,body.get('project_id'),u); return {'project_id':p['id'],'name':p['name'],'guidelines':p['guidelines'],'guideline_version':p['guideline_version'],'section_keys':KEYS,'section_labels':LABELS,'date_guidance':DATE_GUIDANCE}
        if tool=='get_my_report': return get_report(c,body.get('project_id'),u,body.get('week'))
        if tool=='save_my_report': return save(body.get('project_id'),body,u,c)
        if tool=='submit_my_report': return submit(body.get('project_id'),body,u,c)
        if tool=='get_project_reports': return review(c,body.get('project_id'),u,body.get('week'))
        if tool=='create_summary': return make_summary(body.get('project_id'),body,u,c)
        if tool=='save_summary': return update_summary(c,body.get('summary_id'),u,body)
        raise HTTPException(404,'지원하지 않는 연결 기능이에요.')
    # 화면 대화창은 업무 앱 처리 스레드에서 부르므로 DB 연결을 짧게 따로 연다.
    def weekly_call(u,tool,body):
        with connection(db_path) as c: return weekly_tool(c,u,tool,body)
    app.state.weekly_call=weekly_call
    app.state.link_key=link_key
    @app.get('/api/downloads/{name}')
    def download(name:str,u=Depends(user)):
        if name not in ['weeknote-desktop.mcpb','weeknote-code.zip']: raise HTTPException(404)
        path=ROOT/'downloads'/name
        if not path.is_file(): raise HTTPException(404,'연결 파일이 아직 준비되지 않았어요.')
        return FileResponse(path,filename=name)
    mimetypes.add_type('application/javascript','.mjs')
    static=ROOT/'static'; static.mkdir(exist_ok=True)
    app.mount('/static',StaticFiles(directory=static),name='static')
    @app.get('/')
    def home(): return FileResponse(static/'index.html')
    from .automation import mount_automation
    mount_automation(app,db_path)
    from .chat_window import mount_chat_window
    mount_chat_window(app,db_path,link_key)
    from .notices import mount_notices
    mount_notices(app,db_path)
    from .chat_attach import mount_attach
    mount_attach(app,db_path)
    from .today import mount_today
    mount_today(app,db_path)
    from .weekly_hints import mount_weekly_hints
    mount_weekly_hints(app,db_path)
    from .search import mount_search
    mount_search(app,db_path)
    from .project_forms import mount_project_forms
    mount_project_forms(app,db_path)
    from .big_upload import mount_big_upload
    mount_big_upload(app,db_path)
    company_info.mount_company_info(app,db_path)
    company_board.mount_company_board(app,db_path)
    messenger.mount_messenger(app,db_path,getattr(app.state,'automation',None))   # 직원 메신저·웹소켓(docs/integration/messenger.md)
    connector_update.mount_connector_update(app,db_path)
    from .site_pages import mount_site_pages; mount_site_pages(app,db_path)
    return app
