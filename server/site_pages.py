"""회사 서비스다운 바깥 화면: 오류 화면(404·500), 이용약관·개인정보 처리방침, 앱 설치(manifest) 정보.

- 브라우저로 주소를 직접 연 경우(GET, Accept에 text/html, /api/·/static/ 아님)에만 오류 화면을 보여 준다.
  화면 안의 fetch 요청과 /api/ 요청은 지금처럼 JSON으로 답한다(화면 코드가 detail·error 글자를 읽는다).
- 약관·처리방침 안의 【】 칸은 회사가 정해 채울 값이다(개인정보 보호책임자, 시행일 등). 관리자가 채운다.
- 이 화면들은 스크립트를 쓰지 않는다(CSP script-src 'self', 인라인 스크립트 금지).
"""
from html import escape
from pathlib import Path

from fastapi import Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

STATIC = Path(__file__).resolve().parent.parent / 'static'
BRAND = '#57458a'
PAGE_CSP = "default-src 'self'; script-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'; base-uri 'self'; form-action 'none'"
# 프레임워크가 영어로 내는 기본 글자를 한국어로 바꾼다(화면에 그대로 뜨는 경우가 있다).
PLAIN_KO = {'Not Found': '찾을 수 없어요.', 'Method Not Allowed': '허용되지 않은 요청이에요.'}
SERVER_ERROR = '잠시 문제가 생겼어요. 잠시 후 다시 시도해 주세요.'


def version():
    try:
        from .automation import VERSION
        return VERSION
    except Exception:
        return ''


def wants_page(request):
    """주소창·링크로 연 화면 요청인지 (fetch·API·정적 파일 요청은 아님)."""
    if request.method not in ('GET', 'HEAD'): return False
    path = request.url.path
    if path.startswith(('/api/', '/static/', '/automation/api/')): return False
    if request.headers.get('sec-fetch-mode', 'navigate') != 'navigate': return False
    return 'text/html' in request.headers.get('accept', '')


def footer():
    ver = version()
    return ('<footer class="foot">© ㈜지아이랩 · <a href="/terms">이용약관</a> · <a href="/privacy">개인정보 처리방침</a>'
            + (f' · 버전 {escape(ver)}' if ver else '') + '</footer>')


def head(title, description='지아이랩 직원이 쓰는 업무 도구 일봄이에요.'):
    return f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · 일봄</title><meta name="description" content="{escape(description)}"><meta name="theme-color" content="{BRAND}">
