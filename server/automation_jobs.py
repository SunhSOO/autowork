"""Employee-owned PC Claude jobs. No Claude credentials or processes on the web server."""
import asyncio
import datetime as dt
import inspect
import json
import os
import time
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from .db import connection
from . import agents, chat_scope, chat_sessions
from .security import authenticate, digest


class Jobs:
    def __init__(self, db_path, runtime, app=None):
        self.db_path, self.runtime, self.app = db_path, runtime, app

    def identity(self, c, request, worker=False):
        bearer=request.headers.get('authorization','')
        if worker and not bearer.startswith('Bearer '):
            raise HTTPException(401,'PC 연결 키가 필요합니다.')
        user=authenticate(c,request)
        conn=None
        if worker:
            conn=c.execute('SELECT id FROM connections WHERE token=? AND app=? AND revoked=0 AND expires>?',
                           (digest(bearer[7:]),'code',time.time())).fetchone()
            if not conn: raise HTTPException(401,'Claude Code 연결 키가 필요합니다.')
        return user,conn['id'] if conn else None

    def owned(self,c,jid,uid,cid=None):
        row=c.execute('SELECT * FROM automation_jobs WHERE id=? AND user_id=?',(jid,uid)).fetchone()
        if not row or (cid is not None and row['connection_id']!=cid):
            raise HTTPException(404,'요청을 찾을 수 없습니다.')
        if cid is not None and (row['status']!='running' or row['created']<time.time()-900):
            raise HTTPException(409,'종료되었거나 만료된 요청입니다.')
        return dict(row)

    def ready(self,uid):
        with connection(self.db_path) as c:
            return bool(c.execute('SELECT 1 FROM automation_workers w JOIN connections c ON c.id=w.connection_id '
                'WHERE w.user_id=? AND w.ready=1 AND w.seen>? AND c.revoked=0 AND c.expires>?',
                (uid,time.time()-30,time.time())).fetchone())

    def create(self,user,body):
        # 프로젝트가 없으면 처음 화면 대화: 모든 프로젝트를 work_ 도구의 project 인자로 다룬다.
        project=body.get('project') or body.get('p') or ''
        if not isinstance(project,str): raise HTTPException(400,'프로젝트 이름을 확인하세요.')
        msg=body.get('message','')
        if not isinstance(msg,str) or not 0<len(msg.strip())<=32000:
            raise HTTPException(400,'질문은 1~32,000자로 입력하세요.')
        today=dt.date.today().isoformat()
        if project:
            w=self.runtime.activate()
            with w.LOCK:
                w.CFG.clear(); w.CFG.update(w.core.load_config(self.runtime.root/'config/config.yaml'))
                self.runtime.project(w,project)
                from gailab_automation.assistant.chat import system_prompt
                prompt=chat_scope.prompt(system_prompt(self.runtime.root,project,project,today,user['name']))
        else:
            prompt=chat_scope.home_prompt(today,user['name'])
        # 화면 대화창은 그 직원의 대표 에이전트가 응대한다(팀원에게 일을 나눠 맡길 수 있다).
        prompt+='\n'+agents.chat_block(self.db_path,user)
        with connection(self.db_path) as c:
            worker=c.execute('SELECT w.connection_id FROM automation_workers w JOIN connections c ON c.id=w.connection_id '
                'WHERE w.user_id=? AND w.ready=1 AND w.seen>? AND c.revoked=0 AND c.expires>?',
                (user['id'],time.time()-30,time.time())).fetchone()
            if not worker: raise HTTPException(409,'내 PC 연결이 꺼져 있습니다. 연결 프로그램을 실행하고 대표 에이전트의 AI에 로그인하세요.')
            # Expire abandoned requests; never run two questions concurrently for one employee.
            c.execute("UPDATE automation_jobs SET status='error',events=? WHERE user_id=? AND status IN ('queued','running') AND created<?",
                (json.dumps([{'t':'error','v':'PC 응답 시간이 초과되었습니다. 다시 질문하세요.'}],ensure_ascii=False),user['id'],time.time()-900))
            # 대화는 한 번에 하나. 에이전트가 맡은 일을 하는 중이면 그 일이 끝난 뒤 바로 이어서 답한다.
            if c.execute("SELECT 1 FROM automation_jobs WHERE user_id=? AND status IN ('queued','running') AND agent_task_id IS NULL",(user['id'],)).fetchone():
                raise HTTPException(409,'이전 질문을 처리하고 있습니다. 완료 후 다시 질문하세요.')
            # 대화창에서 고른 AI·모델(없으면 대표 에이전트의 AI, 기본 모델). 대화 번호(conversation)로 질문들을 한 대화로 묶는다.
            engine=body.get('engine') if body.get('engine') in agents.ENGINES else agents.lead_engine(c,user)
            model=chat_sessions.model_value(engine,body.get('model'))
            cid=chat_sessions.conversation_value(body.get('conversation')) or str(uuid.uuid4())
            if not agents.worker_engines(c,user['id']).get(engine):
                raise HTTPException(409,f"내 PC에서 {agents.ENGINES[engine]}를 쓸 수 없습니다. 대화창 아래에서 PC에 준비된 AI를 고르거나 {agents.ENGINES[engine]}를 설치·로그인하세요.")
            sid=body.get('session','')
            resume=engine=='claude' and bool(isinstance(sid,str) and c.execute("SELECT 1 FROM automation_jobs WHERE user_id=? AND project=? AND session=? AND connection_id=? AND status='done' AND engine='claude'",
                (user['id'],project,sid,worker['connection_id'])).fetchone())
            if not resume:
                sid=str(uuid.uuid4())
                prompt+=chat_sessions.history_block(c,user,cid)   # AI가 앞 대화를 기억하지 못하면 앞부분을 붙인다
            jid=uuid.uuid4().hex
            c.execute('INSERT INTO automation_jobs(id,user_id,project,message,session,resume,status,connection_id,created,system_prompt,engine,model,conversation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (jid,user['id'],project,msg,sid,int(resume),'queued',worker['connection_id'],time.time(),prompt,engine,model,cid))
        return {'id':jid,'session':sid,'conversation':cid}

    def tool(self,job,user,name=None,args=None,base=''):
        agent=None
        if job.get('agent_task_id'):
            with connection(self.db_path) as c:
                row=c.execute('SELECT a.* FROM agents a JOIN agent_tasks t ON t.agent_id=a.id WHERE t.id=?',(job['agent_task_id'],)).fetchone()
            agent=dict(row) if row else {'lead':0,'can_write':0}
        home=not job['project'] and agent is None   # 처음 화면 대화: 한 프로젝트에 묶인 기본 도구 없이
        # 연결 대화와 같은 업무·주간보고 도구(server/chat_scope.py). 이 도구들은 업무 앱 잠금을 스스로 잡으니 잠금 밖에서 부른다.
        if chat_scope.owns(name):
            state=self.app.state if self.app is not None else None
            return chat_scope.call(self.runtime,user,agent,name,args,base,
                {'key':getattr(state,'link_key',''),'db_path':self.db_path},getattr(state,'weekly_call',None),home)
        extra=chat_scope.tools(self.runtime,user,agent,home) if name is None else []
        if home:
            if name is None: return {'tools':extra+agents.lead_tools(home=True)}
            if name not in {t['name'] for t in agents.LEAD_TOOLS}: raise HTTPException(400,'허용되지 않은 업무 도구입니다.')
            return agents.lead_tool(self.db_path,self.runtime,job,user,name,args if isinstance(args,dict) else {})
        w=self.runtime.activate()
        with w.LOCK:
            w.CFG.clear(); w.CFG.update(w.core.load_config(self.runtime.root/'config/config.yaml'))
            self.runtime.project(w,job['project'])
            from gailab_automation.assistant import mcp_server as m
            m.CFG=w.CFG; m.LOCKED=job['project']
            if name in {t['name'] for t in agents.LEAD_TOOLS} and (agent is None or agent['lead']):
                return agents.lead_tool(self.db_path,self.runtime,job,user,name,args if isinstance(args,dict) else {})
            specs=asyncio.run(m.mcp.list_tools())
            schemas=[s.model_dump(by_alias=True,exclude_none=True) for s in specs]
            # MCP 1 and 2 serialize schema names differently.
            for s in schemas:
                if 'input_schema' in s: s['inputSchema']=s.pop('input_schema')
                s.pop('output_schema',None)
            schemas=agents.tools_for(schemas,agent)
            if name is None: return {'tools':schemas+extra}
            spec=next((s for s in schemas if s['name']==name and 'inputSchema' in s and s not in agents.LEAD_TOOLS),None)
            if spec is None: raise HTTPException(400,'허용되지 않은 업무 도구입니다.')
            if not isinstance(args,dict): raise HTTPException(400,'도구 인자를 확인하세요.')
            fn=getattr(m,name); params=inspect.signature(fn).parameters
            args={k:v for k,v in args.items() if k in params}
            if 'project' in params: args['project']=job['project']
            if 'by' in params: args['by']=user['name']
            from jsonschema import validate, ValidationError
            try: validate(args,spec['inputSchema'])
            except ValidationError: raise HTTPException(400,'도구 인자 형식을 확인하세요.') from None
            return fn(**args)

    async def stream(self,user,body):
        created=await asyncio.to_thread(self.create,user,body)
        async def events():
            offset=0
            def read():
                with connection(self.db_path) as c: return self.owned(c,created['id'],user['id'])
            while True:
                # DB 잠금을 기다리는 일은 스레드에서 한다. 처리 루프에서 기다리면 서버 전체가 멈춘다.
                row=await asyncio.to_thread(read)
                items=json.loads(row['events'])
                for event in items[offset:]: yield json.dumps(event,ensure_ascii=False)+'\n'
                offset=len(items)
                if row['status'] in ('done','error'): break
                if row['created']<time.time()-900:
                    yield json.dumps({'t':'error','v':'PC 응답 시간이 초과되었습니다.'},ensure_ascii=False)+'\n'
                    break
                await asyncio.sleep(.5)
        return StreamingResponse(events(),media_type='application/x-ndjson',headers={'Cache-Control':'no-store'})


def mount_jobs(app,db_path,runtime):
    jobs=Jobs(db_path,runtime,app)
    app.state.automation_jobs=jobs

    @app.post('/api/automation/jobs')
    async def create_job(request:Request):
        def identify():
            with connection(db_path) as c: return jobs.identity(c,request)
        user,_=await asyncio.to_thread(identify)
        return await asyncio.to_thread(jobs.create,user,await request.json())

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
                    c.execute('INSERT INTO automation_workers(user_id,connection_id,seen,ready,engines) VALUES(?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET connection_id=excluded.connection_id,seen=excluded.seen,ready=excluded.ready,engines=excluded.engines',
                        (user['id'],cid,time.time(),int(ready),json.dumps(engines)))
                    row=c.execute("SELECT * FROM automation_jobs WHERE user_id=? AND connection_id=? AND status='queued' AND created>? ORDER BY created LIMIT 1",
                        (user['id'],cid,time.time()-900)).fetchone() if ready else None
                    if row and not engines.get(row['engine'] or 'claude'): row=None   # 이 PC에서 못 쓰는 AI의 대화는 넘기지 않는다
                    if row:
                        c.execute("UPDATE automation_jobs SET status='running' WHERE id=?",(row['id'],))
                    elif ready:
                        # 대화가 없으면 에이전트에게 맡긴 일을 하나 가져간다.
                        agents.expire(c,user['id']); row=agents.next_job(c,user['id'],cid,engines)
                    return {'job':{k:row[k] for k in ('id','project','message','session','resume','system_prompt','engine','model')} if row else None},None,user
                job=jobs.owned(c,body.get('id'),user['id'],cid)
                if action=='event':
                    event=body.get('event')
                    if not isinstance(event,dict) or event.get('t') not in ('session','text','tool','action','done','error','warn'):
                        raise HTTPException(400,'지원하지 않는 진행 알림입니다.')
                    if event['t']=='tool' and chat_scope.label(event.get('name')): event={**event,'label':chat_scope.label(event.get('name'))}
                    events=json.loads(job['events']); events.append(event)
                    encoded=json.dumps(events,ensure_ascii=False)
                    if len(encoded)>2_000_000 or len(events)>10000: raise HTTPException(413,'대화가 너무 깁니다.')
                    status=event['t'] if event['t'] in ('done','error') else 'running'
                    c.execute('UPDATE automation_jobs SET events=?,status=? WHERE id=?',(encoded,status,job['id']))
                    if status in ('done','error'): agents.finish(c,job,events,status)
                    return {'ok':True},None,user
                return None,job,user
        reply,job,user=await asyncio.to_thread(step)
        if reply is not None: return reply
        base=(os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url)).rstrip('/')
        if action=='tools': return await asyncio.to_thread(jobs.tool,job,user,None,None,base)
        if action=='call': return await asyncio.to_thread(jobs.tool,job,user,body.get('name'),body.get('arguments',{}),base)
        raise HTTPException(404,'요청을 찾을 수 없습니다.')
