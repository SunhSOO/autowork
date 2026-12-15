"""일봄을 본인 Claude·Codex 대화에서 쓰는 도구 모음 (연결 프로그램이 /api/mcp/work_* 로 호출).

웹 화면과 같은 입구(Automation.dispatch)를 거치므로 관리자 전용·프로젝트 경계·조회 전용 검사가 그대로 적용된다.
바꾸는 도구는 연결한 직원 이름으로 이력에 남고, 되돌리기 어려운 일은 confirmed=true 가 있어야 실행한다.
비밀번호·API 키를 다루는 연결 설정은 도구로 만들지 않는다 (웹 화면에서 한다).
파일을 넣는 도구(local_files)는 연결 프로그램이 직원 PC에서 파일을 읽어 내용으로 바꿔 보낸다.
"""
import base64
import copy
import json
import re
from datetime import date
from urllib.parse import urlencode

from fastapi import HTTPException

from .instructions import connect_guide

PROJECT={'type':'string','description':'work_list_projects가 알려 준 프로젝트 이름. 일부만 적어도 하나로 좁혀지면 됩니다.'}
CONFIRMED={'type':'boolean','description':'사용자가 이 내용을 실행하라고 분명히 답한 뒤에만 true로 넣습니다.'}
NOT_YET='아직 실행하지 않았습니다. 아래 내용을 사용자에게 보여 주고, 실행하라는 답을 받은 뒤 같은 값에 confirmed=true를 넣어 다시 호출하세요.'
# 연결 대화 규칙. 화면 대화와 같은 한 벌(server/instructions.py)에 연결 대화에만 있는 도구 규칙을 더한 것.
GUIDE=connect_guide()

TOOLS={}


# local_files: 직원 PC의 파일 경로를 받는 인자 이름. 연결 프로그램이 그 경로의 파일을 읽어 {name,data}로 바꿔 보낸다.
# ui: 대화창에 그릴 화면(MCP Apps 의 ui:// 자원). app_only: 그 화면만 부르는 도구라 Claude 에게는 알리지 않는다.
# local_save: 받기 링크를 받는 인자 이름. 연결 프로그램이 그 링크의 파일을 직원 PC의 다운로드 폴더에 저장한다.
# lead: 관리자와 대표(server/roles.py)만 — 회사 전체를 보는 도구.
def tool(name,description,properties=None,required=(),write=False,admin=False,local_files=None,ui=None,app_only=False,local_save=None,lead=False):
    def register(handler):
        meta={'ui':{'resourceUri':ui,**({'visibility':['app']} if app_only else {})}} if ui else None
        TOOLS[name]={'name':name,'description':('관리자 전용. ' if admin else '')+description,
            'inputSchema':{'type':'object','properties':properties or {},'required':list(required),'additionalProperties':False},
            'annotations':{'readOnlyHint':not write,'destructiveHint':False,'openWorldHint':False},
            'handler':handler,'write':write,'admin':admin,'lead':lead,'localFiles':local_files,'localSave':local_save,'_meta':meta}
        return handler
    return register


# 연결 프로그램이 보내는 파일 한 건: 읽었으면 data(base64), 읽지 못했으면 error(이유).
SENT_FILE={'type':'object','properties':{'name':{'type':'string','minLength':1,'maxLength':255},'data':{'type':'string'},'error':{'type':'string','maxLength':300}},
           'required':['name'],'additionalProperties':False}


class Context:
    def __init__(self,runtime,user,base,services=None):
        self.runtime,self.user,self.base,self.services=runtime,user,str(base).rstrip('/'),services or {}

    # 일봄 설정을 다시 읽고 한 번에 한 요청만 파일을 다루게 한다 (Automation.dispatch 와 같은 규칙).
    def locked(self,work):
        w=self.runtime.activate()
        with w.LOCK:
            w.CFG.clear(); w.CFG.update(w.core.load_config(self.runtime.root/'config/config.yaml'))
            return work(w)

    def get(self,path,**query):
        return self.runtime.dispatch('GET',path,query,{},self.user)

    def post(self,path,**body):
        return self.runtime.dispatch('POST',path,{},{k:v for k,v in body.items() if v is not None},self.user)

    def project(self,args):
        wanted=str(args.get('project') or '').strip()
        names=[p['name'] for p in self.get('api/projects')['projects']]
        hits=[wanted] if wanted in names else [n for n in names if wanted and wanted.lower() in n.lower()]
        if len(hits)!=1:
            raise HTTPException(404,('프로젝트 이름이 여러 개와 맞습니다: ' if hits else '프로젝트를 찾을 수 없습니다. 있는 프로젝트: ')+(', '.join(hits or names) or '없음'))
        return hits[0]

    def state(self,name):
        state=self.get('api/state',p=name)
        if state.get('error') or state.get('empty'):
            raise HTTPException(404,state.get('error') or '프로젝트 기록이 아직 없습니다.')
        return state

    # 대화에 내보내는 주소는 로그인 없이 열리는 본인 전용 서명 링크다 (server/chat_links.py). 서명 키가 없으면(시험) 로그인 주소를 준다.
    def link(self,kind,target):
        key=self.services.get('key')
        if not key: return f"{self.base}/automation/download?{urlencode({'p':target.get('p',''),'rel':target.get('rel','')})}"
        from .chat_links import sign
        return f"{self.base}/{'up' if kind=='upload' else 'dl'}/{sign(key,self.user['id'],kind,target)}"

    def download(self,name,rel):
        return self.link('file',{'p':name,'rel':rel})

    def assistant(self,name,work):
        # 화면 대화창과 같은 기록 함수를 쓴다 (메모·초안의 형식을 한 곳에서 정한다).
        def run(w):
            from gailab_automation.assistant import mcp_server
            mcp_server.CFG,mcp_server.LOCKED=w.CFG,name
            return work(w,mcp_server)
        return self.locked(run)


