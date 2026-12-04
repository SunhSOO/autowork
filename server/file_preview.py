"""파일 미리보기: 메일 첨부·프로젝트 파일·발주처 양식을 내려받지 않고 화면 창 안에서 본다 (GET /automation/file-preview).

형식마다 보여 주는 방법
- PDF: 브라우저의 PDF 보기 (inline)
- 그림(png·jpg·gif·webp): 그대로
- 한글 hwpx: kordoc render — 쪽 모양 그대로의 HTML
- hwp·Word·엑셀·PPT·텍스트·CSV: kordoc으로 읽은 글(마크다운)을 표·문단으로
- 메일(.eml): 보낸 사람·받는 사람·제목·본문
미리보기 HTML은 스크립트를 실행하지 않는 sandbox로 내보낸다(파일 안의 글은 남이 쓴 것이다).
"""
import email
import email.policy
import html
import re
import tempfile
from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse

MAX = 30 * 1024 * 1024
IMAGES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp'}
TEXT = {'.md', '.txt', '.csv'}
SANDBOX = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
STYLE = """<style>body{font-family:'Pretendard','Malgun Gothic',system-ui,sans-serif;font-size:14px;line-height:1.7;color:#24212b;margin:0;padding:22px 26px;background:#fff}
h1,h2,h3,h4{margin:18px 0 8px;line-height:1.4}h1{font-size:20px}h2{font-size:17px}h3,h4{font-size:15px}
table{border-collapse:collapse;margin:10px 0;font-size:13px}td,th{border:1px solid #d9d6e0;padding:5px 8px;vertical-align:top}th{background:#f4f2f8}
.note{color:#6b6679;background:#f6f5f9;border-radius:8px;padding:12px 14px}.meta{color:#6b6679;font-size:13px;border-bottom:1px solid #e3e0ea;padding-bottom:10px;margin-bottom:12px}
pre{white-space:pre-wrap;font-family:inherit}ul,ol{padding-left:22px}</style>"""


def _page(body, title=''):
    return HTMLResponse(f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title)}</title>{STYLE}</head><body>{body}</body></html>',
                        headers={'Content-Security-Policy': SANDBOX, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})


def note(text, title=''):
    return _page(f'<p class="note">{html.escape(text)}</p>', title)


def _inline(text):
    t = html.escape(text)
    return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)


def md_html(md):
    """kordoc이 돌려준 마크다운 → 단순 HTML (제목·표·목록·문단·굵게). 모든 글은 먼저 escape 한다."""
    out, table, lst = [], [], None
    def end_table():
        if table:
            rows = [r for r in table if not re.fullmatch(r'\|[\s:|-]+\|', r)]
            cells = [[c.strip() for c in r.strip().strip('|').split('|')] for r in rows]
            out.append('<table>' + ''.join('<tr>' + ''.join(f'<{"th" if i == 0 else "td"}>{_inline(c)}</{"th" if i == 0 else "td"}>' for c in row) + '</tr>'
                                           for i, row in enumerate(cells)) + '</table>')
            table.clear()
    def end_list():
        nonlocal lst
        if lst: out.append(f'</{lst}>'); lst = None
    for raw in (md or '').replace('\r', '').split('\n'):
        line = raw.strip()
        if line.startswith('|') and line.endswith('|'):
            end_list(); table.append(line); continue
        end_table()
        m = re.match(r'^(#{1,4})\s+(.*)', line)
        if m:
            end_list(); n = len(m[1]); out.append(f'<h{n}>{_inline(m[2])}</h{n}>'); continue
        m = re.match(r'^([-*•]|\d+[.)])\s+(.*)', line)
        if m:
            tag = 'ol' if m[1][0].isdigit() else 'ul'
            if lst != tag: end_list(); out.append(f'<{tag}>'); lst = tag
            out.append(f'<li>{_inline(m[2])}</li>'); continue
        end_list()
        if line: out.append(f'<p>{_inline(line)}</p>')
    end_table(); end_list()
    return ''.join(out) or '<p class="note">읽을 수 있는 글이 없어요.</p>'


def _eml(path):
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    body = msg.get_body(preferencelist=('plain', 'html'))
    text = body.get_content() if body is not None else ''
    if body is not None and body.get_content_type() == 'text/html':
        text = re.sub(r'<[^>]+>', ' ', re.sub(r'(?is)<(script|style).*?</\1>', '', text))
        text = html.unescape(re.sub(r'[ \t]+', ' ', text))
    names = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
    meta = ''.join(f'<div>{k} {html.escape(str(msg.get(h) or "-"))}</div>' for k, h in (('보낸 사람', 'From'), ('받는 사람', 'To'), ('날짜', 'Date')))
    att = f'<div>첨부 {html.escape(", ".join(names))}</div>' if names else ''
    return _page(f'<h2>{html.escape(str(msg.get("Subject") or "(제목 없음)"))}</h2><div class="meta">{meta}{att}</div><pre>{html.escape(text.strip())}</pre>', path.name)


def response(w, path: Path):
    """w: 일봄(webapp) 모듈 — kordoc·CFG를 쓴다. path: 이미 프로젝트 안으로 확인한 파일."""
    ext = path.suffix.lower()
    if path.stat().st_size > MAX:
        return note('30MB가 넘는 파일은 미리보기를 하지 않아요. 내려받아 여세요.', path.name)
    if ext == '.pdf':
        return FileResponse(path, media_type='application/pdf', filename=path.name, content_disposition_type='inline',
                            headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})
    if ext in IMAGES:
        return FileResponse(path, media_type=IMAGES[ext], filename=path.name, content_disposition_type='inline',
                            headers={'Content-Security-Policy': SANDBOX, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})
    if ext == '.eml':
        return _eml(path)
    try:
        if ext == '.hwpx':
            with tempfile.TemporaryDirectory() as d:
                out = w.kordoc.render_html(w.CFG, path, Path(d) / 'preview.html')
                page = out.read_text(encoding='utf-8', errors='replace')
            return HTMLResponse(page, headers={'Content-Security-Policy': SANDBOX, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})
        if ext in TEXT:
            raw = path.read_bytes()
            for enc in ('utf-8-sig', 'cp949'):
                try: text = raw.decode(enc); break
                except UnicodeDecodeError: text = raw.decode('utf-8', 'replace')
            return _page(md_html(text) if ext == '.md' else f'<pre>{html.escape(text)}</pre>', path.name)
        if ext in w.kordoc.KORDOC_EXT or ext in w.kordoc.CONVERTIBLE:
            return _page(f'<p class="note">원본 모양이 아니라 글 내용만 보여 줘요. 모양까지 보려면 내려받아 여세요.</p>{md_html(w.kordoc.file_to_md(w.CFG, path))}', path.name)
    except (SystemExit, OSError, ValueError) as e:
        return note(f'미리보기를 만들지 못했어요. 내려받아 여세요. ({str(e).splitlines()[0][:120] if str(e) else "읽기 실패"})', path.name)
    return note('이 형식은 미리보기를 지원하지 않아요. 내려받아 여세요.', path.name)
