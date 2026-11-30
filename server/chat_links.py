"""대화(Claude·Codex)에서 쓰는 받기·올리기 링크.

대화창의 링크는 회사 사이트에 로그인하지 않은 브라우저에서도 열릴 수 있어야 한다. 그래서 링크마다
「누가 · 무엇을 · 언제까지」를 담고 서버 비밀 키로 서명한다. 열 때마다 그 직원이 아직 활성 계정이고
지금도 그 파일·프로젝트에 권한이 있는지 다시 확인하므로, 퇴사·권한 회수 뒤에는 링크가 바로 막힌다.

kind
  file    업무자동화 프로젝트 폴더의 파일  {p, rel}
  form    표준용역체계 양식 파일          {rel}
  weekly  종합보고 → 05-1 주간보고 hwpx   {sid}
  upload  대화에서 프로젝트 자료 올리기   {p}
"""
import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import HTTPException

DOWNLOAD_TTL = 12 * 3600   # 로그인 세션과 같은 12시간
UPLOAD_TTL = 3600


def secret(c):
    """서버마다 한 번 만들어 DB에 두는 서명 키. 대화에 나가는 것은 서명뿐이다."""
    c.execute("INSERT OR IGNORE INTO app_secrets(name,value) VALUES('chat_links',?)", (secrets.token_hex(32),))
    return bytes.fromhex(c.execute("SELECT value FROM app_secrets WHERE name='chat_links'").fetchone()[0])


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unb64(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def sign(key, uid, kind, target, ttl=None, now=None):
    exp = int((now or time.time()) + (ttl or (UPLOAD_TTL if kind == 'upload' else DOWNLOAD_TTL)))
    body = _b64(json.dumps({'u': uid, 'k': kind, 't': target, 'e': exp}, ensure_ascii=False, separators=(',', ':')).encode())
    return body + '.' + _b64(hmac.new(key, body.encode(), hashlib.sha256).digest()[:20])


def verify(key, token, kind=None, now=None):
    try:
        body, mac = token.split('.')
        good = hmac.compare_digest(_unb64(mac), hmac.new(key, body.encode(), hashlib.sha256).digest()[:20])
        data = json.loads(_unb64(body)) if good else None
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, dict) or (kind and data.get('k') != kind):
        raise HTTPException(404, '링크가 올바르지 않습니다.')
    if data['e'] < (now or time.time()):
        raise HTTPException(410, '링크 사용 시간이 지났습니다. 대화에서 다시 요청하면 새 링크를 드립니다.')
    return data


def page(title, message, status=200):
    from fastapi.responses import HTMLResponse
    from html import escape
    return HTMLResponse('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>{escape(title)} · 지아이랩</title><body style="font-family:\'맑은 고딕\',sans-serif;max-width:560px;margin:80px auto;padding:0 20px;line-height:1.7;color:#1f2937">'
                        f'<h2 style="margin-bottom:8px">{escape(title)}</h2><p>{escape(message)}</p></body></html>', status_code=status)