def pick(row,*keys):
    return {k:row.get(k) for k in keys}


def one_of(document,file):
    if bool(document)==bool(file):
        raise HTTPException(422,'document(문서 이름)와 file(프로젝트 폴더의 파일 경로) 중 하나만 지정하세요.')


def check_date(value):
    try: date.fromisoformat(value or '2000-01-01')
    except ValueError: raise HTTPException(422,'date는 YYYY-MM-DD 형식으로 넣어 주세요.') from None


# 파일 이름으로 쓸 수 없는 글자를 뺀다 (폴더 구분 글자 포함).
def file_name(text,fallback):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]',' ',text).strip(' .') or fallback


# ---------------- 조회 ----------------
@tool('work_list_projects','일봄 프로젝트 목록과 대화 규칙(guide)을 조회합니다. 프로젝트 현황·WBS 작업·결정·회의록·문서 요청은 이 도구로 시작하고 guide를 따르세요.')
def list_projects(ctx,a):
    data=ctx.get('api/projects')
    return {'projects':[pick(p,'name','title','status_label','updated') for p in data['projects']],'readonly':data['readonly'],
            'web':ctx.base+'/automation/','guide':GUIDE}


@tool('work_get_status','프로젝트 현황 요약: 작업 완료 수, 기한 초과, 2주 안 마감, 검토 대기 변경, WBS·문서 미반영.',{'project':PROJECT},['project'])
def get_status(ctx,a):
    name=ctx.project(a); s=ctx.state(name); rows={t['id']:t for t in s['tasks']}
    brief=lambda tid:{'id':tid,**pick(rows.get(tid,{}),'name','owner','due','progress')}
    return {'project':name,'title':s['title'],'today':s['today'],'tasks':pick(s['kpi'],'done','total'),
            'overdue':[brief(t) for t in s['alerts']['overdue']],'due_soon':[brief(t) for t in s['alerts']['soon']],
            'pending_reviews':[pick(p,'id','title','old','new') for p in s['pending']],
            'wbs_mismatch':s['alerts']['mismatch'],'stale_documents':s['alerts']['stale']}


@tool('work_list_tasks','WBS 작업 목록(번호·이름·담당·기간·상태·진행률·지연 여부·상위 작업). owner로 한 사람의 작업만 볼 수 있습니다.',
      {'project':PROJECT,'owner':{'type':'string','description':'담당자 이름(일부)'},'include_done':{'type':'boolean','description':'완료한 작업도 포함 (기본 false)'}},['project'])
def list_tasks(ctx,a):
    name=ctx.project(a); s=ctx.state(name); tree={r['id']:r for r in s['wbs']['rows'] if r['id']}; out=[]
    from gailab_automation.assistant.actions import STATUS
    for t in s['tasks']:
        if (a.get('owner') and a['owner'] not in (t['owner'] or '')) or (t['status']=='done' and not a.get('include_done')): continue
        node=tree.get(t['id'],{})
        out.append({**pick(t,'id','name','owner','start','due','progress','late'),'status':t['status_raw'] or STATUS.get(t['status'],t['status']),
                    'parent':node.get('parent'),'has_children':bool(node.get('has_kids')),'decision':t['decision_ref'],'from_github':t['github']})
    return {'project':name,'today':s['today'],'tasks':out,'all_tasks':len(s['tasks'])}


@tool('work_list_decisions','현재 확정된 결정(납기·범위 등 지금 기준)과 이전 값·변경 이유·이력·근거 원문. topic으로 좁힐 수 있습니다.',
      {'project':PROJECT,'topic':{'type':'string','description':'결정 주제나 제목의 일부'}},['project'])
def list_decisions(ctx,a):
    name=ctx.project(a); topic=a.get('topic')
    return {'project':name,'decisions':[d for d in ctx.state(name)['decisions'] if not topic or topic in d['topic'] or topic in (d['title'] or '')]}


