"""AI 질문하기가 '실행해 줘' 요청을 처리하는 기능 목록 — 작업 등록·수정·삭제.

흐름 (사람이 누르기 전에는 아무것도 바뀌지 않는다):
  1. 사용자가 "WBS-2.3 등록해 줘"라고 말한다.
  2. AI 가 propose_action(action, params) 도구를 부른다 → prepare() 가 빠진 정보(missing)·잘못된 값(invalid)을 알려 주거나,
     문제가 없으면 '이렇게 실행해요' 미리보기(ready)를 돌려준다.
  3. 빠진 정보가 있으면 AI 가 사용자에게 되묻고, 받은 값을 합쳐 다시 propose_action 을 부른다.
  4. ready 가 되면 대화창에 실행 카드가 뜨고, 사용자가 **실행**을 눌러야 execute() 가 돈다 (화면의 일반 버튼과 같은 core 함수를 쓴다).
AI 가 직접 실행하는 길은 없다. 변경 확정·반려, 제출본 확정, 설정 변경은 이 목록에 없다 (담당자가 화면에서 한다).
"""
from __future__ import annotations

import datetime as dt
import re

from ..domain import core, wbs_tree
from ..domain.vault import Project

STATUS = {"todo": "시작 전", "in_progress": "진행 중", "done": "완료"}
STATUS_ALIAS = {"시작전": "todo", "시작 전": "todo", "대기": "todo", "할일": "todo", "todo": "todo", "진행중": "in_progress", "진행 중": "in_progress", "진행": "in_progress",
                "in_progress": "in_progress", "작업중": "in_progress", "완료": "done", "끝": "done", "done": "done", "종료": "done"}

# 기능 목록: action 이름 → 라벨·인자. (이름, 설명, 필수 여부). AI 지시문과 도구 설명에 그대로 쓰인다.
ACTIONS: dict[str, dict] = {
    "add_task": {"label": "작업 등록", "params": [
        ("name", "작업 이름", True), ("id", "작업 번호 (예: WBS-2.3, 비우면 자동)", False), ("owner", "담당 (여러 명은 쉼표)", False),
        ("start", "시작일 (YYYY-MM-DD)", False), ("due", "기한 (YYYY-MM-DD)", False), ("parent", "상위 작업 번호", False)]},
    "set_status": {"label": "작업 상태 변경", "params": [("id", "작업 번호", True), ("status", "상태 (시작 전 / 진행 중 / 완료)", True)]},
    "set_owner": {"label": "작업 담당 변경", "params": [("id", "작업 번호", True), ("owner", "새 담당 (비우려면 '미정')", True)]},
    "set_dates": {"label": "작업 기간 변경", "params": [("id", "작업 번호", True), ("start", "시작일 (YYYY-MM-DD)", False), ("due", "기한 (YYYY-MM-DD)", False)]},
    "set_progress": {"label": "작업 진행률 변경", "params": [("id", "작업 번호", True), ("percent", "진행률 (0~100)", True)]},
    "set_parent": {"label": "상위 작업 연결", "params": [("id", "작업 번호", True), ("parent", "상위 작업 번호 (자동으로 되돌리려면 '자동')", True)]},
    "delete_task": {"label": "작업 삭제", "params": [("id", "작업 번호", True), ("with_children", "하위 작업도 함께 삭제할지 (true/false)", False),
                                                    ("exclude_github", "GitHub 후보에서도 제외할지 (true/false)", False)]},
}
DESTRUCTIVE = {"delete_task"}


# AI 지시문·도구 설명에 넣을 목록. 예: '- add_task (작업 등록): name*, id, owner, start, due, parent'
def describe() -> str:
    lines = []
    for a, d in ACTIONS.items():
        lines.append(f"- {a} ({d['label']}): " + ", ".join(f"{n}{'*' if req else ''}={desc}" for n, desc, req in d["params"]))
    return "\n".join(lines)


# ---------------- 값 정리 ----------------
# 사람이 쓰는 번호를 작업 번호로. 예: 'WBS2.3' · 'wbs 2.3' · '2.3' → 'WBS-2.3', 'API-1' 은 그대로
def norm_id(s) -> str:
    s = str(s or "").strip()
    m = re.fullmatch(r"(?i)wbs[\s_-]*(\d[\d.]*)", s) or re.fullmatch(r"(\d[\d.]*)", s)
    return f"WBS-{m.group(1).rstrip('.')}" if m else s


