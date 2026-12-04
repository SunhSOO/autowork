"""업무 흐름: 등록 → 수집 → 검토/확정 → WBS 반영 → 진행 확인 → 문서 작성 → 조회."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

import yaml

from . import extract as ex
from . import wbs_tree
from ..integrations.drive import EXPORTS
from .llm import LLM
from .vault import (CONFLICT_RE, DELETED, PROJECT_INFO, PROJECT_ROLE, PROJECT_STATUS, TRASH_DIR, Project, link, project_role, project_status, read_note, slug,
                    to_date, unlink, write_note)
from .wbs_tree import MAX_DEPTH, depth_of, resolve_parents

# 프로젝트 최상위 폴더 (config.yaml 이 있는 곳).
ROOT = Path(__file__).resolve().parent.parent.parent


# ================= 설정 =================
# 설정 읽기: config.yaml → 상대 경로를 절대 경로로 → 화면에서 저장한 local_settings.yaml 덮어쓰기.
# 테스트는 GAILAB_CONFIG 환경변수로 임시 폴더의 설정을 가리킨다 (실제 데이터를 건드리지 않기 위함).
def load_config(path: str | Path | None = None) -> dict:
    path = Path(path or os.getenv("GAILAB_CONFIG") or ROOT / "config" / "config.yaml")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent.parent if path.parent.name == "config" else path.parent   # config/config.yaml 이면 프로젝트 폴더가 기준 (./vault 등이 여기서 시작)
    for key in ("vault_dir", "files_dir"):
        cfg[key] = str((base / cfg[key]).resolve())
    cfg["_base"] = str(base)
    cfg["_path"] = str(path)
    from ..server import settings

    return settings.apply(cfg)  # 화면에서 저장한 연결 설정(local_settings.yaml) 덮어쓰기


# 프로젝트 하나를 연다. 설정에 없는 이름이면 첫 프로젝트. 폴더는 vault/<이름>/ (없어도 여기서는 만들지 않음).
def project(cfg: dict, name: str | None = None) -> Project:
    names = list(cfg.get("projects", {}))
    name = name or (names[0] if names else None)
    if not name:
        raise SystemExit("config.yaml의 projects에 프로젝트를 추가하세요.")
    return Project(Path(cfg["vault_dir"]), name, {**(cfg["projects"].get(name) or {}), "_key": name})


# config 에 등록된 프로젝트 목록 (시작 화면은 볼트 폴더를 직접 보는 all_projects 를 쓴다).
# 지운 프로젝트(묘비만 남은 것)는 빼고, 상태(active·paused·done)를 함께 준다.
def list_projects(cfg: dict) -> list[dict]:
    gone = deleted_project_names(cfg)
    root = Path(cfg["vault_dir"])
    return [{"name": n, "status": project_status(root / n), "role": project_role(root / n)} for n in cfg.get("projects", {}) if n not in gone]


# ---------------- 시작 화면: 새 프로젝트 만들기 / 기존 프로젝트 들어가기 ----------------
# 프로젝트 이름으로 쓸 수 없는 글자(폴더 이름이 되므로 윈도우 금지 문자와 제어 문자).
BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


# 볼트 안의 프로젝트 폴더 = log.md 나 decisions/tasks 폴더가 있는 것. 팀원이 동기화로 가져온 프로젝트도 여기서 보인다.
# 지운 프로젝트(상태 노트가 'deleted')는 빼고 돌려준다. include_deleted=True 면 함께.
def vault_project_dirs(cfg: dict, include_deleted: bool = False) -> list[Path]:
    """볼트 폴더 안의 프로젝트 폴더 (log.md나 결정·작업 폴더가 있는 것). 공유 볼트면 팀원이 만든 프로젝트도 보임."""
    root = Path(cfg["vault_dir"])
    if not root.is_dir():
        return []
    return [d for d in sorted(root.iterdir())
            if d.is_dir() and not d.name.startswith(".")
            and ((d / "log.md").exists() or (d / "decisions").is_dir() or (d / "tasks").is_dir())
            and (include_deleted or project_status(d) != DELETED)]


# 지운 프로젝트 이름들 (볼트에 묘비만 남은 것). 메일 분류·프로젝트 목록에서 뺄 때 쓴다.
def deleted_project_names(cfg: dict) -> set[str]:
    return {d.name for d in vault_project_dirs(cfg, include_deleted=True) if project_status(d) == DELETED}


# 시작 화면의 '전에 만든 프로젝트' 목록. log.md 수정 시각이 최근인 것이 위.
def all_projects(cfg: dict) -> list[dict]:
    """시작 화면에 보여 줄 '전에 만든 프로젝트' 목록. 최근에 바뀐 것이 위."""
    out = []
    for d in vault_project_dirs(cfg):
        meta = (cfg.get("projects") or {}).get(d.name) or {}
        log = d / "log.md"
        stamp = dt.datetime.fromtimestamp((log if log.exists() else d).stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        st = project_status(d)
        out.append({"name": d.name, "title": meta.get("title") or d.name, "updated": stamp, "status": st, "status_label": PROJECT_STATUS[st],
                    "role": project_role(d)})
    return sorted(out, key=lambda x: x["updated"], reverse=True)


# 이 PC 설정에 프로젝트를 등록해 이름을 메일 분류 키워드로 쓴다 (이미 있으면 그대로). 예: '정수장A' → keywords ['정수장A']
def register_project(cfg: dict, name: str) -> None:
    """이 PC의 설정(local_settings.yaml)에 프로젝트를 등록: 이름을 메일 분류 키워드로 씀. 이미 있으면 그대로."""
    if name in (cfg.get("projects") or {}):
        return
    from ..server import settings

    entry = {"title": name, "keywords": [name]}
    settings.update(cfg["_base"], {"projects": {name: entry}})
    cfg.setdefault("projects", {})[name] = entry


# files/<프로젝트>/ 아래 01·02·03 폴더를 만들어 둔다 (처음 들어오는 PC 에서 파일 가져오기가 바로 되도록).
def ensure_project_files(cfg: dict, name: str) -> None:
    """이 PC의 files/<프로젝트>/ 아래에 01_수신원본·02_작업본·03_제출본 폴더를 만들어 둠 (이미 있으면 그대로)."""
    for d in PULL_DIRS:
        (Path(cfg["files_dir"]) / name / d).mkdir(parents=True, exist_ok=True)


# 새 프로젝트: 이름 검사 → 같은 이름(대소문자 무시) 확인 → 볼트 폴더·파일 폴더 생성 → 이 PC 에 등록.
def create_project(cfg: dict, name: str, role: str = "") -> str:
    """새 프로젝트: 볼트에 프로젝트 폴더를 만들고 이 PC에 등록. 만들어진 이름을 돌려줌."""
    require_writable(cfg)
    name = (name or "").strip()
    if not name:
        raise SystemExit("프로젝트 이름을 입력하세요.")
    if len(name) > 60 or BAD_NAME.search(name) or name.startswith(".") or name.endswith("."):
        raise SystemExit('이름은 60자 이내로, 슬래시·역슬래시와 : * ? " < > | 는 쓸 수 없어요. (맨 앞·뒤의 점도 안 돼요)')
    if any(d.name.lower() == name.lower() for d in vault_project_dirs(cfg)):
        raise SystemExit(f"'{name}' 프로젝트가 이미 있어요. '기존 프로젝트 들어가기'에서 골라 주세요.")
    p = Project(Path(cfg["vault_dir"]), name, {})
    again = p.root.is_dir() and project_status(p.root) == DELETED   # 예전에 지운 프로젝트와 같은 이름 → 묘비를 '진행중'으로 되돌려 새로 시작
    p.init()
    if role and role not in PROJECT_ROLE:
        raise SystemExit("우리 역할은 수주·발주 중 하나만 고를 수 있어요.")
    _write_project_info(p, "active", "", dt.date.today(), ("다시 만듦 (예전 노트는 .삭제됨 보관함에)" if again else "만듦")
                        + (f" · 우리 역할 {PROJECT_ROLE[role]}" if role else ""), role=role)
    ensure_project_files(cfg, name)
    register_project(cfg, name)
    return name


# ---------------- 프로젝트 상태 (진행중 · 중단 · 완료) / 삭제 ----------------
# 상태 노트(wbs/프로젝트.md)를 고치고 본문 '상태 이력'에 한 줄 남긴다. 동기화로 팀원에게도 전달된다.
def _write_project_info(p: Project, status: str, by: str, today: dt.date, line: str, role: str | None = None) -> None:
    got = p.get(*PROJECT_INFO)
    meta, body = got if got else ({}, f"# {p.name} 프로젝트 정보\n\n## 상태 이력\n")
    meta = {**meta, "type": "project_info", "status": status, "updated": today.isoformat(), "by": by}
    if role is not None:
        meta = {k: v for k, v in meta.items() if k != "role"} | ({"role": role} if role else {})
    p.put(*PROJECT_INFO, meta, body + f"- {today.isoformat()} {line}" + (f" by {by}" if by else "") + "\n")


# 이름이 정확히 같은, 지우지 않은 프로젝트 폴더. 없으면 사용자용 오류.
def _live_project_dir(cfg: dict, name: str) -> Path:
    name = (name or "").strip()
    for d in vault_project_dirs(cfg):
        if d.name == name:
            return d
    raise SystemExit(f"'{name}' 프로젝트를 찾을 수 없어요.")


# 상태 바꾸기. 예: ('정수장', 'done') → '정수장: 진행중 → 완료'. 같은 상태면 이력을 남기지 않는다.
def set_project_status(cfg: dict, name: str, status: str, by: str, today: dt.date) -> str:
    """프로젝트 상태를 진행중(active)·중단(paused)·완료(done) 중 하나로 바꾸고 이력에 남김."""
    require_writable(cfg)
    if status not in PROJECT_STATUS:
        raise SystemExit("상태는 진행중·중단·완료 중 하나만 고를 수 있어요.")
    by = (by or "").strip()
    if not by:
        raise SystemExit("바꾸는 사람 이름을 입력하세요.")
    d = _live_project_dir(cfg, name)
    old = project_status(d)
    if old == status:
        return f"{d.name}: 이미 {PROJECT_STATUS[status]} 상태예요."
    p = Project(Path(cfg["vault_dir"]), d.name, {})
    change = f"{PROJECT_STATUS[old]} → {PROJECT_STATUS[status]}"
    _write_project_info(p, status, by, today, f"상태 변경: {change}")
    p.log(f"프로젝트 상태 변경: {change} (by {by})", today)
    return f"{d.name}: {change}"


# 우리 역할 바꾸기 (수주·발주·''=정하지 않음). 표준양식 목록이 이 역할에 맞는 양식부터 보여 준다.
def set_project_role(cfg: dict, name: str, role: str, by: str, today: dt.date) -> str:
    """이 프로젝트에서 우리 회사가 수주처인지 발주처인지 정하고 이력에 남김."""
    require_writable(cfg)
    role = (role or "").strip()
    if role and role not in PROJECT_ROLE:
        raise SystemExit("우리 역할은 수주·발주 중 하나만 고를 수 있어요.")
    d = _live_project_dir(cfg, name)
    old = project_role(d)
    if old == role:
        return f"{d.name}: 이미 그렇게 정해져 있어요."
    p = Project(Path(cfg["vault_dir"]), d.name, {})
    label = lambda r: PROJECT_ROLE.get(r, "정하지 않음")
    _write_project_info(p, project_status(d), (by or "").strip(), today, f"우리 역할: {label(old)} → {label(role)}", role=role)
    return f"{d.name}: 우리 역할 {label(role)}"


# 프로젝트 삭제. 되돌릴 수 있게 지우지 않고 옮긴다:
#   vault/<이름>/ 전체 → vault/.삭제됨/<시각>/<이름>/ , files/<이름>/ → files/.삭제됨/<시각>/<이름>/
# 볼트에는 log.md 와 상태 노트(status: deleted, 묘비)만 다시 남긴다. 동기화는 이 묘비를 보고
# 드라이브와 팀원 PC 에서도 그 프로젝트의 노트를 지운다(휴지통·.삭제됨 보관). 이 PC 설정의 등록(키워드·GitHub 등)도 지운다.
# 폴더를 통째로 한 번에 옮기므로, 열려 있는 파일이 있어 실패하면 아무것도 바뀌지 않는다.
def delete_project(cfg: dict, name: str, by: str, today: dt.date, confirm: str) -> str:
    """프로젝트 삭제 (볼트 노트·파일 폴더를 .삭제됨 보관함으로 옮기고 묘비를 남김). confirm 은 프로젝트 이름과 같아야 함."""
    require_writable(cfg)
    by = (by or "").strip()
    if not by:
        raise SystemExit("삭제하는 사람 이름을 입력하세요.")
    d = _live_project_dir(cfg, name)
    if (confirm or "").strip() != d.name:
        raise SystemExit("확인용으로 입력한 이름이 프로젝트 이름과 달라서 지우지 않았어요.")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    v_dest = Path(cfg["vault_dir"]) / TRASH_DIR / stamp / d.name
    f_src = Path(cfg["files_dir"]) / d.name
    f_dest = Path(cfg["files_dir"]) / TRASH_DIR / stamp / d.name
    n_notes = sum(1 for f in d.rglob("*.md") if f.name not in ("log.md", "00_현황.md") and f.stem != PROJECT_INFO[1])   # 00_현황.md 는 일봄이 만드는 요약
    moved_files = False
    try:
        if f_src.is_dir():   # 파일 폴더 먼저 (실패하면 아무것도 바뀌지 않음)
            f_dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(f_src, f_dest)
            moved_files = True
        v_dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(d, v_dest)
    except OSError as e:
        if moved_files:
            os.replace(f_dest, f_src)   # 볼트를 못 옮겼으면 파일 폴더도 제자리로
        raise SystemExit(f"'{d.name}' 프로젝트를 지우지 못했어요. 옵시디언·엑셀·한글 등에서 이 프로젝트의 파일을 닫고 다시 해 주세요. ({e})")
    # 묘비: 변경 기록(log.md)과 상태 노트만 남긴다
    p = Project(Path(cfg["vault_dir"]), d.name, {})
    p.root.mkdir(parents=True, exist_ok=True)
    if (v_dest / "log.md").is_file():
        shutil.copy2(v_dest / "log.md", p.root / "log.md")
    info = v_dest / PROJECT_INFO[0] / f"{PROJECT_INFO[1]}.md"
    if info.is_file():
        (p.root / PROJECT_INFO[0]).mkdir(exist_ok=True)
        shutil.copy2(info, p.path(*PROJECT_INFO))
    p.init()
    _write_project_info(p, DELETED, by, today, f"프로젝트 삭제 (노트·파일은 {TRASH_DIR}/{stamp} 보관함에)")
    p.log(f"프로젝트 삭제 (by {by}) — 노트·파일은 볼트·파일 폴더의 {TRASH_DIR}/{stamp} 에 보관", today)
    _unregister_project(cfg, d.name)
    where = f"볼트의 {TRASH_DIR}/{stamp} 폴더" + ("와 파일 폴더의 같은 보관함" if moved_files else "")
    return f"'{d.name}' 프로젝트를 삭제했어요. 노트 {n_notes}개는 {where}에 옮겨 두었어요 (꺼내면 되살릴 수 있어요)."


# 이 PC 설정(local_settings.yaml)과 메모리의 등록을 지운다. config.yaml 에 직접 적은 프로젝트는 파일을 고치지 않고 목록에서만 빠진다(묘비로).
def _unregister_project(cfg: dict, name: str) -> bool:
    from ..server import settings

    removed = settings.remove_project(cfg["_base"], name)
    (cfg.get("projects") or {}).pop(name, None)
    return removed


# 다른 PC 에서 지운 프로젝트(동기화로 묘비를 받음)를 이 PC 에서도 정리: 파일 폴더를 보관함으로 옮기고 등록을 지운다.
# 볼트 노트는 동기화가 이미 .삭제됨 으로 옮겼다. 정리한 프로젝트 이름들을 돌려준다.
def cleanup_deleted_projects(cfg: dict) -> list[str]:
    """동기화로 받은 '삭제됨' 프로젝트를 이 PC에서도 정리 (파일 폴더 보관, 설정 등록 해제)."""
    out = []
    for name in sorted(deleted_project_names(cfg)):
        changed = False
        f_src = Path(cfg["files_dir"]) / name
        if f_src.is_dir():
            f_dest = Path(cfg["files_dir"]) / TRASH_DIR / dt.datetime.now().strftime("%Y%m%d-%H%M%S") / name
            f_dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(f_src, f_dest)
                changed = True
            except OSError:
                pass   # 파일이 열려 있으면 다음 번에 다시 시도
        if name in (cfg.get("projects") or {}):
            _unregister_project(cfg, name)
            changed = True
        if changed:
            out.append(name)
    return out


# 기존 프로젝트 들어가기: 목록에 있는지만 확인하고 폴더·등록을 보충한다.
def enter_project(cfg: dict, name: str) -> str:
    """기존 프로젝트 들어가기: 목록에 있는 프로젝트인지 확인하고, 이 PC에 처음이면 등록."""
    if not any(p["name"] == name for p in all_projects(cfg)):
        raise SystemExit(f"'{name}' 프로젝트를 찾을 수 없어요.")
    ensure_project_files(cfg, name)  # 팀원이 만든 프로젝트에 처음 들어오는 PC에도 파일 폴더를 만들어 둠
    register_project(cfg, name)
    return name


# 메일 본문에서 각 프로젝트의 이름·키워드가 나온 횟수를 세어 가장 많은 프로젝트를 고른다. 하나도 없으면 None (수집 건너뜀).
# 예: '정수장A 최종보고서 제출 일정' → 키워드 '정수장A', '최종보고서' 둘 다 세어 '정수장A'
def classify(cfg: dict, text: str) -> str | None:
    """메일 제목·본문의 키워드로 프로젝트를 고릅니다."""
    best, score = None, 0
    gone = deleted_project_names(cfg)   # 지운 프로젝트로는 보내지 않는다 (중단·완료 프로젝트는 계속 받음)
    cands = [(n, [n, *(p or {}).get("keywords", [])]) for n, p in cfg.get("projects", {}).items() if n not in gone]
    for name, kws in cands:
        s = sum(text.count(k) for k in kws)
        if s > score:
            best, score = name, s
    return best


# 설정에서 AI 연결을 만든다. 쓸 수 있는 AI가 없으면 enabled=False 라서 호출하는 쪽이 규칙 기반으로 대신한다.
def llm_of(cfg) -> LLM:
    return LLM(cfg.get("llm", {}))


# ================= 1. 과업 등록 =================
# WBS CSV 등록. 같은 번호가 있으면 이력을 보존하며 갱신하고 'WBS 재등록'을 덧붙인다. 열: id,name,owner,start,due,status,depends_on(;),clause,deliverable,decision_ref
def import_wbs(p: Project, csv_path: Path, today: dt.date) -> int:
    n = 0
    with open(csv_path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            tid = row["id"].strip()
            meta = {
                "type": "task",
                "id": tid,
                "name": row["name"],
                "owner": row.get("owner") or None,
                "start": row.get("start") or None,
                "due": row.get("due") or None,
                "status": row.get("status") or "todo",
                "depends_on": [link(x.strip()) for x in (row.get("depends_on") or "").split(";") if x.strip()],
                "clause": row.get("clause") or None,
                "deliverable": row.get("deliverable") or None,
                "decision_ref": link(row["decision_ref"]) if row.get("decision_ref") else None,
            }
            if (row.get("parent") or "").strip():
                meta["parent"] = link(row["parent"].strip())   # 상위 작업 번호 (CSV 의 parent 열)
            if (row.get("progress") or "").strip():
                pr = parse_percent(row["progress"])
                meta["progress"] = round(pr / 100 if pr > 1 or str(row["progress"]).strip().endswith("%") else pr, 4)   # 0.7 은 70%, 1 은 1% 가 아니라 100% 로 본다
            body = f"# {tid} {row['name']}\n\n## 이력\n- {today} WBS에서 등록\n"
            existing = p.get("tasks", tid)
            if existing:
                _, body = existing
                body += f"- {today} WBS 재등록\n"
            p.put("tasks", tid, meta, body)
            n += 1
    p.log(f"WBS {n}건 등록 ({csv_path.name})", today)
    return n


# 과업지시서 등록: 원문을 sources 에 저장하고, '<산출물>을 YYYY년 M월 D일까지 제출' 문장을 확정된 초기 결정으로 만든다 (예: 최종보고서-납기).
# 작업(WBS)은 만들지 않는다 — 일정과 업무에서 직접 추가하거나 WBS CSV 로 가져온다.
def import_sow(p: Project, sow_path: Path, today: dt.date, llm=None) -> list[str]:
    """과업지시서를 원문으로 저장하고, '~까지 제출' 조항을 초기 결정으로 등록. 만든 결정 주제 목록을 돌려줌."""
    text = Path(sow_path).read_text(encoding="utf-8")
    src = slug(f"과업지시서-{Path(sow_path).stem}")
    p.put("sources", src, {"type": "source", "kind": "sow", "received": today.isoformat(), "file": str(sow_path)}, text)
    made = []
    for d in ex.sow_deadlines(text):
        affects = [link(t) for t, m in p.tasks().items() if unlink(m.get("decision_ref") or "") == d["topic"]]
        meta = {
            "type": "decision", "topic": d["topic"], "title": d["title"], "kind": d["kind"],
            "value": d["value"], "status": "confirmed", "confirmed_at": today.isoformat(),
            "confirmed_by": "과업지시서", "reason": f"과업지시서 {d['clause']}",
            "sources": [link(src)], "affects": affects, "previous": None,
        }
        body = (f"# {d['title']}\n\n현재 기준: **{d['value']}**\n\n최초 근거 ({d['clause']}):\n> {d['evidence']}\n\n"
                f"## 변경 이력\n- {today} 최초 등록: {d['value']} (근거: {link(src)} {d['clause']})\n")
        p.put("decisions", d["topic"], meta, body)
        made.append(d["topic"])
    p.log(f"과업지시서 등록, 초기 결정: {', '.join(link(m) for m in made) or '없음'}", today)
    return made


# ================= 2. 자료 수집 =================
# 수집의 핵심: 원문을 sources 에 저장하고(첨부는 보관·내용 읽기), 변경 후보를 inbox 에 만든다. 후보는 사람이 확정해야 결정이 된다.
# 흐름: 첨부 저장 → 원문 노트 → 후보 추출(AI 또는 규칙) → 후보 노트 → log.md
def ingest(cfg, p: Project, item: dict, today: dt.date, llm: LLM | None = None) -> tuple[str, list[str]]:
    """원문 1건 저장 + 결정 후보 생성. item: kind, subject, from, to, cc, received, text, attachments"""
    received = item.get("received") or dt.datetime.combine(today, dt.time())
    rdate = received.date() if isinstance(received, dt.datetime) else to_date(received)
    kind = item.get("kind", "note")
    src = slug(f"{kind}-{rdate}-{item.get('subject') or item.get('title') or 'note'}")

    files, att_texts = [], []
    for a in item.get("attachments", []):
        files.append(store_file(cfg, p, a["filename"], a["data"], "01_수신원본", rdate))
        t = attachment_text(cfg, a["filename"], a["data"])
        if t:
            att_texts.append((a["filename"], t))

    meta = {
        "type": "source", "kind": kind, "subject": item.get("subject"),
        "from": item.get("from"), "to": item.get("to"), "cc": item.get("cc") or None,
        "received": received.isoformat() if isinstance(received, dt.datetime) else str(received),
        "attachments": files,
    }
    body = f"# {item.get('subject') or src}\n\n{item['text']}\n"
    if files:
        body += "\n## 첨부\n" + "\n".join(f"- {f}" for f in files) + "\n"
    for name, t in att_texts:  # 첨부 내용도 원문에 남겨 누구나 같은 자료를 봄 (슬라이드 14)
        body += f"\n## 첨부 내용: {name} (자동 추출)\n\n{t[:ATT_MAX]}\n" + ("\n…(이하 생략)\n" if len(t) > ATT_MAX else "")
    if att_texts:
        meta["attachments_read"] = [n for n, _ in att_texts]
    p.put("sources", src, meta, body)

    text = item["text"] + "".join(f"\n\n[첨부 {n}]\n{t[:ATT_MAX]}" for n, t in att_texts)
    cands = ex.extract(llm, text, rdate, p.decisions())
    made = [add_candidate(p, c, src, today) for c in cands]
    p.log(f"수집 {link(src)} → 후보 {len(made)}건", today)
    return src, made


# 첨부 내용을 원문 노트와 후보 추출에 넣을 때 자르는 길이 (노트가 너무 커지는 것 방지).
ATT_MAX = 6000  # 첨부 1개당 원문에 남기는 최대 글자 수


# 첨부(Word·PDF·엑셀·CSV·텍스트)를 글자로 읽는다. 읽을 수 없으면 None — 보관만 하고 수집은 계속한다.
def attachment_text(cfg, filename: str, data: bytes) -> str | None:
    """첨부 내용 읽기 (Word·PDF·엑셀·CSV·텍스트). Kordoc이 없거나 못 읽는 형식이면 None — 보관은 그대로 됨."""
    from ..integrations import kordoc

    ext = Path(filename or "").suffix.lower()
    if ext not in kordoc.CONVERTIBLE or not data:
        return None
    try:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / (re.sub(r'[\\/:*?"<>|]', "_", Path(filename).stem)[:80] + ext)
            f.write_bytes(data)
            text = kordoc.file_to_md(cfg, f).strip()
    except (SystemExit, Exception):  # noqa: BLE001 — 첨부를 못 읽어도 메일 수집은 계속
        return None
    return text or None


# 첨부 원본 보관: 드라이브가 켜져 있으면 드라이브에 올리고 링크, 아니면 files/ 에 저장하고 file:// 링크를 돌려준다.
def store_file(cfg, p: Project, filename: str, data: bytes, folder: str, day: dt.date) -> str:
    """첨부 원본 보관. 드라이브 연동이 켜져 있으면 드라이브에, 아니면 로컬 files/에."""
    # Attachment filenames are untrusted email input on the shared server.
    filename = _local_name(str(filename), '')
    name = f"{day}_{filename}"
    if cfg.get("drive", {}).get("enabled"):
        from ..integrations.drive import Drive

        url = Drive(cfg).upload_bytes(data, name, [p.name, folder])
        return f"[{name}]({url})"
    root=(Path(cfg['files_dir']) / p.name).resolve()
    path=(root / folder / name).resolve()
    if not path.is_relative_to(root): raise ValueError('프로젝트 밖에는 첨부를 저장할 수 없습니다.')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return f"[{name}](file://{path})"


# ---------------- 조회 전용 · 충돌 사본 (여러 명이 같은 볼트를 쓸 때) ----------------
# 조회 전용일 때 막힌 요청에 보여 줄 안내.
READONLY_MSG = "조회 전용 모드예요. 확정·수정은 담당자 PC에서 하세요. (연결 설정 → 볼트 동기화에서 바꿀 수 있어요)"


# 조회 전용(실수 방지용, 보안 장치 아님). 켜면 VAULT_WRITES 요청과 동기화가 막힌다.
def vault_readonly(cfg) -> bool:
    return bool(cfg.get("vault_readonly"))


# 볼트를 바꾸는 함수의 맨 앞에서 부른다.
def require_writable(cfg) -> None:
    if vault_readonly(cfg):
        raise SystemExit(READONLY_MSG)


# 볼트에서 충돌 사본처럼 생긴 파일을 찾는다 (이름만 보고 추정, 최대 limit개, 파일 수가 많으면 2만 개까지만 훑음).
def vault_conflicts(cfg, limit: int = 20) -> list[str]:
    """두 사람이 동시에 고쳐서 생긴 충돌 사본으로 보이는 노트 (이름만 보고 추정)."""
    root = Path(cfg["vault_dir"])
    out: list[str] = []
    if not root.is_dir():
        return out
    for i, f in enumerate(root.rglob("*")):
        if i > 20000 or len(out) >= limit:
            break
        if f.is_file() and f.suffix.lower() in (".md", ".html") and CONFLICT_RE.search(f.stem):
            out.append(f.relative_to(root).as_posix())
    return out


# 드라이브에서 가져오는 프로젝트 하위 폴더 (수신원본·작업본·제출본).
PULL_DIRS = ("01_수신원본", "02_작업본", "03_제출본")  # 드라이브에서 내려받는 프로젝트 하위 폴더
# 너무 큰 파일은 자동으로 받지 않는다 (시험에서는 이 값을 줄여 쓴다).
PULL_MAX_BYTES = 100 * 1024 * 1024  # 이보다 큰 파일은 건너뜀


# 자동으로 드라이브에 접속해도 되는 상태인가: 켜짐 + 폴더 설정 + 로그인 토큰 존재.
# 토큰이 없을 때 접속하면 브라우저 로그인 창이 뜨므로 그 전에 걸러낸다.
def drive_ready(cfg) -> bool:
    """드라이브가 켜져 있고 구글 로그인(token.json)까지 끝났는지. 로그인 창을 띄우지 않기 위해 미리 확인."""
    d = cfg.get("drive") or {}
    from ..server import settings

    return bool(d.get("enabled") and d.get("root_folder_id") and (settings.config_dir(cfg["_base"]) / d.get("token", "token.json")).exists())


# 이 PC 에 프로젝트 파일이 하나라도 있는가 (없으면 앱을 열 때 드라이브에서 한 번 자동으로 가져온다).
def project_files_present(cfg, p: Project) -> bool:
    """이 컴퓨터에 이 프로젝트의 파일(수신원본·작업본·제출본)이 하나라도 있는지."""
    root = Path(cfg["files_dir"]) / p.name
    return any(f.is_file() for d in PULL_DIRS for f in (root / d).glob("*"))


# 드라이브 파일 이름을 윈도우에서 쓸 수 있는 이름으로. 예: '주간:보고?' → '주간_보고_' (구글 문서는 .docx 등 확장자를 붙임)
def _local_name(name: str, ext: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "file"
    return safe if not ext or safe.lower().endswith(ext) else safe + ext


# 읽기 전용 가져오기. 결과: {downloaded, already, too_big, missing_folders}
# 받는 도중 끊겨도 반쯤 쓴 파일이 남지 않도록 .part 로 받고 이름을 바꾼다.
def drive_pull(cfg, p: Project, drive=None, log: bool = True) -> dict:
    """드라이브 → 이 컴퓨터. 로컬에 없는 파일만 내려받는다 (읽기 전용: 드라이브 파일은 고치거나 지우지 않고,
    로컬에 같은 이름이 있으면 덮어쓰지 않음). 구글 문서·시트·슬라이드는 Word·엑셀·PPT로 변환해서 받는다."""
    if drive is None:
        from ..integrations.drive import Drive

        drive = Drive(cfg)
    root = Path(cfg["files_dir"]) / p.name
    got, have, big, missing = [], 0, [], []
    for folder in PULL_DIRS:
        fid = drive.find_folder([p.name, folder])
        if not fid:
            missing.append(folder)
            continue
        for f in drive.list_files(fid):
            name = _local_name(f["name"], EXPORTS.get(f.get("mimeType", ""), ("",))[0])
            dst = root / folder / name
            if dst.exists():
                have += 1
                continue
            if int(f.get("size") or 0) > PULL_MAX_BYTES:
                big.append(f"{folder}/{name}")
                continue
            data, _ext = drive.read_bytes(f)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".part")
            tmp.write_bytes(data)
            tmp.replace(dst)
            got.append(f"{folder}/{dst.name}")
    if got and log:
        p.log(f"드라이브에서 {len(got)}개 파일을 내려받음", dt.date.today())
    return {"downloaded": got, "already": have, "too_big": big, "missing_folders": missing}


# 변경 후보 노트 만들기. 같은 주제·같은 새 값이면 새로 만들지 않고 근거만 추가한다 (메일과 회의록이 한 후보로 모임).
# 후보 이름 예: '후보-최종보고서-납기-2026-11-06'
def add_candidate(p: Project, c: dict, src: str, today: dt.date) -> str:
    """같은 주제·같은 새 값의 후보가 이미 있으면 근거만 추가 (메일 + 회의록이 한 후보로 모임)."""
    cid = slug(f"후보-{c['topic']}-{c['new']}")
    existing = p.get("inbox", cid)
    if existing and existing[0].get("status") == "pending":
        meta, body = existing
        if link(src) not in meta["sources"]:
            meta["sources"].append(link(src))
            body += f"- {today} 근거 추가: {link(src)} ({c.get('status_hint')}) — \"{c.get('evidence', '')}\"\n"
        if c.get("status_hint") == "confirmed":
            meta["status_hint"] = "confirmed"
        p.put("inbox", cid, meta, body)
        return cid
    meta = {
        "type": "candidate", "status": "pending", "topic": c["topic"], "title": c.get("title", c["topic"]),
        "kind": c.get("kind", "other"), "old": c.get("old"), "new": c["new"],
        "status_hint": c.get("status_hint", "request"), "reason": c.get("reason"),
        "sources": [link(src)], "created": today.isoformat(),
    }
    body = (f"# 결정 후보: {meta['title']}\n\n기존 **{meta['old']}** → 제안 **{meta['new']}**\n\n"
            f"이유: {meta['reason']}\n\n## 근거\n"
            f"- {today} {link(src)} ({meta['status_hint']}) — \"{c.get('evidence', '')}\"\n")
    p.put("inbox", cid, meta, body)
    return cid


# ================= 3. 검토·확정 =================
# 후보 확정 (사람이 검토한 뒤): 결정 노트 갱신(이전 값·이유·근거 기록) → 연결된 작업 기한 변경 → 후보를 확정 처리 → log.md.
# value 를 주면 제안과 다른 값으로 확정, tasks 를 주면 결정과 연결되지 않은 작업의 기한도 함께 바꾼다.
# 돌려주는 stale_docs 는 이 결정으로 낡은 문서 목록.
def confirm(p: Project, cid: str, by: str, today: dt.date, value: str | None = None, reason: str | None = None,
            tasks: list[str] | None = None) -> dict:
    got = p.get("inbox", cid)
    if not got:
        raise SystemExit(f"후보 없음: {cid}")
    c, cbody = got
    if c["status"] != "pending":
        raise SystemExit(f"이미 처리된 후보입니다: {c['status']}")
    topic, new = c["topic"], value or c["new"]
    if reason:
        c["reason"] = reason

    old_d = p.get("decisions", topic)
    if old_d:
        dmeta, dbody = old_d
        prev = dmeta.get("value")
    else:
        dmeta, dbody, prev = {"type": "decision", "topic": topic, "title": c["title"], "kind": c["kind"]}, \
            f"# {c['title']}\n\n현재 기준: **{new}**\n\n## 변경 이력\n", None

    all_tasks = p.tasks()
    for t in tasks or []:
        if t not in all_tasks:
            raise SystemExit(f"작업 없음: {t}")
    affected = sorted({*(tasks or []), *[t for t, m in all_tasks.items() if unlink(m.get("decision_ref") or "") == topic]})
    dmeta.update({
        "value": new, "status": "confirmed", "confirmed_at": today.isoformat(), "confirmed_by": by,
        "reason": c.get("reason"), "previous": prev,
        "sources": list(dict.fromkeys([*dmeta.get("sources", []), *c["sources"]])),
        "affects": [link(t) for t in affected],
    })
    dbody = re.sub(r"현재 기준: \*\*.*?\*\*", f"현재 기준: **{new}**", dbody, count=1)
    dbody += (f"- {today} 변경: {prev} → **{new}** / 확정: {by} / 이유: {c.get('reason')} "
              f"/ 근거: {', '.join(c['sources'])} / 후보: {link(cid)}\n")
    p.put("decisions", topic, dmeta, dbody)

    # WBS 반영: 이 결정을 참조하는 작업의 기한을 자동 갱신
    for t in affected:
        tmeta, tbody = p.get("tasks", t)
        old_due = tmeta.get("due")
        tmeta["due"] = new
        tmeta["decision_ref"] = link(topic)
        tbody += f"- {today} 기한 변경 {old_due} → {new} ({link(topic)})\n"
        p.put("tasks", t, tmeta, tbody)

    c["status"], c["decided_by"], c["decided_at"] = "confirmed", by, today.isoformat()
    p.put("inbox", cid, c, cbody + f"\n**확정** {today} by {by} → {link(topic)}\n")
    p.log(f"확정 {link(topic)}: {prev} → {new} (by {by}), WBS 반영: {', '.join(affected) or '없음'}", today)
    return {"topic": topic, "old": prev, "new": new, "tasks": affected, "stale_docs": stale_documents(p)}


# 후보 반려: 후보 노트에 기록만 남기고 결정은 바꾸지 않는다.
def reject(p: Project, cid: str, by: str, today: dt.date, why: str = "") -> None:
    c, body = p.get("inbox", cid)
    c["status"], c["decided_by"], c["decided_at"] = "rejected", by, today.isoformat()
    p.put("inbox", cid, c, body + f"\n**반려** {today} by {by}: {why}\n")
    p.log(f"반려 {link(cid)} (by {by}) {why}", today)


# ================= 4. GitHub 연결 (개발 구조 화면용) =================
# 프로젝트의 GitHub 저장소: 화면에서 지정한 값이 우선, 없으면 config 의 github.repo (source 가 api 일 때).
def github_repo(cfg, p: Project) -> str | None:
    """화면에서 프로젝트별로 지정한 저장소 → config의 github.repo 순."""
    repo = ((cfg.get("github") or {}).get("repos") or {}).get(p.cfg.get("_key", p.name))
    g = p.cfg.get("github") or {}
    return repo or (g.get("repo") if g.get("source") == "api" else None)


# GitHub API 호출 (토큰이 있으면 한도가 시간당 60 → 5000회). 실패는 사용자가 할 일을 담은 한글 안내로 바꿔 SystemExit.
def github_get(path: str) -> object:
    import urllib.error

    req = urllib.request.Request("https://api.github.com" + path, headers={"Accept": "application/vnd.github+json"})
    if os.getenv("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0":
            import time as _t
            reset = int(e.headers.get("X-RateLimit-Reset") or 0)
            at = _t.strftime("%H:%M", _t.localtime(reset)) if reset else "잠시 후"
            raise SystemExit(f"GitHub 호출 한도 초과 — {at}에 초기화돼요. 연결 설정 → GitHub에 토큰을 넣으면 한도가 시간당 60회 → 5,000회로 늘어요.")
        if e.code in (401, 403):
            raise SystemExit(f"GitHub 인증 실패({e.code}): 토큰이 틀렸거나 이 저장소에 접근 권한이 없어요.")
        if e.code == 404:
            raise SystemExit("GitHub 저장소를 찾을 수 없습니다(404): 이름이 맞는지, 비공개라면 토큰에 권한이 있는지 확인하세요.")
        raise SystemExit(f"GitHub 오류 {e.code}")
    except urllib.error.URLError as e:
        raise SystemExit(f"GitHub에 연결할 수 없습니다: {e.reason}")


# 작업 상태 변경 (todo/in_progress/done). 작업 노트 이력과 log.md 에 남긴다.
# 작업 상태는 todo·in_progress·done 세 가지만 저장한다. 화면·대화에서 한글로 와도 코드로 바꾸고, 모르는 값은 거절한다
# (예전에는 웹 API가 「완료」를 그대로 저장해 진행률·기한 지남 계산이 틀어졌다).
from .vault import TASK_STATUS_ALIASES  # noqa: E402 — 한 곳에서 관리


def norm_task_status(status) -> str:
    key = str(status or "").strip()
    got = TASK_STATUS_ALIASES.get(key) or TASK_STATUS_ALIASES.get(key.lower())
    if not got:
        raise SystemExit(f"작업 상태 '{key}'는 쓸 수 없어요. '시작 전', '진행 중', '완료' 중 하나로 골라 주세요.")
    return got


def set_task_status(p: Project, tid: str, status: str, by: str, today: dt.date, note: str = "") -> None:
    status = norm_task_status(status)
    m, body = p.get("tasks", tid)
    old = m["status"]
    m["status"] = status
    if status == "done":
        m["progress"] = 1.0
    elif m.get("progress") is not None and not (0 < float(m["progress"]) < 1):
        del m["progress"]   # 100%(또는 0%)로 적어 둔 값이 새 상태와 어긋나므로 지움 → 상태의 기본 진행률을 씀
    p.put("tasks", tid, m, body + f"- {today} 상태 {old} → {status} by {by} {note}\n")
    p.log(f"{link(tid)} 상태 {old} → {status} (by {by}) {note}", today)


# 작업의 진행률(0~1). 노트에 progress 가 있으면 그 값, 없으면 상태로 정한다 (완료 100% · 진행중 50% · 미착수 0%).
TASK_PROGRESS = {"done": 1.0, "in_progress": 0.5, "todo": 0.0}


def task_progress(meta: dict) -> float:
    try:
        if meta.get("progress") not in (None, ""):
            return max(0.0, min(1.0, float(meta["progress"])))
    except (TypeError, ValueError):
        pass
    return TASK_PROGRESS.get(meta.get("status"), 0.0)


# 진행률 입력값(퍼센트)을 검사한다. '70', '70%', '70.5' 모두 받는다. 0~100 밖이거나 숫자가 아니면 안내 메시지와 함께 거절.
def parse_percent(v) -> float:
    try:
        x = float(str(v).strip().rstrip("%").strip())
    except ValueError:
        raise SystemExit("진행률은 0~100 사이 숫자로 입력하세요. 예: 70") from None
    if not 0 <= x <= 100:
        raise SystemExit("진행률은 0~100 사이로 입력하세요.")
    return x


# 진행률 입력. 100% 면 완료, 0% 보다 크면 (미착수였다면) 진행중, 0% 인데 완료였다면 미착수로 상태도 맞춘다. 이력과 변경 기록에 남긴다.
# 반환: 저장된 진행률(퍼센트). 예: set_task_progress(p, 'WBS-2.2', '70%', '담당B', today) → 70
def set_task_progress(p: Project, tid: str, percent, by: str, today: dt.date) -> int:
    got = p.get("tasks", tid)
    if not got:
        raise SystemExit(f"작업 {tid}을(를) 찾을 수 없어요.")
    m, body = got
    x = parse_percent(percent)
    old = round(task_progress(m) * 100)
    m["progress"] = round(x / 100, 4)
    state = m.get("status")
    if x >= 100:
        m["status"] = "done"
    elif x > 0 and state == "todo":
        m["status"] = "in_progress"
    elif x == 0 and state == "done":
        m["status"] = "todo"
    new = round(x)
    extra = f", 상태 {state} → {m['status']}" if m["status"] != state else ""
    p.put("tasks", tid, m, body + f"- {today} 진행률 {old}% → {new}%{extra} by {by}\n")
    p.log(f"{link(tid)} 진행률 {old}% → {new}%{extra} (by {by})", today)
    return new


# 직접 정하는 작업 번호 규칙 (파일 이름이 되므로 글자·숫자·. _ - 만, 30자 이내).
TASK_ID_OK = re.compile(r"^[A-Za-z0-9가-힣._-]{1,30}$")


# 자동 작업 번호: 기존 WBS-<숫자> 중 가장 큰 숫자 + 1. 예: WBS-1.1, WBS-4.1 이 있으면 'WBS-5'
def _next_task_id(p: Project) -> str:
    """WBS-<번호>: 이미 있는 WBS-x(.y) 번호 중 가장 큰 x 다음 숫자. (PR·이슈 제목에 이 번호를 적으면 자동 연결)"""
    nums = [int(m.group(1)) for t in p.tasks() if (m := re.match(r"^WBS-(\d+)", t))]
    n = (max(nums) if nums else 0) + 1
    while p.get("tasks", f"WBS-{n}"):
        n += 1
    return f"WBS-{n}"


# 같은 이름의 작업을 실수로 두 번 만드는 것을 막는 신호 (화면은 '그래도 추가할까요?'로 되묻고 force 로 다시 호출).
class TaskExists(Exception):
    """이름이 같거나 비슷한 작업이 이미 있어서, 확인 없이는 만들지 않음."""

    def __init__(self, tid: str, name: str):
        super().__init__(f"이미 비슷한 작업이 있어요: {tid} {name}")
        self.tid, self.name = tid, name


# 같거나 비슷한 이름의 기존 작업. 공백·대소문자를 무시하고, 한쪽이 다른 쪽을 포함하면 비슷한 것 (둘 다 4자 이상일 때).
# 예: 'API 설계' ↔ 'api설계' → 비슷함
def similar_task(p: Project, name: str) -> tuple[str, str] | None:
    """같거나 비슷한 이름(공백을 빼고 한쪽이 다른 쪽을 포함, 둘 다 4자 이상)의 기존 작업 (번호, 이름). 없으면 None."""
    n = re.sub(r"\s", "", name or "").lower()
    for tid, m in p.tasks().items():
        tn = re.sub(r"\s", "", m.get("name") or "").lower()
        if tn and (tn == n or (len(tn) >= 4 and len(n) >= 4 and (tn in n or n in tn))):
            return tid, m.get("name") or tn
    return None


# 일정과 업무에서 작업 추가. 검사 순서: 이름 → 날짜 형식·순서 → 연결할 결정 존재 → 번호 규칙·중복 → 비슷한 이름(force 없으면 TaskExists).
# 하나라도 틀리면 아무것도 만들지 않는다.
def add_task(cfg, p: Project, name: str, by: str, today: dt.date, owner: str = "", start: str = "", due: str = "",
             task_id: str = "", decision_ref: str = "", force: bool = False, parent: str = "") -> str:
    """일정과 업무에서 작업을 직접 추가. 만들어진 작업 번호를 돌려줌.
    같거나 비슷한 이름의 작업이 이미 있으면 TaskExists 로 멈추고, force=True 로 다시 부르면 만든다."""
    require_writable(cfg)
    name = (name or "").strip()
    if not name:
        raise SystemExit("작업명을 입력하세요.")
    if len(name) > 100:
        raise SystemExit("작업명은 100자 이내로 입력하세요.")
    dates = {}
    for label, v in (("시작일", start), ("기한", due)):
        v = (v or "").strip()
        if v:
            try:
                dates[label] = dt.date.fromisoformat(v).isoformat()
            except ValueError:
                raise SystemExit(f"{label}은 2026-10-31처럼 날짜로 입력하세요.")
    if dates.get("시작일") and dates.get("기한") and dates["기한"] < dates["시작일"]:
        raise SystemExit("기한이 시작일보다 빠를 수 없어요.")
    ref = (decision_ref or "").strip()
    if ref and ref not in p.decisions():
        raise SystemExit(f"연결할 결정 '{ref}'을(를) 찾을 수 없어요.")
    tid = (task_id or "").strip()
    if tid:
        if not TASK_ID_OK.match(tid):
            raise SystemExit("번호는 글자·숫자와 . _ - 만 쓸 수 있고 30자 이내여야 해요. (예: WBS-5, WBS-2.3)")
        if p.get("tasks", tid):
            raise SystemExit(f"'{tid}' 번호의 작업이 이미 있어요.")
    else:
        tid = _next_task_id(p)
    if not force and (dup := similar_task(p, name)):
        raise TaskExists(*dup)
    parent = (parent or "").strip()
    if parent:
        if parent not in p.tasks():
            raise SystemExit(f"상위 작업 '{parent}'을(를) 찾을 수 없어요.")
        if depth_of(parent, resolve_parents(p.tasks())) + 1 > MAX_DEPTH:
            raise SystemExit(f"WBS는 {MAX_DEPTH}단계까지만 만들 수 있어요. 더 위쪽 작업을 상위로 고르세요.")
    meta = {"type": "task", "id": tid, "name": name, "owner": (owner or "").strip() or None,
            "start": dates.get("시작일"), "due": dates.get("기한"), "status": "todo", "depends_on": [],
            "clause": None, "deliverable": None, "decision_ref": link(ref) if ref else None}
    if parent:
        meta["parent"] = link(parent)   # 상위 작업 (WBS 트리)
    body = f"# {tid} {name}\n\n## 이력\n- {today} 직접 추가 by {by}" + (f" (상위 {parent})" if parent else "") + "\n"
    p.put("tasks", tid, meta, body)
    p.log(f"{link(tid)} 작업 추가: {name} (by {by})", today)
    return tid


# 상위 작업 연결(WBS 트리): 이 작업을 어느 작업의 하위로 둘지 정한다. 비우면 직접 연결을 지우고 번호 앞부분으로 자동 판단.
# 막는 경우: 자기 자신·자신의 하위 아래로 두기(고리), 결과가 4단계(A~D 열)를 넘는 경우. 반환: 알림 문장 (번호가 서로 안 맞으면 엑셀 번호 안내를 덧붙임).
# 예: set_task_parent(p, 'WBS-1.1.2', 'WBS-1.1', '담당A', today) → 'WBS-1.1.2 상위: WBS-1.1'
def set_task_parent(p: Project, tid: str, parent: str, by: str, today: dt.date) -> str:
    got = p.get("tasks", tid)
    if not got:
        raise SystemExit(f"작업 {tid}을(를) 찾을 수 없어요.")
    parent = (parent or "").strip()
    tasks = p.tasks()
    if parent:
        if parent == tid:
            raise SystemExit("자기 자신 아래에는 둘 수 없어요.")
        if parent not in tasks:
            raise SystemExit(f"상위 작업 '{parent}'을(를) 찾을 수 없어요.")
    if parent and parent in wbs_tree.descendants(tid, resolve_parents(tasks)):
        raise SystemExit(f"'{parent}'은(는) 이 작업의 하위 작업이라 상위로 둘 수 없어요 (서로를 가리키게 돼요).")
    trial = {t: dict(m) for t, m in tasks.items()}
    trial[tid]["parent"] = link(parent) if parent else None
    parents = resolve_parents(trial)
    if parent and parents[tid] != parent:
        raise SystemExit(f"'{parent}'은(는) 이 작업의 하위 작업이라 상위로 둘 수 없어요 (서로를 가리키게 돼요).")
    if max(depth_of(t, parents) for t in trial) > MAX_DEPTH:
        raise SystemExit(f"WBS는 {MAX_DEPTH}단계까지만 만들 수 있어요. 이렇게 연결하면 {MAX_DEPTH}단계를 넘어요.")
    m, body = got
    old = unlink(m["parent"]) if m.get("parent") else ""
    if old == parent:
        return f"{tid} 상위는 이미 {parent or '자동(번호로 판단)'}예요."
    if parent:
        m["parent"] = link(parent)
    else:
        m.pop("parent", None)
    p.put("tasks", tid, m, body + f"- {today} 상위 작업 {old or '자동'} → {parent or '자동(번호로 판단)'} by {by}\n")
    p.log(f"{link(tid)} 상위 작업 {old or '자동'} → {parent or '자동'} (by {by})", today)
    msg = f"{tid} 상위: {parent}" if parent else f"{tid} 상위 연결을 지웠어요 (번호로 자동 판단: {parents[tid] or '없음 → 맨 위'})"
    if parent and wbs_tree.id_nums(tid)[: len(wbs_tree.id_nums(parent))] != wbs_tree.id_nums(parent):
        msg += f". ⚠ 작업 번호({tid})가 상위({parent})의 번호로 시작하지 않아요. 엑셀에는 작업 번호가 그대로 나오니 번호도 맞춰 두면 좋아요"
    return msg


# 작업 삭제: 작업 노트(tasks/<번호>.md)를 지운다. 되돌릴 수 없다 (볼트는 git 에 없음).
# with_children=False 면 하위 작업은 남기고, 그 하위가 이 작업을 직접 상위로 가리키고 있던 연결만 지워 '자동(번호로 판단)'으로 돌린다.
# with_children=True 면 하위(손자 포함)까지 함께 지운다.
# exclude_github=True 면 GitHub 에서 가져온 작업의 이슈·PR 번호/커밋을 '후보에서 제외'에 넣어, 후보 가져오기에 다시 나오지 않게 한다.
# 동기화는 삭제를 전달하지 않는다 → 드라이브 사본·팀원 PC 에는 노트가 남아 있고, 그쪽에서 바뀌면 되살아날 수 있다 (화면 안내문에 적는다).
# 반환: 알림 문장. 예: delete_task(p, 'WBS-1.1', '담당A', today, with_children=True) → 'WBS-1.1 외 2건을 삭제했어요 (하위 포함)'
def delete_task(p: Project, tid: str, by: str, today: dt.date, with_children: bool = False, exclude_github: bool = False) -> str:
    from ..integrations import github_wbs   # github_wbs 가 core 를 가져오므로 함수 안에서 가져온다 (순환 방지)
    tasks = p.tasks()
    if tid not in tasks:
        raise SystemExit(f"작업 {tid}을(를) 찾을 수 없어요.")
    parents = resolve_parents(tasks)
    kids = sorted(wbs_tree.descendants(tid, parents))
    targets = [tid] + (kids if with_children else [])
    nums, shas = [], []
    for t in targets:
        gh = tasks[t].get("github")
        if exclude_github and isinstance(gh, dict):
            if str(gh.get("number", "")).isdigit():
                nums.append(int(gh["number"]))
            if gh.get("sha"):
                shas.append(str(gh["sha"]))
    if not with_children:
        # 직접 상위로 이 작업을 가리키던 하위는 연결을 지운다 (없는 작업을 가리키는 채로 두지 않기)
        for t, m in tasks.items():
            if m.get("parent") and unlink(m["parent"]) == tid:
                got = p.get("tasks", t)
                if got:
                    mm, body = got
                    mm.pop("parent", None)
                    p.put("tasks", t, mm, body + f"- {today} 상위 작업 {tid} 삭제로 연결을 지움 (번호로 자동 판단) by {by}\n")
    for t in targets:
        f = p.path("tasks", t)
        if f.exists():
            f.unlink()
    if nums or shas:
        github_wbs.ignore(p, nums, by, today, shas)
    names = ", ".join(link(t) for t in targets)
    p.log(f"{names} 작업 삭제 (by {by})" + (" — 하위 포함" if with_children and kids else "") + (" — GitHub 후보에서 제외" if nums or shas else ""), today)
    return f"{tid} 외 {len(targets) - 1}건을 삭제했어요 (하위 포함)" if len(targets) > 1 else f"{tid}을(를) 삭제했어요"


# 기간 수정. 바뀐 내용이 없으면 이력을 남기지 않는다.
# 연결된 결정의 값과 새 기한이 다르면 경고를 붙인다 — 현황의 '확인 필요(WBS 미반영)'에 그대로 잡힌다.
# 예: '2026-10-21','2026-11-02' → 'WBS-3.2 기간 변경: 2026-10-21 ~ 2026-11-02'
def set_task_dates(cfg, p: Project, tid: str, start: str, due: str, by: str, today: dt.date) -> str:
    """작업 기간(시작~기한) 변경. 비우면 '미정'. 이력에 남기고, 연결된 결정의 기한과 달라지면 알려 준다."""
    got = p.get("tasks", tid)
    if not got:
        raise SystemExit(f"작업 {tid}을(를) 찾을 수 없어요.")
    new = {}
    for key, label, v in (("start", "시작일", start), ("due", "기한", due)):
        v = (v or "").strip()
        if v:
            try:
                v = dt.date.fromisoformat(v).isoformat()
            except ValueError:
                raise SystemExit(f"{label}은 2026-10-31처럼 날짜로 입력하세요.")
        new[key] = v or None
    if new["start"] and new["due"] and new["due"] < new["start"]:
        raise SystemExit("기한이 시작일보다 빠를 수 없어요.")
    m, body = got
    fmt = lambda s, d: f"{str(s) if s else '미정'} ~ {str(d) if d else '미정'}"  # noqa: E731
    old, now = fmt(m.get("start"), m.get("due")), fmt(new["start"], new["due"])
    if old == now:
        return "바뀐 내용이 없어요."
    m["start"], m["due"] = new["start"], new["due"]
    p.put("tasks", tid, m, body + f"- {today} 기간 {old} → {now} by {by}\n")
    p.log(f"{link(tid)} 기간 {old} → {now} (by {by})", today)
    msg = f"{tid} 기간 변경: {now}"
    ref = unlink(m.get("decision_ref") or "")
    dec = p.decisions().get(ref) if ref else None
    if dec and new["due"] and str(dec.get("value")) != new["due"]:
        msg += f"  ⚠ 연결된 결정 '{ref}'({dec.get('value')})의 기한과 달라서 현황의 확인 필요에 표시돼요."
    return msg


# 담당 변경 (여러 명은 쉼표). 비우면 미정.
def set_task_owner(p: Project, tid: str, owner: str, by: str, today: dt.date) -> str:
    """작업 담당 변경. 이력에 남긴다."""
    got = p.get("tasks", tid)
    if not got:
        raise SystemExit(f"작업 {tid}을(를) 찾을 수 없어요.")
    m, body = got
    old = m.get("owner") or "-"
    new = (owner or "").strip()
    m["owner"] = new or None
    p.put("tasks", tid, m, body + f"- {today} 담당 {old} → {new or '-'} by {by}\n")
    p.log(f"{link(tid)} 담당 {old} → {new or '-'} (by {by})", today)
    return new


# ================= 5. 관리자 확인 =================
# 문서 미반영 찾기: 초안을 쓸 때 기준으로 삼은 결정 값(based_on)이 지금 결정 값과 다르면 낡은 문서.
# 예: 주간보고가 납기 10-30 기준인데 결정이 11-06 → {doc, topic, used: 10-30, current: 11-06}
def stale_documents(p: Project) -> list[dict]:
    """초안을 만들 때 쓴 결정 값과 현재 결정 값이 다르면 '문서 미반영'."""
    dec = p.decisions()
    out = []
    for name, m, _ in p.notes("documents"):
        if m.get("status") == "superseded":
            continue
        for topic, used in (m.get("based_on") or {}).items():
            cur = dec.get(topic, {}).get("value")
            if cur is not None and str(cur) != str(used):
                out.append({"doc": name, "topic": topic, "used": str(used), "current": str(cur)})
    return out


# 관리자 확인 항목 계산 (저장하지 않고 요청 때마다 계산): 기한 지남, 2주 내 마감, 검토 대기, 작업 기한≠결정 값, 낡은 문서, 검토 대기 초안.
def status(p: Project, today: dt.date) -> dict:
    tasks, dec = p.tasks(), p.decisions()
    overdue = [(t, m) for t, m in tasks.items() if m["status"] != "done" and to_date(m.get("due")) and to_date(m["due"]) < today]
    soon = [(t, m) for t, m in tasks.items() if m["status"] != "done" and to_date(m.get("due"))
            and today <= to_date(m["due"]) <= today + dt.timedelta(days=14)]
    mismatch = []
    for t, m in tasks.items():
        ref = unlink(m.get("decision_ref") or "")
        if ref and ref in dec and str(dec[ref]["value"]) != str(m.get("due")):
            mismatch.append({"task": t, "due": str(m.get("due")), "decision": str(dec[ref]["value"])})
    drafts = [(n, m) for n, m, _ in p.notes("documents") if m.get("status") == "draft"]
    return {"overdue": overdue, "soon": soon, "pending": p.pending(), "mismatch": mismatch,
            "stale_docs": stale_documents(p), "drafts": drafts}


# ================= 6. 문서 작성 =================
# 보고서 초안: 확정된 결정과 WBS 만 읽는다 (검토 대기 후보는 절대 쓰지 않음). AI 가 있으면 요약 문단만 쓰게 하고 없으면 규칙 문장.
# 같은 종류의 이전 초안은 '대체됨'으로 바꾸고, 기준 결정 값(based_on)을 기록해 나중에 낡았는지 비교한다.
def draft_report(cfg, p: Project, today: dt.date, llm: LLM | None = None, kind: str = "주간보고") -> Path:
    """'확정된' 결정과 WBS만 읽어서 초안 작성. 후보(inbox)는 절대 쓰지 않습니다."""
    dec, tasks = p.decisions(), p.tasks()
    week_ago = today - dt.timedelta(days=7)
    changes = [(t, m) for t, m in dec.items() if m.get("previous") and to_date(m.get("confirmed_at")) and to_date(m["confirmed_at"]) >= week_ago]

    lines = [f"# {p.cfg.get('title', p.name)} {kind}", "",
             f"> {p.cfg.get('title', p.name)}의 진행 현황과 변경 확정 사항을 보고하고자 함", "",
             f"- 작성 기준일: {today}", f"- 프로젝트: {p.name}", ""]
    summary = None
    if llm and llm.enabled:
        summary = llm.text("공공 SI 사업 주간보고의 '요약' 문단을 3문장 이내 존댓말 보고체로 쓰세요. 주어진 사실만 사용.",
                           context_text(p, today))
    if not summary:
        done = sum(1 for m in tasks.values() if m["status"] == "done")
        summary = f"전체 {len(tasks)}개 작업 중 {done}개를 완료하였습니다."
        if changes:
            summary += " 이번 주 변경 확정 사항: " + ", ".join(f"{m['title']} {m['previous']} → {m['value']}" for _, m in changes) + "."
    lines += ["## 1. 요약", "", summary.strip(), ""]

    lines += ["## 2. 주요 기준 (확정)", "", "| 항목 | 현재 기준 | 확정일 | 비고 |", "|---|---|---|---|"]
    for t, m in dec.items():
        note = f"{m['previous']} → {m['value']} 변경 ({m.get('reason')})" if m.get("previous") else ""
        lines.append(f"| {m['title']} | {m['value']} | {m.get('confirmed_at')} | {note} |")
    lines += ["", "## 3. 작업 진행 현황", "", "| 번호 | 작업 | 담당 | 기한 | 상태 |", "|---|---|---|---|---|"]
    label = {"done": "완료", "in_progress": "진행 중", "todo": "예정"}
    for t, m in sorted(tasks.items()):
        lines.append(f"| {t} | {m['name']} | {m.get('owner')} | {m.get('due')} | {label.get(m['status'], m['status'])} |")
    nxt = [(t, m) for t, m in sorted(tasks.items()) if m["status"] != "done"
           and to_date(m.get("due")) and to_date(m["due"]) <= today + dt.timedelta(days=14)]
    lines += ["", "## 4. 향후 계획 (2주)", ""] + [f"- {t} {m['name']} ({m.get('owner')}, ~{m['due']})" for t, m in nxt]
    lines += ["", ""]

    name = slug(f"{kind}-{today}")
    for old, om, ob in p.notes("documents"):  # 같은 종류의 이전 초안은 '대체됨' 처리
        if old != name and om.get("kind") == kind and om.get("status") == "draft":
            om["status"], om["superseded_by"] = "superseded", link(name)
            p.put("documents", old, om, ob)
    based_on = {t: str(m["value"]) for t, m in dec.items()}
    meta = {"type": "document", "kind": kind, "status": "draft", "created": today.isoformat(),
            "based_on": based_on, "sources": [link(t) for t in dec]}
    path = p.put("documents", name, meta, "\n".join(lines))
    p.log(f"문서 초안 {link(name)} 작성 (기준: {', '.join(f'{k} {v}' for k, v in based_on.items())})", today)
    return path


# 초안(MD) → 한글(HWPX). 이전 작업본은 지우지 않고 버전으로 보관한다. 고른 양식은 문서에 기억해 다음 변환에도 쓴다.
def export_hwp(cfg, p: Project, doc: str, preset: str | None = None) -> dict:
    """Kordoc으로 보고서 초안(MD) → 한글(HWPX). files/<프로젝트>/02_작업본/ 에 저장 (드라이브 연결 시 업로드)."""
    from ..integrations import kordoc

    src = p.path("documents", doc)
    if not src.exists():
        raise SystemExit(f"문서 없음: {doc}")
    out = Path(cfg["files_dir"]) / p.name / "02_작업본" / f"{doc}.hwpx"
    meta, body = read_note(src)
    if preset in kordoc.preset_names(cfg):
        meta["preset"] = preset  # 이 문서에 고른 양식을 기억 (다시 변환해도 유지)
    use = kordoc.preset_for(cfg, meta)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / out.name
        kordoc.convert(cfg, src, tmp, use)
        save_version(tmp, out)  # 이전 작업본은 _이전버전/ 에 보관
    meta["hwpx_preset"] = use
    meta["hwpx"] = str(out)
    write_note(src, meta, body)
    result = {"path": str(out), "url": None}
    if cfg.get("drive", {}).get("enabled"):
        from ..integrations.drive import Drive

        result["url"] = Drive(cfg).upload_bytes(out.read_bytes(), out.name, [p.name, "02_작업본"])
    return result


# ---------------- 파일 버전 · 제출본 (최신 작업본과 실제 제출본을 따로 보관) ----------------
# 이전 작업본을 보관하는 하위 폴더 이름.
VERSION_DIR = "_이전버전"
SUBMIT_DIR = "03_제출본"

# ================= 저장 규칙 =================
# 프로젝트 자료는 회사 서버 로컬 폴더(files/<프로젝트>/)에만 둔다. 폴더마다 정해진 것만:
#   00_발주처양식  발주처가 준 양식 (수주 프로젝트)
#   01_수신원본    받은 원본: 메일 첨부·자료 넣기·대화 첨부. 이름은 「YYYY-MM-DD_원래이름」
#   02_작업본      일봄이 만든 작업본(초안 변환·양식 쓰기). 같은 이름을 다시 만들면 이전 것은 _이전버전/ 으로
#   03_제출본      확정 제출본 「이름_제출_YYYYMMDD」
# 폴더 밖(프로젝트 바로 아래·다른 폴더)에 놓인 파일은 규칙 위반 → 「규칙대로 정리」가 01_수신원본 으로 옮긴다(지우지 않음).
STORAGE_DIRS = ("00_발주처양식", "01_수신원본", "02_작업본", "03_제출본")
_DATED = re.compile(r"^\d{4}-\d{2}-\d{2}_")


def storage_rules() -> str:
    return ("# 일봄 자료 저장 규칙\n\n"
            "프로젝트 자료는 회사 서버의 로컬 폴더에만 저장해요(구글 드라이브를 쓰지 않아요). 공유 폴더는 읽기 전용이고, 넣기·고치기는 일봄 화면과 대화로 해요.\n\n"
            "| 폴더 | 넣는 것 | 이름 규칙 |\n|---|---|---|\n"
            "| `00_발주처양식` | 발주처가 준 양식(수주 프로젝트) | 원래 이름 |\n"
            "| `01_수신원본` | 받은 원본: 메일 첨부·자료 넣기·대화 첨부 | `YYYY-MM-DD_원래이름` |\n"
            "| `02_작업본` | 일봄이 만든 작업본(한글 변환·양식에 맞춰 쓰기) | 같은 이름이면 이전 것은 `_이전버전/` |\n"
            "| `03_제출본` | 확정한 제출본 | `이름_제출_YYYYMMDD` |\n\n"
            "- 노트(옵시디언 볼트)는 `vault/<프로젝트>/`: `sources`(원문)·`inbox`(검토 대기 후보)·`decisions`(확정된 결정)·`tasks`(WBS 작업)·`documents`(문서)·`log.md`(변경 기록).\n"
            "- `00_현황.md`·`00_전체현황.md`는 일봄이 자동으로 다시 써요. 지금 기준과 최신 변경은 여기서 보면 돼요.\n"
            "- 지운 프로젝트·파일은 `.삭제됨/`에 보관돼요.\n")


def storage_audit(cfg) -> dict:
    """프로젝트 폴더가 저장 규칙을 지키는지 점검. {projects, files, outside: [rel…], undated: [rel…]}"""
    root = Path(cfg["files_dir"])
    out = {"root": str(root.resolve()), "projects": 0, "files": 0, "outside": [], "undated": []}
    if not root.is_dir():
        return out
    for pd in sorted(root.iterdir()):
        if pd.name.startswith((".", "_")):
            continue
        if not pd.is_dir():
            out["outside"].append(pd.name); continue
        out["projects"] += 1
        for f in pd.rglob("*"):
            rel = f.relative_to(pd)
            if not f.is_file() or any(x.startswith(".") or x.startswith("~$") for x in rel.parts) or rel.parts[0] in ("codemap",):
                continue
            out["files"] += 1
            if len(rel.parts) == 1 or rel.parts[0] not in STORAGE_DIRS:
                out["outside"].append(f"{pd.name}/{rel.as_posix()}")
            elif rel.parts[0] == "01_수신원본" and len(rel.parts) == 2 and not _DATED.match(f.name):
                out["undated"].append(f"{pd.name}/{rel.as_posix()}")
    return out


def storage_fix(cfg, today: dt.date) -> dict:
    """규칙 밖 파일(정해진 네 폴더 밖)을 그 프로젝트의 01_수신원본/YYYY-MM-DD_이름 으로 옮긴다(파일 날짜 기준, 같은 이름이면 번호). 지우지 않는다.
    날짜 없는 01_수신원본 파일은 원문 노트의 첨부 링크가 깨지지 않게 옮기지 않고 알리기만 한다."""
    root = Path(cfg["files_dir"])
    moved = []
    for rel in storage_audit(cfg)["outside"]:
        src = root / rel
        if not src.is_file() or "/" not in rel:
            continue
        proj = rel.split("/", 1)[0]
        day = dt.date.fromtimestamp(src.stat().st_mtime).isoformat()
        name = src.name if _DATED.match(src.name) else f"{day}_{src.name}"
        dst, i = root / proj / "01_수신원본" / name, 2
        while dst.exists():
            dst, i = dst.with_name(f"{Path(name).stem}_{i}{Path(name).suffix}"), i + 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        moved.append(f"{rel} → {dst.relative_to(root).as_posix()}")
    return {"moved": moved}


# ================= 발주처 양식 =================
# 우리가 수주처일 때 발주처가 준 양식(과업지시서·보고서·착수계 양식 등)을 프로젝트마다 따로 모아 둔다.
# 자료 넣기로 올리면 '과업'이 든 이름은 과업지시서로 읽혀 결정 후보가 생기므로, 양식은 이 폴더에 그대로만 둔다.
# 대화의 양식에 맞춰 쓰기(work_form_*)는 수주 프로젝트에서 이 양식을 표준양식보다 먼저 쓴다. 바로 쓸 수 있는 것은 .hwpx 뿐.
CLIENT_FORM_DIR = "00_발주처양식"
CLIENT_FORM_EXT = {".hwpx", ".hwp", ".hml", ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".md"}
CLIENT_FORM_REMOVED = "_뺀양식"   # 뺀 양식은 지우지 않고 여기로 옮긴다 (되살릴 수 있게)
CLIENT_FORM_MAX = 30 * 1024 * 1024


def client_form_dir(cfg, p: Project) -> Path:
    return Path(cfg["files_dir"]) / p.name / CLIENT_FORM_DIR


def client_form_state(ext: str) -> tuple[bool, str]:
    """(대화로 바로 양식에 맞춰 쓸 수 있는지, 보여 줄 설명)."""
    ext = ext.lower()
    if ext == ".hwpx": return True, "바로 쓸 수 있어요"
    if ext in (".hwp", ".hml"): return False, "한글에서 「다른 이름으로 저장 → HWPX」로 바꿔 다시 올리면 바로 쓸 수 있어요"
    return False, "내용 참고용이에요 (양식에 맞춰 쓰려면 한글 hwpx 파일이 필요해요)"


def client_forms(cfg, p: Project) -> list[dict]:
    """등록된 발주처 양식 목록 (최근 것이 위)."""
    d = client_form_dir(cfg, p)
    if not d.is_dir():
        return []
    out = []
    for f in sorted((x for x in d.iterdir() if x.is_file() and not x.name.startswith((".", "~$"))), key=lambda x: x.stat().st_mtime, reverse=True):
        usable, note = client_form_state(f.suffix)
        out.append({"name": f.name, "file": f"{CLIENT_FORM_DIR}/{f.name}", "ext": f.suffix.lstrip(".").upper(),
                    "date": dt.date.fromtimestamp(f.stat().st_mtime).isoformat(), "size": f.stat().st_size,
                    "usable": usable, "note": note})
    return out


def add_client_form(cfg, p: Project, filename: str, data: bytes) -> dict:
    """발주처 양식 등록. 같은 이름이 있으면 이전 것은 _이전버전 에 보관하고 바꾼다."""
    name = _local_name(Path(str(filename or "")).name, "")
    ext = Path(name).suffix.lower()
    if ext not in CLIENT_FORM_EXT:
        raise ValueError(f"'{name}'은 양식으로 등록할 수 없는 형식이에요. 한글(hwpx·hwp)·PDF·Word·엑셀·PPT 파일을 올려 주세요.")
    if not data:
        raise ValueError(f"'{name}' 파일이 비어 있어요.")
    if len(data) > CLIENT_FORM_MAX:
        raise ValueError(f"'{name}'이 너무 커요(30MB까지).")
    d = client_form_dir(cfg, p).resolve()
    out = (d / name).resolve()
    if out.parent != d:
        raise ValueError("양식 파일 이름이 올바르지 않아요.")
    d.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=d, prefix=".up-", delete=False) as f:
        f.write(data)
    replaced = out.exists()
    save_version(Path(f.name), out)
    usable, note = client_form_state(ext)
    return {"name": name, "file": f"{CLIENT_FORM_DIR}/{name}", "replaced": replaced, "usable": usable, "note": note}


def remove_client_form(cfg, p: Project, name: str) -> dict:
    """양식 빼기: 지우지 않고 00_발주처양식/_뺀양식/ 으로 옮긴다."""
    d = client_form_dir(cfg, p).resolve()
    f = (d / Path(str(name or "")).name).resolve()
    if f.parent != d or not f.is_file():
        raise ValueError("그 이름의 발주처 양식이 없어요.")
    keep = d / CLIENT_FORM_REMOVED
    keep.mkdir(exist_ok=True)
    dst, i = keep / f.name, 2
    while dst.exists():
        dst, i = keep / f"{f.stem}_{i}{f.suffix}", i + 1
    shutil.move(str(f), str(dst))
    return {"name": f.name, "kept": f"{CLIENT_FORM_DIR}/{CLIENT_FORM_REMOVED}/{dst.name}"}


# 보관된 이전 버전 파일 이름 패턴. 예: '주간보고_20261015-101500.hwpx' (같은 초에 겹치면 -2, -3)
def _version_re(out: Path) -> re.Pattern:
    return re.compile(rf"^{re.escape(out.stem)}_\d{{8}}-\d{{6}}(-\d+)?{re.escape(out.suffix)}$")


def versions(out: Path) -> list[Path]:
    """보관된 이전 작업본 (오래된 순)."""
    d = out.parent / VERSION_DIR
    if not d.exists():
        return []
    pat = _version_re(out)
    return sorted((f for f in d.iterdir() if pat.match(f.name)), key=lambda f: f.name)


# 새 작업본을 저장하기 전에 기존 파일을 _이전버전/<이름>_<수정시각>.hwpx 로 옮긴다 (덮어쓰기 없음). 돌려주는 값은 보관된 버전 수.
def save_version(tmp: Path, out: Path) -> int:
    """새 작업본 저장. 기존 작업본은 덮어쓰지 않고 02_작업본/_이전버전/<이름>_<날짜-시간>.hwpx 로 옮겨 보관."""
    if out.exists():
        keep = out.parent / VERSION_DIR
        keep.mkdir(parents=True, exist_ok=True)
        ts = dt.datetime.fromtimestamp(out.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
        dst, i = keep / f"{out.stem}_{ts}{out.suffix}", 2
        while dst.exists():
            dst, i = keep / f"{out.stem}_{ts}-{i}{out.suffix}", i + 1
        shutil.move(str(out), str(dst))
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(out))
    return len(versions(out))


# 검토가 끝난 작업본을 03_제출본/<이름>_제출_<날짜>.hwpx 로 복사 (제출 이후 작업본을 고쳐도 제출본은 그대로). 같은 날 또 제출하면 -2, -3.
def submit_file(cfg, p: Project, hwpx: Path, by: str, today: dt.date) -> Path:
    """검토한 작업본을 확정 제출본으로 복사: files/<프로젝트>/03_제출본/<이름>_제출_<날짜>.hwpx (드라이브 연결 시 업로드)."""
    if not hwpx.exists():
        raise SystemExit("한글 작업본이 없어요. 먼저 한글 변환을 해 주세요.")
    folder = Path(cfg["files_dir"]) / p.name / SUBMIT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    dst, i = folder / f"{hwpx.stem}_제출_{today:%Y%m%d}{hwpx.suffix}", 2
    while dst.exists():
        dst, i = folder / f"{hwpx.stem}_제출_{today:%Y%m%d}-{i}{hwpx.suffix}", i + 1
    shutil.copy2(hwpx, dst)
    if cfg.get("drive", {}).get("enabled"):
        from ..integrations.drive import Drive

        Drive(cfg).upload_bytes(dst.read_bytes(), dst.name, [p.name, SUBMIT_DIR])
    p.log(f"제출본 확정 {dst.name} by {by}", today)
    return dst


# 문서를 '제출됨'으로 확정: 제출본 파일 복사 + 문서 노트에 제출 시점·사람·파일 기록.
def submit(cfg, p: Project, doc: str, by: str, today: dt.date) -> dict:
    """초안 문서의 제출본 확정: 한글 작업본을 03_제출본에 복사하고, 제출 시점·사람·파일을 기록."""
    m, body = p.get("documents", doc)
    hwpx = Path(cfg["files_dir"]) / p.name / "02_작업본" / f"{doc}.hwpx"
    dst = submit_file(cfg, p, hwpx, by, today) if hwpx.exists() else None
    m["status"], m["submitted_at"], m["submitted_by"] = "submitted", today.isoformat(), by
    if dst:
        m["submitted_file"] = dst.relative_to(Path(cfg["files_dir"]) / p.name).as_posix()
    p.put("documents", doc, m, body + f"\n- {today} 제출본 확정 by {by}" + (f" ({dst.name})" if dst else "") + "\n")
    p.log(f"제출 {link(doc)} by {by}", today)
    return {"file": dst.name if dst else None}


# ================= 7. 조회 (인수인계·개인 AI) =================
# AI 에 줄 프로젝트 요약 글 (확정 결정, 작업, 검토 대기 후보 — 후보는 '아직 확정 아님'이라고 구분해서).
def context_text(p: Project, today: dt.date) -> str:
    out = [f"오늘: {today}", f"프로젝트: {p.name} ({p.cfg.get('title', '')})", "", "[현재 확정 결정]"]
    for t, m in p.decisions().items():
        out.append(f"- {m['title']} = {m['value']} (확정 {m.get('confirmed_at')} by {m.get('confirmed_by')}, "
                   f"이전 {m.get('previous')}, 이유: {m.get('reason')}, 근거: {', '.join(m.get('sources', []))})")
    out.append("\n[WBS 작업]")
    for t, m in sorted(p.tasks().items()):
        out.append(f"- {t} {m['name']} / 담당 {m.get('owner')} / 기한 {m.get('due')} / 상태 {m['status']}")
    pend = p.pending()
    if pend:
        out.append("\n[검토 대기 후보 - 아직 확정 아님]")
        out += [f"- {m['title']}: {m['old']} → {m['new']}" for _, m, _ in pend]
    return "\n".join(out)


# ================= 메일 가져오기 (하이웍스 POP3) =================
# 하이웍스는 외부 메일 프로그램용으로 POP3(받기)·SMTP(보내기)만 안내합니다 (IMAP 없음).
# 하이웍스 기본 서버. 설정(mail.pop_host/pop_port)으로 바꿀 수 있다.
POP_HOST, POP_PORT = "pop3s.hiworks.com", 995
# POP3 는 날짜 검색이 없어서 최신부터 거꾸로 보다가, 기간보다 오래된 메일이 이만큼 연속으로 나오면 중단한다.
OLD_STOP = 30  # 새 메일부터 거꾸로 보다가 기간보다 오래된 메일이 연속 이만큼 나오면 그만 봄


# 비밀번호는 설정 파일이 아니라 환경변수에서 읽는다 (화면에서 저장하면 환경변수로 올려 줌).
def mail_password(cfg) -> str:
    m = cfg.get("mail") or {}
    return os.getenv(m.get("password_env") or "HIWORKS_PASSWORD") or ""


def mail_server(cfg) -> tuple[str, int]:
    m = cfg.get("mail") or {}
    return (m.get("pop_host") or POP_HOST).strip(), int(m.get("pop_port") or POP_PORT)


# POP3 접속. 받기만 하고 DELE 를 하지 않아 서버의 메일은 그대로 남는다. 실패 원인별로 사용자가 할 일을 안내.
def mail_connect(cfg, password: str | None = None):
    """하이웍스 POP3 접속 (SSL, TLS 1.2 이상). 메일을 받기만 하고 삭제(DELE)는 하지 않음."""
    import poplib

    m = cfg.get("mail") or {}
    host, port = mail_server(cfg)
    if not m.get("user"):
        raise SystemExit("연결 설정 → 하이웍스 메일에서 아이디(메일 주소)를 입력하세요.")
    pw = password or mail_password(cfg)
    if not pw:
        raise SystemExit("메일 비밀번호가 없어요. 연결 설정 → 하이웍스 메일에서 입력하세요.")
    try:
        box = poplib.POP3_SSL(host, port, timeout=30)
    except OSError as e:
        raise SystemExit(f"메일 서버에 연결할 수 없어요 ({host}:{port}): {e}")
    try:
        box.user(m["user"])
        box.pass_(pw)
    except poplib.error_proto as e:
        _pop_close(box)
        raise SystemExit("메일 로그인 실패: 아이디(전체 메일 주소)·비밀번호를 확인하세요. "
                         "하이웍스 환경설정에서 POP3 사용이 꺼져 있거나, 관리자가 외부 접속을 막았을 수도 있어요. "
                         f"({e.args[0].decode(errors='replace') if e.args and isinstance(e.args[0], bytes) else e})")
    return box


def _pop_close(box) -> None:
    try:
        box.quit()  # DELE를 하지 않았으므로 서버의 메일은 그대로
    except Exception:  # noqa: BLE001
        pass


# 메일 헤더의 Date 를 날짜로. 읽을 수 없으면 None (그 메일은 기간 판단 없이 받는다).
def _mail_date(header: bytes) -> dt.date | None:
    from email.parser import BytesHeaderParser
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(BytesHeaderParser().parsebytes(header)["Date"]).date()
    except (TypeError, ValueError, IndexError):
        return None


# 새 메일을 .eml 로 저장 (이미 받은 메일은 UIDL 로 기억해 건너뜀, 최대 5000개 기억).
# 흐름: UIDL 목록 → 최신부터 헤더(TOP)만 보고 기간 안이면 본문(RETR) 저장 → 상태 파일 갱신
def fetch_mail(cfg, days: int | None = None, password: str | None = None) -> list[Path]:
    """최근 N일 메일 중 아직 안 가져온 것만 .eml로 저장.
    POP3는 받은편지함만 보이고 날짜 검색이 없어서, 새 메일부터 거꾸로 헤더(TOP)만 보고 기간 안의 메일만 받음(RETR).
    이미 가져온 메일은 UIDL로 기억해 다시 받지 않고, 서버의 메일은 지우지 않음.
    password: 직원 개인 메일함처럼 환경변수가 아닌 비밀번호로 접속할 때 (server/mail_boxes.py)."""
    m = cfg.get("mail") or {}
    days = int(days or m.get("days") or 7)
    save = Path(cfg["_base"]) / m.get("save_dir", "mail_inbox")
    save.mkdir(parents=True, exist_ok=True)
    state_file = save / ".fetched.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    host, _ = mail_server(cfg)
    key = f"{m.get('user')}@{host}/pop3"
    seen = list(state.get(key, {}).get("uidls", []))
    known = set(seen)
    since = dt.date.today() - dt.timedelta(days=days)
    box = mail_connect(cfg, password)
    out = []
    try:
        _, lines, _ = box.uidl()  # [b"1 abc", b"2 def", ...] — 번호가 클수록 최근 메일
        msgs = []
        for ln in lines:
            num, _, uid = ln.decode(errors="replace").partition(" ")
            msgs.append((int(num), uid.strip()))
        old_run = 0
        for num, uid in sorted(msgs, reverse=True):
            if uid in known:
                old_run = 0
                continue
            _, head, _ = box.top(num, 0)  # 헤더만
            day = _mail_date(b"\r\n".join(head))
            if day and day < since:
                old_run += 1
                if old_run >= OLD_STOP:
                    break
                continue
            old_run = 0
            _, body, _ = box.retr(num)  # 받기만 함 (DELE 안 함)
            safe = re.sub(r"[^0-9A-Za-z._-]", "_", uid)[:60] or str(num)
            path = save / f"{(day or dt.date.today()):%Y%m%d}_{safe}.eml"
            path.write_bytes(b"\r\n".join(body) + b"\r\n")
            out.append(path)
            known.add(uid)
            seen.append(uid)
        state[key] = {"uidls": seen[-5000:]}
        state_file.write_text(json.dumps(state), encoding="utf-8")
        return out
    finally:
        _pop_close(box)
