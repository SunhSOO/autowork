"""옵시디언 볼트 읽기/쓰기.

볼트 = markdown 파일이 들어 있는 폴더일 뿐이라, 이 모듈이 파일을 쓰면
옵시디언은 그대로 보여 줍니다. 각 노트 맨 위 --- 사이가 frontmatter(속성)입니다.

프로젝트 폴더 구조
  vault/<프로젝트>/
    sources/     원문(메일·회의록·통화·카톡·과업지시서)
    inbox/       결정 후보 (담당자 검토 대기)
    decisions/   현재 유효한 결정 1개 = 파일 1개 (이력은 본문 + git)
    tasks/       WBS 작업 1개 = 파일 1개
    documents/   보고서 초안·제출본 기록
    models/      AI 모델 정보 (종류·WBS 연결·정량 목표) — 모델 1개 = 노트 1개
    evals/       AI 평가 결과 (<모델종류>_<날짜>.md) — 성능 히스토리의 원본
    wbs/         WBS 정보 (단계 이름 목록 등 — 작업 노트 밖의 WBS 전체 설정)
                 wbs/프로젝트.md = 프로젝트 상태(진행중·중단·완료·삭제됨)와 상태 이력 — 동기화로 팀원에게도 전달
    log.md       변경 기록
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import yaml

# 노트 맨 위 '---' 사이(머리말)와 본문을 가르는 패턴. 예: '---\ntype: task\n---\n본문' → (type: task, 본문)
FM = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.S)
# 프로젝트 폴더 아래 노트 종류. 새 종류를 만들면 vault_sync.KINDS 도 같이 고쳐야 동기화된다.
DIRS = ["sources", "inbox", "decisions", "tasks", "documents", "models", "evals", "wbs"]


# 노트 파일명으로 쓸 수 없는 글자를 없애고 공백은 '-'로 바꾼다 (최대 80자).
# 예: '최종보고서 납기?' → '최종보고서-납기'
def slug(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|#^\[\]]', "", str(text)).strip()
    return re.sub(r"\s+", "-", text)[:80]


# 옵시디언 링크 표기. 예: link('WBS-1.1') → '[[WBS-1.1]]'
def link(name: str) -> str:
    return f"[[{name}]]"


# 링크 표기에서 이름만 꺼낸다. 예: '[[WBS-1.1]]' → 'WBS-1.1'
def unlink(value: str) -> str:
    return str(value).strip().removeprefix("[[").removesuffix("]]")


# 노트를 (머리말 dict, 본문)으로 읽는다. 머리말이 없으면 ({}, 전체 글).
# 머리말이 올바른 YAML 이 아니면 예외가 나므로, 여러 노트를 훑는 곳에서는 건너뛰도록 처리한다 (notes 참고).
def read_note(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = FM.match(text)
    if not m:
        return {}, text
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


# 예: '---\ntype: a\n---' → True,  '---\n\ntype: a kind: b\n---' → False (줄바꿈이 무너진 머리말)
def readable(text: str) -> bool:
    """머리말(---)이 있으면 올바른 YAML 이어야 읽을 수 있는 노트 (드라이브 웹에서 고쳐 서식이 깨진 파일 등을 가려냄)."""
    if not text.startswith("---"):
        return True
    m = FM.match(text)
    if not m:
        return False
    try:
        return isinstance(yaml.safe_load(m.group(1)) or {}, dict)
    except yaml.YAMLError:
        return False


# 화면 위 경고용: 읽을 수 없는 노트의 '프로젝트/종류/파일명' 목록 (충돌 사본은 제외, 최대 limit개).
def broken_notes(root: Path, limit: int = 20) -> list[str]:
    """볼트에서 머리말을 읽을 수 없는 노트 (이름만)."""
    out: list[str] = []
    root = Path(root)
    if not root.is_dir():
        return out
    for pd in sorted(root.iterdir()):
        if not pd.is_dir() or pd.name[0] in "._":
            continue
        for k in DIRS:
            for f in sorted((pd / k).glob("*.md")) if (pd / k).is_dir() else []:
                if CONFLICT_RE.search(f.stem):
                    continue
                try:
                    ok = readable(f.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    ok = False
                if not ok and len(out) < limit:
                    out.append(f"{pd.name}/{k}/{f.name}")
    return out


# 머리말(YAML) + 본문으로 노트를 쓴다. 키 순서를 유지하고 한글을 그대로 둔다 (옵시디언에서 바로 읽힘).
def write_note(path: Path, meta: dict, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fm = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, default_flow_style=None)
    path.write_text(f"---\n{fm}---\n{body.lstrip()}", encoding="utf-8")
    return path


# 머리말 값을 날짜로 바꾼다. 날짜가 아니면 None (예: 결정 값이 '담당A'인 경우).
def to_date(v) -> dt.date | None:
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:  # 담당자·범위처럼 날짜가 아닌 결정 값 (AI가 찾은 변경 후보)
        return None


# 공유 드라이브 동기화가 동시에 고친 파일에 만드는 충돌 사본 이름 (추정). 앱은 이런 파일을 읽지 않고 화면에서 경고만 한다.
# 예: '납기 (1)', 'WBS-1 (충돌한 사본)', 'log conflict copy' → 일치.
# 주의: 사람이 쓴 노트 이름에 '사본' 같은 말이 들어가면 충돌 사본으로 오인된다.
CONFLICT_RE = re.compile(r"(\s\(\d+\)$|conflict|충돌한|사본)", re.I)

# 지운 노트·프로젝트를 옮겨 두는 보관함 (볼트·파일 폴더 바로 아래, 점으로 시작해 목록·동기화에서 빠짐). 직접 꺼내면 되살릴 수 있다.
TRASH_DIR = ".삭제됨"
# 프로젝트 상태 노트 위치 (종류, 이름). wbs/ 아래라서 기존 동기화가 그대로 팀원에게 전달한다.
PROJECT_INFO = ("wbs", "프로젝트")
# 프로젝트 상태 → 화면 이름. 'deleted' 는 지운 프로젝트의 흔적(묘비)이라 목록에서 빠지고, 동기화가 팀원 PC 에서도 지우게 한다.
PROJECT_STATUS = {"active": "진행중", "paused": "중단", "done": "완료"}
DELETED = "deleted"
# 작업 상태 코드와 화면·대화에서 쓰는 다른 이름 (core.norm_task_status 와 Project.tasks 가 같이 쓴다)
TASK_STATUS_ALIASES = {"todo": "todo", "시작 전": "todo", "시작전": "todo", "예정": "todo", "미착수": "todo", "대기": "todo",
                       "in_progress": "in_progress", "진행 중": "in_progress", "진행중": "in_progress", "작업 중": "in_progress", "작업중": "in_progress",
                       "done": "done", "완료": "done", "끝": "done", "종료": "done"}
# 이 프로젝트에서 우리 회사의 역할 (표준용역체계 양식을 고를 때 씀). 비어 있으면 아직 정하지 않음.
PROJECT_ROLE = {"수주": "수주처", "발주": "발주처"}


# 프로젝트 폴더의 상태. 상태 노트가 없거나 읽을 수 없으면 '진행중' (이 기능 전에 만든 프로젝트).
def project_status(project_dir: Path) -> str:
    """vault/<프로젝트>/wbs/프로젝트.md 의 status (active·paused·done·deleted)."""
    f = Path(project_dir) / PROJECT_INFO[0] / f"{PROJECT_INFO[1]}.md"
    if not f.is_file():
        return "active"
    try:
        meta, _ = read_note(f)
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        return "active"
    st = (meta or {}).get("status")
    return st if st in PROJECT_STATUS or st == DELETED else "active"


# 프로젝트 폴더의 우리 역할 ('수주'·'발주'·''). 상태 노트의 role.
def project_role(project_dir: Path) -> str:
    """vault/<프로젝트>/wbs/프로젝트.md 의 role (수주·발주, 없으면 '')."""
    f = Path(project_dir) / PROJECT_INFO[0] / f"{PROJECT_INFO[1]}.md"
    if not f.is_file():
        return ""
    try:
        meta, _ = read_note(f)
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        return ""
    role = (meta or {}).get("role")
    return role if role in PROJECT_ROLE else ""


# 상위 작업의 상태·진행률은 하위 작업에서 계산한다(MS Project 방식). 하위가 다 끝나면 상위도 완료라서
# 끝난 일이 「기한 지남」·「오늘 할 일」에 남지 않는다. 상위에 직접 적은 상태는 status_own 에 남긴다.
_PROGRESS = {"done": 1.0, "in_progress": 0.5, "todo": 0.0}


def _leaf_progress(m: dict) -> float:
    try:
        if m.get("progress") not in (None, ""):
            return max(0.0, min(1.0, float(m["progress"])))
    except (TypeError, ValueError):
        pass
    return _PROGRESS.get(m.get("status"), 0.0)


def rollup(tasks: dict[str, dict]) -> dict[str, dict]:
    from .wbs_tree import resolve_parents
    try:
        parents = resolve_parents(tasks)
    except Exception:
        return tasks
    kids: dict[str, list[str]] = {}
    for t, par in parents.items():
        if par and par in tasks:
            kids.setdefault(par, []).append(t)
    if not kids:
        return tasks
    def leaves(t):
        out, stack = [], list(kids.get(t, []))
        while stack:
            x = stack.pop()
            if x in kids: stack.extend(kids[x])
            else: out.append(x)
        return out
    out = dict(tasks)
    for t in kids:
        ls = [tasks[x] for x in leaves(t) if x in tasks]
        if not ls:
            continue
        sts = [x.get("status") for x in ls]
        st = "done" if all(x == "done" for x in sts) else "in_progress" if any(x in ("done", "in_progress") for x in sts) else "todo"
        prog = round(sum(_leaf_progress(x) for x in ls) / len(ls), 4)
        out[t] = {**tasks[t], "status": st, "progress": prog, "status_own": tasks[t].get("status"), "rolled": True}
    return out


# 프로젝트 하나 = vault/<이름>/ 폴더. 노트를 읽고 쓰는 모든 접근은 이 클래스를 거친다.
class Project:
    def __init__(self, vault_dir: Path, name: str, cfg: dict | None = None):
        self.name = name
        self.cfg = cfg or {}
        self.root = Path(vault_dir) / name

    # ---------- 공통 ----------
    def init(self):
        for d in DIRS:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        log = self.root / "log.md"
        if not log.exists():
            log.write_text(f"# {self.name} 변경 기록\n\n", encoding="utf-8")

    def path(self, kind: str, name: str) -> Path:
        if kind not in DIRS or not isinstance(name,str) or not name or name in ('.','..') or any(c in name for c in '/\\\x00'):
            raise ValueError('노트 이름과 종류를 확인하세요.')
        target=(self.root / kind / f"{name}.md").resolve()
        if not target.is_relative_to((self.root/kind).resolve()):
            raise ValueError('프로젝트 밖의 노트에는 접근할 수 없습니다.')
        return target

    # 종류별 노트 목록 [(이름, 머리말, 본문)]. 충돌 사본·읽을 수 없는 노트·머리말 없는 파일은 조용히 건너뛴다.
    def notes(self, kind: str) -> list[tuple[str, dict, str]]:
        out = []
        for p in sorted((self.root / kind).glob("*.md")):
            if CONFLICT_RE.search(p.stem):
                continue  # 충돌 사본은 원본 노트를 덮어쓰거나 헷갈리게 하므로 읽지 않음
            try:
                meta, body = read_note(p)
            except (yaml.YAMLError, UnicodeDecodeError):
                continue  # 머리말을 읽을 수 없는 노트(서식이 깨진 파일)는 건너뜀 — 화면 위에 경고로 알려 줌
            if not meta:
                continue  # 머리말(frontmatter)이 없는 파일은 앱이 만든 노트가 아님
            out.append((p.stem, meta, body))
        return out

    def get(self, kind: str, name: str) -> tuple[dict, str] | None:
        p = self.path(kind, name)
        return read_note(p) if p.exists() else None

    def put(self, kind: str, name: str, meta: dict, body: str) -> Path:
        return write_note(self.path(kind, name), meta, body)

    # log.md 에 한 줄 추가 (변경 이력). 예: '- 2026-10-12 확정 [[최종보고서-납기]]: ...'
    # 동기화 때 줄 단위로 합쳐지므로 줄을 고치지 말고 덧붙이기만 한다.
    def log(self, text: str, today: dt.date):
        with (self.root / "log.md").open("a", encoding="utf-8") as f:
            f.write(f"- {today.isoformat()} {text}\n")

    # ---------- 편의 조회 ----------
    def decisions(self) -> dict[str, dict]:
        return {n: m for n, m, _ in self.notes("decisions")}

    def tasks(self) -> dict[str, dict]:
        """작업 노트. 상태가 한글(「완료」 등)로 적혀 있어도 todo·in_progress·done 으로 읽고 원래 글자는 status_raw 에 둔다."""
        out = {}
        for n, m, _ in self.notes("tasks"):
            raw = str(m.get("status") or "todo").strip()
            code = TASK_STATUS_ALIASES.get(raw) or TASK_STATUS_ALIASES.get(raw.lower()) or "todo"
            if code != raw:
                m = {**m, "status": code, "status_raw": raw}
            out[n] = m
        return rollup(out)

    # 검토 대기 중인 변경 후보 (inbox 노트 중 status 가 pending).
    def pending(self) -> list[tuple[str, dict, str]]:
        return [x for x in self.notes("inbox") if x[1].get("status") == "pending"]
