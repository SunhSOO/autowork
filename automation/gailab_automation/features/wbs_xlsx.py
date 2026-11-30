"""WBS 엑셀 만들기: 프로젝트의 WBS(vault/<프로젝트>/tasks/*.md 작업 노트)를 발주처 제출용 엑셀로 내보낸다.

파일 이름: <프로젝트명>_WBS_<버전>_<월>_<일>.xlsx   예) 정수장A_WBS_0.0.2_10_13.xlsx  (files/<프로젝트>/02_작업본/ 에 저장)
시트 두 개 (발주처가 쓰는 양식)
  개정이력                       — 제목 · 버전 이력(날짜 · 버전 · 작성자 · 승인자 · 내용) · 색상 범례
  <프로젝트>_WBS_<연도>           — 작업명(A~D 열: 레벨은 '몇 번째 열에 쓰느냐') · 시작일 · 종료일 · 진행율 · 비고 · 간트(한 달 = 2칸) · 노션 링크
    · 레벨: L1(단계)=A열, L2=B열, L3=C열, L4=D열. 번호는 글자에 직접 들어간다 (예: '1.1.1 킥오프').
    · 상위 레벨의 날짜 = 하위 작업의 가장 빠른 시작·가장 늦은 종료, 진행율 = 바로 아래 자식의 AVERAGE 수식 (행이 늘어도 빠뜨리지 않게 자동 생성)
    · 간트 = 날짜로 계산해 칸 배경을 칠한다 (1~15일 / 16일~말일). 색은 레벨별 (L1 진회색 · L2 회색 · L3~L4 연회색)
    · 진행율 칸에는 조건부서식: 업무지연 · 경고 · 주의 · 완료 · 진행중 (범례와 같은 색)
읽기만 한다: 엑셀을 만들어도 노트·WBS 는 바뀌지 않는다 (진행율은 작업 노트의 값에서 가져옴).
엑셀 쓰기는 openpyxl 이 필요하다 (requirements.txt). 없으면 설치 안내와 함께 거절한다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from ..domain import core
from ..domain.vault import Project, to_date, unlink
from ..domain.wbs_tree import MAX_DEPTH, explicit_parent, id_nums, natural as _natural, resolve_parents

SHEET_REV = "개정이력"
OUT_DIR = "02_작업본"
SETTINGS_FILE = ".WBS설정.json"   # (예전 버전) 프로젝트 파일 폴더의 숨김 파일에 적던 단계 이름 — 읽기만 한다
FILE_RE = re.compile(r"_WBS_v?(\d+(?:\.\d+)*)_\d{2}_\d{2}\.xlsx$")
MAX_LEVEL = MAX_DEPTH   # A~D 열: 이보다 깊은 작업은 4단계로 취급
ROW_HEIGHT = 16.5     # 작업 행 높이 (모든 레벨 동일)
MAX_MONTHS = 18      # 간트에 넣는 최대 개월 수 (한 달 = 2칸)
# 색 (범례와 조건부서식이 같은 색을 쓴다)
LEGEND = [("FF0000", "업무지연"), ("FFB689", "경고"), ("FFF7CC", "주의"), ("42C7F1", "진행중"), ("BAFF1A", "완료"), (None, "미진행")]
LEVEL_FILL = {1: "808080", 2: "BFBFBF", 3: "D9D9D9", 4: "D9D9D9"}   # 간트 칠하기 색 (레벨별)


def available() -> bool:
    """엑셀을 쓸 수 있는지 (openpyxl 설치 여부)."""
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------- 작업 읽기
def progress_of(meta: dict) -> float:
    return core.task_progress(meta)   # 화면·CLI 와 같은 규칙 (노트의 progress → 없으면 상태)


# 단계 이름은 WBS 정보다: 볼트의 wbs/단계.md 에 저장돼 팀원과 공유되고, 일정과 업무 화면·엑셀이 같은 값을 쓴다.
# 예전 버전이 files/<프로젝트>/.WBS설정.json 에 적어 둔 값은 볼트에 아직 없을 때만 읽어 온다 (저장하면 볼트로 옮겨짐).
PHASE_KIND, PHASE_NOTE = "wbs", "단계"


def load_phases(p: Project, files_root: Path | None = None) -> list[str]:
    """이 프로젝트의 단계 이름 목록 (1단계부터)."""
    got = p.get(PHASE_KIND, PHASE_NOTE)
    if got:
        return [str(x) for x in (got[0].get("phases") or [])]
    try:
        return list(json.loads((Path(files_root) / SETTINGS_FILE).read_text(encoding="utf-8")).get("phases") or []) if files_root else []
    except (OSError, ValueError):
        return []


def save_phases(p: Project, phases: list[str], by: str, today: dt.date) -> None:
    """단계 이름을 볼트 노트로 저장하고 변경 기록에 남긴다. 예: ['분석 및 설계', '상세 설계']"""
    body = "# WBS 단계 이름\n\n" + "\n".join(f"{i}. {n}" for i, n in enumerate(phases, 1)) + "\n"
    p.put(PHASE_KIND, PHASE_NOTE, {"type": "wbs_phases", "phases": phases, "updated": today.isoformat(), "by": by or ""}, body)
    p.log(f"WBS 단계 이름 {len(phases)}개 저장 (by {by or '-'})", today)


def parse_phases(text: str) -> list[str]:
    """줄마다 단계 이름 하나. 앞의 번호('1.', '1)')는 지운다. 예: '1. 분석 및 설계' → '분석 및 설계'"""
    return [re.sub(r"^\s*\d+\s*[.)]\s*", "", ln).strip() for ln in (text or "").splitlines() if ln.strip()][:20]


# ---------------------------------------------------------------- 제안 값 (화면이 미리 채움)
def existing_files(out_dir: Path, project: str) -> list[Path]:
    return sorted((f for f in Path(out_dir).glob(f"{project}_WBS_*.xlsx") if FILE_RE.search(f.name)), key=lambda f: f.stat().st_mtime)


# 버전 올리기: 마지막 숫자에 1을 더한다. 예: '0.0.11' → '0.0.12', '1.0' → '1.1'
def bump(version: str) -> str:
    parts = version.split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    return ".".join(parts)


def next_version(out_dir: Path, project: str) -> str:
    """이미 만든 파일 중 가장 높은 버전의 다음. 처음이면 0.0.1."""
    best = None
    for f in existing_files(out_dir, project):
        v = FILE_RE.search(f.name).group(1)
        key = tuple(int(x) for x in v.split("."))
        if best is None or key > best[0]:
            best = (key, v)
    return "0.0.1" if best is None else bump(best[1])


# 확정된 변경 결정(날짜순). [(날짜, 확정자, 문장)] — 개정이력의 처음 내용과 '내용' 제안에 쓴다.
def confirmed_changes(p: Project) -> list[tuple[dt.date, str, str]]:
    out = []
    for _, m, _ in p.notes("decisions"):
        d = to_date(m.get("confirmed_at"))
        if not d:
            continue
        old, new = m.get("previous"), m.get("value")
        what = f"{m.get('title') or ''}: {old} → {new}" if old not in (None, "") else f"{m.get('title') or ''}: {new}"
        out.append((d, str(m.get("confirmed_by") or ""), what + (f" ({m['reason']})" if m.get("reason") else "")))
    return sorted(out)


# 개정이력의 날짜 칸은 날짜형이 아니라 글자다. 예: date(2025,10,24) ↔ '2025.10.24'
def date_text(d: dt.date) -> str:
    return f"{d.year}.{d.month:02d}.{d.day:02d}"


def _text_date(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    m = re.match(r"^\s*(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", str(v or ""))
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def suggest(files_dir, p: Project) -> dict:
    out_dir = Path(files_dir) / p.name / OUT_DIR
    prev = existing_files(out_dir, p.name)
    last = _read_revisions(prev[-1]) if prev and available() else []
    since = max((d for d in (_text_date(r[0]) for r in last) if d), default=None)
    new = [c for c in confirmed_changes(p) if since is None or c[0] > since]
    return {"version": next_version(out_dir, p.name), "phases": load_phases(p, Path(files_dir) / p.name),
            "change": "; ".join(c[2] for c in new) if new else ("초기 작성" if not prev else "정기 갱신"),
            "last_file": prev[-1].name if prev else "", "ready": available()}


# ---------------------------------------------------------------- 엑셀 쓰기
def _read_revisions(path: Path) -> list[list]:
    """이전에 만든 엑셀의 개정이력 줄들 [날짜, 버전, 작성자, 승인자, 내용] (머리글 제외). 양식이 다른 옛 파일은 빈 목록."""
    from openpyxl import load_workbook
    wb = None
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        rows = [list(r[1:6]) for r in wb[SHEET_REV].iter_rows(min_row=5, values_only=True) if r and len(r) > 1 and r[1] is not None]
    except Exception:  # noqa: BLE001 — 열 수 없는 파일·시트가 없는 옛 양식은 이력을 이어받지 않음 (새로 시작)
        return []
    finally:
        if wb is not None:
            wb.close()   # 닫지 않으면 윈도우에서 같은 이름으로 다시 만들 때(이전 파일을 옮길 때) '파일이 사용 중'으로 막힌다
    return rows


# 작업 번호를 글자로: 맨 위 레벨은 '1.', 그 아래는 '1.1', '1.1.1'. 번호가 없는 작업은 작업 번호 그대로.
def _number(tid: str) -> str:
    nums = id_nums(tid)
    return (".".join(map(str, nums)) + ("." if len(nums) == 1 else "")) if nums else tid


# WBS 작업을 엑셀 줄 순서의 트리로. 노드: {kind, level, number, name, meta, kids, id}.
#   상위-하위는 wbs_tree.resolve_parents 가 정한다 (직접 연결한 상위 작업 → 없으면 번호 앞부분). 상위가 없는 작업이 L1.
#   예외: 같은 첫 번호의 L1 작업이 둘 이상인데 그 번호의 대표 작업(WBS-1 처럼 번호 하나짜리)이 없거나, 단계 이름을 정해 둔 경우에는
#   '1. <단계 이름>' 머리 줄(작업이 아닌 묶음)을 만들어 그 아래에 둔다. 단계 이름을 안 정했으면 '1단계'.
def build_tree(tasks: dict[str, dict], phases: list[str]) -> list[dict]:
    parents = resolve_parents(tasks)
    nodes = {tid: {"kind": "task", "level": 0, "number": _number(tid), "name": m.get("name") or "", "meta": m, "kids": [], "id": tid} for tid, m in tasks.items()}
    roots: list[dict] = []
    for tid in sorted(tasks, key=_natural):
        par = parents[tid]
        (nodes[par]["kids"] if par else roots).append(nodes[tid])
    by_key: dict[int, list[dict]] = {}
    for n in roots:
        by_key.setdefault((id_nums(n["id"]) or [0])[0], []).append(n)
    top: list[dict] = []
    for key, rs in by_key.items():
        named = phases[key - 1] if 1 <= key <= len(phases) and phases[key - 1] else ""
        has_head = any(id_nums(n["id"]) == [key] for n in rs)
        if not has_head and (named or len(rs) >= 2):
            top.append({"kind": "phase", "level": 1, "number": f"{key}.", "name": named or f"{key}단계", "meta": {}, "kids": rs, "id": None})
        else:
            top.extend(rs)

    def set_level(n, lv):
        n["level"] = min(MAX_LEVEL, lv)
        if n["id"] and len(id_nums(n["id"])) == 1 and lv > 1:
            n["number"] = str(id_nums(n["id"])[0])   # 번호 하나짜리 작업을 하위로 연결한 경우: '7.' 이 아니라 '7' (맨 위 레벨만 끝에 점)
        for k in n["kids"]:
            set_level(k, lv + 1)

    for n in top:
        set_level(n, 1)
    return top


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n["kids"])


def _span(n: dict) -> tuple[dt.date | None, dt.date | None]:
    """노드의 기간. 하위 작업이 있으면 그들의 가장 빠른 시작 ~ 가장 늦은 종료, 없으면 자기 날짜."""
    pool = [x for x in _walk(n["kids"]) if not x["kids"]] or [n]
    starts = [to_date(x["meta"].get("start")) for x in pool if to_date(x["meta"].get("start"))]
    ends = [to_date(x["meta"].get("due")) for x in pool if to_date(x["meta"].get("due"))]
    return (min(starts) if starts else None), (max(ends) if ends else None)


walk, span_of = _walk, _span   # 현황(dashboard)도 같은 트리·기간 계산을 쓴다


def _months(spans) -> list[tuple[int, int]]:
    dates = [d for s in spans for d in s if d]
    if not dates:
        return []
    y, m = min(dates).year, min(dates).month
    out = []
    while (y, m) <= (max(dates).year, max(dates).month) and len(out) < MAX_MONTHS:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _half(y: int, m: int, second: bool) -> tuple[dt.date, dt.date]:
    """한 달의 앞 반(1~15일) 또는 뒤 반(16일~말일)."""
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).day
    return (dt.date(y, m, 16), dt.date(y, m, last)) if second else (dt.date(y, m, 1), dt.date(y, m, 15))


def file_name(project: str, version: str, day: dt.date) -> str:
    """<프로젝트명>_WBS_<버전>_<월>_<일>.xlsx. 버전에서 파일 이름에 못 쓰는 글자·공백은 뺀다."""
    ver = re.sub(r'[\\/:*?"<>|\s]', "", version or "") or "0.0.1"
    return f"{project}_WBS_{ver}_{day.month:02d}_{day.day:02d}.xlsx"


# 만들기. opts: version, writer, approver, change, phases(이름 목록). 반환: {"path", "revisions", "tasks"}.
# 읽기 전용 입력(p 의 노트)에서 값을 만들고 out_path 에 쓰기만 한다.
def build(cfg: dict, p: Project, out_path: Path, opts: dict, today: dt.date, prev_file: Path | None = None) -> dict:
    if not available():
        raise SystemExit("엑셀 파일을 만들려면 openpyxl 이 필요해요. 화면의 '설치' 버튼을 누르거나  pip install openpyxl  을 실행하세요.")
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as L

    tasks = p.tasks()
    if not tasks:
        raise SystemExit("WBS 작업이 없어요. 먼저 '일정과 업무'에서 작업을 등록하세요.")
    roots = build_tree(tasks, list(opts.get("phases") or []))
    flat = list(_walk(roots))
    spans = {id(n): _span(n) for n in flat}
    months = _months(spans.values())
    title = p.cfg.get("title", p.name)

    thin = Side(style="thin", color="000000")
    solid = lambda c: PatternFill("solid", start_color=c, end_color=c)  # noqa: E731
    font = lambda **k: Font(name="맑은 고딕", size=k.pop("size", 11), **k)  # noqa: E731
    vmid = Alignment(vertical="center")
    wb = Workbook()

    # ===== 개정이력 시트 =====
    ws = wb.active
    ws.title = SHEET_REV
    rows = _read_revisions(prev_file) if prev_file else []
    if not rows:   # 처음 만드는 경우: 확정된 변경 결정으로 이력을 채운다 (버전 칸은 비움)
        rows = [[date_text(d), "", "", who, what] for d, who, what in confirmed_changes(p)]
    mine = [date_text(today), opts["version"], opts.get("writer") or "", opts.get("approver") or "", opts.get("change") or ""]
    if rows and str(rows[-1][1]) == mine[1] and str(rows[-1][0]) == mine[0]:
        rows.pop()   # 같은 버전을 같은 날 다시 만들면 그 줄을 바꾼다 (줄이 늘지 않게)
    rows.append(mine)
    ws.merge_cells("B2:F2")
    ws["B2"] = f"WBS ({title})"
    ws["B2"].font = font(size=22, bold=True)
    ws["B2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 36
    for c, h in zip("BCDEF", ["날짜", "버전", "작성자", "승인자", "내 용"]):
        cell = ws[f"{c}4"]
        cell.value, cell.font, cell.fill = h, font(color="FFFFFF", bold=True), solid("000000")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for r, row in enumerate(rows, 5):
        for c, v in zip("BCDEF", row):
            cell = ws[f"{c}{r}"]
            cell.value = "" if v is None else str(v)   # 날짜·버전도 글자 (2025.10.24 · 0.0.11)
            cell.font = font(size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=(c == "F"))
    for i, (color, name) in enumerate(LEGEND):   # 색상 범례 I4:J9
        ws[f"I{4 + i}"].fill = solid(color) if color else PatternFill()
        ws[f"J{4 + i}"] = name
        ws[f"J{4 + i}"].font = font(size=10)
    for col, w in zip("ABCDEF", (13, 11.4, 10.2, 10.9, 12.2, 51.4)):
        ws.column_dimensions[col].width = w

    # ===== WBS 시트 =====
    year = min((d.year for s in spans.values() for d in s if d), default=today.year)
    wsw = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "", f"{p.name}_WBS_{year}")[:31])
    g0 = 9                                   # 간트 첫 열 (I)
    link_col = g0 + 2 * len(months)          # 노션 링크 열 (간트 바로 뒤, 7개월이면 W)
    wsw.sheet_view.zoomScale = 80
    blue, gantt_blue = solid("96ACE4"), solid("A0B4E6")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    for rng, text, fill in (("A1:D2", "작업명", None), ("E1:E2", "시작일", None), ("F1:F2", "종료일", None), ("G1:G2", "진행율", blue), ("H1:H2", "비고", blue),
                            (f"{L(link_col)}1:{L(link_col)}2", "노션 링크", None)):
        wsw.merge_cells(rng)
        first = rng.split(":")[0]
        wsw[first] = text
        for row in wsw[rng]:
            for cell in row:
                cell.font, cell.border = font(), box
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if fill:
                    cell.fill = fill
    for i, (y, m) in enumerate(months):      # 간트 머리: 1행 월(왼쪽 칸에만, 병합 안 함), 2행 12주/34주
        for k, wk in enumerate(("12주", "34주")):
            for r in (1, 2):
                cell = wsw.cell(r, g0 + 2 * i + k)
                cell.font, cell.fill, cell.border = font(size=9), gantt_blue, box
                cell.alignment = Alignment(horizontal="center", vertical="center")
            wsw.cell(2, g0 + 2 * i + k, wk)
        wsw.cell(1, g0 + 2 * i, f"{m}월")

    # 행 번호 정하기 → 자식 행을 알아야 상위 노드의 평균 수식을 만들 수 있다
    for r, n in enumerate(flat, 3):
        n["row"] = r
    last_row = 2 + len(flat)
    for n in flat:
        r, lv = n["row"], n["level"]
        start, end = spans[id(n)]
        meta = n["meta"]
        name_cell = wsw.cell(r, lv, f"{n['number']} {n['name']}")
        name_cell.font, name_cell.alignment = font(), vmid
        sc, ec, pc = wsw.cell(r, 5, start), wsw.cell(r, 6, end), wsw.cell(r, 7)
        for c in (sc, ec):
            c.number_format = "mm-dd-yy"
        if n["kids"]:   # 상위 레벨: 바로 아래 자식 칸의 평균 (이어진 칸이면 범위, 아니면 콤마로 나열)
            rr = [k["row"] for k in n["kids"]]
            pc.value = f"=AVERAGE(G{rr[0]}:G{rr[-1]})" if len(rr) > 1 and rr == list(range(rr[0], rr[0] + len(rr))) else "=AVERAGE(" + ",".join(f"G{x}" for x in rr) + ")"
        else:
            pc.value = round(progress_of(meta), 4)
        pc.number_format = "0%"
        remark = "; ".join(x for x in [
            (f"산출물: {meta['deliverable']}" if meta.get("deliverable") else ""), (f"근거: {meta['clause']}" if meta.get("clause") else ""),
            (f"선행: {', '.join(unlink(x) for x in meta['depends_on'])}" if meta.get("depends_on") else ""),
            (f"담당: {meta['owner']}" if meta.get("owner") else "")] if x)
        hc = wsw.cell(r, 8, remark or None)
        hc.alignment = Alignment(vertical="center", wrap_text=True)
        url = str(meta.get("link") or meta.get("notion") or "").strip()
        lc = wsw.cell(r, link_col)
        if url:
            lc.value, lc.hyperlink = url, url
            lc.alignment = Alignment(vertical="center", wrap_text=True)
            wsw.row_dimensions[r].height = 49.5   # 링크가 있는 행만 높게 (원본 양식)
        else:
            wsw.row_dimensions[r].height = ROW_HEIGHT   # 비고가 길어도 엑셀이 줄바꿈에 맞춰 키우지 않게 고정 (안 그러면 33 등으로 제각각)
        for c in (sc, ec, pc, hc, lc):
            c.font = font(color=("0563C1" if c is lc and url else "000000"), underline=("single" if c is lc and url else None))
            if c is not hc and c is not lc:
                c.alignment = vmid
        for c in (5, 6, 7):
            wsw.cell(r, c).border = box
        # 간트: 날짜가 걸친 반달 칸을 레벨 색으로 칠한다
        for i, (y, m) in enumerate(months):
            for k in (0, 1):
                cell = wsw.cell(r, g0 + 2 * i + k)
                cell.border = box
                a, b = _half(y, m, bool(k))
                if start and end and start <= b and end >= a:
                    cell.fill = solid(LEVEL_FILL[lv])
        lc.border = box
        # A~D 칸 테두리: 박스 하나처럼 (왼쪽=A, 오른쪽=D, L1 행은 위쪽 선, 마지막 줄은 아래쪽 선)
        for c in (1, 2, 3, 4):
            wsw.cell(r, c).border = Border(left=thin if c == 1 else None, right=thin if c == 4 else None,
                                           top=thin if lv == 1 else None, bottom=thin if r == last_row else None)
    # 조건부서식 (진행율 칸): 우선순위 순서. 경과율 = (오늘−시작)/(종료−시작+1) → 하루짜리 작업도 0 으로 나누지 않는다.
    el = "(TODAY()-E3)/(F3-E3+1)"
    rng = f"G3:G{last_row}"
    rules = [("FF0000", "AND(G3<1,F3<TODAY())"), ("FFB689", f"AND(G3<1,G3<={el}/3,F3>=TODAY())"), ("FFF7CC", f"AND(G3<1,G3<={el}/2,F3>=TODAY())"),
             ("BAFF1A", "G3=1"), ("42C7F1", "AND(E3<=TODAY(),TODAY()<=F3)")]
    for color, formula in rules:
        wsw.conditional_formatting.add(rng, FormulaRule(formula=[formula], fill=solid(color), stopIfTrue=True))
    for c, w in zip(range(1, 9), (5, 5, 5, 46, 14, 14, 8, 34)):   # 시작일·종료일: 서식 mm-dd-yy 는 PC 의 날짜 형식(예: 2026-10-10)으로 보이므로 넉넉히 (좁으면 ####)
        wsw.column_dimensions[L(c)].width = w
    for i in range(len(months) * 2):
        wsw.column_dimensions[L(g0 + i)].width = 7.5   # 월 칸(주 열) 너비. 머리의 "12주/34주"가 겹치지 않을 만큼
    wsw.column_dimensions[L(link_col)].width = 33.13   # 노션 링크 열 너비
    wb.active = 1
    wb.calculation.fullCalcOnLoad = True   # 열 때 평균 수식을 계산 (저장된 값이 없으므로)
    wb.properties.creator = opts.get("writer") or "GAILAB Work Automation"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return {"path": str(out_path), "revisions": len(rows), "tasks": sum(1 for n in flat if n["kind"] == "task")}


# 노드의 진행율(%): 가장 아래 작업은 자기 값, 위쪽은 바로 아래 자식 값의 평균 (엑셀의 AVERAGE 수식과 같은 계산).
def _pct(n: dict) -> float:
    return sum(_pct(k) for k in n["kids"]) / len(n["kids"]) if n["kids"] else 100 * core.task_progress(n["meta"])


# 일정과 업무 화면용 WBS 정보: 단계 이름 목록 + 트리 순서의 줄 목록(레벨·번호·진행율·상위 연결). 엑셀과 같은 build_tree 규칙을 쓴다.
def view(p: Project, files_dir) -> dict:
    tasks = p.tasks()
    phases = load_phases(p, Path(files_dir) / p.name)
    parents = resolve_parents(tasks)
    rows = [{"kind": n["kind"], "id": n["id"], "level": n["level"], "number": n["number"], "title": n["name"], "progress": round(_pct(n)),
             "has_kids": bool(n["kids"]), "parent": parents.get(n["id"]) if n["id"] else None,
             "parent_set": bool(n["id"] and explicit_parent(n["id"], n["meta"], tasks))} for n in _walk(build_tree(tasks, phases))]
    return {"phases": phases, "rows": rows, "leaves": [r["id"] for r in rows if r["id"] and not r["has_kids"]]}
