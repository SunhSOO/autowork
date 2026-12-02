"""프로젝트 현황 대시보드 (HTML 한 파일). 앱의 '현황' 화면이 요청 때마다 build() 로 만들어 보여 준다.

볼트(결정·원문·문서)와 WBS를 읽어서 브라우저로 보는 화면을 만듭니다.
외부 라이브러리·인터넷 없이 열리는 파일 하나입니다.
"""
from __future__ import annotations

import datetime as dt
import html
import re

from ..domain import core
from . import wbs_xlsx
from ..domain.vault import Project, to_date, unlink

# 작업 상태 코드 → 화면에 보일 한글.
LOG_SHOWN = 10   # 현황에 바로 보이는 변경 기록 수 (나머지는 '이전 기록 더 보기'로 펼침)
CARDS_SHOWN = 3  # 현황에 바로 보이는 '현재 기준' 결정 카드 수 (최근 확정순, 나머지는 '이전 결정 더 보기'로 펼침)
TODO_SHOWN = 4   # 현황 '확인 필요'에 보이는 항목 수 (마감이 급한 순 상위만)
BAR_HEIGHT = {1: 22, 2: 18, 3: 14, 4: 10}   # 일정 막대 두께(px): 상위 WBS(L1) > L2 > L3 > L4
STATUS_LABEL = {"done": "완료", "in_progress": "진행 중", "todo": "시작 전"}


# HTML 에 넣는 모든 값은 이 함수를 거쳐 이스케이프한다 (노트 내용에 < > & 가 있어도 화면이 깨지거나 스크립트가 실행되지 않게).
def e(s) -> str:
    return html.escape(str(s if s is not None else ""))


# 옵시디언 링크 표기를 이름만 남긴다. 예: '[[최종보고서-납기]] 확정' → '최종보고서-납기 확정'
def clean(s: str) -> str:
    """[[링크]] → 링크 이름만."""
    return re.sub(r"\[\[([^\]]+)\]\]", r"\1", str(s))


# 날짜를 '월/일'로 짧게. 예: '2026-11-06' → '11/6'. 날짜가 아니면 값 그대로, 비었으면 '-'.
def md(d) -> str:
    v = to_date(d)
    return f"{v.month}/{v.day}" if v else (str(d) if d not in (None, "") else "-")  # 날짜가 아니면 값 그대로 (예: 담당C)


