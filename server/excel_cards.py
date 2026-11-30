"""Paper/card layouts adapted from the user-supplied October 15 style reference."""
import math
from .excel_style import item_details
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.utils import get_column_letter as L

# 통합 현황(status_report)과 같은 색: 남색 표 머리, 완료 초록, 진행 주황, 계획·링크 파랑, 경고 빨강.
INK, GROUND, RULE, GRAY, GRAY2, WHITE, DESK = "172B45", "F4F6FA", "D7DEE8", "5B6675", "9AA3AF", "FFFFFF", "D6D3D1"
GREEN, GREEN1, AMBER, BLUE, ALERT = "16876F", "E3F3EE", "C17A00", "3A5FC6", "C24848"
FN = "맑은 고딕"
MARGIN = 30          # 왼쪽 바탕 여백 열 폭 — 종이가 화면 가운데 오도록 조정 (1920px 모니터 기준 30~40)
DESK_COLS = 80       # 바탕색을 칠할 열 수 (종이 오른쪽까지 충분히)
RANK_ORDER = ["대표", "부사장", "전무", "상무", "이사", "수석연구원", "부장", "책임연구원", "차장",
              "선임연구원", "과장", "선임", "연구원", "매니저", "대리", "주임", "사원", "인턴"]
ROLE_ORDER = ["대표", "본부장", "실장", "팀장", "파트장", "팀원"]

def F(sz=10, c=INK, b=False): return Font(name=FN, size=sz, bold=b, color=c)
def FILL(c): return PatternFill("solid", fgColor=c)
def side(c, s="thin"): return Side(style=s, color=c)
RULE_B = Border(bottom=side(RULE))
CARD_B = Border(bottom=side(WHITE))
SECTION_B = Border(bottom=side(INK, "medium"))
RED_B = Border(bottom=side(INK, "medium"))      # 제목 아래 굵은 줄
GRID_E = Border(left=side(RULE), bottom=side(RULE))
GRID_F = Border(left=side(WHITE), bottom=side(WHITE))
DIV_B = Border(left=side(INK, "medium"))
def AL(h="left", v="center", wrap=False, ind=0): return Alignment(horizontal=h, vertical=v, wrap_text=wrap, indent=ind)
CATS = ["이번 주 수행 업무", "진행 중인 업무", "다음 주 계획", "기타 업무", "이슈사항"]

def put(ws, ref, v=None, font=None, fill=None, border=None, align=None, fmt=None):
    c = ws[ref]
    if v is not None:
        c.value = v
        if isinstance(v, str): c.data_type = "s"
    if font: c.font = font
    if fill: c.fill = fill
    if border: c.border = border
    if align: c.alignment = align
    if fmt: c.number_format = fmt
    return c

def wlen(s): return sum(1.75 if "\u3131" <= ch <= "\ud79d" or ch == "·" else 1 for ch in s or "")
def nlines(txt, cap): return sum(max(1, math.ceil(wlen(l) / cap)) for l in (txt or " ").split("\n"))
def trunc(s, cap):
    s = s or ""
    if wlen(s) <= cap: return s
    out = ""
    for ch in s:
        if wlen(out + ch) > cap - 1.5: break
        out += ch
    return out.rstrip() + "…"
def nz(v): return 0 if v is None else v
def rank_key(e):
    rank = {"책임": "책임연구원"}.get(e.get("rank"), e.get("rank"))
    ri = RANK_ORDER.index(rank) if rank in RANK_ORDER else len(RANK_ORDER)
    oi = ROLE_ORDER.index(e["role"]) if e.get("role") in ROLE_ORDER else len(ROLE_ORDER)
    return (ri, oi, e.get("team", ""), e.get("name", ""))

def setup(ws, widths):
    """widths: 종이 안쪽 열 폭 목록. A=바탕 여백, B=종이 안쪽 여백(3), 마지막+1=종이 안쪽 여백(3)."""
    allw = [MARGIN, 3] + list(widths) + [3]
    for i, w in enumerate(allw): ws.column_dimensions[L(i + 1)].width = w
    for i in range(1, DESK_COLS + 1): ws.column_dimensions[L(i)].fill = FILL(DESK)   # 빈 곳 전부 바탕색
    ws.sheet_view.showGridLines = False
    ws.sheet_view.showRowColHeaders = False
    ws.sheet_view.zoomScale = 100
    ws.sheet_view.view = "normal"
    ws.sheet_properties.pageSetUpPr.autoPageBreaks = False
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = .25
    ws.page_margins.top = ws.page_margins.bottom = .35
    ws.page_setup.orientation = "landscape"; ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.row_dimensions[1].height = 20     # 바탕 상단 여백
    ws.row_dimensions[2].height = 16     # 종이 상단 여백
    return 3, len(allw)                  # 콘텐츠 시작 열(C), 종이 마지막 열

