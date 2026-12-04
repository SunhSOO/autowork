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
from html.parser import HTMLParser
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


class _Cells(HTMLParser):
    """kordoc이 병합 셀 표를 <table> HTML로 줄 때: 칸 글자와 colspan·rowspan만 뽑는다(다른 태그·속성은 버린다)."""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.rows, self.cell = [], None
    def handle_starttag(self, tag, attrs):
        if tag == 'tr': self.rows.append([])
        elif tag in ('td', 'th'):
            if not self.rows: self.rows.append([])
            a = dict(attrs); span = lambda k: max(1, min(50, int(a[k]))) if str(a.get(k) or '').isdigit() else 1
            self.cell = {'th': tag == 'th', 'text': '', 'colspan': span('colspan'), 'rowspan': span('rowspan')}; self.rows[-1].append(self.cell)
        elif tag == 'br' and self.cell is not None: self.cell['text'] += '\n'
    def handle_endtag(self, tag):
        if tag in ('td', 'th'): self.cell = None
    def handle_data(self, data):
        if self.cell is not None: self.cell['text'] += data


def html_table(src):
    """HTML 표 글 → 안전한 표(모든 글자는 escape, 칸 병합만 살림)."""
    p = _Cells(); p.feed(src); p.close()
    def td(c):
        tag = 'th' if c['th'] else 'td'
        span = (f' colspan="{c["colspan"]}"' if c['colspan'] > 1 else '') + (f' rowspan="{c["rowspan"]}"' if c['rowspan'] > 1 else '')
        return f'<{tag}{span}>' + '<br>'.join(html.escape(x.strip()) for x in c['text'].strip().split('\n')) + f'</{tag}>'
    return '<table>' + ''.join('<tr>' + ''.join(td(c) for c in r) + '</tr>' for r in p.rows if r) + '</table>'


def md_html(md):
    """kordoc이 돌려준 마크다운 → 단순 HTML (제목·표·목록·문단·굵게). 모든 글은 먼저 escape 한다.
    병합 셀 표는 kordoc이 <table> HTML로 주므로 그 부분만 따로 안전한 표로 바꾼다."""
    md = md or ''
    if '<table' in md.lower():
        parts, out = re.split(r'(?is)(<table\b.*?</table>)', md), []
        for i, part in enumerate(parts):
            out.append(html_table(part) if i % 2 else _md_html(part))
        return ''.join(x for x in out if x != _EMPTY) or _EMPTY
    return _md_html(md)


_EMPTY = '<p class="note">읽을 수 있는 글이 없어요.</p>'


def _md_html(md):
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
    return ''.join(out) or _EMPTY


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


def _xlsx(path, limit_rows=1000, limit_cols=60):
    """엑셀은 시트마다 실제 표로: 계산된 값, 병합 칸, 숨긴 시트 표시. 모든 글자는 escape."""
    import openpyxl
    from openpyxl.utils import get_column_letter
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    tabs, sheets = [], []
    for n, ws in enumerate(wb.worksheets):
        rows = min(ws.max_row or 0, limit_rows); cols = min(ws.max_column or 0, limit_cols)
        # 오른쪽·아래의 빈 줄은 뺀다
        while rows and all(ws.cell(rows, c).value in (None, '') for c in range(1, cols + 1)): rows -= 1
        while cols and all(ws.cell(r, cols).value in (None, '') for r in range(1, rows + 1)): cols -= 1
        skip, span = set(), {}
        for m in ws.merged_cells.ranges:
            if m.min_row > rows or m.min_col > cols: continue
            span[(m.min_row, m.min_col)] = (min(m.max_row, rows) - m.min_row + 1, min(m.max_col, cols) - m.min_col + 1)
            skip |= {(r, c) for r in range(m.min_row, min(m.max_row, rows) + 1) for c in range(m.min_col, min(m.max_col, cols) + 1)} - {(m.min_row, m.min_col)}
        def val(v):
            if v is None: return ''
            if hasattr(v, 'strftime'): return v.strftime('%Y-%m-%d') if not getattr(v, 'hour', 0) and not getattr(v, 'minute', 0) else v.strftime('%Y-%m-%d %H:%M')
            if isinstance(v, float): return f'{v:,.2f}'.rstrip('0').rstrip('.') if abs(v) >= 1000 else (f'{v:.4f}'.rstrip('0').rstrip('.'))
            if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 10000: return f'{v:,}'
            return str(v)
        body = ['<tr><th class="rn"></th>' + ''.join(f'<th class="cn">{get_column_letter(c)}</th>' for c in range(1, cols + 1)) + '</tr>']
        for r in range(1, rows + 1):
            cells = []
            for c in range(1, cols + 1):
                if (r, c) in skip: continue
                rs, cs = span.get((r, c), (1, 1))
                v = ws.cell(r, c).value
                num = isinstance(v, (int, float)) and not isinstance(v, bool)
                attr = (f' rowspan="{rs}"' if rs > 1 else '') + (f' colspan="{cs}"' if cs > 1 else '') + (' class="num"' if num else '')
                cells.append(f'<td{attr}>' + '<br>'.join(html.escape(x) for x in val(v).split('\n')) + '</td>')
            body.append(f'<tr><th class="rn">{r}</th>{"".join(cells)}</tr>')
        hidden = ws.sheet_state != 'visible'
        more = ' <span class="note2">(앞 {limit_rows}줄만)</span>' if (ws.max_row or 0) > limit_rows else ''
        tabs.append(f'<a href="#s{n}">{html.escape(ws.title)}{" (숨김)" if hidden else ""}</a>')
        sheets.append(f'<h3 id="s{n}">{html.escape(ws.title)}{" <span class=note2>(숨긴 시트)</span>" if hidden else ""}{more}</h3>'
                      + (f'<div class="xw"><table class="x">{"".join(body)}</table></div>' if rows and cols else '<p class="note">빈 시트예요.</p>'))
    style = ('<style>.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}.tabs a{background:#f4f2f8;border-radius:999px;padding:3px 10px;color:#4b3a8c;text-decoration:none;font-size:12.5px}'
             '.xw{overflow:auto;max-width:100%}table.x{font-size:12.5px;white-space:nowrap}table.x td{white-space:pre-wrap;min-width:40px;max-width:420px}table.x td.num{text-align:right}'
             'table.x th.rn,table.x th.cn{background:#f4f2f8;color:#8a8597;font-weight:400;font-size:11px;text-align:center}.note2{color:#8a8597;font-size:12px;font-weight:400}</style>')
    return _page(style + (f'<div class="tabs">{"".join(tabs)}</div>' if len(tabs) > 1 else '') + ''.join(sheets), path.name)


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
        if ext in ('.xlsx', '.xlsm'):
            try: return _xlsx(path)
            except Exception: pass   # 엑셀로 열리지 않으면 아래 kordoc 글 보기로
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