@tool('work_list_pending','아직 확정되지 않은 변경 후보(검토 대기)를 조회합니다. 확정된 기준처럼 답하지 마세요.',{'project':PROJECT},['project'])
def list_pending(ctx,a):
    name=ctx.project(a)
    return {'project':name,'pending':ctx.state(name)['pending']}


@tool('work_list_records','들어온 메일·회의록·통화·카톡·과업지시서 목록(최근 순)과 각 원문에서 나온 변경 후보. 원문은 work_get_note로 엽니다.',
      {'project':PROJECT,'kind':{'type':'string','enum':['mail','meeting','call','kakao','sow']},'limit':{'type':'integer','minimum':1,'maximum':200,'description':'기본 30'}},['project'])
def list_records(ctx,a):
    name=ctx.project(a); rows=[r for r in ctx.state(name)['records'] if not a.get('kind') or r['kind']==a['kind']]
    return {'project':name,'total':len(rows),'records':rows[:a.get('limit') or 30]}


@tool('work_get_note','노트 원문을 엽니다: 결정의 변경 이력, 메일·회의록 원문, 문서 초안 본문, 작업 이력, 변경 후보. 다른 도구가 알려 준 노트 이름을 name에 넣습니다.',
      {'project':PROJECT,'name':{'type':'string','description':'노트 이름. [[이름]] 형식도 됩니다. 작업은 작업 번호.'},
       'kind':{'type':'string','enum':['auto','decisions','sources','documents','tasks','inbox'],'description':'종류를 모르면 auto (기본)'}},['project','name'])
def get_note(ctx,a):
    name=ctx.project(a)
    return ctx.get('api/note',p=name,kind=a.get('kind') or 'auto',name=a['name'].strip().removeprefix('[[').removesuffix(']]'))


@tool('work_list_documents','문서 초안·제출본, 프로젝트 폴더의 문서 파일, 고를 수 있는 한글 양식(presets)을 조회합니다. 받을 수 있는 파일에는 download 주소가 있습니다.',{'project':PROJECT},['project'])
def list_documents(ctx,a):
    name=ctx.project(a); s=ctx.state(name)
    hwpx=lambda stem,made:ctx.download(name,f'02_작업본/{stem}.hwpx') if made else None
    return {'project':name,'presets':s['presets'],
            'documents':[{**pick(d,'name','kind','status','created','by','origin','submitted'),'needs_rewrite':d['stale'],'hwpx':hwpx(d['name'],d['hwpx'])} for d in s['docs']],
            'files':[{'file':f['rel'],'type':f['ext'],'date':f['date'],'convertible':f['convertible'],'download':ctx.download(name,f['rel']),
                      'hwpx':hwpx(f['stem'],f['hwpx']),'submitted':f['submitted']} for f in s['files']]}


@tool('work_list_folder','프로젝트 자료 폴더(00_발주처양식·01_수신원본·02_작업본·03_제출본, 규칙 밖)에 어떤 파일이 있는지 폴더별로 봅니다. 각 파일에 받기 주소가 있습니다. 「○○ 프로젝트 폴더에 뭐 있어?」에 씁니다.',
      {'project':PROJECT,'folder':{'type':'string','enum':['00_발주처양식','01_수신원본','02_작업본','03_제출본'],'description':'한 폴더만 볼 때'},
       'limit':{'type':'integer','minimum':1,'maximum':200,'description':'폴더마다 최근 파일 몇 개 (기본 40)'}},['project'])
def list_folder(ctx,a):
    name=ctx.project(a); r=ctx.get('api/folder',p=name); n=a.get('limit') or 40
    row=lambda f:{'file':f['rel'],'type':f['ext'],'date':f['date'],'size':f['size'],'download':ctx.download(name,f['rel'])}
    out={'project':name,'total':r['total'],'screen':'일봄 화면 왼쪽 메뉴 「자료·문서 › 파일 보관함」에서 미리보기·내려받기를 할 수 있어요.',
         'folders':[{'folder':d['name'],'desc':d['desc'],'count':d['count'],'files':[row(f) for f in d['files'][:n]]} for d in r['folders'] if not a.get('folder') or d['name']==a['folder']]}
    if r['other'] and not a.get('folder'): out['outside_rules']=[row(f) for f in r['other'][:n]]
    return out


@tool('work_get_manual','일봄 웹 화면의 사용 방법 메뉴얼을 찾습니다. 대화로 할 수 없는 일(연결 설정·파일 올리기 등)을 화면에서 하는 방법을 안내할 때 씁니다.',
      {'question':{'type':'string','description':'사용자의 질문 그대로'}})
def get_manual(ctx,a):
    ctx.runtime.activate()
    from gailab_automation.assistant import manual
    return manual.lookup(ctx.runtime.root,a.get('question'))


@tool('work_github_candidates','GitHub 이슈·병합된 PR·main 커밋 중 아직 WBS에 없는 등록 후보를 조회합니다. 저장소 연결은 관리자가 웹의 연결 설정에서 합니다.',
      {'project':PROJECT,'sources':{'type':'array','items':{'type':'string','enum':['issue','pr','commit']}},
       'days':{'type':'integer','enum':[0,30,90,180,365],'description':'최근 며칠 (0=전체, 기본 90)'},'limit':{'type':'integer','minimum':1,'maximum':300,'description':'기본 60'}},['project'])