<meta name="robots" content="noindex"><link rel="icon" href="/static/ilbom-icon.png"><link rel="manifest" href="/manifest.webmanifest">
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f7f7f9;color:#292638;font:15px/1.75 'Segoe UI','Malgun Gothic',sans-serif;letter-spacing:-.2px;word-break:keep-all;overflow-wrap:anywhere;-webkit-font-smoothing:antialiased}}
a{{color:{BRAND}}}.top{{display:flex;align-items:center;gap:10px;padding:18px 28px;background:#fff;border-bottom:1px solid #dedce5}}
.top img{{height:26px}}.top .name{{font-weight:700;font-size:17px;color:#292638;text-decoration:none}}.top .sp{{flex:1}}.top .home{{font-size:13px;text-decoration:none}}
.wrap{{max-width:820px;margin:36px auto;padding:0 20px}}.doc{{background:#fff;border:1px solid #dedce5;border-radius:8px;padding:40px 44px}}
h1{{font-size:26px;letter-spacing:-.8px;margin:0 0 6px}}.sub{{color:#696675;font-size:13px;margin:0 0 28px}}
h2{{font-size:17px;margin:32px 0 8px;letter-spacing:-.4px}}p{{margin:0 0 10px}}ul,ol{{margin:0 0 10px;padding-left:22px}}li{{margin:3px 0}}
table{{border-collapse:collapse;width:100%;font-size:14px;margin:8px 0 12px}}th,td{{border:1px solid #dedce5;padding:8px 10px;text-align:left;vertical-align:top}}th{{background:#f6f5f9;font-weight:600;width:24%}}
.fill{{background:#fff6dc;border-radius:3px;padding:0 3px;color:#8a5a00}}.note{{background:#f6f5f9;border-radius:6px;padding:12px 16px;font-size:13px;color:#595566;margin:0 0 24px}}
.foot{{text-align:center;color:#8d8a98;font-size:12px;padding:26px 20px 34px}}.foot a{{color:#8d8a98}}
.err{{min-height:calc(100vh - 140px);display:grid;place-items:center;padding:40px 20px}}.box{{text-align:center;max-width:440px}}
.box img{{width:72px;height:72px;margin-bottom:18px}}.code{{font-size:13px;font-weight:700;color:{BRAND};letter-spacing:2px;margin-bottom:6px}}
.box h1{{font-size:24px;margin-bottom:10px}}.box p{{color:#696675;margin-bottom:26px}}
.btn{{display:inline-block;padding:11px 22px;border-radius:6px;font-weight:600;font-size:14px;text-decoration:none;border:1px solid #d3d0db;color:#292638;background:#fff;margin:0 4px}}
.btn.pri{{background:{BRAND};border-color:{BRAND};color:#fff}}
@media(max-width:600px){{.doc{{padding:26px 20px}}.wrap{{margin:20px auto}}th{{width:32%}}.top{{padding:14px 16px}}}}
@media print{{.top,.foot{{display:none}}.doc{{border:0;padding:0}}body{{background:#fff}}}}
</style></head><body>
<header class="top"><a href="/"><img src="/static/gailab-logo.svg" alt="지아이랩"></a><a class="name" href="/">일봄</a><span class="sp"></span><a class="home" href="/">처음 화면으로</a></header>'''


def error_page(code, title, message, retry=False):
    buttons = '<a class="btn pri" href="/">홈으로</a>' + ('<a class="btn" href="">다시 시도</a>' if retry else '')
    return (head(title) + f'<main class="err"><div class="box"><img src="/static/ilbom-icon.png" alt="">'
            f'<div class="code">{code}</div><h1>{escape(title)}</h1><p>{escape(message)}</p>{buttons}</div></main>'
            + footer() + '</body></html>')


def page_headers():
    return {'Content-Security-Policy': PAGE_CSP, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'same-origin'}


def not_found_response(detail=None):
    detail = detail if isinstance(detail, str) and detail and detail not in PLAIN_KO and detail.rstrip('.') != '페이지를 찾을 수 없어요' else ''
    message = detail or '주소가 바뀌었거나 없어진 페이지예요. 주소를 다시 확인하거나 처음 화면에서 다시 찾아 주세요.'
    return HTMLResponse(error_page(404, '페이지를 찾을 수 없어요', message), status_code=404, headers=page_headers())


def server_error_response():
    return HTMLResponse(error_page(500, '잠시 문제가 생겼어요', '요청을 처리하다가 문제가 생겼어요. 잠시 후 다시 시도해 주세요. 계속되면 관리자에게 알려 주세요.', retry=True),
                        status_code=500, headers=page_headers())


def doc_page(title, updated_note, body):
    return HTMLResponse(head(title, f'일봄 {title}') + f'<div class="wrap"><article class="doc"><h1>{escape(title)}</h1><p class="sub">{updated_note}</p>{body}</article></div>' + footer() + '</body></html>',
                        headers={'Cache-Control': 'no-cache'})


F = lambda text: f'<span class="fill">【{escape(text)}】</span>'   # 회사가 채울 칸

NOTE = ('<div class="note">이 문서는 ㈜지아이랩 직원이 쓰는 사내 업무 도구 일봄에 대한 안내예요. '
        f'{F("…")} 표시는 회사가 정해 채울 값이에요. 관리자가 채운 뒤 직원에게 알려 주세요.</div>')

TERMS = NOTE + f'''
<h2>제1조 (목적)</h2>
<p>이 약관은 ㈜지아이랩(이하 「회사」)이 직원에게 제공하는 업무 도구 「일봄」(이하 「서비스」, https://ilbomi.com)을 쓰는 방법과 회사·이용자 사이의 권리와 의무를 정해요.</p>
<h2>제2조 (이용자)</h2>
<ol><li>서비스는 회사 직원과 회사가 허락한 사람만 쓸 수 있어요.</li>
<li>회원가입을 신청하면 관리자가 확인하고 승인한 뒤부터 쓸 수 있어요.</li>
<li>퇴사하거나 업무가 끝나면 관리자가 계정을 멈추거나 지울 수 있어요.</li></ol>
<h2>제3조 (서비스 내용)</h2>
<ul><li>주간보고 작성·제출·취합</li><li>프로젝트 일정·업무·문서·자료 관리, 표준양식 작성</li>
<li>대표 에이전트와의 대화(AI 도우미), 메일 정리, 업무 지시와 알림</li><li>직원 PC의 연결 프로그램과의 연결</li></ul>
<h2>제4조 (계정 관리)</h2>
<ol><li>아이디와 비밀번호는 본인이 관리하고, 다른 사람에게 알려 주거나 빌려주지 않아요.</li>
<li>「로그인 상태 유지」는 본인만 쓰는 기기에서만 켜 주세요. 여러 사람이 쓰는 PC에서는 쓰고 나서 꼭 로그아웃해 주세요.</li>
<li>다른 사람이 내 계정을 쓴 것 같으면 바로 비밀번호를 바꾸고 관리자에게 알려 주세요.</li></ol>
<h2>제5조 (AI 기능 이용)</h2>
<ol><li>AI 답변은 틀릴 수 있어요. 문서 제출·발송·삭제처럼 결과가 남는 일은 실행 전에 내용을 직접 확인해 주세요.</li>
<li>개인 AI(Claude·Codex 등)는 직원 본인 PC에 로그인한 본인 계정으로 동작해요. 그 AI 서비스의 이용 조건도 함께 지켜 주세요.</li>
<li>회사 AI는 회사 서버 안에서 동작하는 AI 모델이에요.</li></ol>
<h2>제6조 (이용자가 지킬 일)</h2>
<ul><li>업무 목적으로만 써요.</li><li>회사 보안 규정과 고객사·발주처와의 비밀유지 약속을 지켜요.</li>
<li>권한이 없는 자료를 보려고 하거나, 서비스의 정상 운영을 방해하지 않아요.</li></ul>
<h2>제7조 (자료의 소유)</h2>
<p>서비스에 올리거나 만든 업무 자료는 회사의 업무 자료예요. 회사 규정에 따라 보관하고 관리해요.</p>
<h2>제8조 (서비스 변경과 중단)</h2>
<p>회사는 점검·업데이트·장애 대응을 위해 서비스를 잠시 멈추거나 바꿀 수 있어요. 미리 알릴 수 있으면 화면 알림으로 알려 드려요.</p>
<h2>제9조 (문의)</h2>
<p>서비스 이용 문의는 관리자에게 해 주세요. 담당: {F("담당 부서·담당자")} · 연락처 {F("전화·메일")}</p>
<h2>부칙</h2>
<p>이 약관은 {F("시행일 예: 2027년 1월 1일")}부터 시행해요.</p>
'''

PRIVACY = NOTE + f'''
<p>㈜지아이랩(이하 「회사」)은 사내 업무 도구 「일봄」을 운영하면서 직원의 개인정보를 아래와 같이 처리해요.</p>
<h2>1. 처리하는 정보</h2>
<table>
<tr><th>계정 정보</th><td>아이디, 이름, 소속 팀, 직급, 직책, 비밀번호(복원할 수 없게 암호화해 저장)</td></tr>
<tr><th>업무 자료</th><td>주간보고, 프로젝트 일정·업무·문서·첨부 파일, 받은 자료, 직원이 연결한 메일함의 메일(메일 비밀번호는 암호화해 저장)</td></tr>
<tr><th>AI 대화 기록</th><td>대표 에이전트와 나눈 대화, 첨부한 파일, AI가 한 작업 내역</td></tr>
<tr><th>접속 기록</th><td>로그인 기록, 작업 기록(누가 언제 무엇을 했는지), 접속 IP 주소, 연결 프로그램 버전, 이 브라우저가 놓인 PC를 알아보는 값</td></tr>
</table>
<h2>2. 처리 목적</h2>
<ul><li>직원 확인과 로그인, 권한 관리</li><li>주간보고·프로젝트·문서 등 업무 처리와 공유</li>
<li>AI 도우미 기능 제공(질문에 답하기, 문서 초안, 메일 정리, 업무 알림)</li><li>보안 사고 예방과 원인 확인, 서비스 개선</li></ul>
<h2>3. 보관 기간</h2>
<table>
<tr><th>계정 정보</th><td>퇴사 또는 계정 삭제 때까지</td></tr>
<tr><th>업무 자료·AI 대화 기록</th><td>회사 업무 기록으로 보관하고, 보관 기간은 회사 규정을 따라요. {F("보관 기간")}</td></tr>
<tr><th>로그인 정보</th><td>12시간(「로그인 상태 유지」를 켜면 30일). 로그아웃하거나 비밀번호를 바꾸면 바로 지워요.</td></tr>
<tr><th>작업 기록·접속 기록</th><td>{F("보관 기간 예: 1년")}</td></tr>
</table>
<h2>4. AI 처리</h2>
<ul><li><b>개인 AI(Claude·Codex 등)</b>: 대화창에서 개인 AI를 고르면, 질문과 필요한 업무 자료가 직원 본인 PC의 연결 프로그램을 거쳐 그 직원이 로그인한 AI 계정으로 보내져요. 이때 자료는 해당 AI 회사(예: Anthropic, OpenAI)의 이용 조건에 따라 처리돼요.</li>
<li><b>회사 AI</b>: 회사 서버 안에서 동작하는 AI 모델이 답해요. 질문과 자료가 회사 밖으로 나가지 않아요.</li>
<li>AI는 내 권한으로 볼 수 있는 자료만 다뤄요.</li></ul>
<h2>5. 저장 위치와 제3자 제공</h2>
<ul><li>정보는 회사가 관리하는 서버에 저장해요.</li>
<li>법령에 정해진 경우나 위 4번의 AI 처리를 빼고는 회사 밖에 제공하지 않아요.</li></ul>
<h2>6. 쿠키와 브라우저 저장</h2>
<ul><li>로그인을 유지하는 쿠키, 이 브라우저가 놓인 PC를 알아보는 쿠키를 써요.</li>
<li>「아이디 저장」을 켜면 아이디를 이 브라우저에만 저장해요.</li></ul>
<h2>7. 안전하게 지키는 방법</h2>
<ul><li>비밀번호는 복원할 수 없게 암호화하고, 메일 비밀번호 같은 연결 정보도 암호화해 저장해요.</li>
<li>회사 밖에서 접속할 때는 암호화된 연결(HTTPS)을 써요.</li><li>직원마다 볼 수 있는 자료를 나누고, 누가 무엇을 했는지 기록해요.</li></ul>
<h2>8. 직원의 권리</h2>
<p>직원은 자기 정보를 보거나 고치거나 지워 달라고 요청할 수 있어요. 내 정보 화면에서 바로 고치거나, 아래 담당자에게 요청해 주세요.</p>
<h2>9. 개인정보 보호책임자</h2>
<table>
<tr><th>책임자</th><td>{F("이름·직책")}</td></tr>
<tr><th>연락처</th><td>{F("전화번호")} · {F("메일 주소")}</td></tr>
<tr><th>문의</th><td>일봄 관리자에게 먼저 알려 주셔도 돼요.</td></tr>
</table>
<h2>10. 바뀌는 경우</h2>
<p>이 처리방침이 바뀌면 시행 전에 화면 알림으로 알려 드려요. 시행일: {F("시행일 예: 2027년 1월 1일")}</p>
'''


def manifest():
    return {
        'name': '일봄 · 지아이랩', 'short_name': '일봄', 'lang': 'ko', 'dir': 'ltr',
        'description': '지아이랩 직원이 쓰는 업무 도구예요. 주간보고·프로젝트·문서·AI 도우미를 한곳에서 써요.',
        'id': '/', 'start_url': '/', 'scope': '/', 'display': 'standalone',
        'background_color': '#f7f7f9', 'theme_color': BRAND,
        'icons': [
            {'src': '/static/ilbom-icon.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/ilbom-icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/ilbom-maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }


def mount_site_pages(app, db_path):
    @app.get('/terms', include_in_schema=False)
    def terms():
        return doc_page('이용약관', '일봄 서비스 이용약관', TERMS)

    @app.get('/privacy', include_in_schema=False)
    def privacy():
        return doc_page('개인정보 처리방침', '일봄에서 처리하는 개인정보 안내', PRIVACY)

    @app.get('/manifest.webmanifest', include_in_schema=False)
    def web_manifest():
        return JSONResponse(manifest(), media_type='application/manifest+json', headers={'Cache-Control': 'no-cache'})

    @app.get('/favicon.ico', include_in_schema=False)
    def favicon():
        return FileResponse(STATIC / 'ilbom-icon.png', media_type='image/png', headers={'Cache-Control': 'public, max-age=86400'})

    @app.get('/robots.txt', include_in_schema=False)
    def robots():
        # 직원 전용 서비스라 검색에 나오지 않게 한다.
        return PlainTextResponse('User-agent: *\nDisallow: /\n')

    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404 and wants_page(request):
            return not_found_response(exc.detail)
        if exc.status_code >= 500 and wants_page(request):
            return server_error_response()
        if isinstance(exc.detail, str) and exc.detail in PLAIN_KO:   # dict detail(예: 큰 파일 올리기의 have)은 그대로 둔다
            return JSONResponse({'detail': PLAIN_KO[exc.detail]}, status_code=exc.status_code, headers=getattr(exc, 'headers', None))
        return await http_exception_handler(request, exc)

    async def server_error(request: Request, exc: Exception):
        # 예상하지 못한 오류. 서버 기록에는 그대로 남고(uvicorn), 사람에게는 쉬운 안내만 보여 준다.
        if wants_page(request):
            return server_error_response()
        body = {'detail': SERVER_ERROR}
        if request.url.path.startswith('/automation/'): body['error'] = SERVER_ERROR   # 일봄 화면은 error 글자를 읽는다
        return JSONResponse(body, status_code=500, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(Exception, server_error)
