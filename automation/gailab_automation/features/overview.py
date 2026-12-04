"""옵시디언 지식 최신화: 프로젝트마다 `00_현황.md`, 볼트 맨 위에 `00_전체현황.md`를 일봄이 다시 쓴다.

옵시디언에서 볼트를 열면 이 두 노트가 맨 위에 보이고, 지금 기준(확정된 결정)·확정 전 최신 변경(주제별 최신 후보)·
일정·최근 자료·변경 기록이 한 장에 모인다. 원본은 각 노트([[링크]])이고 이 노트는 그것을 모아 보여 주기만 한다.
- 다시 쓰는 때: 기록을 바꾸는 요청(webapp.act 의 VAULT_WRITES)·메일 자동 가져오기 뒤, 그리고 화면을 볼 때 5분에 한 번.
- 내용이 같으면 파일을 건드리지 않는다(갱신 시각 줄은 비교에서 뺀다) → 옵시디언·공유 폴더에서 괜히 바뀌지 않게.
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from pathlib import Path

from ..domain.vault import DELETED, Project, link, project_status, read_note

OVERVIEW = "00_현황.md"
INDEX = "00_전체현황.md"
RULES = "00_저장규칙.md"
HEAD = "> 일봄이 자동으로 다시 쓰는 노트예요. 여기서 고치면 다음 갱신 때 덮어써요. 고칠 것은 링크된 원본 노트나 일봄 화면에서 고쳐요."
_LAST = {"at": 0.0}
_LOCK = threading.Lock()


def _cell(v) -> str:
    s = " ".join(str(v if v is not None else "").split())
    return s.replace("|", "／")[:120]


def _day(v) -> str:
    return str(v or "")[:10]


def _latest_candidates(p: Project) -> list[tuple[str, dict, int]]:
    """검토 대기 후보를 주제별로 묶어 최신 1건씩 (이름, 머리말, 같은 주제 건수). 최신이 위."""
    groups: dict[str, list[tuple[str, dict]]] = {}
    for name, m, _ in p.pending():
        groups.setdefault(str(m.get("topic") or name), []).append((name, m))
    out = []
    for items in groups.values():
        items.sort(key=lambda x: (_day(x[1].get("created")), x[0]), reverse=True)
        out.append((items[0][0], items[0][1], len(items)))
    out.sort(key=lambda x: (_day(x[1].get("created")), x[0]), reverse=True)
    return out


def project_overview(p: Project, today: dt.date) -> str:
    from ..domain import core
    st = core.status(p, today)
    dec = sorted(p.decisions().items(), key=lambda x: str(x[1].get("confirmed_at") or ""), reverse=True)
    cands = _latest_candidates(p)
    # 메일함에서 가져온 메일(agent 정리가 붙은 원문)은 사내 공유 볼트에 제목도 내보내지 않는다 — 관리자 메일은 공유하지 않는다
    sources = sorted([x for x in p.notes("sources") if not x[1].get("agent")], key=lambda x: str(x[1].get("received") or x[1].get("created") or ""), reverse=True)[:10]
    docs = [(n, m) for n, m, _ in p.notes("documents") if m.get("status") != "superseded"]
    tasks = p.tasks()
    done = sum(1 for m in tasks.values() if m.get("status") == "done")
    log = (p.root / "log.md")
    log_lines = [l for l in log.read_text(encoding="utf-8").splitlines() if l.startswith("- ")][-15:] if log.is_file() else []
    out = [f"# {p.name} 현황", "", HEAD, "",
           f"- 작업 {done}/{len(tasks)} 완료 · 기한 지남 {len(st['overdue'])} · 2주 내 마감 {len(st['soon'])}"
           f" · 확정된 결정 {len(dec)} · 검토 대기 후보 {len(st['pending'])}건(주제 {len(cands)}개)", ""]
    out += ["## 현재 기준 (확정된 결정)", ""]
    if dec:
        out += ["| 결정 | 지금 값 | 이전 값 | 확정일 | 확정자 |", "|---|---|---|---|---|"]
        out += [f"| {link(n)} {_cell(m.get('title'))} | {_cell(m.get('value'))} | {_cell(m.get('previous'))} | {_day(m.get('confirmed_at'))} | {_cell(m.get('confirmed_by'))} |"
                for n, m in dec]
    else:
        out.append("아직 확정된 결정이 없어요. 아래 「확정 전 최신 변경」을 일봄 **검토·확정**에서 확정하면 여기에 올라와요.")
    out += ["", "## 확정 전 최신 변경 (검토 대기 · 주제별 최신 1건)", ""]
    if cands:
        out += ["| 주제 | 지금 | 바뀔 값 | 받은 날 | 같은 주제 | 근거 |", "|---|---|---|---|---|---|"]
        for name, m, n in cands[:40]:
            src = ", ".join(str(s) for s in (m.get("sources") or [])[:2])
            out.append(f"| {link(name)} {_cell(m.get('title'))} | {_cell(m.get('old'))} | **{_cell(m.get('new'))}** | {_day(m.get('created'))} | {n}건 | {src} |")
        if len(cands) > 40:
            out.append(f"\n나머지 주제 {len(cands) - 40}개는 `inbox/` 폴더에 있어요.")
    else:
        out.append("검토 대기 중인 변경이 없어요.")
    out += ["", "## 일정", ""]
    rows = [("기한 지남", t, m) for t, m in st["overdue"]] + [("2주 내 마감", t, m) for t, m in st["soon"]]
    out += [f"- {k} {link(t)} {_cell(m.get('name'))} · 기한 {_day(m.get('due'))}{' · ' + _cell(m.get('owner')) if m.get('owner') else ''}" for k, t, m in rows] or ["- 기한이 지났거나 2주 안에 마감인 작업이 없어요."]
    for x in st["mismatch"]:
        out.append(f"- ⚠ {link(x['task'])} 기한 {x['due']} ≠ 결정 값 {x['decision']}")
    out += ["", "## 최근 들어온 자료", ""]
    out += [f"- {_day(m.get('received') or m.get('created'))} {link(n)} · {_cell(m.get('kind'))} · {_cell(m.get('subject') or m.get('title'))}" for n, m, _ in sources] or ["- 아직 들어온 자료가 없어요."]
    if docs:
        out += ["", "## 문서", ""]
        out += [f"- {link(n)} · {_cell(m.get('status'))} · {_day(m.get('created'))}" for n, m in docs[-15:]]
    out += ["", "## 최근 변경 기록", ""] + (log_lines or ["- 기록이 없어요."]) + [""]
    return "\n".join(out)


def _write(path: Path, meta: dict, body: str) -> bool:
    """내용이 바뀌었을 때만 쓴다 (updated 는 비교에서 뺀다)."""
    if path.is_file():
        try:
            old_meta, old_body = read_note(path)
            if old_body.strip() == body.strip() and {k: v for k, v in (old_meta or {}).items() if k != "updated"} == {k: v for k, v in meta.items() if k != "updated"}:
                return False
        except Exception:
            pass
    from ..domain.vault import write_note
    write_note(path, meta, body)
    return True


def write_project(cfg: dict, name: str, today: dt.date | None = None) -> bool:
    today = today or dt.date.today()
    p = Project(Path(cfg["vault_dir"]), name, cfg)
    if not p.root.is_dir() or project_status(p.root) == DELETED:
        return False
    meta = {"type": "overview", "project": name, "updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    return _write(p.root / OVERVIEW, meta, project_overview(p, today))


def write_index(cfg: dict, today: dt.date | None = None) -> bool:
    from ..domain import core
    today = today or dt.date.today()
    rows = []
    for item in core.all_projects(cfg):
        p = Project(Path(cfg["vault_dir"]), item["name"], cfg)
        if not p.root.is_dir() or item.get("status") == "deleted":
            continue
        st = core.status(p, today)
        dec = p.decisions()
        last = max((str(m.get("confirmed_at") or "") for m in dec.values()), default="")
        rows.append(f"| [[{item['name']}/00_현황\\|{_cell(item['name'])}]] | {_cell(item.get('role'))} | {_cell(item.get('status'))} | {len(dec)} | {_day(last)} | {len(st['pending'])} | {len(st['overdue'])} |")
    body = "\n".join(["# 일봄 전체 현황", "", HEAD, "",
                      "| 프로젝트 | 우리 역할 | 상태 | 확정된 결정 | 마지막 확정 | 검토 대기 | 기한 지남 |", "|---|---|---|---|---|---|---|", *rows, ""])
    meta = {"type": "overview-index", "updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    rules = _write(Path(cfg["vault_dir"]) / RULES, {"type": "rules"}, core.storage_rules())
    return _write(Path(cfg["vault_dir"]) / INDEX, meta, body) or rules


def refresh(cfg: dict, project: str | None = None, today: dt.date | None = None) -> None:
    """기록이 바뀐 뒤 부른다. 실패해도 원래 요청은 그대로 성공해야 하므로 예외를 삼킨다."""
    try:
        with _LOCK:
            if project:
                write_project(cfg, project, today)
            write_index(cfg, today)
    except Exception:
        pass


def refresh_all(cfg: dict, today: dt.date | None = None, every: float = 300) -> int:
    """모든 프로젝트를 다시 쓴다(내용이 바뀐 것만 실제로 씀). every 초 안에 이미 했으면 건너뛴다. 바뀐 노트 수."""
    from ..domain import core
    if time.time() - _LAST["at"] < every:
        return 0
    _LAST["at"] = time.time()
    n = 0
    try:
        with _LOCK:
            for item in core.all_projects(cfg):
                n += write_project(cfg, item["name"], today)
            n += write_index(cfg, today)
    except Exception:
        pass
    return n
