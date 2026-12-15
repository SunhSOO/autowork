"""사용 설명서 화면 사진을 시험 서버에서 찍는다(예시 데이터만, 운영 서버 아님).

사용: python scripts/manual/shots.py <시험 서버 주소> <저장 폴더>
- 브라우저는 이 PC의 Chrome(Playwright)을 쓴다. 사진은 JPEG(설명서에 넣을 때 크기를 줄이려고).
- 바탕 화면 「봄」 동그라미·설치 창·Claude/Codex 로그인처럼 웹 화면이 아닌 사진은 여기서 찍지 않고 이전 판 사진을 그대로 쓴다(build.py).
"""
import os, sys, json
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip('/'); OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
PW = os.environ.get('MANUAL_PW', 'demo-pass-2026!')
CHROME = os.environ.get('CHROME', r'C:/Program Files/Google/Chrome/Application/chrome.exe')
P1 = '정수장B 운영 고도화 및 원격 감시 시스템 구축 사업'
done, errors = [], {}

REPORT = ("이번 주 마감 작업은 2건이고, 둘 다 일정 안에 끝날 것 같아요.\n\n### 확인한 내용\n- 현장 조사: 진행 60%, 이번 주 목요일 마감\n"
          "- 센서 위치 선정: 후보 4곳 확정, 토요일 마감\n\n### 남은 문제\n- 통신망 설계는 도면 회신이 늦어 3일 밀릴 수 있어요. 발주처에 도면 회신 날짜를 물어볼까요?")


def shot(page, name, full=False, clip=None, top=True):
    if top: page.evaluate("()=>{scrollTo(0,0);document.querySelectorAll('#main,.ov,.ag-main').forEach(e=>e.scrollTop=0)}")
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / f'{name}.jpg'), type='jpeg', quality=82, full_page=full, clip=clip)
    done.append(name)


def page_for(b, user, w=1280, h=800):
    ctx = b.new_context(viewport={'width': w, 'height': h}, locale='ko-KR', device_scale_factor=1)
    p = ctx.new_page(); errs = errors.setdefault(f'{user}-{w}', [])
    p.on('pageerror', lambda e: errs.append(str(e)))
    if user:
        r = ctx.request.post(BASE + '/api/login', data={'username': user, 'password': PW}, headers={'X-Requested-With': 'Weeknote'})
        assert r.ok, r.text()
        p.goto(BASE + '/automation/'); p.wait_for_timeout(3000)
        p.add_style_tag(content='#cpSetup,.verbar,.ms-warn{display:none!important}')   # 시험 서버에는 연결 프로그램·회사 AI가 없어 뜨는 띠를 가린다
    return ctx, p


def nav(p, fid, wait=1800):
    p.evaluate(f"()=>navOpen({json.dumps(fid)})"); p.wait_for_timeout(wait)