# 있는 작업 번호로 찾는다 (정리한 번호 → 입력 그대로 순서). 없으면 None.
def find_id(p: Project, s) -> str | None:
    tasks = p.tasks()
    for c in (norm_id(s), str(s or "").strip()):
        if c in tasks:
            return c
    return None


def _date(v, label: str) -> str:
    v = str(v or "").strip()
    if v in ("", "미정", "없음"):
        return ""
    m = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", v)
    try:
        if not m:
            raise ValueError
        return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        raise SystemExit(f"{label} '{v}'을(를) 날짜로 읽지 못했어요. YYYY-MM-DD 형식(예: 2026-10-21)으로 알려 주세요.") from None


def _bool(v):
    if isinstance(v, bool) or v is None:
        return v
    s = str(v).strip().lower()
    return True if s in ("true", "1", "yes", "y", "예", "네", "함께", "같이") else False if s in ("false", "0", "no", "n", "아니오", "아니요", "남겨") else None


def _provided(params: dict, key: str) -> bool:
    return key in params and params[key] is not None and str(params[key]).strip() != ""


# ---------------- 준비(점검 + 미리보기) ----------------
# 반환 status: missing(빠진 정보) · invalid(값이 잘못됨) · ready(실행 카드를 띄워도 됨)
# 예: prepare(p,'add_task',{'id':'WBS2.3'}) → {'status':'missing','missing':[{'name':'name','label':'작업 이름'}], 'params':{'id':'WBS-2.3'}}
def prepare(cfg, p: Project, action: str, params: dict | None) -> dict:
    spec = ACTIONS.get(action)
    if not spec:
        return {"status": "invalid", "error": f"'{action}'은(는) 실행할 수 없는 기능이에요.", "actions": list(ACTIONS)}
    raw = {k: v for k, v in (params or {}).items() if k in {n for n, _, _ in spec["params"]}}
    try:
        return _prepare(cfg, p, action, spec, raw)
    except SystemExit as e:
        return {"status": "invalid", "action": action, "label": spec["label"], "error": str(e), "params": raw}


def _missing(spec, raw: dict, names: list[str], extra: dict | None = None) -> dict:
    label = {n: d for n, d, _ in spec["params"]}
    return {"status": "missing", "label": spec["label"], "params": raw,
            "missing": [{"name": n, "label": (extra or {}).get(n) or label.get(n, n)} for n in names]}