def github_candidates(ctx,a):
    name=ctx.project(a); r=ctx.post('api/github/candidates',p=name,sources=a.get('sources'),days=a.get('days'))
    return {'project':name,'repo':r['repo'],'total':len(r['candidates']),'unmatched_logins':r['unmatched'],
            'candidates':[pick(c,'kind','number','sha','title','name','id','owner','start','due','status','url') for c in r['candidates'][:a.get('limit') or 60]]}


@tool('work_ai_eval_status','등록된 AI 모델과 최근 성능 평가 결과(지표, 목표 달성 여부)를 조회합니다.',{'project':PROJECT},['project'])
def ai_eval_status(ctx,a):
    name=ctx.project(a)
    return {'project':name,'models':[{**pick(m,'name','wbs','targets','log_files','latest'),'kind':m['kind_label'] or m['kind'],'evaluations':len(m['history'])}
                                    for m in ctx.state(name)['ai']['models']]}


@tool('work_team_contribution','팀원별 담당 작업 수와 GitHub 활동, 종합 기여도(%)를 조회합니다. 숫자는 일의 크기를 반영하지 못하는 참고 자료입니다.',
      {'project':PROJECT,'days':{'type':'integer','enum':[0,30,90],'description':'집계 기간 (0=전체, 기본 30)'}},['project'],admin=True)
def team_contribution(ctx,a):
    name=ctx.project(a)
    return ctx.post('api/contrib',p=name,days=a.get('days'))


# ---------------- 기록·변경 ----------------
@tool('work_task_action','WBS 작업을 등록·수정·삭제합니다. 분명한 수정 요청은 바로 실행하고, 삭제나 경고가 있는 요청은 status=needs_confirmation으로 미리보기만 돌려줍니다. '
      'status=missing이면 missing의 값만 사용자에게 되묻습니다. action별 params(*는 필수):\n{actions}',
      {'project':PROJECT,'action':{'type':'string'},'params':{'type':'object','description':'action에 맞는 값. 사용자가 말한 값만 넣습니다.'},'confirmed':CONFIRMED},['project','action'],write=True)
def task_action(ctx,a):
    name=ctx.project(a)
    def prepare(w):
        from gailab_automation.assistant import actions
        return actions.prepare(w.CFG,w.core.project(w.CFG,name),a['action'],a.get('params') or {})
    ready=ctx.locked(prepare)
    if ready['status']!='ready': return ready
    # always_confirm: 실행 카드가 없는 일봄 처음 화면 대화는 모든 변경을 미리 보여 주고 확인받는다.
    if (ready['destructive'] or ready['warnings'] or ctx.services.get('always_confirm')) and a.get('confirmed') is not True:
        return {**ready,'status':'needs_confirmation','message':NOT_YET}
    done=ctx.post('api/chat/execute',p=name,action=a['action'],params=ready['params'])
    return {'status':'done','message':done['message'],'preview':ready['preview']}


@tool('work_add_task_note','작업의 이력에 진행 메모(한 일, 산출물 위치, 남은 문제)를 남깁니다. 상태·기한은 바꾸지 않습니다.',
      {'project':PROJECT,'task_id':{'type':'string','description':'작업 번호 (예: WBS-2.3)'},'note':{'type':'string','minLength':1,'maxLength':4000}},['project','task_id','note'],write=True)
def add_task_note(ctx,a):
    name=ctx.project(a)
    def run(w,assistant):
        from gailab_automation.assistant import actions
        return assistant.add_task_note(task_id=actions.find_id(w.core.project(w.CFG,name),a['task_id']) or a['task_id'],note=a['note'],by=ctx.user['name'])
    message=ctx.assistant(name,run)
    if not message.startswith('기록 완료'): raise HTTPException(400,message)
    return {'message':message}


@tool('work_add_record','대화에 적은 회의록·통화·카톡 기록·과업지시서·메일 원문(.eml의 내용)을 프로젝트 자료로 등록합니다. 변경 후보가 있으면 검토 대기로 쌓입니다. '
      'PC에 있는 파일은 work_add_files로 넣습니다.',
      {'project':PROJECT,'kind':{'type':'string','enum':['meeting','call','kakao','sow','mail'],'description':'meeting=회의록, call=통화, kakao=카카오톡, sow=과업지시서, mail=메일(.eml 원문)'},
       'title':{'type':'string','minLength':1,'maxLength':80},'text':{'type':'string','minLength':1,'description':'기록 내용 전체'},
       'date':{'type':'string','format':'date','description':'기록 날짜 YYYY-MM-DD (비우면 오늘)'}},['project','kind','title','text'],write=True)