def paper(ws, last_col, last_row):
    """B2 ~ (last_col, last_row) 를 흰 종이로. 이미 채움이 있는 셀은 유지."""
    last_row += 1; ws.row_dimensions[last_row].height = 16   # 종이 하단 여백
    for r in range(2, last_row + 1):
        for c in range(2, last_col + 1):
            cell = ws.cell(r, c)
            if cell.fill is None or cell.fill.fill_type is None: cell.fill = FILL(WHITE)
    ws.print_area = f"B2:{L(last_col)}{last_row}"

def link(cell, sheet):
    if sheet:
        # openpyxl fills an empty linked cell with its destination unless it has text.
        if cell.value is None or cell.value=='': cell.value=' '
        cell.hyperlink = Hyperlink(ref=cell.coordinate, location="'" + sheet.replace("'", "''") + "'!A1")
def sheet_name(e): return e.get("sheet")

def title_block(ws, r, c0, c1, title, right=None, right_from=None, right_link=None):
    ws.row_dimensions[r].height = 36
    put(ws, f"{L(c0)}{r}", title, F(18, b=True), align=AL())
    if right:
        c = put(ws, f"{L(right_from)}{r}", right, F(10 if right_link else 11, BLUE if right_link else INK, True), align=AL())
        if right_link: link(c, right_link)
        ws.merge_cells(f"{L(c0)}{r}:{L(right_from-1)}{r}"); ws.merge_cells(f"{L(right_from)}{r}:{L(c1)}{r}")
    ws.row_dimensions[r + 1].height = 5
    for i in range(c0, c1 + 1): put(ws, f"{L(i)}{r+1}", border=RED_B)
    return r + 2

def meta_row(ws, r, c0, c1, text):
    ws.row_dimensions[r].height = max(22, nlines(text, sum(ws.column_dimensions[L(c)].width for c in range(c0,c1+1))-4)*14+10)
    put(ws, f"{L(c0)}{r}", text, F(10, GRAY), align=AL(wrap=True)); ws.merge_cells(f"{L(c0)}{r}:{L(c1)}{r}")
    ws.row_dimensions[r + 1].height = 12
    return r + 2

def counts(e):
    n = {c: 0 for c in CATS}
    for t in e.get("tasks", []): n[t["category"]] = n.get(t["category"], 0) + 1
    return n

def detail_rows(items, width):
    """Wrap and split rich text without losing text to Excel's cell/row limits."""
    result=[]
    for index,item in enumerate(items,1):
        lines=[]
        details=item_details(item)
        if item.get('note'): details.append('비고: '+item['note'])
        if item.get('date_label') and item['date_label'] not in item.get('note',''):
            details.append('일정: '+item['date_label'])
        for text,bold in [(item['title'],True)]+[("– "+v,False) for v in details]:
            for line in text.split('\n'):
                part=''; used=0
                for char in line:
                    size=wlen(char)
                    if used+size>width-3:
                        lines.append((part,bold)); part=''; used=0
                    part+=char; used+=size
                lines.append((part,bold))
        for start in range(0,len(lines),20):
            chunk=lines[start:start+20]
            blocks=[TextBlock(InlineFont(rFont=FN,sz=10 if bold else 9.5,b=bold,color=INK),
                              ('\n' if i else '')+text) for i,(text,bold) in enumerate(chunk)]
            result.append((f'{index:02d}' if not start else '계속',CellRichText(*blocks),'\n'.join(t for t,_ in chunk)))
    return result

def frame_sheet(ws,widths,last_row):
    """Add the supplied desk/paper frame to the existing four-column report."""
    merges=list(ws.merged_cells.ranges)
    heights={r:d.height for r,d in ws.row_dimensions.items()}
    titles=ws.print_title_rows
    for area in merges: ws.unmerge_cells(str(area))
    ws.move_range(f'A1:{L(len(widths))}{last_row}',rows=2,cols=2)
    for area in merges:
        ws.merge_cells(start_row=area.min_row+2,end_row=area.max_row+2,
                       start_column=area.min_col+2,end_column=area.max_col+2)
    ws.row_dimensions.clear(); ws.column_dimensions.clear()
    for row,height in heights.items(): ws.row_dimensions[row+2].height=height
    _,last_col=setup(ws,widths)
    if titles:
        first,last=(int(v.replace('$','')) for v in titles.split(':'))
        ws.print_title_rows=f'{first+2}:{last+2}'
    paper(ws,last_col,last_row+2)

