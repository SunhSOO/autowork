"""Employee-owned PC Claude jobs. No Claude credentials or processes on the web server."""
import asyncio
import datetime as dt
import json
import os
import time
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from .db import connection
from . import agents, chat_scope, chat_sessions, instructions, local_ai
from .security import authenticate, digest

# 화면 대화의 실행 카드. 이 대화의 프로젝트 작업만 준비한다(실행은 사용자가 카드를 눌러서).
CARD={'name':'propose_action',
      'description':'작업 등록·수정·삭제를 준비한다. 바로 실행되지 않고, status=ready면 대화창에 실행 카드가 떠서 사용자가 누르면 실행된다. '
                    'status=missing이면 missing의 항목만 되묻고 받은 값을 params에 합쳐 다시 부른다. action과 params는 지시문의 목록을 따른다. '
                    '예: {"action":"add_task","params":{"id":"WBS-2.3","name":"인터페이스 설계"}}',
      'inputSchema':{'type':'object','properties':{'action':{'type':'string'},'params':{'type':'object'}},'required':['action'],'additionalProperties':False},
      'annotations':{'readOnlyHint':True,'destructiveHint':False,'openWorldHint':False}}


class Jobs:
    def __init__(self, db_path, runtime, app=None):
        self.db_path, self.runtime, self.app = db_path, runtime, app

    def identity(self, c, request, worker=False):
        bearer=request.headers.get('authorization','')
        if worker and not bearer.startswith('Bearer '):
            raise HTTPException(401,'PC 연결 키가 필요해요.')
        user=authenticate(c,request)
        conn=None
        if worker:
            conn=c.execute('SELECT id FROM connections WHERE token=? AND app=? AND revoked=0 AND expires>?',
                           (digest(bearer[7:]),'code',time.time())).fetchone()
            if not conn: raise HTTPException(401,'Claude Code 연결 키가 필요해요.')
        return user,conn['id'] if conn else None

    def owned(self,c,jid,uid,cid=None):
        # 연결 프로그램(cid)은 자기 PC에 배정된 일이면 다른 계정의 일도 처리한다(그 자리에서 로그인한 사람의 일).
        row=(c.execute('SELECT * FROM automation_jobs WHERE id=? AND connection_id=?',(jid,cid)) if cid is not None else
             c.execute('SELECT * FROM automation_jobs WHERE id=? AND user_id=?',(jid,uid))).fetchone()
        if not row or (cid is not None and row['connection_id']!=cid):
            raise HTTPException(404,'요청을 찾을 수 없어요.')
        if cid is not None and (row['status']!='running' or row['created']<time.time()-900):
            raise HTTPException(409,'종료되었거나 만료된 요청이에요.')
        return dict(row)

    def ready(self,uid):
        with connection(self.db_path) as c:
            return any(r['ready'] for r in agents.live_workers(c,uid))

    def create(self,user,body,base=''):
        # 프로젝트가 없으면 처음 화면 대화: 모든 프로젝트를 work_ 도구의 project 인자로 다룬다.
        project=body.get('project') or body.get('p') or ''
        if not isinstance(project,str): raise HTTPException(400,'프로젝트 이름을 확인하세요.')
        msg=body.get('message','')
        if not isinstance(msg,str) or not 0<len(msg.strip())<=32000:
            raise HTTPException(400,'질문은 1~32,000자로 입력하세요.')
        today=dt.date.today().isoformat()
        actions=''
        if project:
            w=self.runtime.activate()
            with w.LOCK:
                w.CFG.clear(); w.CFG.update(w.core.load_config(self.runtime.root/'config/config.yaml'))
                self.runtime.project(w,project)
            from gailab_automation.assistant import actions as card_actions
            actions=card_actions.describe()
        prompt=instructions.screen(today,user['name'],project,actions)
        # 사용자가 지금 보고 있는 화면(대화창 입력칸 위 맥락 칩). 「이거」「여기」가 가리키는 곳.
        view=body.get('screen')
        if isinstance(view,str) and view.strip():
            prompt+='\n지금 사용자가 보고 있는 화면: '+' '.join(view.split())[:200]+'. 「이거」「여기」「이 작업」처럼 말하면 이 화면을 가리킨다.\n'
        # 화면 대화창은 그 직원의 대표 에이전트가 응대한다(팀원에게 일을 나눠 맡길 수 있다).
        prompt+='\n'+agents.chat_block(self.db_path,user)
        # 회사 AI(사내 올라마)는 PC 없이 이 서버가 답한다(server/local_ai.py). AI를 고르지 않았고 대표의 AI가 회사 AI이면 회사 AI로.
        if body.get('engine') not in (*agents.ENGINES,local_ai.KEY):
            with connection(self.db_path) as c:
                if agents.lead_engine(c,user)==local_ai.KEY: body={**body,'engine':local_ai.KEY}
        local=body.get('engine')==local_ai.KEY
        if local and not local_ai.available():
            raise HTTPException(409,'회사 AI 서버에 닿지 않아요. 잠시 뒤 다시 하거나 다른 AI를 고르세요.')
        with connection(self.db_path) as c:
            worker=None if local else next((r for r in agents.live_workers(c,user['id']) if r['ready']),None)
            if not worker and not local: raise HTTPException(409,'내 PC 연결이 꺼져 있어요. 연결 프로그램을 실행하고 대표 에이전트의 AI에 로그인하세요.')
            # Expire abandoned requests; never run two questions concurrently for one employee.
            c.execute("UPDATE automation_jobs SET status='error',events=? WHERE user_id=? AND status IN ('queued','running') AND created<?",
                (json.dumps([{'t':'error','v':'PC 응답 시간이 초과됐어요. 다시 질문하세요.'}],ensure_ascii=False),user['id'],time.time()-900))
            # 대화는 한 번에 하나. 에이전트가 맡은 일을 하는 중이면 그 일이 끝난 뒤 바로 이어서 답한다.
            if c.execute("SELECT 1 FROM automation_jobs WHERE user_id=? AND status IN ('queued','running') AND agent_task_id IS NULL",(user['id'],)).fetchone():
                raise HTTPException(409,'이전 질문을 처리하고 있어요. 완료 후 다시 질문하세요.')
            # 대화창에서 고른 AI·모델(없으면 대표 에이전트의 AI, 기본 모델). 대화 번호(conversation)로 질문들을 한 대화로 묶는다.
            engine=local_ai.KEY if local else body.get('engine') if body.get('engine') in agents.ENGINES else agents.lead_engine(c,user)
            model=chat_sessions.model_value(engine,body.get('model'),c,user['id'])
            effort=chat_sessions.effort_value(engine,body.get('effort'))
            cid=chat_sessions.conversation_value(body.get('conversation')) or str(uuid.uuid4())
            # 이 AI가 준비된 내 PC로 보낸다(PC가 여러 대면 같은 대화를 이어 온 PC 먼저).
            last=c.execute("SELECT connection_id FROM automation_jobs WHERE user_id=? AND conversation=? ORDER BY created DESC LIMIT 1",(user['id'],cid)).fetchone()
            worker=None if local else agents.worker_for(c,user['id'],engine,last['connection_id'] if last else None)
            if not worker and not local:
                raise HTTPException(409,f"내 PC에서 {agents.ENGINES[engine]}를 쓸 수 없어요. 대화창 아래에서 PC에 준비된 AI를 고르거나 {agents.ENGINES[engine]}를 설치·로그인하세요.")
            sid=body.get('session','')
            resume=not local and engine=='claude' and bool(isinstance(sid,str) and c.execute("SELECT 1 FROM automation_jobs WHERE user_id=? AND project=? AND session=? AND connection_id=? AND status='done' AND engine='claude'",
                (user['id'],project,sid,worker['connection_id'])).fetchone())
            if not resume:
                sid=str(uuid.uuid4())
                prompt+=chat_sessions.history_block(c,user,cid)   # AI가 앞 대화를 기억하지 못하면 앞부분을 붙인다
            jid=uuid.uuid4().hex
            c.execute('INSERT INTO automation_jobs(id,user_id,project,message,session,resume,status,connection_id,created,system_prompt,engine,model,conversation,effort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (jid,user['id'],project,msg,sid,int(resume),'running' if local else 'queued',None if local else worker['connection_id'],time.time(),prompt,engine,model,cid,effort))
        if local: local_ai.start(self,jid,user,base)
        return {'id':jid,'session':sid,'conversation':cid}

    def tool(self,job,user,name=None,args=None,base=''):
        agent=None
        if job.get('agent_task_id'):
            with connection(self.db_path) as c:
                row=c.execute('SELECT a.* FROM agents a JOIN agent_tasks t ON t.agent_id=a.id WHERE t.id=?',(job['agent_task_id'],)).fetchone()
            agent=dict(row) if row else {'lead':0,'can_write':0}
        home=not job['project'] and agent is None   # 처음 화면 대화: 프로젝트가 정해져 있지 않다
        card=agent is None and not home             # 실행 카드는 프로젝트 화면 대화에서만(누를 사람이 있을 때)
        team=agents.lead_tools(home) if agent is None or agent['lead'] else []
        if name is None:
            return {'tools':([CARD] if card else [])+chat_scope.tools(self.runtime,user,agent,home)+team}
        # 연결 대화와 같은 업무·주간보고 도구(server/chat_scope.py). 이 도구들은 업무 앱 잠금을 스스로 잡으니 잠금 밖에서 부른다.
        if chat_scope.owns(name):
            state=self.app.state if self.app is not None else None
            return chat_scope.call(self.runtime,user,agent,name,args,base,
                {'key':getattr(state,'link_key',''),'db_path':self.db_path},getattr(state,'weekly_call',None),home,job['project'])
        if not isinstance(args,dict): raise HTTPException(400,'도구 인자를 확인하세요.')
        if name in {t['name'] for t in team}:
            return agents.lead_tool(self.db_path,self.runtime,job,user,name,args)
        if name=='propose_action' and card:
            from jsonschema import validate, ValidationError
            try: validate(args,CARD['inputSchema'])
            except ValidationError: raise HTTPException(400,'도구 인자 형식을 확인하세요.') from None
            w=self.runtime.activate()
            with w.LOCK:
                w.CFG.clear(); w.CFG.update(w.core.load_config(self.runtime.root/'config/config.yaml'))
                p=self.runtime.project(w,job['project'])
                from gailab_automation.assistant import actions
                # status=ready 결과를 연결 프로그램이 화면의 실행 카드로 보낸다. 실행은 사람이 카드를 누를 때(/api/chat/execute).
                return actions.prepare(w.CFG,p,args['action'],args.get('params'))
        raise HTTPException(400,'허용되지 않은 업무 도구예요.')

    async def stream(self,user,body,base=''):
        created=await asyncio.to_thread(self.create,user,body,base)
        async def events():
            offset=0; quiet=time.time()
            def read():
                with connection(self.db_path) as c: return self.owned(c,created['id'],user['id'])
            while True:
                # DB 잠금을 기다리는 일은 스레드에서 한다. 처리 루프에서 기다리면 서버 전체가 멈춘다.
                row=await asyncio.to_thread(read)
                items=json.loads(row['events'])
                for event in items[offset:]: yield json.dumps(event,ensure_ascii=False)+'\n'
                if len(items)>offset: quiet=time.time()
                elif time.time()-quiet>=15:
                    # 앞단(Cloudflare 100초·nginx)이 오래 조용한 연결을 끊지 않게 빈 신호를 보낸다. 화면은 모르는 t를 무시한다.
                    yield '{"t":"ping"}\n'; quiet=time.time()
                offset=len(items)
                if row['status'] in ('done','error'): break
                if row['created']<time.time()-900:
                    yield json.dumps({'t':'error','v':'PC 응답 시간이 초과됐어요.'},ensure_ascii=False)+'\n'
                    break
                await asyncio.sleep(.5)
        return StreamingResponse(events(),media_type='application/x-ndjson',headers={'Cache-Control':'no-store, no-transform','X-Accel-Buffering':'no'})


def base_url(request):
    return (os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url)).rstrip('/')