def add_record(ctx,a):
    name=ctx.project(a); check_date(a.get('date'))
    return ctx.post('api/upload',p=name,kind=a['kind'],title=a['title'],date=a.get('date'),filename=file_name(a['title'],'기록')+('.eml' if a['kind']=='mail' else '.txt'),
                    data=base64.b64encode(a['text'].encode('utf-8')).decode())


# 자료로 넣을 수 있는 파일 형식. 웹의 자료 넣기가 읽는 형식에 한글 파일을 더했다 (한글은 아래에서 먼저 글로 푼다).
RECORD_FILES={'.eml','.txt','.md','.csv','.docx','.pdf','.xlsx','.xls','.hwp','.hwpx'}


@tool('work_add_files','이 PC에 있는 파일 여러 개를 프로젝트 자료로 한 번에 등록합니다 (메일 .eml, 회의록·통화·카톡 기록, 과업지시서). files에 파일의 전체 경로를 넣으면 연결 프로그램이 읽어 회사 서버로 보냅니다. '
      '받는 형식: .eml .txt .md .csv .docx .pdf .xlsx .xls .hwp .hwpx (파일당 20MB, 한 번에 20개·합계 40MB). 종류는 파일마다 자동 판단하고 파일별 결과를 돌려줍니다. 변경 후보는 검토 대기로 쌓입니다. '
      '대화에 첨부만 한 파일은 경로가 없습니다. 내용을 읽을 수 있으면 work_add_record로 등록하고, 아니면 사용자에게 파일 경로를 물어보세요.',
      {'project':PROJECT,'files':{'type':'array','minItems':1,'maxItems':20,'items':{'type':'string'},'description':'파일의 전체 경로 목록. 예: C:\\Users\\이름\\Downloads\\회의록.docx'},
       'kind':{'type':'string','enum':['auto','mail','meeting','call','kakao','sow'],'description':'모든 파일을 같은 종류로 넣을 때만 지정. 기본 auto(파일마다 자동 판단)'},
       'date':{'type':'string','format':'date','description':'기록 날짜 YYYY-MM-DD (비우면 오늘. 메일은 받은 날짜를 씁니다)'}},['project','files'],write=True,local_files='files')
def add_files(ctx,a):
    name=ctx.project(a); check_date(a.get('date')); results=[]
    for item in a['files']:
        shown=item['name'].replace('\\','/').rsplit('/',1)[-1]; safe=file_name(shown,'자료'); kind=a.get('kind') or 'auto'
        stem,dot,ext=safe.rpartition('.')
        try:
            if 'data' not in item: raise SystemExit(item.get('error') or '파일 내용을 받지 못했습니다.')   # 직원 PC에서 읽지 못한 파일
            if not dot or '.'+ext.lower() not in RECORD_FILES:
                raise SystemExit('이 형식은 자료로 넣을 수 없습니다. (가능: 메일 .eml, 텍스트, CSV, Word, PDF, 엑셀, 한글)')
            data=item['data']
            if ext.lower() in ('hwp','hwpx'):
                # 자료 넣기는 한글 파일을 글자로 풀지 못한다. 먼저 Kordoc으로 읽고, 과업지시서인지는 Word·PDF와 같은 규칙으로 본다.
                text,sow=ctx.locked(lambda w:hangul_text(w,ext.lower(),base64.b64decode(item['data'],validate=True)))
                safe,data,kind=stem+'.md',base64.b64encode(text.encode('utf-8')).decode(),'sow' if kind=='auto' and sow else kind
            made=ctx.post('api/upload',p=name,filename=safe,kind=kind,date=a.get('date'),data=data)
            results.append({'file':shown,'ok':True,**{k:made[k] for k in ('message','source','candidates','project') if k in made}})
        except (SystemExit,HTTPException,ValueError) as e:   # 한 파일이 실패해도 나머지는 계속 넣는다
            results.append({'file':shown,'ok':False,'error':str(getattr(e,'detail',e))})
    added=sum(r['ok'] for r in results)
    return {'project':name,'added':added,'failed':len(results)-added,'results':results}


@tool('work_record_file','프로젝트 폴더에 이미 있는 파일(대화창에 첨부한 파일 등)을 자료(메일과 기록)로 등록합니다. 변경 후보가 있으면 검토 대기로 쌓입니다. '
      '사용자가 자료·기록으로 넣으라고 했을 때만 부릅니다.',
      {'project':PROJECT,'file':{'type':'string','description':'프로젝트 폴더 안 경로. 예: 01_수신원본/2026-12-02_회의록.docx'},
       'kind':{'type':'string','enum':['auto','mail','meeting','call','kakao','sow'],'description':'기본 auto'},
       'date':{'type':'string','format':'date','description':'기록 날짜 YYYY-MM-DD (비우면 오늘)'}},['project','file'],write=True)