# ------------------------------------------------------------------ 전체 현황 (카드)
def build_overview(ws, d, emps):
    # 종이 안쪽: 카드(라벨12, 값34) × 3 + 간격 3
    c0, pl = setup(ws, [15, 34, 3, 15, 34, 3, 15, 34])
    cards = [(c0, c0 + 1), (c0 + 3, c0 + 4), (c0 + 6, c0 + 7)]
    c1 = c0 + 7
    p = d["period"]; sub = sum(1 for e in emps if e.get("complete", bool(e.get("submitted_at"))))
    r = title_block(ws, 3, c0, c1, f'{d.get("report_title","주간보고")} 전체 현황', f'{p["start"]} ~ {p["end"][5:]}', c0 + 6)
    r = meta_row(ws, r, c0, c1, f'제출 {sub}명 / 대상 {len(emps)}명  |  {p.get("scope","")}  |  직급순  |  카드를 누르면 보고서로 이동합니다.')
    rows = [("bar", 4), ("name", 30), ("소속 정보", 34), ("프로젝트", 34), ("제출 현황", 34),
            ("보고 기간", 20), ("업무 요약", 34), ("주요 업무", 52), ("link", 24), ("pad", 4), ("gap", 16)]
    r0 = r
    for idx, e in enumerate(emps):                     # n명 → ceil(n/3) 줄
        col = idx % 3
        if col == 0 and idx: r0 += len(rows)
        lc, vc = (L(x) for x in cards[col])
        sn = sheet_name(e); done = e.get("complete", bool(e.get("submitted_at"))); n = counts(e)
        top = [t["title"] for t in e.get("tasks", []) if t["category"] == "이번 주 수행 업무"][:3]
        vals = {
            "소속 정보": f'{e["team"]} · {e["rank"]} · {e["role"]}',
            "프로젝트": trunc(e.get("project", ""), 58),
            "제출 현황": '\n'.join(x for x in [e.get("status_label"),e.get("submitted_at")] if x) or '미제출',
            "보고 기간": f'{p["start"]} ~ {p["end"]}',
            "업무 요약": (f'완료 {n["이번 주 수행 업무"]} · 진행 {n["진행 중인 업무"]} · 계획 {n["다음 주 계획"]} · 기타 {n["기타 업무"]} · 이슈 {n["이슈사항"]}' if e.get("tasks") else "—"),
            "주요 업무": "\n".join("· " + trunc(t, 30) for t in top) if top else "—",
        }
        for k, (key, h) in enumerate(rows):
            rr = r0 + k
            ws.row_dimensions[rr].height = h
            if key == "gap": continue
            for c in (lc, vc):
                put(ws, f"{c}{rr}", fill=FILL((INK if done else GRAY2) if key == "bar" else GROUND))
            for c in (lc, vc): link(ws[f"{c}{rr}"], sn)
            if key in ("bar", "pad"): continue
            if key == "name":
                put(ws, f"{lc}{rr}", e["name"], F(14, INK if done else GRAY, True), align=AL(ind=1))
                ws[f"{lc}{rr}"].alignment=Alignment(horizontal='left',vertical='center',indent=1,shrink_to_fit=True)
                put(ws, f"{vc}{rr}", e["account"], F(9, GRAY), align=AL())
            elif key == "link":
                put(ws, f"{lc}{rr}", "보고서 보기 →", F(9, BLUE, True), align=AL(ind=1))
            else:
                put(ws, f"{lc}{rr}", "" if key == "주요 업무" else key, F(9, GRAY), border=CARD_B, align=AL(v="top", ind=1))
                red = key == "제출 현황" and not done
                put(ws, f"{vc}{rr}", vals[key], F(10, ALERT if red else INK, red or key == "업무 요약"), border=CARD_B, align=AL(v="top", wrap=True))
            for c in (lc, vc): link(ws[f"{c}{rr}"], sn)
    if not emps:
        put(ws, f"C{r0}", "해당 주차의 보고 대상자가 없습니다.", F(), align=AL())
    last = r0 + len(rows) - 1
    paper(ws, pl, last)