def _prepare(cfg, p: Project, action: str, spec: dict, raw: dict) -> dict:
    tasks = p.tasks()
    out: dict = {}
    warn: list[str] = []
    need = [n for n, _, req in spec["params"] if req and not _provided(raw, n)]
    # 번호가 필요한 기능은 번호를 먼저 정리·확인한다 (없는 번호면 어떤 작업이 있는지 알려 줌)
    if action != "add_task" and _provided(raw, "id"):
        tid = find_id(p, raw["id"])
        if not tid:
            near = ", ".join(sorted(tasks)[:12])
            raise SystemExit(f"'{raw['id']}' 작업을 찾지 못했어요. 있는 작업 번호 예: {near}")
        out["id"] = tid

    if action == "add_task":
        if _provided(raw, "id"):
            tid = norm_id(raw["id"])
            if not core.TASK_ID_OK.match(tid):
                raise SystemExit("작업 번호는 글자·숫자와 . _ - 만 쓸 수 있고 30자 이내여야 해요. (예: WBS-5, WBS-2.3)")
            if tid in tasks:
                raise SystemExit(f"'{tid}' 번호의 작업이 이미 있어요 ({tasks[tid].get('name')}). 다른 번호로 할지, 그 작업을 고칠지 알려 주세요.")
            out["id"] = tid
        if _provided(raw, "name"):
            out["name"] = str(raw["name"]).strip()
        if _provided(raw, "owner"):
            out["owner"] = "" if str(raw["owner"]).strip() in ("미정", "없음") else str(raw["owner"]).strip()
        for k, lb in (("start", "시작일"), ("due", "기한")):
            if _provided(raw, k):
                out[k] = _date(raw[k], lb)
        if _provided(raw, "parent"):
            par = find_id(p, raw["parent"])
            if not par:
                raise SystemExit(f"상위 작업 '{raw['parent']}'을(를) 찾지 못했어요.")
            if wbs_tree.depth_of(par, wbs_tree.resolve_parents(tasks)) + 1 > wbs_tree.MAX_DEPTH:
                raise SystemExit(f"WBS는 {wbs_tree.MAX_DEPTH}단계까지만 만들 수 있어요. 더 위쪽 작업을 상위로 골라 주세요.")
            out["parent"] = par
        if need:
            return _missing(spec, out, need)
        if out.get("start") and out.get("due") and out["start"] > out["due"]:
            raise SystemExit("시작일이 기한보다 늦어요. 날짜를 다시 알려 주세요.")
        if (dup := core.similar_task(p, out["name"])):
            warn.append(f"이름이 비슷한 작업 {dup[0]} '{dup[1]}'이(가) 이미 있어요. 그래도 등록하려면 실행을 누르세요.")
        shown = out.get("id") or "(번호 자동)"
        bits = [f"담당 {out['owner']}"] if out.get("owner") else []
        if out.get("start") or out.get("due"):
            bits.append(f"기간 {out.get('start') or '미정'} ~ {out.get('due') or '미정'}")
        if out.get("parent"):
            bits.append(f"상위 {out['parent']}")
        preview = f"작업 {shown} '{out['name']}'을(를) 등록합니다" + (f" ({', '.join(bits)})" if bits else "")

    elif action == "set_status":
        if _provided(raw, "status"):
            st = STATUS_ALIAS.get(str(raw["status"]).strip().lower()) or STATUS_ALIAS.get(str(raw["status"]).strip())
            if not st:
                raise SystemExit("상태는 '시작 전', '진행 중', '완료' 중 하나로 알려 주세요.")
            out["status"] = st
        if need:
            return _missing(spec, out, need)
        preview = f"{out['id']} '{tasks[out['id']].get('name')}' 상태를 {STATUS[tasks[out['id']]['status']]} → {STATUS[out['status']]}(으)로 바꿉니다" + (" (진행률도 100%가 돼요)" if out["status"] == "done" else "")

    elif action == "set_owner":
        if _provided(raw, "owner"):
            out["owner"] = "" if str(raw["owner"]).strip() in ("미정", "없음") else str(raw["owner"]).strip()
        if need:
            return _missing(spec, out, need)
        preview = f"{out['id']} '{tasks[out['id']].get('name')}' 담당을 {tasks[out['id']].get('owner') or '미정'} → {out['owner'] or '미정'}(으)로 바꿉니다"

    elif action == "set_dates":
        for k, lb in (("start", "시작일"), ("due", "기한")):
            if k in raw and raw[k] is not None:
                out[k] = _date(raw[k], lb)
        if "id" in out and not ("start" in out or "due" in out):
            return _missing(spec, out, ["start 또는 due"], {"start 또는 due": "바꿀 시작일이나 기한"})
        if need:
            return _missing(spec, out, need)
        cur = tasks[out["id"]]
        s2, d2 = out.get("start", str(cur.get("start") or "")), out.get("due", str(cur.get("due") or ""))
        if s2 and d2 and s2 > d2:
            raise SystemExit("시작일이 기한보다 늦어요. 날짜를 다시 알려 주세요.")
        preview = f"{out['id']} '{cur.get('name')}' 기간을 {s2 or '미정'} ~ {d2 or '미정'}(으)로 바꿉니다"

    elif action == "set_progress":
        if _provided(raw, "percent"):
            try:
                pc = int(float(str(raw["percent"]).strip().rstrip("%")))
            except ValueError:
                raise SystemExit("진행률은 0~100 사이 숫자로 알려 주세요.") from None
            if not 0 <= pc <= 100:
                raise SystemExit("진행률은 0~100 사이 숫자로 알려 주세요.")
            out["percent"] = pc
        if need:
            return _missing(spec, out, need)
        kids = [t for t, par in wbs_tree.resolve_parents(tasks).items() if par == out["id"]]
        if kids:
            raise SystemExit(f"{out['id']}에는 하위 작업이 있어서 진행률을 직접 바꿀 수 없어요 (하위 작업의 평균으로 계산돼요). 하위 작업의 진행률을 알려 주세요.")
        preview = f"{out['id']} '{tasks[out['id']].get('name')}' 진행률을 {round(core.task_progress(tasks[out['id']]) * 100)}% → {out['percent']}%로 바꿉니다" + (" (완료로 바뀌어요)" if out["percent"] == 100 else "")

    elif action == "set_parent":
        if _provided(raw, "parent"):
            v = str(raw["parent"]).strip()
            if v in ("자동", "없음", "맨 위", "맨위"):
                out["parent"] = ""
            else:
                par = find_id(p, v)
                if not par:
                    raise SystemExit(f"상위 작업 '{v}'을(를) 찾지 못했어요.")
                out["parent"] = par
        if need:
            return _missing(spec, out, need)
        # 고리·깊이 점검은 실제와 같은 규칙으로 미리 해 본다 (실행 때 막히지 않도록)
        _check_parent(p, out["id"], out["parent"])
        preview = f"{out['id']} '{tasks[out['id']].get('name')}' 상위 작업을 {out['parent'] or '자동(번호로 판단)'}(으)로 연결합니다"

    elif action == "delete_task":
        kids = sorted(wbs_tree.descendants(out["id"], wbs_tree.resolve_parents(tasks))) if "id" in out else []
        gh = isinstance(tasks.get(out.get("id", ""), {}).get("github"), dict)
        if "with_children" in raw and _bool(raw["with_children"]) is not None:
            out["with_children"] = _bool(raw["with_children"])
        if "exclude_github" in raw and _bool(raw["exclude_github"]) is not None:
            out["exclude_github"] = _bool(raw["exclude_github"])
        if need:
            return _missing(spec, out, need)
        ask = []
        if kids and "with_children" not in out:
            ask.append("with_children")
        if gh and "exclude_github" not in out:
            ask.append("exclude_github")
        if ask:
            return _missing(spec, out, ask, {"with_children": f"하위 작업 {len(kids)}건({', '.join(kids[:5])}{'…' if len(kids) > 5 else ''})도 함께 삭제할지, 이 작업만 지울지",
                                            "exclude_github": "GitHub에서 가져온 작업이에요. GitHub 후보에서도 제외해 다시 후보로 안 나오게 할지"})
        out.setdefault("with_children", False)
        out.setdefault("exclude_github", False)
        targets = [out["id"]] + (kids if out["with_children"] else [])
        warn.append("삭제하면 되돌릴 수 없어요." + (" 동기화를 켜 두었다면 드라이브·팀원 PC에서도 지워져요." if (cfg.get("drive") or {}).get("vault_sync") else ""))
        if kids and not out["with_children"]:
            warn.append(f"하위 작업 {len(kids)}건은 남고, 번호로 상위가 자동 판단돼요.")
        preview = f"작업 {', '.join(targets)}을(를) 삭제합니다" + (" (GitHub 후보에서도 제외)" if out["exclude_github"] and gh else "")

    changes, undo = _changes(tasks, action, out)
    return {"status": "ready", "action": action, "label": spec["label"], "params": out, "preview": preview, "warnings": warn, "destructive": action in DESTRUCTIVE,
            "changes": changes, "undo": undo}


