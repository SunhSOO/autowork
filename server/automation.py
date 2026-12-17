"""일봄의 로컬 기능을 회사 계정과 프로젝트 파일 경계 안에서 제공한다."""
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import time
from urllib.parse import urlencode, unquote
import zipfile
from contextlib import asynccontextmanager

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse, Response

from .db import connection
from .security import authenticate, public_user
from .reports import now
from . import agent_office

# 화면 버전(배포마다 올린다). 열린 화면이 /api/version 과 비교해 새 버전을 알아챈다(automation/chat.js cxVerCheck).
VERSION='3.4.0'

SOURCE=Path(__file__).resolve().parent.parent/'automation'
ADMIN_ACTIONS={'confirm','reject','project/delete','github/match','contrib','admin/login','vault-sync','drive-pull','install','kordoc/install','codemap/install','storage/fix'}
FORBIDDEN_SETTINGS={'settings/weekly','auth/server'}
# 회사 서버는 프로젝트 자료를 서버 로컬 폴더에만 둔다(구글 드라이브를 쓰지 않음, 2.32.0 사용자 결정).
LOCAL_ONLY={'settings/drive','settings/drive-login','settings/vault-sync','vault-sync','drive-pull'}


class Automation:
    def __init__(self, root):
        self.root=Path(root).resolve()
        self.ready=False

    def activate(self):
        import yaml
        if str(SOURCE) not in sys.path: sys.path.insert(0,str(SOURCE))
        from gailab_automation.server import webapp as w
        # Shared server never detects or launches its own Claude login.
        w.personal_ai=lambda: {'cli':False,'login':False}
        w.claude_cli=lambda: None
        os.environ.setdefault('GAILAB_TOOLS_ROOT',str(SOURCE/'tools'))
        os.environ['GAILAB_SHARED_SERVER']='1'
        if not self.ready:
            self.root.mkdir(parents=True,exist_ok=True)
            config=self.root/'config/config.yaml'; config.parent.mkdir(exist_ok=True)
            if not config.exists():
                data=yaml.safe_load((SOURCE/'config/config.yaml').read_text(encoding='utf-8'))
                data.update(vault_dir='./vault',files_dir='./files',weekly={'url':''})
                data['llm']['provider']='none'
                data['mail']['auto']=True  # No automatic access until an administrator configures credentials.
                config.write_text(yaml.safe_dump(data,allow_unicode=True),encoding='utf-8')
            for folder in ('vault','files','mail_inbox'): (self.root/folder).mkdir(exist_ok=True)
            shutil.copytree(SOURCE/'docs',self.root/'docs',dirs_exist_ok=True)
            self.ready=True
        return w

    def project(self,w,name):
        if not isinstance(name,str) or not name or name not in {p['name'] for p in w.core.all_projects(w.CFG)}:
            raise HTTPException(404,'일봄 프로젝트를 찾을 수 없어요.')
        return w.core.project(w.CFG,name)

    def file(self,w,p,rel):
        base=(Path(w.CFG['files_dir'])/p.name).resolve()
        target=(base/str(rel)).resolve()
        if not target.is_relative_to(base): raise HTTPException(400,'프로젝트 안의 파일만 선택하세요.')
        return target

    def html(self):
        text=(SOURCE/'gailab_automation/server/web/index.html').read_text(encoding='utf-8')
        # 원본 UI의 같은 사이트 경로만 통합 경로로 바꾼다.
        text=re.sub(r'(?<=[\"\'`])/(api/|web/|wk/|preview\?|dashboard\?|codemap/)',r'/automation/\1',text)
        from server.chat_scope import LABELS   # 답에 도구 이름이 섞여 나오면 화면이 한국어 이름으로 바꿔 보여 준다(automation/chat.js cxTidy)
        from server.features import client_list   # 메뉴·찾기·홈 바로가기가 함께 쓰는 기능 목록(관리자 전용 기능은 화면이 직원에게 숨기고, 서버도 따로 막는다)
        nav=client_list()
        script=('const CX_TOOL_KO='+json.dumps(LABELS,ensure_ascii=False)+';\nconst NAV_FEATURES='+json.dumps(nav,ensure_ascii=False)+';\n'
                +'\n'.join((SOURCE/name).read_text(encoding='utf-8') for name in ('integration.js','agents.js','chat.js','chatview.js','formwrite.js','navigation.js','companyboard.js','messenger.js') if (SOURCE/name).exists()))
        return text.replace('</body>',f'<script>{script}</script><script src="/static/connector-update.js?v={VERSION}"></script><script src="/static/site-footer.js?v={VERSION}"></script></body>')

    def attachment_links(self,w,p,note):
        converted=[]
        for attachment in note.get('meta',{}).get('attachments',[]):
            match=re.fullmatch(r'\[(.*?)\]\((file://.*?)\)',str(attachment))
            if match:
                location=unquote(match[2]).replace('\\','/')
                marker='/files/'+p.name+'/'
                if marker in location:
                    rel=location.split(marker,1)[1]
                    try:
                        if self.file(w,p,rel).is_file():
                            attachment='['+match[1]+'](/automation/download?'+urlencode({'p':p.name,'rel':rel})+')'
                    except HTTPException:
                        pass
            converted.append(attachment)
        if 'attachments' in note.get('meta',{}): note['meta']['attachments']=converted
        return note

    def dispatch(self,method,path,q,body,user):
        # 관리자 메일함 메일은 직원에게 공유하지 않는다: 받은 자료함·노트·자료 폴더·첨부에서 뺀다 (server/mail_privacy.py)
        hidden=None
        if method=='GET' and user.get('role')!='admin' and getattr(self,'db_path',None):
            from . import mail_privacy
            hidden=mail_privacy.guard(self,path,q,user)
        result=self._dispatch(method,path,q,body,user)
        if method=='GET' and user.get('role')!='admin' and getattr(self,'db_path',None):
            from . import mail_privacy
            hidden=hidden or mail_privacy.after(self,path,result,user)
            if hidden: result=mail_privacy.scrub(path,result,hidden)
        if method=='POST' and getattr(self,'db_path',None):   # 작업 담당자를 정하면 그 사람에게 「업무 지시」 알림 (화면·대화 모두 여기로 온다)
            try:
                from .mail_triage import note_assignment
                note_assignment(self.db_path,path,body,user,result)
            except Exception: pass
        return result

    def _dispatch(self,method,path,q,body,user):
        w=self.activate()
        if method=='POST' and path=='api/vault-sync':
            if user['role']!='admin': raise HTTPException(403,'관리자만 사용할 수 있어요.')
            with w.LOCK:
                w.CFG.clear(); w.CFG.update(w.core.load_config(self.root/'config/config.yaml'))
            return w.vault_sync_now(body)
        with w.LOCK:
            w.CFG.clear(); w.CFG.update(w.core.load_config(self.root/'config/config.yaml'))
            if path=='': return HTMLResponse(self.html(),headers={'Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'"})
            if path=='web/gailab-logo.svg': return FileResponse(SOURCE/'gailab_automation/server/web/gailab-logo.svg')
            if path=='download-eval-helper': return FileResponse(SOURCE/'scripts/eval_log.py',filename='eval_log.py')
            if path=='api/auth/status': return {'enabled':True,'reachable':True,'user':public_user(user),'integrated':True}
            if path=='api/projects': return {'projects':w.core.all_projects(w.CFG),'readonly':w.core.vault_readonly(w.CFG),'sync_on':bool(w.CFG.get('drive',{}).get('vault_sync'))}
            admin=user['role']=='admin'
            action=path.removeprefix('api/')
            if method!='GET' and (action.startswith('settings/') or action in ADMIN_ACTIONS or action=='auth/server') and not admin:
                raise HTTPException(403,'관리자만 사용할 수 있어요.')
            if method!='GET' and action in LOCAL_ONLY:
                raise HTTPException(400,'회사 서버는 프로젝트 자료를 서버 로컬 폴더에만 저장해요. 구글 드라이브는 쓰지 않아요.')
            if method!='GET' and action in FORBIDDEN_SETTINGS:
                raise HTTPException(400,'계정과 관리자 권한은 주간보고의 직원 관리에서 설정하세요.')
            body=dict(body); body['by']=user['name']; q=dict(q)
            selected=body.get('p') or body.get('project') or q.get('p')
            if selected: self.project(w,selected)
            if method=='GET':
                if path=='api/settings':
                    if not admin: raise HTTPException(403,'관리자만 사용할 수 있어요.')
                    result=w.settings_view(q)
                    result['integrated']=True; result['can_manage']=admin
                    result['local_only']=True; result['share']=os.environ.get('WEEKNOTE_SHARE','')   # 사내 공유 폴더 주소(compose)
                    result['admin']['set']=True
                    return result
                if path=='download':
                    p=self.project(w,q.get('p')); target=self.file(w,p,q.get('rel',''))
                    if not target.is_file(): raise HTTPException(404,'파일을 찾을 수 없어요.')
                    return FileResponse(target,filename=target.name,headers={'Content-Security-Policy':"sandbox; default-src 'none'"})
                if path=='file-preview':   # 첨부·프로젝트 파일을 창 안에서 보기 (server/file_preview.py)
                    p=self.project(w,q.get('p')); target=self.file(w,p,q.get('rel',''))
                    if not target.is_file(): raise HTTPException(404,'파일을 찾을 수 없어요.')
                    from .file_preview import response as preview_file
                    return preview_file(w,target)
                views={'api/state':w.state,'api/codemap':w.codemap_state,'api/codemap/compare':w.codemap_compare,'api/note':w.note,'api/folder':w.folder_view}
                if path in views:
                    p=self.project(w,q.get('p'))
                    result=views[path](q)
                    return self.attachment_links(w,p,result) if path=='api/note' else result
                pages={'preview':w.preview_view,'codemap/view':w.codemap_view}
                if path in pages:
                    self.project(w,q.get('p'))
                    return HTMLResponse(pages[path](q),headers={'Content-Security-Policy':"sandbox allow-scripts; default-src 'self' data: blob: https:; script-src 'self' 'unsafe-inline' https:; style-src 'self' 'unsafe-inline' https:; frame-ancestors 'self'"})
                if path=='dashboard':
                    p=self.project(w,q.get('p'))
                    # 대시보드는 sandbox(같은 출처 아님)라 화면이 높이를 읽지 못한다 → 대시보드가 자기 높이를 알려 주게 한다(잘림 방지)
                    page=w.dashboard.build(p,w._today(q.get('today')),embed=True)
                    tell="<script>(function(){function h(){parent.postMessage({dashH:Math.max(document.documentElement.scrollHeight,document.body.scrollHeight)},'*')}addEventListener('load',h);setTimeout(h,300);setTimeout(h,1500);try{new ResizeObserver(h).observe(document.body)}catch(e){}})()</script>"
                    page=page.replace('</body>',tell+'</body>') if '</body>' in page else page+tell
                    return HTMLResponse(page,headers={'Content-Security-Policy':"sandbox allow-scripts; default-src 'self' data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'self'"})
                raise HTTPException(404,'페이지를 찾을 수 없어요.')
            if method!='POST': raise HTTPException(405,'허용되지 않은 요청이에요.')
            if admin:
                w.admin._sessions={k:v for k,v in w.admin._sessions.items() if v>time.time()}
                token=secrets.token_urlsafe(24)
                w.admin._sessions[token]=time.time()+60
                body['token']=token
            else: body.pop('token',None)
            if path=='api/admin/login': return {'token':'company-admin-session','message':'관리자 계정으로 확인했어요.'}
            if path=='api/settings/admin':
                p=self.project(w,body.get('p'))
                w.contrib.save_ids(w.CFG['_base'],p.name,w.contrib.parse_ids(body.get('ids','')))
                return {'message':'프로젝트의 GitHub 계정 연결을 저장했어요.'}
            if path=='api/settings/ai' and body.get('provider') in ('auto','claude-code'):
                raise HTTPException(400,'서버 자동 분류는 규칙 또는 회사 API를 선택하세요. 개인 AI는 대화창에서 사용해요.')
            if path in ('api/install','api/kordoc/install','api/codemap/install'):
                return {'message':'서버에 포함된 도구를 사용해요. 업데이트는 서버 배포 시 적용돼요.'}
            if path=='api/agent-office/issue':
                if w.core.vault_readonly(w.CFG): raise HTTPException(403,'조회 전용에서는 이슈를 보낼 수 없어요.')
                p=self.project(w,body.get('p'))
                return agent_office.send_issue(w,p,body.get('id'),user['name'],w._today(body.get('today')))
            if path=='api/contrib': return w.contrib_view(body)
            if path=='api/github/candidates':
                p=self.project(w,body.get('p'))
                sources=[x for x in body.get('sources',w.github_wbs.SOURCES) if x in w.github_wbs.SOURCES]
                days=int(body.get('days',90))
                return w.github_wbs.overview(w.CFG,p,sources=sources,days=days if days in (0,30,90,180,365) else 90)
            if path=='api/open':
                p=self.project(w,body.get('p'))
                if body.get('doc'): target=self.file(w,p,'02_작업본/'+str(body['doc'])+'.hwpx')
                elif body.get('file'): target=self.file(w,p,body['file'])
                else: target=self.file(w,p,'02_작업본')
                if body.get('versions'): target=self.file(w,p,'02_작업본/'+w.core.VERSION_DIR)
                if body.get('hwpx'): target=self.file(w,p,'02_작업본/'+target.stem+'.hwpx')
                if body.get('folder') and target.is_file(): target=target.parent
                if not target.exists(): raise HTTPException(404,'파일이 없어요. 먼저 문서를 생성하세요.')
                base=(Path(w.CFG['files_dir'])/p.name).resolve()
                files=[target] if target.is_file() else sorted(f for f in target.rglob('*') if f.is_file())
                return {'message':'다운로드할 파일을 선택하세요.','files':[{'name':f.relative_to(base).as_posix(),'url':'/automation/download?'+urlencode({'p':p.name,'rel':f.relative_to(base).as_posix()})} for f in files if f.resolve().is_relative_to(base)]}
            if path=='api/ai/upload':
                p=self.project(w,body.get('p')); files=body.get('files',[])
                if not isinstance(files,list) or not 1<=len(files)<=100: raise HTTPException(400,'업로드할 파일을 선택하세요.')
                upload=secrets.token_hex(8); folder=self.file(w,p,'AI_uploads/'+upload); folder.mkdir(parents=True)
                paths=[]
                for f in files:
                    name=str(f.get('name','')).replace('\\','/')
                    if not name or name.startswith('/') or '..' in name.split('/') or ':' in name: raise HTTPException(400,'파일 이름을 확인하세요.')
                    target=(folder/name).resolve()
                    if not target.is_relative_to(folder): raise HTTPException(400,'파일 경로를 확인하세요.')
                    content=base64.b64decode(f.get('content',''),validate=True)
                    target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(content); paths.append(target)
                path=paths[0] if len(paths)==1 else folder
                return {'path':str(path),'name':paths[0].stem if len(paths)==1 else upload}
            if path.startswith('api/ai/') and body.get('path'):
                p=self.project(w,body.get('p')); body['path']=str(self.file(w,p,body['path']))
            return w.act('/'+path,body)


def mount_automation(app,db_path):
    runtime=Automation(Path(db_path).parent/'automation')
    runtime.db_path=db_path
    app.state.automation=runtime
    from .mail_triage import mount_mail_triage, triage_tick
    mount_mail_triage(app,db_path,runtime)
    from .mail_boxes import mount_mail_boxes, box_tick
    mount_mail_boxes(app,db_path,runtime)
    from .person_orders import mount_person_orders
    mount_person_orders(app,db_path,runtime)
    from .automation_jobs import mount_jobs
    mount_jobs(app,db_path,runtime)
    from .agents import mount_agents
    mount_agents(app,db_path,runtime)
    from .agent_routing import mount_agent_routing, local_tick
    mount_agent_routing(app,db_path,app.state.automation_jobs)   # 맡긴 일을 다른 AI로·회사 AI가 처리(3.4.0)
    from .chat_sessions import mount_sessions
    mount_sessions(app,db_path)
    from .automation_oauth import mount_oauth
    mount_oauth(app,db_path,runtime)
    original_lifespan=app.router.lifespan_context
    async def background():
        await asyncio.sleep(20)
        last_mail=0; last_sync=0
        while True:
            def tick():
                nonlocal last_mail,last_sync
                w=runtime.activate()
                with w.LOCK:
                    w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root/'config/config.yaml'))
                    mail=w.mail_auto_enabled() and not w.MAIL_AUTO['paused'] and w.mail_due(last_mail or None,w.mail_minutes(),time.time())
                    sync=bool(w.CFG.get('drive',{}).get('vault_sync')) and time.time()-last_sync>=60
                if mail:
                    w.mail_auto_run(); last_mail=time.time()
                # 직원 개인 메일함(「내 메일 연결」)에서 새 메일 받기: 메일함마다 10분에 한 번
                try: box_tick(runtime,db_path)
                except Exception: pass
                # 가져온 메일을 대표 에이전트(회사 AI)가 정리: 같은 메일 묶기·프로젝트 넣기·요약·할 일·업무 지시 알림 (몇 통씩)
                triage_tick(runtime,db_path)
                # 회사 AI 팀원의 기다리는 일(서버를 다시 켠 뒤·동시 처리 수가 차 있던 것)을 시작한다
                try: local_tick(db_path)
                except Exception: pass
                if sync:
                    w.sync_run(); last_sync=time.time()
            try: await asyncio.to_thread(tick)
            except (Exception,SystemExit): pass
            await asyncio.sleep(15)
    @asynccontextmanager
    async def lifespan(instance):
        async with original_lifespan(instance) as state:
            task=asyncio.create_task(background())
            try: yield state
            finally:
                task.cancel()
                try: await task
                except asyncio.CancelledError: pass
    app.router.lifespan_context=lifespan

    @app.api_route('/automation/{path:path}',methods=['GET','POST','PUT','DELETE'])
    async def automation_route(path:str,request:Request):
        try:
            # DB 작업은 스레드에서 한다. 처리 루프에서 잠금을 기다리면 서버 전체가 멈춘다(2026-11-19 장애).
            def signed_in():
                with connection(db_path) as c: return authenticate(c,request)
            user=await asyncio.to_thread(signed_in)
            if path.startswith('wk/'):
                # 주간보고는 기존 화면과 API를 그대로 사용한다.
                return RedirectResponse('/'+path[3:]+('?' + request.url.query if request.url.query else ''),status_code=307)
            raw=await request.body()
            if len(raw)>150_000_000: raise HTTPException(413,'한 번에 100MB 이하의 파일을 올려 주세요.')
            body=json.loads(raw) if raw else {}
            if not isinstance(body,dict): raise HTTPException(400,'요청 내용을 확인하세요.')
            if path=='api/chat' and request.method=='POST':
                from .automation_jobs import base_url
                return await app.state.automation_jobs.stream(user,body,base_url(request))
            if path=='api/settings/drive-login':
                raise HTTPException(400,'구글 연결 프로그램을 다운로드하고 본인 PC에서 실행하세요.')
            result=await asyncio.to_thread(runtime.dispatch,request.method,path,dict(request.query_params),body,user)
            if path in ('api/state','api/projects') and isinstance(result,dict):   # 처음 화면 대화도 PC 준비 여부를 본다
                ready=await asyncio.to_thread(app.state.automation_jobs.ready,user['id'])
                if not ready:   # PC가 없어도 회사 AI(사내 올라마)가 있으면 대화창을 연다
                    from . import local_ai
                    ready=await asyncio.to_thread(local_ai.available)
                result['personal_ai']={'cli':ready,'login':ready,'personal':True}
            if request.method!='GET':
                def record():
                    with connection(db_path) as c: c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)',(user['id'],'automation_action',path,now()))
                await asyncio.to_thread(record)
            return result if isinstance(result,Response) else JSONResponse(json.loads(json.dumps(result,ensure_ascii=False,default=str)))
        except HTTPException as e:
            if path=='' and e.status_code==401: return RedirectResponse('/#/',status_code=303)
            if path=='download' and e.status_code==401:
                # Claude 대화에서 받은 파일 주소를 로그인하지 않은 브라우저로 열었을 때 오류 글자 대신 안내한다.
                return HTMLResponse('<!doctype html><html lang="ko"><meta charset="utf-8"><title>일봄 · 지아이랩</title><body style="font-family:sans-serif;max-width:520px;margin:80px auto;line-height:1.7"><h2>로그인이 필요해요</h2><p>회사 사이트에 로그인한 뒤 이 주소를 다시 열면 파일을 받을 수 있어요.</p><p><a href="/">로그인하러 가기</a></p></body></html>',status_code=401)
            if e.status_code in (401,404):   # 주소창으로 연 화면은 JSON 대신 로그인 화면·안내 화면으로 (server/site_pages.py)
                from .site_pages import wants_page, not_found_response
                if wants_page(request): return RedirectResponse('/#/',status_code=303) if e.status_code==401 else not_found_response(e.detail)
            return JSONResponse({'error':e.detail,'login':e.status_code==401},status_code=e.status_code)
        except (SystemExit,ValueError,KeyError) as e:
            return JSONResponse({'error':str(e)},status_code=400)