def record_file(ctx,a):
    name=ctx.project(a)
    def read(w):
        path=ctx.runtime.file(w,ctx.runtime.project(w,name),a['file'].replace(chr(92),'/'))
        if not path.is_file(): raise HTTPException(404,'파일이 없습니다. 첨부 줄의 경로를 확인하세요.')
        if path.stat().st_size>20*1024*1024: raise HTTPException(413,'20MB가 넘는 파일은 자료로 읽어 넣을 수 없어요. 일봄 대화창이나 자료 넣기에 끌어다 놓으면 원본으로 보관돼요(한 개 3GB까지).')
        return path.name,base64.b64encode(path.read_bytes()).decode()
    shown,data=ctx.locked(read)
    return add_files(ctx,{'project':name,'files':[{'name':shown,'data':data}],'kind':a.get('kind'),'date':a.get('date')})


def hangul_text(w,ext,data):
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/('input.'+ext); path.write_bytes(data)
        text=w.kordoc.file_to_md(w.CFG,path)
    return text,bool(w.SOW_HINT.search(text))


@tool('work_save_document','작성한 문서(Markdown)를 프로젝트 문서 목록에 초안으로 등록합니다. 사용자에게 내용을 먼저 보여 주고 등록하라는 답을 받은 뒤 호출하세요.',
      {'project':PROJECT,'title':{'type':'string','minLength':1,'maxLength':80},'content':{'type':'string','minLength':1},
       'kind':{'type':'string','description':'문서 종류. 예: 주간보고, 월간보고, 회의록, 산출문서, 작업결과(기본)'}},['project','title','content'],write=True)
def save_document(ctx,a):
    name=ctx.project(a)
    message=ctx.assistant(name,lambda w,assistant:assistant.save_document_draft(title=a['title'],content=a['content'],by=ctx.user['name'],kind=a.get('kind') or '작업결과'))
    if not message.startswith('등록 완료'): raise HTTPException(400,message)
    return {'message':message,'document':re.search(r'\[\[([^\]]+)\]\]',message)[1]}


@tool('work_draft_report','확정된 결정과 WBS만으로 보고서 초안을 자동 작성해 문서 목록에 등록하고 본문을 돌려줍니다. 같은 종류의 이전 초안은 대체됨으로 바뀝니다.',
      {'project':PROJECT,'kind':{'type':'string','description':'주간보고(기본), 월간보고, 회의록'}},['project'],write=True)
def draft_report(ctx,a):
    name=ctx.project(a); made=ctx.post('api/draft',p=name,kind=a.get('kind'))
    return {'message':made['message'],'document':made['doc'],'content':ctx.get('api/note',p=name,kind='documents',name=made['doc'])['body']}


@tool('work_export_hwpx','문서 초안 또는 프로젝트 폴더의 파일(Word·PDF·엑셀·CSV·md)을 한글(HWPX) 파일로 변환합니다. 이전 변환본은 버전으로 보관합니다. '
      'document와 file 중 하나만 지정하고, preset은 work_list_documents의 presets에서 고릅니다.',
      {'project':PROJECT,'document':{'type':'string','description':'문서 이름'},'file':{'type':'string','description':'work_list_documents의 file 경로'},
       'preset':{'type':'string','description':'한글 양식 이름 (비우면 기본 양식)'}},['project'],write=True)
def export_hwpx(ctx,a):
    name=ctx.project(a); document,file=a.get('document'),a.get('file'); one_of(document,file)
    made=ctx.post('api/export',p=name,doc=document,preset=a.get('preset')) if document else ctx.post('api/file-export',p=name,rel=file,preset=a.get('preset'))
    stem=document or file.replace('\\','/').rsplit('/',1)[-1].rsplit('.',1)[0]
    return {'message':made['message'],'download':ctx.download(name,f'02_작업본/{stem}.hwpx'),**({'drive':made['url']} if made.get('url') else {})}


@tool('work_submit_document','제출본 확정: 지금 한글 작업본을 03_제출본에 복사하고 제출한 사람과 날짜를 기록합니다. 사용자가 확정을 분명히 지시한 뒤 confirmed=true로 호출합니다.',
      {'project':PROJECT,'document':{'type':'string','description':'문서 이름'},'file':{'type':'string','description':'work_list_documents의 file 경로'},'confirmed':CONFIRMED},['project'],write=True)
def submit_document(ctx,a):
    name=ctx.project(a); document,file=a.get('document'),a.get('file'); one_of(document,file)
    if document and not any(d['name']==document for d in ctx.state(name)['docs']):
        raise HTTPException(404,'문서를 찾을 수 없습니다. work_list_documents로 이름을 확인하세요.')
    if a.get('confirmed') is not True:
        return {'status':'needs_confirmation','message':NOT_YET,'preview':f"'{document or file}'의 지금 한글 작업본을 제출본으로 확정합니다."}
    return {'status':'done','message':ctx.post('api/submit',p=name,doc=document,rel=file)['message']}


@tool('work_make_wbs_excel','WBS 작업으로 발주처 제출용 WBS 엑셀을 만듭니다. version과 change를 비우면 다음 버전과 최근 확정 변경으로 채웁니다.',
      {'project':PROJECT,'version':{'type':'string','description':'예: 0.0.2'},'change':{'type':'string','description':'개정 내용'},
       'writer':{'type':'string','description':'작성자 (비우면 연결한 직원 이름)'},'approver':{'type':'string','description':'승인자'}},['project'],write=True)
