"""맡긴 일을 어느 AI가 처리할지 정한다(3.4.0).

- 팀원마다 고른 AI(Claude·Codex·Gemini·회사 AI)가 있다. 예전에는 그 AI가 준비된 PC가 켜질 때까지 일이 「대기」에 머물렀다.
  Claude가 없는 PC만 쓰는 직원은 기본 팀(모두 Claude로 만들어진다)에 맡긴 일이 끝없이 기다렸다.
- 이제 켜진 내 PC 어디에서도 그 AI를 못 쓰면, 일을 가져가는 PC가 자기에게 준비된 AI로 대신 처리한다.
  다른 PC에 그 AI가 켜져 있으면 그 PC를 기다린다. 대신 처리했으면 맡긴 일 화면에 「Claude 대신 Codex」로 보인다.
- 회사 AI로 고른 팀원의 일은 PC 없이 이 서버가 올라마로 처리한다(server/local_ai.py).
  한글 양식·kordoc 도구(work_form_write·work_export_hwpx·work_read_file 등)는 회사 서버에서 돌기 때문에 어느 AI든 같은 도구를 쓴다.
- 기다리는 일은 사람이 「○○로 처리」를 눌러 AI를 바꿀 수 있다(대화 도구 work_change_task_ai 도 같은 일을 한다).
"""
import json
import os
import time
import uuid

from fastapi import Depends, HTTPException, Request

from . import agents, local_ai
from .db import connection
from .security import authenticate

PC_ORDER = ('claude', 'codex', 'gemini')   # 대신 처리할 때 고르는 차례
LOCAL_PARALLEL = 2                          # 회사 AI가 동시에 처리하는 맡긴 일(올라마 동시 처리 수와 같다)
_runner = {'jobs': None}                    # mount 때 정한다(automation_jobs.Jobs: 도구 권한·실행 규칙)


def pick_for_pc(c, user_id, usable):
    """일을 가져가려는 PC(usable: 그 PC에 준비된 AI)에 줄 일과 쓸 AI. 없으면 (None, None). 같은 DB 거래 안에서 부른다.
    그 PC에서 쓸 수 있는 AI의 일이면 그대로, 켜진 내 PC 어디에서도 못 쓰는 AI의 일이면 이 PC의 AI로 대신."""
    anywhere = agents.worker_engines(c, user_id)
    fallback = next((k for k in PC_ORDER if k in usable), None)
    for t in c.execute("SELECT * FROM agent_tasks WHERE user_id=? AND status='waiting' ORDER BY id LIMIT 100", (user_id,)).fetchall():
        want = t['engine'] or 'claude'
        if want == local_ai.KEY:
            if local_ai.enabled(): continue        # 회사 AI의 일은 서버가 한다
            want = ''                               # 회사 AI가 꺼진 서버: PC가 대신
        if want in usable: return t, want
        if fallback and not anywhere.get(want): return t, fallback
    return None, None


def job_values(t, engine):
    """대신 처리하면 모델은 그 AI의 기본, 노력은 그 AI가 받는 값일 때만 그대로."""
    from . import chat_sessions as cs
    same = engine == (t['engine'] or 'claude')
    effort = t['effort'] or ''
    return (t['model'] or '') if same else '', effort if effort in cs.EFFORTS.get(engine, []) else ''


def base():
    return (os.environ.get('WEEKNOTE_PUBLIC_URL') or '').rstrip('/')


def local_tick(db_path):
    """회사 AI 팀원의 기다리는 일을 시작한다(동시에 LOCAL_PARALLEL 건까지). 일을 맡길 때·끝날 때·배경 루프에서 부른다."""
    jobs = _runner['jobs']
    if jobs is None or not local_ai.enabled(): return 0
    started = []
    with connection(db_path) as c:
        busy = c.execute("SELECT COUNT(*) FROM automation_jobs WHERE engine=? AND agent_task_id IS NOT NULL AND status IN ('queued','running') AND created>?",
                         (local_ai.KEY, time.time() - 900)).fetchone()[0]
        for t in c.execute("SELECT * FROM agent_tasks WHERE status='waiting' AND engine=? ORDER BY id LIMIT 20", (local_ai.KEY,)).fetchall():
            if busy >= LOCAL_PARALLEL: break
            user = c.execute('SELECT * FROM users WHERE id=? AND active=1', (t['user_id'],)).fetchone()
            if not user: continue
            jid = uuid.uuid4().hex
            c.execute('INSERT INTO automation_jobs(id,user_id,project,message,session,resume,status,connection_id,created,system_prompt,agent_task_id,engine,model,effort) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (jid, t['user_id'], t['project'], t['request'], str(uuid.uuid4()), 0, 'running', None, time.time(), t['prompt'], t['id'], local_ai.KEY,
                       t['model'] or '', t['effort'] or ''))
            c.execute("UPDATE agent_tasks SET status='running',job_id=?,updated=? WHERE id=? AND status='waiting'", (jid, time.time(), t['id']))
            started.append((jid, dict(user))); busy += 1
    for jid, user in started: local_ai.start(jobs, jid, user, base())
    return len(started)


def change_ai(db_path, user, task_id, engine, model=''):
    """기다리는 일 하나의 AI를 바꾼다(그 일만. 팀원 설정은 그대로)."""
    from . import chat_sessions as cs
    if engine == local_ai.KEY:
        if not local_ai.enabled(): raise HTTPException(422, '이 서버에는 회사 AI가 없어요.')
    elif engine not in agents.ENGINES: raise HTTPException(422, 'AI는 Claude·Codex·Gemini·회사 AI 중에서 고르세요.')
    local_ai.models()   # 회사 AI 모델 목록은 DB 거래 밖에서 미리 받아 둔다(거래 안에서 올라마를 기다리지 않게)
    with connection(db_path) as c:
        t = c.execute('SELECT * FROM agent_tasks WHERE id=? AND user_id=?', (task_id, user['id'])).fetchone()
        if not t: raise HTTPException(404, '맡긴 일을 찾을 수 없어요.')
        if t['status'] != 'waiting': raise HTTPException(409, '기다리는 일만 AI를 바꿀 수 있어요.')
        model = cs.model_value(engine, model or '', c, user['id'])
        effort = t['effort'] if (t['effort'] or '') in cs.EFFORTS.get(engine, []) else ''
        c.execute('UPDATE agent_tasks SET engine=?,model=?,effort=?,updated=? WHERE id=?', (engine, model, effort, time.time(), task_id))
        agents.audit(c, user, 'agent_task_ai_changed', json.dumps({'task': task_id, 'engine': engine}))
    if engine == local_ai.KEY: local_tick(db_path)
    with connection(db_path) as c:
        return agents.tasks(c, user, task_id=task_id)


def mount_agent_routing(app, db_path, jobs):
    _runner['jobs'] = jobs

    def user_dep(request: Request):
        with connection(db_path) as c: return authenticate(c, request)

    @app.post('/api/agents/tasks/{task_id}/ai')
    def agents_task_ai(task_id: int, body: dict, u=Depends(user_dep)):
        return change_ai(db_path, u, task_id, body.get('engine'), body.get('model') or '')