# 실행 카드의 「지금 → 바뀐 뒤」 표와 「되돌리기」(실행한 뒤 사람이 누르면 이 순서대로 다시 실행). 작업 등록·삭제는 되돌리기가 없다.
def _changes(tasks: dict, action: str, out: dict) -> tuple[list[dict], list[dict]]:
    row = lambda item, before, after: {"item": item, "before": before, "after": after}
    if action == "add_task":
        bits = [("작업명", out.get("name")), ("번호", out.get("id") or "(자동)"), ("담당", out.get("owner")), ("시작", out.get("start")), ("기한", out.get("due")), ("상위 작업", out.get("parent"))]
        return [row(k, "없음", v) for k, v in bits if v], []
    if action not in ("set_status", "set_owner", "set_dates", "set_progress", "set_parent") or out.get("id") not in tasks:
        return [], []
    tid, m = out["id"], tasks[out["id"]]
    st0, pc0 = m.get("status") or "todo", round(core.task_progress(m) * 100)
    leaf = not any(par == tid for par in wbs_tree.resolve_parents(tasks).values())
    back = [{"action": "set_status", "params": {"id": tid, "status": st0}}] + ([{"action": "set_progress", "params": {"id": tid, "percent": pc0}}] if leaf else [])
    if action == "set_status":
        ch = [row("상태", STATUS.get(st0, st0), STATUS.get(out["status"], out["status"]))]
        if out["status"] == "done" and pc0 != 100:
            ch.append(row("진행률", f"{pc0}%", "100%"))
        return ch, back
    if action == "set_progress":
        pc = out["percent"]
        st = "done" if pc >= 100 else "in_progress" if pc > 0 and st0 == "todo" else "todo" if pc == 0 and st0 == "done" else st0
        return [row("진행률", f"{pc0}%", f"{pc}%")] + ([row("상태", STATUS.get(st0, st0), STATUS.get(st, st))] if st != st0 else []), back
    if action == "set_owner":
        o0 = str(m.get("owner") or "")
        return [row("담당", o0 or "미정", out["owner"] or "미정")], [{"action": "set_owner", "params": {"id": tid, "owner": o0 or "미정"}}]
    if action == "set_dates":
        s0, d0 = str(m.get("start") or ""), str(m.get("due") or "")
        ch = [row(lb, old or "미정", out[k] or "미정") for k, lb, old in (("start", "시작", s0), ("due", "기한", d0)) if k in out and out[k] != old]
        return ch, [{"action": "set_dates", "params": {"id": tid, "start": s0, "due": d0}}]
    par0 = wbs_tree.explicit_parent(tid, m, tasks)
    now = wbs_tree.resolve_parents(tasks).get(tid)
    return [row("상위 작업", par0 or f"자동 · {now or '맨 위'}", out["parent"] or "자동(번호로 판단)")], [{"action": "set_parent", "params": {"id": tid, "parent": par0 or "자동"}}]