# ---------------- WBS 타임라인 (HTML, 폭에 맞춰 늘어나고 글자 크기는 고정) ----------------
# WBS 일정 막대 그림(HTML). WBS 트리의 모든 작업을 트리 순서·들여쓰기로 그린다 (맨 아래 작업은 자기 기간, 상위 작업은 하위 작업들의 가장 이른 시작 ~ 가장 늦은 기한).
# 막대=시작~기한, 회색 막대=상위 작업(하위 일정의 범위), 점선 막대=변경 전 기한(결정에서 가져옴), 주황 테두리=기한 지남, 점선 세로선=오늘.
# 맨 위 작업(1., 2. …)이 바뀔 때마다 가로선을 그어 묶음이 구분되게 한다. 날짜가 전혀 없는 작업도 줄은 보여 주고 '일정 없음'이라고 적는다. 좌표는 전체 기간 대비 퍼센트라서 화면 폭에 맞춰 늘어난다.
def gantt(tree: list[dict], decisions: dict, today: dt.date) -> str:
    rows = []
    for n in wbs_xlsx.walk(tree):
        start, due = wbs_xlsx.span_of(n)
        start = start or due
        ref = unlink(n["meta"].get("decision_ref") or "") if not n["kids"] else ""
        prev = to_date(decisions.get(ref, {}).get("previous")) if ref else None
        rows.append((n, start, due, prev if prev and prev != due else None))
    dated = [r for r in rows if r[2]]
    if not dated:
        return '<p class="muted">기한이 입력된 작업이 없습니다.</p>'

    # 표시 기간: 가장 이른 시작 ~ 가장 늦은 기한(변경 전 기한 포함) 앞뒤로 여유를 둔다.
    lo = min([r[1] for r in dated] + [today]) - dt.timedelta(days=3)
    hi = max([r[2] for r in dated] + [r[3] for r in dated if r[3]] + [today]) + dt.timedelta(days=12)
    span = (hi - lo).days or 1
    pct = lambda d: 100 * (d - lo).days / span

    # 눈금은 매주 월요일.
    ticks, d = [], lo + dt.timedelta(days=(7 - lo.weekday()) % 7)
    while d <= hi:
        ticks.append(d)
        d += dt.timedelta(days=7)
    grid = "".join(f'<i class="gl" style="left:{pct(t):.2f}%"></i>' for t in ticks)
    today_line = f'<i class="tl" style="left:{pct(today):.2f}%"></i>'

    out = ['<div class="gantt"><div class="g-row g-head"><div class="g-lbl"></div><div class="g-own"></div><div class="g-track">'
           + "".join(f'<span class="tick" style="left:{pct(t):.2f}%">{md(t)}</span>' for t in ticks)
           + '</div></div>']
    for k, (n, s_, due, prev) in enumerate(rows):
        if k and n["level"] == 1:
            out.append('<div class="g-sep"></div>')   # 맨 위 작업(1., 2. …)이 바뀔 때마다 가로선으로 묶음을 나눈다
        meta, sub = n["meta"], bool(n["kids"])
        label = (f'<div class="g-lbl{" g-sub" if sub else ""}" style="padding-left:{(n["level"] - 1) * 14}px" title="{e(n["number"] + " " + n["name"])}">'
                 f'<span class="tid">{e(n["number"])}</span> {e(n["name"])}</div>')
        own = f'<div class="g-own">{e(meta.get("owner") or "")}</div>'
        if not due:
            out.append(f'<div class="g-row">{label}{own}<div class="g-track">{grid}{today_line}<span class="due" style="left:0">일정 없음</span></div></div>')
            continue
        leaves = [x for x in wbs_xlsx.walk(n["kids"]) if not x["kids"]] or [n]
        sts = [x["meta"].get("status") for x in leaves]
        status = "done" if all(x == "done" for x in sts) else "in_progress" if any(x in ("done", "in_progress") for x in sts) else "todo"
        late = (not sub) and status != "done" and due < today
        left, right = pct(s_), pct(due + dt.timedelta(days=1))
        tip = f'{n["number"]} {n["name"]} | {md(s_)} ~ {md(due)} | ' + ("하위 일정의 범위" if sub else STATUS_LABEL.get(status, status)) + (f" | 변경 전 기한 {md(prev)}" if prev else "")
        h = BAR_HEIGHT.get(n["level"], 10)
        bar = (f'<b class="bar bar-{"sum" if sub else status}{" late" if late else ""}" '
               f'style="left:{left:.2f}%;width:{max(right - left, 0.6):.2f}%;height:{h}px;top:{(36 - h) // 2}px" title="{e(tip)}"></b>')
        ghost = ""
        if prev:
            pr = pct(prev + dt.timedelta(days=1))
            ghost = f'<b class="ghost" style="left:{left:.2f}%;width:{max(pr - left, 0.6):.2f}%"></b><b class="ghost-end" style="left:{pr:.2f}%"></b>'
        tag = f'<span class="{"chg" if prev else "due"}" style="left:{right:.2f}%">{e(md(prev) + " → " + md(due) if prev else md(due))}</span>'
        out.append(f'<div class="g-row">{label}{own}<div class="g-track">{grid}{today_line}{bar}{ghost}{tag}</div></div>')
    out.append(f'<div class="g-foot"><div></div><div></div><div class="g-track"><span class="tick today-t" style="left:{pct(today):.2f}%">오늘 {md(today)}</span></div></div></div>')
    return "".join(out)