def mount_jobs(app,db_path,runtime):
    jobs=Jobs(db_path,runtime,app)
    app.state.automation_jobs=jobs
    local_ai.recover(db_path)

    @app.post('/api/automation/jobs')
    async def create_job(request:Request):
        def identify():
            with connection(db_path) as c: return jobs.identity(c,request)
        user,_=await asyncio.to_thread(identify)
        return await asyncio.to_thread(jobs.create,user,await request.json(),base_url(request))

    @app.get('/api/automation/jobs/{jid}')
    def get_job(jid:str,request:Request):
        with connection(db_path) as c:
            user,_=jobs.identity(c,request); row=jobs.owned(c,jid,user['id'])
        return {'id':row['id'],'status':row['status'],'events':json.loads(row['events'])}

    @app.post('/api/automation/worker/{action}')
    async def worker(action:str,request:Request):
        body=await request.json()
        if not isinstance(body,dict): raise HTTPException(400,'요청 형식을 확인하세요.')
        # 이 함수는 처리 루프에서 돌기 때문에 DB 작업을 여기서 직접 하면, 다른 요청이 DB를 쓰는 동안
        # 잠금을 기다리며 서버 전체가 멈춘다(2026-11-19 장애). DB 작업은 스레드에서 한다.
        def step():
            with connection(db_path) as c:
                user,cid=jobs.identity(c,request,worker=True)
                if action=='poll':
                    ready=body.get('ready') is True
                    # 새 연결 프로그램은 이 PC에서 쓸 수 있는 AI(claude·codex·gemini)를 알려 준다. 예전 것은 Claude만.
                    engines=agents.reported_engines(body.get('engines'),ready)
                    # 한 계정이 PC 여러 대에서 연결돼 있을 수 있다: 연결마다 한 줄(서로 덮어쓰지 않음). 하루 넘게 안 온 줄은 지운다.
                    ip=request.client.host if request.client else None   # 같은 PC의 브라우저를 알아보는 데 쓴다(server/pc_device.py)
                    c.execute('INSERT INTO automation_workers(user_id,connection_id,seen,ready,engines,ip) VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,connection_id) DO UPDATE SET seen=excluded.seen,ready=excluded.ready,engines=excluded.engines,ip=excluded.ip',
                        (user['id'],cid,time.time(),int(ready),json.dumps(engines),ip))
                    c.execute('DELETE FROM automation_workers WHERE user_id=? AND seen<?',(user['id'],time.time()-86400))
                    from . import connector_update
                    version=connector_update.record(c,user['id'],cid,request.headers.get('x-gailab-connector'))   # 2.13.0: 자동 업데이트 판단에 쓰는 PC 연결 버전
                    # 연결 프로그램 2.8.0은 이 PC의 AI가 아는 모델 목록(Codex)을 같이 보낸다.
                    if isinstance(body.get('notes'),dict):   # 2.8.1: AI마다 찾은 곳·안 되는 까닭
                        notes={k:str(v)[:300] for k,v in body['notes'].items() if k in agents.ENGINES}
                        c.execute('UPDATE automation_workers SET notes=? WHERE user_id=? AND connection_id=?',(json.dumps(notes,ensure_ascii=False),user['id'],cid))
                    from . import ai_account
                    ai_account.save_account(c,user['id'],body.get('account'))   # 2.10.0: 요금제·로그인 만료·로그인 여부
                    if isinstance(body.get('models'),dict):
                        c.execute('UPDATE automation_workers SET models=? WHERE user_id=? AND connection_id=?',(json.dumps(body['models'],ensure_ascii=False)[:20000],user['id'],cid))
                    # 이 PC에 배정된 대화(이 자리에서 다른 계정으로 로그인한 사람의 것일 수도 있다)
                    row=c.execute("SELECT * FROM automation_jobs WHERE connection_id=? AND status='queued' AND created>? ORDER BY created LIMIT 1",
                        (cid,time.time()-900)).fetchone() if ready else None
                    if row and not engines.get(row['engine'] or 'claude'): row=None   # 이 PC에서 못 쓰는 AI의 대화는 넘기지 않는다
                    if row:
                        c.execute("UPDATE automation_jobs SET status='running' WHERE id=?",(row['id'],))
                    elif ready:
                        # 대화가 없으면 에이전트에게 맡긴 일을 하나 가져간다.
                        agents.expire(c,user['id']); row=agents.next_job(c,user['id'],cid,engines)
                    login=ai_account.take_login(c,user['id'])   # 대화창의 「다시 로그인」 → 이 PC에 로그인 창
                    return {'job':{k:row[k] for k in ('id','project','message','session','resume','system_prompt','engine','model','effort') if k in row.keys()} if row else None,'login':login,
                            'update':None if row else connector_update.offer(c,user,cid,version)},None,user   # 일이 없을 때만 새 버전을 안내한다
                job=jobs.owned(c,body.get('id'),user['id'],cid)
                if job['user_id']!=user['id']:   # 다른 계정의 일: 도구는 그 일을 맡긴 사람의 권한으로 쓴다
                    owner=c.execute('SELECT * FROM users WHERE id=? AND active=1',(job['user_id'],)).fetchone()
                    if not owner: raise HTTPException(404,'요청을 찾을 수 없어요.')
                    user=dict(owner)
                if action=='event':
                    event=body.get('event')
                    if isinstance(event,dict) and event.get('t') in ('usage','login'):   # 계정 상태: 대화 기록에는 넣지 않는다
                        from . import ai_account
                        if event['t']=='usage': ai_account.save_usage(c,job['user_id'],str(event.get('engine') or ''),event.get('v'))
                        else: ai_account.mark_login(c,job['user_id'],str(event.get('engine') or ''))
                        return {'ok':True},None,user
                    if not isinstance(event,dict) or event.get('t') not in ('session','text','tool','action','done','error','warn'):
                        raise HTTPException(400,'지원하지 않는 진행 알림이에요.')
                    if event['t']=='tool' and chat_scope.label(event.get('name')): event={**event,'label':chat_scope.label(event.get('name'))}
                    events=json.loads(job['events']); events.append(event)
                    encoded=json.dumps(events,ensure_ascii=False)
                    if len(encoded)>2_000_000 or len(events)>10000: raise HTTPException(413,'대화가 너무 길어요.')
                    status=event['t'] if event['t'] in ('done','error') else 'running'
                    c.execute('UPDATE automation_jobs SET events=?,status=? WHERE id=?',(encoded,status,job['id']))
                    if status in ('done','error'): agents.finish(c,job,events,status)
                    return {'ok':True},None,user
                return None,job,user
        reply,job,user=await asyncio.to_thread(step)
        if reply is not None: return reply
        base=base_url(request)
        if action=='tools': return await asyncio.to_thread(jobs.tool,job,user,None,None,base)
        if action=='call': return await asyncio.to_thread(jobs.tool,job,user,body.get('name'),body.get('arguments',{}),base)
        raise HTTPException(404,'요청을 찾을 수 없어요.')