def _check_parent(p: Project, tid: str, parent: str) -> None:
    tasks = p.tasks()
    if not parent:
        return
    if parent == tid:
        raise SystemExit("자기 자신 아래에는 둘 수 없어요.")
    if parent in wbs_tree.descendants(tid, wbs_tree.resolve_parents(tasks)):
        raise SystemExit(f"'{parent}'은(는) 이 작업의 하위 작업이라 상위로 둘 수 없어요.")
    trial = {t: dict(m) for t, m in tasks.items()}
    trial[tid]["parent"] = core.link(parent)
    parents = wbs_tree.resolve_parents(trial)
    if parents[tid] != parent or max(wbs_tree.depth_of(t, parents) for t in trial) > wbs_tree.MAX_DEPTH:
        raise SystemExit(f"이렇게 연결하면 서로를 가리키거나 {wbs_tree.MAX_DEPTH}단계를 넘어요.")


# ---------------- 실행 ----------------
# 사용자가 카드의 실행을 눌렀을 때만 부른다. 다시 점검(prepare)해서 ready 가 아니면 실행하지 않는다. 반환: 알림 문장.
def execute(cfg, p: Project, action: str, params: dict | None, by: str, today: dt.date) -> str:
    if not (by or "").strip():
        raise SystemExit("실행하는 사람 이름이 필요해요.")
    r = prepare(cfg, p, action, params)
    if r["status"] == "missing":
        raise SystemExit("필요한 정보가 아직 부족해요: " + ", ".join(m["label"] for m in r["missing"]))
    if r["status"] != "ready":
        raise SystemExit(r.get("error") or "실행할 수 없어요.")
    a = r["params"]
    tid = a.get("id", "")
    if action == "add_task":
        new = core.add_task(cfg, p, a["name"], by, today, a.get("owner", ""), a.get("start", ""), a.get("due", ""), tid, "", force=True, parent=a.get("parent", ""))
        return f"작업 {new} 등록: {a['name']}"
    if action == "set_status":
        core.set_task_status(p, tid, a["status"], by, today)
        return f"{tid} 상태 변경: {STATUS[a['status']]}"
    if action == "set_owner":
        return f"{tid} 담당 변경: {core.set_task_owner(p, tid, a['owner'], by, today) or '미정'}"
    if action == "set_dates":
        cur = p.tasks()[tid]   # 말하지 않은 쪽(시작일 또는 기한)은 지금 값을 그대로 둔다
        return core.set_task_dates(cfg, p, tid, a.get("start", str(cur.get("start") or "")), a.get("due", str(cur.get("due") or "")), by, today)
    if action == "set_progress":
        return f"{tid} 진행률 변경: {core.set_task_progress(p, tid, a['percent'], by, today)}%"
    if action == "set_parent":
        return core.set_task_parent(p, tid, a["parent"], by, today)
    if action == "delete_task":
        return core.delete_task(p, tid, by, today, a["with_children"], a["exclude_github"])
    raise SystemExit("실행할 수 없는 기능이에요.")