with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME)
    # 로그인 화면
    ctx, p = page_for(b, None); p.goto(BASE + '/'); p.wait_for_timeout(2000); shot(p, 'login'); ctx.close()

    # 직원(김지아)
    ctx, p = page_for(b, 'kimjia')
    shot(p, 'home-staff')
    p.click('#newBtn'); shot(p, 'newwrite'); p.keyboard.press('Escape'); p.mouse.click(900, 600)
    p.evaluate("()=>navSearchOpen()"); p.wait_for_timeout(400); p.keyboard.type('회의록'); shot(p, 'search'); p.keyboard.press('Escape')
    p.click('#bell'); shot(p, 'bell'); p.mouse.click(900, 600)
    nav(p, 'pc-ai'); shot(p, 'pc-ai')
    p.evaluate(f"()=>enterProject({json.dumps(P1)})"); p.wait_for_timeout(2000)
    nav(p, 'status'); shot(p, 'status')
    nav(p, 'tasks'); shot(p, 'tasks')
    p.evaluate("()=>{const b=[...document.querySelectorAll('#main button')].find(x=>x.textContent.trim()==='달력');b&&b.click()}"); p.wait_for_timeout(800); shot(p, 'calendar')
    nav(p, 'records'); p.evaluate("()=>{const r=document.querySelector('#main [data-rec], #main .rec-item, #main .reclist button');r&&r.click()}"); p.wait_for_timeout(800); shot(p, 'records')
    nav(p, 'folder'); shot(p, 'folder')
    nav(p, 'docs'); shot(p, 'docs')
    nav(p, 'form-write', 1200); shot(p, 'formwrite'); p.keyboard.press('Escape')
    nav(p, 'review'); shot(p, 'review')
    nav(p, 'weekly-write', 3000); shot(p, 'weekly-write')
    nav(p, 'weekly-history', 2500); shot(p, 'weekly-history')
    nav(p, 'agent-team', 2500); shot(p, 'agents')
    nav(p, 'agent-tasks', 2000); shot(p, 'agent-tasks')
    nav(p, 'forms', 2500); shot(p, 'forms')
    p.keyboard.press('Escape'); p.wait_for_timeout(300)
    # 대화창: 대표 에이전트 보고(예시 답을 화면에 넣어 그 모양만 찍는다)
    p.evaluate("()=>openChat()"); p.wait_for_timeout(800)
    p.evaluate("""(r)=>{CHAT.msgs=[{role:'u',text:'정수장B 이번 주 마감이랑 밀린 일 알려줘'},{role:'a',ai:{engine:'claude'},tools:['프로젝트 현황','WBS 작업','원문 노트'],text:r}];drawChat()}""", REPORT)
    p.wait_for_timeout(500); shot(p, 'chat-report')
    p.evaluate("()=>{try{closeChat()}catch(e){}}")
    # 메신저
    nav(p, 'messenger', 1500)
    rid = p.evaluate("()=>MS.rooms.find(r=>r.kind==='project'&&r.name.startsWith('정수장B'))?.id")
    p.evaluate(f"()=>msOpenRoom({rid})"); p.wait_for_timeout(1200); shot(p, 'messenger-project')
    dm = p.evaluate("()=>MS.rooms.find(r=>r.kind==='dm')?.id")
    p.evaluate(f"()=>msOpenRoom({dm})"); p.wait_for_timeout(1000); shot(p, 'messenger-dm')
    p.click('[data-ms="new"]'); p.wait_for_timeout(400); shot(p, 'messenger-new'); p.keyboard.press('Escape')
    ctx.close()

    # 받은 사람(이봄, 대표 역할): 에이전트 카드·회사 전체 현황·휴대폰 화면
    ctx, p = page_for(b, 'leebom')
    shot(p, 'home-ceo')
    nav(p, 'company-board', 2500); shot(p, 'board')
    nav(p, 'messenger', 1500)
    rid = p.evaluate("()=>MS.rooms.find(r=>r.kind==='project'&&r.name.startsWith('정수장B'))?.id")
    p.evaluate(f"()=>msOpenRoom({rid})"); p.wait_for_timeout(1200); shot(p, 'messenger-agent')
    ctx.close()
    ctx, p = page_for(b, 'leebom', 390, 760)
    nav(p, 'messenger', 1500); shot(p, 'messenger-m-list')
    rid = p.evaluate("()=>MS.rooms.find(r=>r.kind==='project'&&r.name.startsWith('정수장B'))?.id")
    p.evaluate(f"()=>msOpenRoom({rid})"); p.wait_for_timeout(1200); shot(p, 'messenger-m-room')
    ctx.close()

    # 관리자
    ctx, p = page_for(b, 'admin')
    shot(p, 'home-admin')
    nav(p, 'settings', 2500); shot(p, 'settings')
    nav(p, 'users', 2500); shot(p, 'users')
    ctx.close()
    b.close()
print(json.dumps({'shots': done, 'errors': {k: v[:3] for k, v in errors.items() if v}}, ensure_ascii=False))