# ------------------------------------------------------------------ 직원 시트
# 종이 안쪽 열: No4 | 업무 항목46 | 날짜 6×7 | 비고20 | 간격4 | 분리선열4 | No4 | 계획 항목52 | 비고22
PW = [4, 46, 6, 6, 6, 6, 6, 6, 6, 20, 4, 4, 4, 52, 22]

def build_person(ws, d, e, overview_name, start_row=3, finalize=True):
    c0, pl = setup(ws, PW)
    C = {k: c0 + i for i, k in enumerate(["no", "title", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "note", "gap", "div", "rno", "rtitle", "rnote"])}
    X = lambda k: L(C[k])
    p = d["period"]; start = date.fromisoformat(p["start"])
    week = [date.fromordinal(start.toordinal() + i) for i in range(7)]
    r = title_block(ws, start_row, c0, C["rnote"], f'{e["name"]} 주간보고', "← 전체 현황", C["rno"], overview_name)
    r = meta_row(ws, r, c0, C["rnote"], f'{e["team"]} · {e["rank"]} · {e["role"]}  |  {e.get("project","")}  |  '
                                         f'보고 기간 {p["start"]} ~ {p["end"]}  |  제출 {e.get("submitted_at") or "미제출"}')
    tasks = e.get("tasks", [])
    left = [t for t in tasks if t["category"] in ("이번 주 수행 업무", "진행 중인 업무")]
    right = [t for t in tasks if t["category"] == "다음 주 계획"]
    div_from = r

    def section(r, a, b, text):
        ws.row_dimensions[r].height = 26
        for i in range(C[a], C[b] + 1): put(ws, f"{L(i)}{r}", border=SECTION_B)
        put(ws, f"{X(a)}{r}", text, F(12, b=True), align=AL())
    def th(r, cells):
        ws.row_dimensions[r].height = 22
        for k, t in cells: put(ws, f"{X(k)}{r}", t, F(9 if k in ('no','rno') else 10, WHITE, True), FILL(INK), align=AL())

    section(r, "no", "note", f"이번 주 업무  {len(left)}건"); section(r, "rno", "rnote", f"다음 주 계획  {len(right)}건")
    r += 1; ws.row_dimensions[r].height = 6
    r += 1
    th(r, [("no", "No"), ("title", "업무 항목")] + [(f"d{i+1}", f"{week[i].month}/{week[i].day}") for i in range(7)] +
          [("note", "비고"), ("rno", "No"), ("rtitle", "계획 항목"), ("rnote", "비고")])
    for i in range(max(len(left), len(right), 1)):
        r += 1; ws.row_dimensions[r].height = 22
        if i < len(left):
            t = left[i]; prog = t["category"] == "진행 중인 업무"; ds = set(t.get("dates", []))
            put(ws, f"{X('no')}{r}", f"{i+1:02d}", F(9, GRAY2), border=RULE_B, align=AL())
            put(ws, f"{X('title')}{r}", trunc(t["title"], 45), F(10, INK, True), border=RULE_B, align=AL())
            for k in range(7):
                hit = week[k].isoformat() in ds
                put(ws, f"{X(f'd{k+1}')}{r}", fill=FILL(AMBER if prog else GREEN) if hit else None, border=GRID_F if hit else GRID_E)
            note = "진행 중" if prog and not t.get("note") else t.get("note", "")
            if not ds: note = "날짜 미입력"
            elif not any(day.isoformat() in ds for day in week): note = "주차 외 날짜"
            put(ws, f"{X('note')}{r}", trunc(note, 19), F(9, AMBER if prog else GRAY, prog), border=RULE_B, align=AL(ind=1))
        elif i == 0:
            put(ws, f"{X('title')}{r}", "해당 없음", F(10, GRAY2), border=RULE_B, align=AL())
        if i < len(right):
            t = right[i]; dl, nt = t.get("date_label", "") or ', '.join(d[5:].replace('-','/') for d in t.get('dates',[])), t.get("note", "")
            note = nt if (dl and nt.startswith(dl)) else " ".join(x for x in [dl, nt] if x)
            put(ws, f"{X('rno')}{r}", f"{i+1:02d}", F(9, GRAY2), border=RULE_B, align=AL())
            put(ws, f"{X('rtitle')}{r}", trunc(t["title"], 51), F(10, INK, True), border=RULE_B, align=AL())
            put(ws, f"{X('rnote')}{r}", trunc(note, 21), F(9, GRAY), border=RULE_B, align=AL())
        elif i == 0:
            put(ws, f"{X('rtitle')}{r}", "해당 없음", F(10, GRAY2), border=RULE_B, align=AL())
    r += 1; ws.row_dimensions[r].height = 18
    for k, fc, lab in (("d1", GREEN, "완료"), ("d4", AMBER, "진행 중")):
        put(ws, f"{X(k)}{r}", fill=FILL(fc))
        put(ws, f"{L(C[k]+1)}{r}", lab, F(9, GRAY), align=AL())
    r += 1; ws.row_dimensions[r].height = 14

    # 세부 내용: 왼쪽 = 이번 주 업무 세부, 오른쪽 = 다음 주 계획 세부. 1건 = 1행(제목 굵게 + 세부 줄)
    r += 1
    section(r, "no", "note", "이번 주 업무 세부 내용"); section(r, "rno", "rnote", "다음 주 계획 세부 내용")
    r += 1; ws.row_dimensions[r].height = 6
    left_detail = detail_rows(left, 106)
    right_detail = detail_rows(right, 68)
    for i in range(max(len(left_detail), len(right_detail))):
        r += 1; h = 1
        for entries, no, title, end, cap in [(left_detail,"no","title","note",106),(right_detail,"rno","rtitle","rnote",68)]:
            if i >= len(entries): continue
            number, rich, plain = entries[i]
            h = max(h, nlines(plain,cap))
            put(ws, f"{X(no)}{r}", number, F(10, GRAY2), border=RULE_B, align=AL(v="top"))
            for col in range(C[title], C[end]+1): put(ws,f"{L(col)}{r}",border=RULE_B)
            put(ws,f"{X(title)}{r}",rich,align=AL(v="top",wrap=True))
            ws.merge_cells(f"{X(title)}{r}:{X(end)}{r}")
        ws.row_dimensions[r].height = min(360,round(h*14+10))
    div_to = r
    for rr in range(div_from, div_to + 1): put(ws, f"{X('div')}{rr}", border=DIV_B)   # 가운데 분리선
    r += 2; ws.row_dimensions[r].height = 18
    put(ws, f"{X('no')}{r}", "※ 날짜가 기록된 업무만 날짜 칸에 표시합니다. 기타 업무·이슈사항 원문은 별도 시트에서 확인하세요.", F(9, GRAY), align=AL())
    if finalize: paper(ws, pl, r)
    return r, pl