# ---------------- 조립 ----------------
# 대시보드 HTML 을 만든다 (저장하지 않고 요청 때마다 계산). embed=True 면 앱 화면 안에 넣기 좋게 제목·숫자 칸을 숨긴다.
# 읽는 것은 확정된 결정·작업·문서·log.md 뿐이고, 검토 대기 후보는 '확인 필요'에만 나온다.
def build(p: Project, today: dt.date, embed: bool = False) -> str:
    tasks, dec = p.tasks(), p.decisions()
    st = core.status(p, today)
    done = sum(1 for m in tasks.values() if m["status"] == "done")
    pct = round(100 * done / len(tasks)) if tasks else 0

    # 상단 숫자 칸. warn 이면서 값이 0 이 아닐 때만 주황으로 강조.
    def kpi(label, val, warn=False, sub=""):
        return (f'<div class="kpi{" warn" if warn and val else ""}"><div class="k-l">{e(label)}</div>'
                f'<div class="k-v">{e(val)}</div><div class="k-s">{e(sub)}</div></div>')

    kpis = "".join([
        kpi("작업 진행", f"{done}/{len(tasks)}", sub=f"완료 {pct}%"),
        kpi("기한 지난 작업", len(st["overdue"]), True, "완료 안 됨"),
        kpi("검토 대기 변경", len(st["pending"]), True, "확정 필요"),
        kpi("미반영", len(st["mismatch"]) + len(st["stale_docs"]), True, "WBS·문서"),
    ])

    # 결정 카드: 현재 값, 이전 값(취소선), 이유, 근거 노트, 변경 이력(결정 노트 본문의 '- ' 줄).
    # 결정 카드
    cards = []
    for t, m in sorted(dec.items(), key=lambda kv: (to_date(kv[1].get("confirmed_at")) or dt.date.min, kv[0]), reverse=True):   # 최근 확정이 위로
        _, body = p.get("decisions", t)
        hist = [clean(l[2:]) for l in body.splitlines() if l.startswith("- ")]
        srcs = "".join(f'<span class="chip">{e(clean(s))}</span>' for s in m.get("sources", []))
        prev = f'<span class="old">{e(md(m["previous"]))}</span> → ' if m.get("previous") else ""
        cards.append(
            f'<div class="card"><div class="c-t">{e(m["title"])}</div>'
            f'<div class="c-v">{prev}<b>{e(md(m["value"]))}</b> <span class="muted">({e(m["value"])})</span></div>'
            f'<div class="c-r">이유: {e(m.get("reason"))}</div>'
            f'<div class="c-m">확정 {e(md(m.get("confirmed_at")))} · {e(m.get("confirmed_by"))}</div>'
            f'<div class="chips">{srcs}</div>'
            f'<details><summary>변경 이력 {len(hist)}건</summary><ul>'
            + "".join(f"<li>{e(h)}</li>" for h in hist) + "</ul></details></div>")

    # 확인 필요 목록: 마감이 급한 순(기한이 지난 것 → 오늘 → 가까운 날짜). 날짜가 없는 항목(검토 대기·문서 미반영)은 '오늘 처리'로 보고 기한 초과 바로 뒤에 둔다.
    # 같은 날이면 기한 초과 → 검토 대기 → 미반영 → 마감 임박 순. 화면에는 TODO_SHOWN 건만 보이고 나머지는 건수로만 알린다.
    # 확인 필요
    def left(d):   # 오늘까지 남은 일수 (지났으면 음수, 날짜가 없으면 0)
        v = to_date(d)
        return (v - today).days if v else 0

    todo = []   # (남은 일수, 같은 날 순서, 종류, 이름표, 문장)
    for t, m in st["overdue"]:
        todo.append((left(m["due"]), 0, "late", "기한 초과", f"{t} {m['name']} · {m.get('owner') or '-'} · {md(m['due'])}"))
    for c, m, _ in st["pending"]:
        todo.append((0, 1, "pend", "검토 대기", f"{m['title']}: {md(m['old'])} → {md(m['new'])}"))
    for x_ in st["mismatch"]:
        todo.append((left(x_["due"]), 2, "miss", "WBS 미반영", f"{x_['task']} 기한 {md(x_['due'])} ≠ 결정 {md(x_['decision'])}"))
    for x_ in st["stale_docs"]:
        todo.append((0, 2, "miss", "문서 미반영", f"{x_['doc']} ({md(x_['used'])} 기준 → 현재 {md(x_['current'])})"))
    for t, m in st["soon"]:
        todo.append((left(m["due"]), 3, "soon", "2주 내 마감", f"{t} {m['name']} · {m.get('owner') or '-'} · {md(m['due'])}"))
    todo.sort(key=lambda x: (x[0], x[1]))
    todo_html = "".join(f'<li class="t-{k}"><span class="badge">{e(lab)}</span>{e(txt)}</li>' for _, _, k, lab, txt in todo[:TODO_SHOWN]) \
        or '<li class="muted">확인할 항목이 없습니다.</li>'
    if len(todo) > TODO_SHOWN:
        todo_html += f'<li class="muted">외 {len(todo) - TODO_SHOWN}건 — 일정과 업무·검토·확정에서 확인하세요</li>'

    # log.md 의 '- 날짜 내용' 줄을 최신이 위로. 확정/수집/문서 줄은 점 색을 다르게 한다.
    # 변경 기록
    log_path = p.root / "log.md"
    logs = []
    if log_path.exists():
        for l in log_path.read_text(encoding="utf-8").splitlines():
            mm = re.match(r"- (\d{4}-\d{2}-\d{2}) (.*)", l)
            if mm:
                txt = clean(mm.group(2))
                kind = "c" if txt.startswith("확정") else "i" if txt.startswith("수집") else "d" if "문서" in txt else ""
                logs.append(f'<li class="lg-{kind}"><span class="ld">{e(md(mm.group(1)))}</span>{e(txt)}</li>')

    # 최신이 위로. 앞의 LOG_SHOWN 건은 바로, 나머지는 접어 둔 목록으로 (문서 상태는 문서 작성 화면과 '확인 필요'에 있어 여기서는 뺐다)
    newest = list(reversed(logs))
    older = newest[LOG_SHOWN:]
    logs_more = (f'<details class="more"><summary>이전 기록 {len(older)}건 더 보기</summary><ul class="log">{"".join(older)}</ul></details>'
                 if older else "")

    title = p.cfg.get("title", p.name)
    page = TEMPLATE.format(
        title=e(title), name=e(p.name), today=e(today), now=e(dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        kpis=kpis, gantt=gantt(wbs_xlsx.build_tree(tasks, wbs_xlsx.load_phases(p)), dec, today),
        cards=("".join(cards[:CARDS_SHOWN]) + (f'<details class="more"><summary>이전 결정 {len(cards) - CARDS_SHOWN}건 더 보기</summary>{"".join(cards[CARDS_SHOWN:])}</details>'
                                               if len(cards) > CARDS_SHOWN else "")) or '<p class="muted">결정 없음</p>',
        todo=todo_html, logs="".join(newest[:LOG_SHOWN]), logs_more=logs_more)
    if embed:  # 웹 앱 안에 넣을 때: 제목·숫자 칸은 앱 화면에 이미 있으므로 숨김
        page = page.replace("</style>", ".hd,.kpis{display:none}.wrap{padding:0;max-width:none}body{background:transparent}</style>")
    return page


TEMPLATE = """<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{name} 현황</title>
<style>
:root{{--bg:#f7f7f9;--card:#fff;--tx:#292638;--mu:#696675;--ln:#dedce5;--ac:#57458a;--ok:#23724f;--wa:#b54343;--wa-bg:#fcebec;--pe:#6955a2;--pe-bg:#efecf6;--gh:#bdb8ca}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--tx);font:14px/1.6 'Segoe UI','Malgun Gothic',sans-serif;letter-spacing:-.2px}}
.wrap{{max-width:1180px;margin:0 auto;padding:28px 20px 60px}}
h1{{font-size:22px;margin:0}}h2{{font-size:16px;margin:0 0 12px}}.muted{{color:var(--mu)}}
.hd{{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:8px;margin-bottom:20px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:16px}}
.kpi,.box{{background:var(--card);border:1px solid var(--ln);border-radius:8px;padding:14px 16px}}
.kpi .k-l{{color:var(--mu);font-size:13px}}.kpi .k-v{{font-size:28px;font-weight:600}}.kpi .k-s{{color:var(--mu);font-size:12px}}
.kpi.warn{{border-color:var(--wa);background:var(--wa-bg)}}.kpi.warn .k-v{{color:var(--wa)}}
.box{{margin-bottom:16px}}.grid2{{display:grid;grid-template-columns:1.2fr 1fr;gap:16px;align-items:stretch;margin-bottom:16px}}.grid2>.box,.stack .box{{margin-bottom:0}}
.stack{{display:flex;flex-direction:column;gap:16px;min-width:0}}.stack .grow{{flex:1}}   /* 오른쪽 두 칸의 합 = 왼쪽 칸 높이 (남는 높이는 변경 기록이 채움) */
@media(max-width:860px){{.grid2{{grid-template-columns:1fr}}}}
.gantt{{font-size:13px;padding-right:90px}}.g-row{{display:grid;grid-template-columns:minmax(160px,240px) 90px 1fr;align-items:center;height:36px}}
.g-sep{{border-top:1.5px solid var(--gh);margin:3px 0}}.g-head{{height:26px}}.g-lbl{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-right:8px}}.tid{{color:var(--mu);font-size:11px}}
.g-own{{color:var(--mu);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.g-track{{position:relative;height:100%}}.g-track>*{{position:absolute}}
.gl{{top:0;bottom:0;border-left:1px solid var(--ln)}}.tl{{top:0;bottom:0;border-left:1.5px dashed var(--wa);z-index:2}}
.tick{{top:4px;transform:translateX(-50%);color:var(--mu);font-size:11px;white-space:nowrap}}.today-t{{color:var(--wa);top:0}}
.bar{{top:9px;height:18px;border-radius:4px}}.bar-sum{{background:var(--gh);opacity:.8}}.g-sub{{font-weight:600}}.bar-done{{background:var(--ok) repeating-linear-gradient(135deg,transparent 0 4px,rgba(255,255,255,.55) 4px 6px);opacity:.75}}.bar-in_progress{{background:var(--ac)}}.bar-todo{{background:transparent;border:1.5px solid var(--ac);box-sizing:border-box}}
.bar.late{{outline:2.5px solid var(--wa);outline-offset:-1px}}
.ghost{{top:6px;height:24px;border:1.5px dashed var(--wa);border-radius:5px;z-index:1}}.ghost-end{{top:3px;height:30px;border-left:2px solid var(--wa);z-index:1}}
.due,.chg{{top:10px;margin-left:6px;white-space:nowrap;font-size:11px;color:var(--mu)}}.chg{{color:var(--wa);font-size:12px;font-weight:600}}
.g-foot{{display:grid;grid-template-columns:minmax(160px,240px) 90px 1fr;height:18px}}
.legend{{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--mu);margin-top:6px}}.legend i{{display:inline-block;width:14px;height:10px;border-radius:3px;margin-right:4px;vertical-align:middle}}
.card{{background:var(--bg);border-radius:6px;padding:12px 14px;margin-bottom:8px}}.c-t{{font-weight:600}}
.c-v{{font-size:22px;margin:2px 0}}.old{{text-decoration:line-through;color:var(--mu);font-size:16px}}.c-r,.c-m{{font-size:13px;color:var(--mu)}}
.chips{{margin:6px 0}}.chip{{display:inline-block;font-size:12px;background:var(--bg);border:1px solid var(--ln);border-radius:20px;padding:1px 9px;margin:2px 4px 2px 0}}
details{{font-size:13px}}summary{{cursor:pointer;color:var(--ac)}}details ul{{padding-left:18px;margin:6px 0 0}}
ul.todo,ul.log{{list-style:none;padding:0;margin:0}}ul.todo li{{padding:5px 0;border-bottom:1px solid var(--ln);font-size:13px}}
.badge{{display:inline-block;font-size:12px;border-radius:6px;padding:0 7px;margin-right:8px;background:var(--bg);border:1px solid var(--ln)}}
.t-late .badge,.t-miss .badge{{background:var(--wa-bg);color:var(--wa);border-color:var(--wa)}}.t-pend .badge{{background:var(--pe-bg);color:var(--pe);border-color:var(--pe)}}
ul.log li{{position:relative;padding:4px 0 10px 22px;font-size:14px;border-left:2px solid var(--ln);margin-left:6px}}
ul.log li:before{{content:"";position:absolute;left:-7px;top:9px;width:12px;height:12px;border-radius:50%;background:var(--card);border:2px solid var(--gh)}}
ul.log li.lg-c:before{{border-color:var(--wa);background:var(--wa)}}ul.log li.lg-i:before{{border-color:var(--pe)}}ul.log li.lg-d:before{{border-color:var(--ac)}}
.ld{{display:inline-block;min-width:48px;color:var(--mu);font-size:13px}}
details.more{{margin-top:8px;font-size:13px}}details.more summary{{cursor:pointer;color:var(--ac)}}
</style></head><body><div class="wrap">
<div class="hd"><div><div class="muted">GAILAB Work Automation · {name}</div><h1>{title}</h1></div>
<div class="muted">기준일 {today} · 생성 {now}</div></div>
<div class="kpis">{kpis}</div>
<div class="box"><h2>WBS 일정</h2>{gantt}
<div class="legend"><span><i style="background:var(--ac)"></i>진행 중 (채움)</span><span><i style="border:1.5px solid var(--ac);box-sizing:border-box"></i>시작 전 (테두리)</span>
<span><i style="background:var(--ok) repeating-linear-gradient(135deg,transparent 0 4px,rgba(255,255,255,.55) 4px 6px);opacity:.75"></i>완료 (빗금)</span><span><i style="border:2px solid var(--wa)"></i>기한 초과</span>
<span><i style="border:1.5px dashed var(--wa)"></i>변경 전 기한</span><span><i style="background:var(--gh);height:6px"></i>상위 작업(하위 일정의 범위)</span></div></div>
<div class="grid2"><div class="box"><h2>현재 기준 (확정된 결정) <span class="muted" style="font-size:12px;font-weight:400">최근 확정순</span></h2>{cards}</div>
<div class="stack"><div class="box"><h2>확인 필요 <span class="muted" style="font-size:12px;font-weight:400">마감 임박순 상위 4건</span></h2><ul class="todo">{todo}</ul></div>
<div class="box grow"><h2>변경 기록</h2><ul class="log">{logs}</ul>{logs_more}</div></div></div>
</div>
<script>
/* 앱 안(iframe)에 들어 있을 때, 접힌 목록을 펼치거나 접으면 바깥 화면이 높이를 다시 맞추게 알린다 */
document.querySelectorAll('details').forEach(function (d) {{
  d.addEventListener('toggle', function () {{ try {{ window.parent.fitFrame(window.frameElement); }} catch (e) {{}} }});
}});
</script></body></html>"""