def make_wbs_excel(ctx,a):
    name=ctx.project(a); hint=ctx.post('api/wbs/prepare',p=name)
    if not hint.get('ready'): raise HTTPException(400,'서버에 엑셀 도구가 없어 WBS 엑셀을 만들 수 없습니다. 관리자에게 알려 주세요.')
    version=a.get('version') or hint['version']
    made=ctx.post('api/wbs/xlsx',p=name,version=version,change=a.get('change') or hint['change'],writer=a.get('writer') or ctx.user['name'],approver=a.get('approver'))
    return {'message':made['message'],'version':version,'file':made['file'],'download':ctx.download(name,'02_작업본/'+made['file'])}


@tool('work_review_change','검토 대기 변경 후보를 확정하거나 반려합니다. 확정하면 결정이 바뀌고 연결된 작업 기한도 바뀝니다. 사용자가 분명히 지시한 뒤 confirmed=true로 호출합니다.',
      {'project':PROJECT,'id':{'type':'string','description':'work_list_pending의 후보 id'},'decision':{'type':'string','enum':['confirm','reject']},
       'value':{'type':'string','description':'확정: 제안과 다른 값으로 확정할 때만'},'reason':{'type':'string','description':'확정: 변경 이유를 고칠 때만'},
       'tasks':{'type':'array','items':{'type':'string'},'description':'확정: 기한을 함께 바꿀 작업 번호'},'why':{'type':'string','description':'반려 사유'},'confirmed':CONFIRMED},
      ['project','id','decision'],write=True,admin=True)
def review_change(ctx,a):
    name=ctx.project(a); candidate=next((p for p in ctx.state(name)['pending'] if p['id']==a['id']),None)
    if not candidate: raise HTTPException(404,'검토 대기 중인 후보가 아닙니다. work_list_pending으로 id를 확인하세요.')
    if a.get('confirmed') is not True:
        return {'status':'needs_confirmation','message':NOT_YET,'decision':a['decision'],'candidate':candidate}
    if a['decision']=='confirm':
        return {'status':'done',**ctx.post('api/confirm',p=name,id=a['id'],value=a.get('value'),reason=a.get('reason'),tasks=a.get('tasks'))}
    return {'status':'done',**ctx.post('api/reject',p=name,id=a['id'],why=a.get('why') or '')}


@tool('work_github_register','work_github_candidates에서 사용자가 고른 후보를 WBS 작업으로 등록합니다. 이미 등록된 것은 건너뜁니다.',
      {'project':PROJECT,'picks':{'type':'array','minItems':1,'maxItems':50,'items':{'type':'object','properties':{
          'kind':{'type':'string','enum':['issue','pr','commit']},'number':{'type':'integer','description':'이슈·PR 번호'},'sha':{'type':'string','description':'커밋 sha'},
          'name':{'type':'string','description':'작업 이름'},'id':{'type':'string','description':'작업 번호 (비우면 자동)'},'owner':{'type':'string'},
          'start':{'type':'string'},'due':{'type':'string'},'parent':{'type':'string'},'status':{'type':'string','enum':['todo','in_progress','done']}},
          'required':['kind','name']}}},['project','picks'],write=True)
def github_register(ctx,a):
    return ctx.post('api/github/register',p=ctx.project(a),picks=a['picks'])


@tool('work_github_ignore','WBS로 만들지 않을 GitHub 후보를 후보 목록에서 뺍니다. 다시 후보로 나오지 않습니다.',
      {'project':PROJECT,'numbers':{'type':'array','items':{'type':'integer'},'description':'이슈·PR 번호'},'shas':{'type':'array','items':{'type':'string'},'description':'커밋 sha'}},['project'],write=True)
def github_ignore(ctx,a):
    return ctx.post('api/github/ignore',p=ctx.project(a),numbers=a.get('numbers') or [],shas=a.get('shas') or [])


@tool('work_run_ai_eval','등록된 AI 모델의 로그로 성능 평가를 실행하고 결과 노트를 저장합니다. 모델 등록과 로그 올리기는 웹의 AI 평가 화면에서 합니다.',
      {'project':PROJECT,'model':{'type':'string','description':'work_ai_eval_status의 모델 이름'},'days':{'type':'integer','minimum':1,'description':'최근 며칠의 로그만 (비우면 전체)'}},['project','model'],write=True)
def run_ai_eval(ctx,a):
    return ctx.post('api/ai/run',p=ctx.project(a),model=a['model'],days=a.get('days'))


ROLE={'type':'string','enum':['수주','발주',''],'description':'이 프로젝트에서 우리 회사의 역할. 수주=우리가 일을 받아 수행, 발주=우리가 업체에 맡김, 빈 값=정하지 않음'}