# ------------------------------------------------------------------ 표 시트 공통
def table_sheet(ws, d, title, cols, rows, empty_text, status_col=None, link_col=None):
    c0, pl = setup(ws, [w for _, w in cols]); c1 = c0 + len(cols) - 1; p = d["period"]
    r = title_block(ws, 3, c0, c1, title, f'{p["start"]} ~ {p["end"][5:]}', c1 - 1)
    ws.row_dimensions[r].height = 26
    for i, (t, _) in enumerate(cols): put(ws, f"{L(c0+i)}{r}", t, F(10, WHITE, True), FILL(INK), align=AL(ind=1))
    hdr = r
    for vals, num_cols, sheet in rows:
        r += 1; ws.row_dimensions[r].height = max(24,max(nlines(str(v or ""),w-3) for v,(_,w) in zip(vals,cols))*14+10)
        for i, v in enumerate(vals):
            num = i in num_cols
            put(ws, f"{L(c0+i)}{r}", v, F(10, b=(i == 0 or i == link_col)), border=RULE_B,
                align=AL("right" if num else "left", ind=1,wrap=True), fmt="#,##0" if num else None)
        if status_col is not None:
            done = vals[status_col] == "제출 완료"
            put(ws, f"{L(c0+status_col)}{r}", font=F(9, GREEN if done else GRAY, True), fill=FILL(GREEN1 if done else GROUND))
        if link_col is not None and sheet: link(ws[f"{L(c0+link_col)}{r}"], sheet)
    if not rows:
        r += 1; ws.row_dimensions[r].height = 24
        for i in range(len(cols)): put(ws, f"{L(c0+i)}{r}", border=RULE_B)
        put(ws, f"{L(c0)}{r}", empty_text, F(10, GRAY2), align=AL(ind=1))
    else:
        ws.auto_filter.ref = f"{L(c0)}{hdr}:{L(c1)}{r}"
    ws.freeze_panes = f"A{hdr+1}"
    paper(ws, pl, r)