@tool('work_create_project','새 일봄 프로젝트를 만듭니다. 우리 역할(수주·발주)을 알면 role에 넣습니다(표준양식을 이 역할에 맞춰 보여 줌).',
      {'name':{'type':'string','minLength':1,'maxLength':60},'role':ROLE},['name'],write=True)
def create_project(ctx,a):
    return ctx.post('api/project/create',name=a['name'],role=a.get('role') or '')


@tool('work_set_project_role','프로젝트에서 우리 회사의 역할(수주처·발주처)을 정합니다. 표준양식 목록이 이 역할에 맞춰집니다.',
      {'project':PROJECT,'role':ROLE},['project','role'],write=True)
def set_project_role(ctx,a):
    return ctx.post('api/project/role',name=ctx.project(a),role=a.get('role') or '',by=ctx.user['name'])


@tool('work_set_project_status','프로젝트 상태를 진행 중(active)·중단(paused)·완료(done)로 바꿉니다. 삭제는 웹 화면에서만 할 수 있습니다.',
      {'project':PROJECT,'status':{'type':'string','enum':['active','paused','done']}},['project','status'],write=True)
def set_project_status(ctx,a):
    return ctx.post('api/project/status',name=ctx.project(a),status=a['status'])


# ---------------- 연결 프로그램이 부르는 입구 ----------------
# 연결한 사람이 쓸 수 있는 도구 목록. 연결 프로그램은 이 목록을 주간보고 도구 뒤에 붙여 Claude·Codex 에 알려 준다.
# 2.30.0 사용자 요청으로 AI 평가를 일봄에서 뺐다. 기능 코드는 남겨 두고 목록에서만 숨긴다(되살리려면 여기서 지움).
HIDDEN={'work_ai_eval_status','work_run_ai_eval'}


def listing(runtime,user):
    runtime.activate()
    from gailab_automation.assistant import actions
    out=[]
    for spec in TOOLS.values():
        if spec['admin'] and user['role']!='admin': continue
        if spec['lead'] and user['role'] not in ('admin','ceo'): continue
        if spec['name'] in HIDDEN: continue   # 일봄에서 뺀 기능: 도구 목록(대화창·Claude·Codex 연결)에 내보내지 않는다
        item=copy.deepcopy(pick(spec,'name','description','inputSchema','annotations'))
        if spec['_meta']: item['_meta']=copy.deepcopy(spec['_meta'])
        if spec['localFiles']: item['localFiles']=spec['localFiles']   # 연결 프로그램만 보고 Claude·Codex에는 알리지 않는 표시
        if spec['localSave']: item['localSave']=spec['localSave']
        if spec['name']=='work_task_action':
            item['description']=item['description'].replace('{actions}',actions.describe())
            item['inputSchema']['properties']['action']['enum']=list(actions.ACTIONS)
        out.append(item)
    return out


# 실제로 바꾼 호출만 작업 기록(audit)에 남긴다. 되묻기와 미리보기는 아무것도 바꾸지 않는다.
def changed(name,result):
    quiet=isinstance(result,dict) and (result.get('status') in ('missing','invalid','needs_confirmation') or result.get('added')==0)
    return TOOLS[name]['write'] and not quiet


def call(runtime,name,args,user,base,services=None):
    spec=TOOLS.get(name)
    if not spec: raise HTTPException(404,'지원하지 않는 연결 기능입니다.')
    if spec['admin'] and user['role']!='admin': raise HTTPException(403,'관리자만 사용할 수 있습니다.')
    if spec['lead'] and user['role'] not in ('admin','ceo'): raise HTTPException(403,'대표와 관리자만 사용할 수 있습니다.')
    schema=spec['inputSchema']
    if spec['localFiles']:
        # 경로 글자가 그대로 왔다면 파일을 읽어 보내지 못하는 예전 연결 프로그램이다.
        sent=args.get(spec['localFiles'])
        if isinstance(sent,list) and any(isinstance(x,str) for x in sent):
            raise HTTPException(400,'연결 프로그램이 이 PC의 파일을 읽어 보내지 못했습니다. 웹의 내 정보에서 최신 연결 프로그램을 다시 받아 설치하세요.')
        schema=copy.deepcopy(schema); schema['properties'][spec['localFiles']]['items']=SENT_FILE
    from jsonschema import ValidationError,validate
    try: validate(args,schema)
    except ValidationError as e: raise HTTPException(422,'도구에 넣은 값을 확인하세요: '+e.message) from None
    try:
        result=spec['handler'](Context(runtime,user,base,services),args)
    except SystemExit as e:   # 일봄은 사용자에게 보여 줄 오류를 SystemExit 으로 올린다
        raise HTTPException(400,str(e)) from None
    except KeyError as e:
        raise HTTPException(400,f'필요한 값이 빠졌습니다: {e.args[0]}') from None
    except ValueError as e:
        raise HTTPException(400,str(e)) from None
    return json.loads(json.dumps(result,ensure_ascii=False,default=str))
