"""코드 구조 다이어그램: GitHub main 구조 + 미병합 PR(빨간색) → Archify HTML.

흐름
  1. main(기본 브랜치) 최신 커밋의 코드를 tarball 한 번으로 받아 폴더를 '모듈'로 묶고,
     import 관계로 모듈 간 연결선을 만듭니다. (Python·JS/TS·Java/Kotlin·Go)
  2. 열린 PR마다 빨간 노드 '#PR 79' + 작성자(gm2256)를 만들고, 그 PR이 수정하는 모듈로 빨간 점선을 잇습니다.
     PR이 새로 만든 모듈·새 import 관계도 빨간색으로 그립니다.
  3. Archify(MIT, https://github.com/tt-a1i/archify)로 HTML을 만듭니다. tools/archify 에 설치.
  4. main 커밋과 PR 목록이 바뀌었을 때만 다시 그립니다 (GitHub 호출 절약).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict

from . import archmap
from pathlib import Path

# 설치하는 Archify 의 고정 커밋 (그림 형식이 달라지지 않게 버전을 못 박음). 올리면 SPEC_VERSION 도 확인.
ARCHIFY_COMMIT = "69cf672"
# 그림을 만드는 방식(build_*_spec)을 바꾸면 올린다. 파일 이름 해시에 들어가서 이전에 캐시된 그림이 자동으로 다시 그려진다.
# 핵심 흐름 그림의 가로 크기(최소). 아키텍처 그림의 가로(보통 약 2000)와 비슷해야 두 그림의 글자 크기가 비슷하다.
FLOW_MIN_WIDTH = 1984
SPEC_VERSION = 11  # 그리는 방식이 바뀌면 올림 → 캐시된 그림을 다시 그림
# 분석 대상 코드 확장자 (archmap.analyze 의 대상과 같게 유지).
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".java", ".kt", ".go",
            ".cs", ".cpp", ".cc", ".c", ".h", ".hpp", ".rs", ".rb", ".php", ".swift", ".dart", ".scala"}
# 받은 코드에서 건너뛸 폴더 (의존성·빌드 결과·가상환경).
IGNORE_DIRS = {"node_modules", ".git", "dist", "build", "out", "venv", ".venv", "env", "__pycache__", ".next",
               ".nuxt", "coverage", "vendor", "target", "obj", ".idea", ".vscode", ".gradle", "site-packages"}
# 한 파일이 이보다 크면 읽지 않는다 (생성된 파일·번들).
MAX_FILE = 400_000
# 폴더 구조 그림의 상한: 모듈 수. 넘으면 파일이 적은 모듈은 '기타'로 묶는다.
MAX_MODULES = 14
# 폴더 구조 그림에서 main 연결선을 이 수까지만 그린다 (너무 많으면 읽을 수 없고 렌더도 느려짐). PR 연결선은 별도.
MAX_EDGES = 24
MAIN_EDGES = 12
# 그림에 반영하는 열린 PR 수 (최근 수정 순). GitHub 호출 수도 이만큼 늘어난다.
MAX_PRS = 8

# 폴더 이름 → 상자 종류 추정 (위쪽 규칙이 우선). 예: 'tests' → external, 'models' → database, 'components' → frontend
KIND_WORDS = [
    ("external", {"test", "tests", "spec", "specs", "__tests__", "e2e", "docs", "doc", "examples", "example", "scripts",
                  "script", "tools", "tool", "journal", "benchmarks", "bench", "samples", "fixtures"}),
    ("cloud", {"infra", "deploy", "deployment", "deployments", "docker", "k8s", "helm", "terraform", "config", "configs",
               "ci", ".github", "ops", "devops", "charts"}),
    ("database", {"db", "database", "databases", "models", "model", "migrations", "migration", "schema", "schemas",
                  "sql", "repository", "repositories", "repo", "storage", "entities", "entity", "dao", "orm", "data"}),
    ("messagebus", {"queue", "queues", "events", "event", "mq", "kafka", "broker", "pubsub", "messaging", "jobs",
                    "job", "workers", "worker", "tasks", "celery", "consumers", "producers"}),
    ("frontend", {"web", "ui", "frontend", "client", "components", "component", "pages", "views", "view", "static",
                  "public", "viewer", "site", "website", "www", "app-ui", "screens", "templates", "assets", "styles"}),
]
FRONT_EXT = {".tsx", ".jsx", ".vue", ".svelte", ".html", ".css", ".scss"}
# 범례: Archify 의 상자 종류 → 화면에 보일 이름.
LEGEND = {"frontend": "화면(UI)", "backend": "서버·로직", "database": "데이터", "messagebus": "비동기·작업",
          "cloud": "배포·설정", "external": "테스트·도구·문서", "security": "미병합 PR"}


# 화면에 그대로 보여 줄 수 있는 사용자용 오류 (한도 초과·권한·연결 문제 등). webapp 이 SystemExit 으로 바꿔 안내한다.
class CodemapError(Exception):
    pass


# ================= GitHub =================
# GitHub 호출 창구. calls 로 이번에 쓴 API 횟수를 센다 (토큰 없이는 시간당 60회라 아껴 써야 함).
class GitHub:
    def __init__(self, token: str | None = None):
        self.token = token or os.getenv("GITHUB_TOKEN") or None
        self.calls = 0

    # 공통 요청: 한도 초과(403)·인증(401/403)·없음(404)·연결 오류를 사용자가 할 일이 담긴 CodemapError 로 바꾼다.
    def _req(self, url: str, accept="application/vnd.github+json", raw=False, timeout=60):
        req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "gailab-work-automation"})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if "api.github.com" in url:
            self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 403 and e.headers.get("X-RateLimit-Remaining") == "0":
                reset = int(e.headers.get("X-RateLimit-Reset") or 0)
                at = time.strftime("%H:%M", time.localtime(reset)) if reset else "잠시 후"
                raise CodemapError(f"GitHub 호출 한도 초과 — {at}에 초기화돼요. 연결 설정 → GitHub에 토큰을 넣으면 한도가 시간당 60회 → 5,000회로 늘어요.")
            if e.code in (401, 403):
                raise CodemapError(f"GitHub 인증 실패({e.code}): 비공개 저장소는 토큰이 필요해요.")
            if e.code == 404:
                raise CodemapError("GitHub에서 찾을 수 없습니다(404): 저장소 이름이나 토큰 권한을 확인하세요.")
            raise CodemapError(f"GitHub 오류 {e.code}")
        except urllib.error.URLError as e:
            raise CodemapError(f"GitHub에 연결할 수 없습니다: {e.reason}")
        return data if raw else json.loads(data)

    def api(self, path: str):
        return self._req("https://api.github.com" + path)

    # 저장소 전체 코드를 압축 파일 한 번으로 받는다 (파일마다 호출하지 않아 API 호출이 1번뿐).
    def tarball(self, repo: str, sha: str) -> bytes:
        return self._req(f"https://api.github.com/repos/{repo}/tarball/{sha}", raw=True, timeout=180)

    # PR 이 바꾼 파일 한 개의 내용 (너무 크거나 못 받으면 None).
    def raw(self, repo: str, sha: str, path: str) -> str | None:
        from urllib.parse import quote
        try:
            data = self._req(f"https://raw.githubusercontent.com/{repo}/{sha}/{quote(path)}", accept="*/*", raw=True)
        except CodemapError:
            return None
        return data.decode("utf-8", errors="replace") if len(data) < MAX_FILE else None


# ================= 모듈 구조 =================
# 분석할 코드 파일인가: 무시 폴더·숨김 폴더(.github 제외) 밖이고 코드 확장자.
def is_code(path: str) -> bool:
    parts = path.split("/")
    if any(p in IGNORE_DIRS or (p.startswith(".") and p not in (".github",)) for p in parts[:-1]):
        return False
    return posixpath.splitext(path)[1].lower() in CODE_EXT


# 파일 경로 → 모듈(폴더) 묶음. 규칙: 단일 최상위 폴더(src/ 등)면 한 단계 내려가고, 한 폴더에 60% 이상 몰리면 하위 폴더로 쪼개며,
# 모듈이 MAX_MODULES 를 넘으면 작은 것은 '기타'로 묶는다.
class Structure:
    """파일 경로 목록 → 모듈(폴더) 단위 구조."""

    def __init__(self, paths: list[str]):
        self.paths = [p for p in paths if is_code(p)]
        self.prefix = ""
        self.split: set[str] = set()
        paths = self.paths
        for _ in range(4):  # src/ 같은 단일 최상위 폴더면 한 단계 내려감
            groups = Counter(self._first(p, self.prefix) for p in paths if p.startswith(self.prefix))
            dirs = [g for g in groups if g != "(루트)"]
            if len(dirs) == 1 and groups.get("(루트)", 0) <= max(1, sum(groups.values()) // 10):
                self.prefix += dirs[0] + "/"
            else:
                break
        groups = Counter(self.module_of(p) for p in paths)
        total = sum(groups.values()) or 1
        for g, n in groups.most_common(2):  # 한 모듈에 60% 이상 몰리면 하위 폴더로 나눔
            if n / total > 0.6 and g != "(루트)":
                sub = Counter(self._first(p, self.prefix + g + "/") for p in paths if p.startswith(self.prefix + g + "/"))
                if len([s for s in sub if s != "(루트)"]) >= 2:
                    self.split.add(g)
        self.counts = Counter(self.module_of(p) for p in paths)
        top = [m for m, _ in self.counts.most_common(MAX_MODULES - 1)]
        self.keep = set(top) if len(self.counts) > MAX_MODULES else set(self.counts)

    @staticmethod
    def _first(path: str, prefix: str) -> str:
        rest = path[len(prefix):]
        return rest.split("/", 1)[0] if "/" in rest else "(루트)"

    def module_of(self, path: str) -> str:
        if self.prefix and not path.startswith(self.prefix):
            first = path.split("/", 1)[0] if "/" in path else "(루트)"
            return first
        m = self._first(path, self.prefix)
        if m in self.split:
            sub = self._first(path, self.prefix + m + "/")
            return f"{m}/{sub}" if sub != "(루트)" else m
        return m

    def final(self, module: str) -> str:
        return module if module in self.keep else "기타"


# 모듈 이름의 단어로 종류를 정하고, 단서가 없으면 파일 확장자(화면 파일이 절반 넘으면 frontend), 그 밖은 backend.
def kind_of(module: str, files: list[str]) -> str:
    words = set(re.split(r"[/_\-.]", module.lower()))
    for kind, keys in KIND_WORDS:
        if words & keys:
            return kind
    ext = Counter(posixpath.splitext(f)[1].lower() for f in files)
    if files and sum(ext[e] for e in FRONT_EXT) / len(files) > 0.5:
        return "frontend"
    return "backend"


# ================= import 분석 =================
# 언어별 import 구문 패턴 (정규식이라 동적 import·조건부 import 는 못 잡는다).
PY_IMP = re.compile(r"^\s*(?:from\s+([.\w]+)\s+import|import\s+([\w.]+(?:\s*,\s*[\w.]+)*))", re.M)
JS_IMP = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|export\s[^'"]*?from\s*|import\s+)['"]([^'"]+)['"]""")
JAVA_IMP = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)", re.M)
GO_IMP = re.compile(r'"([\w./\-]+)"')
JS_EXT = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"]


# import 문이 가리키는 프로젝트 안의 파일 찾기: py(모듈 이름 색인), js(상대 경로·@/·~/ 별칭), java/kotlin/scala(패키지 폴더), go(go.mod 모듈명).
# 반환 값 중 '폴더/_' 는 '그 폴더의 아무 파일'을 뜻한다 (java·go 는 파일이 아니라 패키지를 가져오므로).
class Resolver:
    def __init__(self, paths: list[str], files: dict[str, str]):
        self.paths = set(paths)
        self.py_index: dict[str, str] = {}
        for p in paths:
            if p.endswith(".py"):
                mod = p[:-3].replace("/", ".")
                if mod.endswith(".__init__"):
                    mod = mod[: -len(".__init__")]
                parts = mod.split(".")
                for i in range(len(parts)):  # src/pkg/a.py → pkg.a 도 등록 (src 레이아웃)
                    self.py_index.setdefault(".".join(parts[i:]), p)
        self.dirs = {posixpath.dirname(p) for p in paths}
        self.go_mod = ""
        gm = files.get("go.mod", "")
        m = re.search(r"^module\s+(\S+)", gm, re.M)
        if m:
            self.go_mod = m.group(1)

    def targets(self, path: str, text: str) -> list[str]:
        ext = posixpath.splitext(path)[1].lower()
        out = []
        if ext == ".py":
            for a, b in PY_IMP.findall(text):
                for name in ([a] if a else [x.strip() for x in b.split(",")]):
                    t = self._py(path, name)
                    if t:
                        out.append(t)
        elif ext in JS_EXT:
            for spec in JS_IMP.findall(text):
                t = self._js(path, spec)
                if t:
                    out.append(t)
        elif ext in (".java", ".kt", ".scala"):
            for name in JAVA_IMP.findall(text):
                pkg = "/".join(name.split(".")[:-1])
                for d in self.dirs:
                    if pkg and (d == pkg or d.endswith("/" + pkg)):
                        out.append(d + "/_")
                        break
        elif ext == ".go" and self.go_mod:
            for spec in GO_IMP.findall(text):
                if spec.startswith(self.go_mod + "/"):
                    out.append(spec[len(self.go_mod) + 1:] + "/_")
        return out

    def _py(self, path: str, name: str) -> str | None:
        if name.startswith("."):
            level = len(name) - len(name.lstrip("."))
            base = posixpath.dirname(path)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            rest = name.lstrip(".")
            cand = (base.replace("/", ".") + ("." + rest if rest else "")).strip(".")
        else:
            cand = name
        parts = cand.split(".")
        while parts:
            hit = self.py_index.get(".".join(parts))
            if hit:
                return hit
            parts.pop()
        return None

    def _js(self, path: str, spec: str) -> str | None:
        if spec.startswith("@/") or spec.startswith("~/"):
            base = "src/" + spec[2:]
        elif spec.startswith("."):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
        else:
            return None
        if base in self.paths:
            return base
        for e in JS_EXT:
            if base + e in self.paths:
                return base + e
            if f"{base}/index{e}" in self.paths:
                return f"{base}/index{e}"
        return None


# main 코드 → 모듈 구조와 모듈 간 연결선(import 횟수). 폴더 구조 그림과 PR 영향 계산의 기준이 된다.
def module_graph(files: dict[str, str]) -> dict:
    st = Structure(list(files))
    res = Resolver(st.paths, files)
    mods: dict[str, list[str]] = defaultdict(list)
    for p in st.paths:
        mods[st.final(st.module_of(p))].append(p)
    edges = Counter()
    for p in st.paths:
        src = st.final(st.module_of(p))
        for t in res.targets(p, files.get(p, "")):
            dst = st.final(st.module_of(t))
            if dst != src and dst in mods:
                edges[(src, dst)] += 1
    return {"prefix": st.prefix, "split": sorted(st.split), "keep": sorted(st.keep), "all": sorted(st.counts),
            "modules": {m: {"files": len(fs), "kind": kind_of(m, fs)} for m, fs in mods.items()},
            "edges": [[a, b, n] for (a, b), n in edges.most_common()]}


def module_for(graph: dict, path: str) -> str:
    """main 구조 기준으로 PR 파일이 속한 모듈 (새 폴더면 새 모듈 이름)."""
    st = Structure.__new__(Structure)
    st.prefix, st.split, st.keep = graph["prefix"], set(graph["split"]), set(graph["keep"])
    m = st.module_of(path)
    if m in graph["modules"]:
        return m
    if m in graph.get("all", []):  # main에 있지만 '기타'로 묶인 모듈
        return "기타"
    return m  # main에 없는 새 폴더 = PR이 만든 새 모듈


# ================= main + PR 수집 =================
# tarball 에서 코드 파일만 {경로: 내용} 으로 꺼낸다 (최상위 '<owner>-<repo>-<sha>/' 폴더는 떼고, 큰 파일은 건너뜀).
def extract_tar(data: bytes) -> dict[str, str]:
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf:
            if not m.isfile() or m.size > MAX_FILE:
                continue
            path = m.name.split("/", 1)[1] if "/" in m.name else m.name  # 맨 앞 '<owner>-<repo>-<sha>/' 제거
            if is_code(path) or path in ("go.mod",):
                f = tf.extractfile(m)
                if f:
                    files[path] = f.read().decode("utf-8", errors="replace")
    return files


# 캐시 파일은 gzip JSON 으로 저장 (main 코드 전체가 들어 있어 용량이 크다).
def _save_gz(path: Path, obj) -> None:
    import gzip
    path.write_bytes(gzip.compress(json.dumps(obj, ensure_ascii=False).encode("utf-8")))


def _load_gz(path: Path):
    import gzip
    return json.loads(gzip.decompress(path.read_bytes()).decode("utf-8")) if path.exists() else None


# PR 을 병합한 뒤의 아키텍처: 캐시된 main 코드에 PR 이 바꾼 파일을 덮어(삭제된 파일은 제거) 다시 분석한다. 캐시가 없으면 None.
# main 에 있던 파일은 must_keep 으로 남겨서 비교할 때 상자가 갑자기 사라지지 않게 한다.
def after_arch(cache_dir: Path, data: dict, pr: dict) -> dict | None:
    """main 코드 + 이 PR의 변경 파일 → 병합 후 아키텍처 (PR 내용이 캐시에 있을 때)"""
    files = _load_gz(cache_dir / f"main-{data['sha'][:12]}.files.json.gz")
    texts = _load_gz(cache_dir / f"pr-{pr['number']}-{pr['head_sha'][:12]}.files.json.gz")
    if files is None or texts is None:
        return None
    for path, text in texts.items():
        if text is None:
            files.pop(path, None)
        else:
            files[path] = text
    before = data["graph"]["arch"]
    main_files = {n["file"] for n in before["nodes"].values() if n.get("file")}
    hint = set(before.get("entries", [])) | {path for path, st in pr.get("changed", []) if st != "removed"}
    return archmap.analyze(files, must_keep=main_files, entry_hint=hint, max_part=archmap.MAX_PART + 3)


# 병합 후 분석 결과 캐시. 키 = PR 번호 + PR 커밋 + main 커밋 + 분석 버전이라 어느 하나가 바뀌면 다시 계산한다.
def after_arch_cached(cache_dir: Path, data: dict, pr: dict) -> dict | None:
    f = cache_dir / f"pr-{pr['number']}-{pr['head_sha'][:12]}-{data['sha'][:12]}-a{archmap.VERSION}.after.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    a = after_arch(cache_dir, data, pr)
    if a:
        for old in cache_dir.glob(f"pr-{pr['number']}-*.after.json"):
            old.unlink(missing_ok=True)
        f.write_text(json.dumps(a, ensure_ascii=False, default=list), encoding="utf-8")
    return a


# 흐름 단계가 '같은 단계'인지 비교하는 키 (merge_flow 용).
def _skey(st: dict) -> tuple:
    return (st["from"], st["to"], st["loop"], (st.get("all") or [st["label"]])[0])


# 병합 전/후 흐름을 한 줄로 합쳐 각 호출에 same/added/removed/changed 표시를 붙인다 (최장 공통 부분 순서 LCS).
def merge_flow(before: dict | None, after: dict | None) -> dict:
    """병합 전 흐름과 병합 후 흐름을 한 줄로 합침 (LCS). 각 호출에 same/added/removed/changed 표시."""
    b = before["steps"] if before else []
    a = after["steps"] if after else []
    kb, ka = [_skey(x) for x in b], [_skey(x) for x in a]
    n, m = len(kb), len(ka)
    L = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            L[i][j] = L[i + 1][j + 1] + 1 if kb[i] == ka[j] else max(L[i + 1][j], L[i][j + 1])
    items, i, j = [], 0, 0
    while i < n or j < m:
        if i < n and j < m and kb[i] == ka[j]:
            old, new = set(b[i].get("all") or [b[i]["label"]]), a[j].get("all") or [a[j]["label"]]
            plus = [x for x in new if x not in old]
            minus = sorted(old - set(new))
            items.append({"step": a[j], "status": "changed" if plus or minus else "same", "plus": plus, "minus": minus})
            i, j = i + 1, j + 1
        elif j < m and (i >= n or L[i][j + 1] >= L[i + 1][j]):
            items.append({"step": a[j], "status": "added"})
            j += 1
        else:
            items.append({"step": b[i], "status": "removed"})
            i += 1
    parts, seen = [], set()
    bp = {p["id"]: p for p in (before or {}).get("participants", [])}
    ap = {p["id"]: p for p in (after or {}).get("participants", [])}
    for p in (after or {}).get("participants", []) + (before or {}).get("participants", []):
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        st = "same" if p["id"] in bp and p["id"] in ap else "added" if p["id"] in ap else "removed"
        parts.append({**p, "status": st})
    src = after or before
    return {"entry": src["entry"], "title": src["title"], "participants": parts, "items": items}


# 비교가 공정하도록 main 흐름도 병합 후 분석과 같은 참여자 수 기준으로 다시 계산한다 (커밋당 1번만 하고 캐시).
def wide_main_flows(cache_dir: Path, data: dict) -> list[dict] | None:
    """PR 비교용: main 흐름을 병합 후 분석과 같은 기준(참여자 수)으로 다시 계산 (커밋당 1번, 캐시)."""
    f = cache_dir / f"main-{data['sha'][:12]}-a{archmap.VERSION}.wideflows.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    files = _load_gz(cache_dir / f"main-{data['sha'][:12]}.files.json.gz")
    if files is None:
        return None
    before = data["graph"]["arch"]
    main_files = {n["file"] for n in before["nodes"].values() if n.get("file")}
    a = archmap.analyze(files, must_keep=main_files, entry_hint=set(before.get("entries", [])), max_part=archmap.MAX_PART + 3)
    for old in cache_dir.glob("main-*.wideflows.json"):
        old.unlink(missing_ok=True)
    f.write_text(json.dumps(a["flows"], ensure_ascii=False, default=list), encoding="utf-8")
    return a["flows"]


# PR 병합 시 구조 변화 = {components, connections, flows}별 추가/삭제/수정 요약. 캐시가 없으면 None.
def pr_diff(cache_dir: Path, data: dict, pr: dict) -> dict | None:
    """PR을 병합하면 아키텍처·핵심 흐름이 어떻게 바뀌는지 (추가 / 삭제 / 수정)."""
    before = data["graph"]["arch"]
    after = after_arch_cached(cache_dir, data, pr)
    if not after:
        return None
    before = {**before, "flows": wide_main_flows(cache_dir, data) or before.get("flows", [])}
    bn, an = before["nodes"], after["nodes"]
    changed_files = {path for path, st in pr.get("changed", []) if st != "removed"}
    added = [k for k in an if k not in bn]
    removed = [k for k in bn if k not in an]
    modified = [k for k, v in bn.items() if k in an and v.get("file") in changed_files]
    be = {(x, y) for x, y, _ in before["edges"]}
    ae = {(x, y) for x, y, _ in after["edges"]}
    flows = []
    bf = {f["entry"]: f for f in before.get("flows", [])}
    af = {f["entry"]: f for f in after.get("flows", [])}
    for entry in list(bf) + [e for e in af if e not in bf]:
        mf = merge_flow(bf.get(entry), af.get(entry))
        mf["new_entry"] = entry not in bf
        mf["gone_entry"] = entry not in af
        flows.append(mf)
    lab = lambda k: (an.get(k) or bn.get(k))["label"]  # noqa: E731
    return {
        "pr": {k: pr[k] for k in ("number", "author", "title", "url")},
        "added": added, "removed": removed, "modified": modified,
        "added_edges": sorted(ae - be), "removed_edges": sorted(be - ae),
        "flows": flows, "after": after,
        "summary": {
            "pr": {k: pr[k] for k in ("number", "author", "title", "url")},
            "arch": {"added": [lab(k) for k in added], "removed": [lab(k) for k in removed],
                     "modified": [lab(k) for k in modified],
                     "added_edges": [f"{lab(x)} → {lab(y)}" for x, y in sorted(ae - be)],
                     "removed_edges": [f"{lab(x)} → {lab(y)}" for x, y in sorted(be - ae)]},
            "flows": [{"entry": f["entry"], "title": f["title"], "new_entry": f["new_entry"], "gone_entry": f["gone_entry"],
                       **{k: [_step_text(f, it) for it in f["items"] if it["status"] == k] for k in ("added", "removed", "changed")}}
                      for f in flows],
        },
    }


def _step_text(f: dict, it: dict) -> str:
    names = {p["id"]: p["label"] for p in f["participants"]}
    st = it["step"]
    extra = ""
    if it["status"] == "changed":
        extra = " (" + ", ".join([f"+{x}" for x in it["plus"]] + [f"−{x}" for x in it["minus"]])[:60] + ")"
    return f"{names.get(st['from'], '?')} → {names.get(st['to'], '?')}: {st['label']}{extra}"


# PR 영향 수치(화면의 PR 목록에 표시): 파일 추가·삭제·수정 수, 흐름 호출 추가·삭제·변경 수. 병합 후 분석이 없으면 None.
def impact(cache_dir: Path, data: dict, pr: dict) -> dict | None:
    d = pr_diff(cache_dir, data, pr)
    if not d:
        return None
    fl = d["summary"]["flows"]
    return {"files_added": len([k for k in d["added"] if not k.startswith("x-")]), "files_removed": len(d["removed"]),
            "files_modified": len(d["modified"]),
            "calls_added": sum(len(f["added"]) for f in fl), "calls_removed": sum(len(f["removed"]) for f in fl),
            "calls_changed": sum(len(f["changed"]) for f in fl)}


# AI 가 있으면 상자·흐름 설명을 한국어로 다듬는다. 실패해도 규칙 기반 설명이 그대로 남는다 (호출한 쪽이 예외를 삼킴).
def enrich(arch: dict, llm) -> bool:
    """AI 키가 있으면 상자·흐름 설명을 한국어로 다듬음 (없으면 규칙 기반 설명 그대로)."""
    if not getattr(llm, "enabled", False):
        return False
    items = {nid: {"file": n.get("file"), "label": n["label"], "classes": n.get("classes"), "now": n.get("desc")}
             for nid, n in arch["nodes"].items() if n["kind"] != "ext"}
    steps = {f"{i}:{j}": f"{st['from']} -> {st['to']} : {', '.join(st.get('all') or [st['label']])}"
             for i, fl in enumerate(arch.get("flows", [])) for j, st in enumerate(fl["steps"])}
    out = llm.json("너는 코드 구조를 설명하는 도우미야. 각 파일의 역할을 한국어 12자 이내로, 각 호출의 의미를 한국어 12자 이내로 적어.",
                   json.dumps({"files": items, "calls": steps}, ensure_ascii=False)
                   + '\n형식: {"files": {"id": "역할"}, "calls": {"i:j": "의미"}}')
    if not out:
        return False
    for nid, d in (out.get("files") or {}).items():
        if nid in arch["nodes"] and isinstance(d, str) and d.strip():
            arch["nodes"][nid]["desc"] = d.strip()[:16]
    for k, d in (out.get("calls") or {}).items():
        try:
            i, j = (int(x) for x in k.split(":"))
            st = arch["flows"][i]["steps"][j]
        except (ValueError, IndexError, KeyError):
            continue
        if isinstance(d, str) and d.strip():
            st["label"] = f"{d.strip()[:14]} · {st['label']}"
    arch["ai"] = True
    return True


# GitHub 에서 main 구조와 열린 PR 정보를 모은다. 호출을 아끼는 장치:
#   저장소 정보는 하루 1번, main 분석은 커밋별 캐시, PR 은 (번호+커밋+main 커밋) 키로 캐시, 파일 내용은 PR 당 최대 40개만 받는다.
#   결과: {main 구조(graph), PR 목록, 호출 수}
def collect(repo: str, cache_dir: Path, gh: GitHub | None = None, force: bool = False, llm=None) -> dict:
    """GitHub에서 main 구조와 열린 PR 정보를 모읍니다. main 분석 결과는 커밋별로 캐시."""
    gh = gh or GitHub()
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_file = cache_dir / "repo.json"
    info = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
    if force or info.get("_repo") != repo or time.time() - info.get("_at", 0) > 86400:  # 저장소 정보는 하루 1번만
        full = gh.api(f"/repos/{repo}")
        info = {"_repo": repo, "_at": time.time(), "default_branch": full["default_branch"], "html_url": full["html_url"]}
        meta_file.write_text(json.dumps(info), encoding="utf-8")
    branch = info["default_branch"]
    head = gh.api(f"/repos/{repo}/commits/{branch}")
    sha = head["sha"]
    gfile = cache_dir / f"main-{sha[:12]}.json"
    ffile = cache_dir / f"main-{sha[:12]}.files.json.gz"
    graph = json.loads(gfile.read_text(encoding="utf-8")) if gfile.exists() and not force else None
    if not graph or graph.get("arch_version") != archmap.VERSION or not ffile.exists():
        files = extract_tar(gh.tarball(repo, sha))
        graph = module_graph(files)
        graph["resolver_files"] = sorted(files)  # PR 분석 때 경로 해석용
        graph["arch"] = archmap.analyze(files)
        graph["arch_version"] = archmap.VERSION
        gfile.write_text(json.dumps(graph, ensure_ascii=False, default=list), encoding="utf-8")
        _save_gz(ffile, files)
        for old in list(cache_dir.glob("main-*.json")) + list(cache_dir.glob("main-*.files.json.gz")):
            if old not in (gfile, ffile):
                old.unlink(missing_ok=True)
    if llm is not None and not graph["arch"].get("ai"):
        try:
            if enrich(graph["arch"], llm):
                gfile.write_text(json.dumps(graph, ensure_ascii=False, default=list), encoding="utf-8")
        except Exception:  # noqa: BLE001 — AI 설명은 부가 기능, 실패해도 그림은 그림
            pass
    pulls = gh.api(f"/repos/{repo}/pulls?state=open&per_page=30&sort=updated&direction=desc")
    prs = []
    pr_cache_file = cache_dir / "prs.json"
    pr_cache = json.loads(pr_cache_file.read_text(encoding="utf-8")) if pr_cache_file.exists() else {}
    for pr in pulls[:MAX_PRS]:
        key = f"v2-{pr['number']}-{pr['head']['sha'][:12]}-{sha[:12]}"
        if key in pr_cache and not force:
            prs.append(pr_cache[key])
            continue
        flist = gh.api(f"/repos/{repo}/pulls/{pr['number']}/files?per_page=100")
        head_repo = (pr["head"].get("repo") or {}).get("full_name") or repo
        touched = Counter()
        removed = Counter()
        new_files = []
        new_edges = Counter()
        paths_after = set(graph["resolver_files"])
        for f in flist:
            if f["status"] != "removed":
                paths_after.add(f["filename"])
        res = Resolver(sorted(paths_after), {})
        fetched = 0
        texts: dict[str, str | None] = {}
        for f in flist:
            path = f["filename"]
            if not is_code(path):
                continue
            mod = module_for(graph, path)
            touched[mod] += 1
            if f["status"] == "removed":
                removed[mod] += 1
                texts[path] = None
            if f["status"] == "added":
                new_files.append(path)
            if f["status"] in ("added", "modified", "renamed") and fetched < 40:
                text = gh.raw(head_repo, pr["head"]["sha"], path)
                fetched += 1
                texts[path] = text
                if text:
                    for t in res.targets(path, text):
                        dst = module_for(graph, t)
                        if dst != mod:
                            new_edges[(mod, dst)] += 1
        main_edges = {(a, b) for a, b, _ in graph["edges"]}
        item = {
            "number": pr["number"], "title": pr["title"], "author": pr["user"]["login"], "url": pr["html_url"],
            "draft": pr.get("draft", False), "updated": pr["updated_at"], "head_sha": pr["head"]["sha"],
            "files": len(flist), "touched": dict(touched.most_common()), "removed": dict(removed),
            "new_modules": sorted({module_for(graph, p) for p in new_files} - set(graph["modules"])),
            "new_edges": [[a, b, n] for (a, b), n in new_edges.items() if (a, b) not in main_edges],
            "changed": [[f["filename"], f["status"]] for f in flist if is_code(f["filename"])][:100],
        }
        _save_gz(cache_dir / f"pr-{pr['number']}-{pr['head']['sha'][:12]}.files.json.gz", texts)
        pr_cache[key] = item
        prs.append(item)
    keep_keys = {f"v2-{p['number']}-{p['head_sha'][:12]}-{sha[:12]}" for p in prs}
    alive = {f"pr-{p['number']}-{p['head_sha'][:12]}.files.json.gz" for p in prs}
    for old in cache_dir.glob("pr-*.files.json.gz"):
        if old.name not in alive:
            old.unlink(missing_ok=True)
    pr_cache_file.write_text(json.dumps({k: v for k, v in pr_cache.items() if k in keep_keys}, ensure_ascii=False), encoding="utf-8")
    return {"repo": repo, "url": info["html_url"], "branch": branch, "sha": sha,
            "commit": {"message": head["commit"]["message"].split("\n")[0][:80], "author": (head.get("author") or {}).get("login")
                       or head["commit"]["author"]["name"], "date": head["commit"]["author"]["date"]},
            "graph": {k: v for k, v in graph.items() if k != "resolver_files"}, "prs": prs, "api_calls": gh.calls,
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}


# ================= Archify JSON =================
# 폴더 구조 그림의 행 배치: 종류별로 위(화면)→아래(배포·테스트) 층에 놓는다.
ROW_OF = {"frontend": 0, "backend": 1, "messagebus": 1, "database": 2, "cloud": 3, "external": 3}


# 모듈 이름 → 그림 요소 ID (이름이 같아도 겹치지 않게 해시를 붙임).
def _id(s: str) -> str:
    x = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return (x or "m") + "-" + hashlib.md5(s.encode()).hexdigest()[:4]


# 폴더 구조 그림(Archify architecture JSON) 만들기: 모듈 상자 + import 연결선 + PR 노드(빨강, 수정하는 모듈로 점선).
# 상자는 종류별 행에 격자로 배치하고, 열 수는 3~5.
def build_spec(data: dict, pr_filter: str | None = None, with_labels: bool = True) -> dict:
    g = data["graph"]
    prs = [p for p in data["prs"] if not pr_filter or pr_filter == "all" or str(p["number"]) == str(pr_filter)]
    if pr_filter == "main":
        prs = []
    rows: dict[int, list[str]] = defaultdict(list)
    comps, conns = [], []
    ids = {}
    for m, info in sorted(g["modules"].items(), key=lambda kv: -kv[1]["files"]):
        rows[ROW_OF.get(info["kind"], 1)].append(m)
    new_mods = {}
    for p in (prs[:5] if len(prs) > 1 else prs):
        for m in p["new_modules"]:
            new_mods.setdefault(m, []).append(p)
    cols = max(3, min(5, max((len(v) for v in rows.values()), default=3)))
    grid_rows = []
    for r in sorted(rows):
        items = rows[r]
        for i in range(0, len(items), cols):
            grid_rows.append(items[i:i + cols])
    for ri, items in enumerate(grid_rows):
        for ci, m in enumerate(items):
            info = g["modules"][m]
            ids[m] = _id(m)
            comps.append({"id": ids[m], "type": info["kind"], "label": m, "sublabel": f"파일 {info['files']}개",
                          "row": ri, "col": ci})
    # 미병합 PR 노드와 PR이 만든 새 모듈은 오른쪽 세로 열(빨간색)에 모음
    pr_col = cols
    r = 0
    overview = len(prs) > 1  # 전체 보기: 최근 PR 5건, PR마다 주요 모듈 3개(테스트·문서 제외)
    kinds = {m: i["kind"] for m, i in g["modules"].items()}
    for p in (prs[:5] if overview else prs):
        pid = f"pr-{p['number']}"
        comps.append({"id": pid, "type": "security", "label": f"#PR {p['number']}",
                      "sublabel": f"{p['author']} · 파일 {p['files']}개" + (" · 초안" if p["draft"] else ""),
                      "row": r, "col": pr_col})
        r += 1
        targets = [m for m in p["touched"] if m in ids and (not overview or kinds.get(m) != "external")]
        for m in targets[:3 if overview else 8]:
            conns.append({"id": f"{pid}-{ids[m]}", "from": pid, "to": ids[m], "variant": "security"})
    extra = [m for m in new_mods if m not in ids]
    for m in extra[:6]:
        ids[m] = _id(m)
        who = new_mods[m][0]
        comps.append({"id": ids[m], "type": "security", "label": m,
                      "sublabel": f"새 모듈 · #PR {who['number']} · {who['author']}", "row": r, "col": pr_col})
        r += 1
        for p in new_mods[m]:
            conns.append({"id": f"pr-{p['number']}-{ids[m]}", "from": f"pr-{p['number']}", "to": ids[m], "variant": "security"})
    kind = {m: i["kind"] for m, i in g["modules"].items()}
    main_edges = [e for e in g["edges"] if kind.get(e[0]) != "external" and kind.get(e[1]) != "external"]
    for a, b, n in main_edges[:MAIN_EDGES]:  # 테스트·스크립트·문서에서 나가는 선은 구조를 가려서 제외
        if a in ids and b in ids:
            c = {"id": f"e-{ids[a]}-{ids[b]}", "from": ids[a], "to": ids[b]}
            conns.append(c)
    seen = {(c["from"], c["to"]) for c in conns}
    for p in (prs[:5] if overview else prs):
        for a, b, n in p["new_edges"][:2 if overview else 6]:
            if a in ids and b in ids and (ids[a], ids[b]) not in seen:
                c = {"id": f"pe-{p['number']}-{ids[a]}-{ids[b]}", "from": ids[a], "to": ids[b], "variant": "security"}
                if with_labels:
                    c["label"] = f"#PR {p['number']}"
                conns.append(c)
                seen.add((ids[a], ids[b]))
    shown = prs[:5] if len(prs) > 1 else prs
    title = f"{data['repo']} · {data['branch']} {data['sha'][:7]}" + (
        f" + 미병합 PR {len(shown)}건" + (f" (전체 {len(prs)}건 중 최근)" if len(prs) > len(shown) else "") if len(prs) > 1
        else (f" + 미병합 #PR {prs[0]['number']} · {prs[0]['author']}" if prs else " (병합된 코드만)"))
    used = {c["type"] for c in comps}
    return {"schema_version": 1, "diagram_type": "architecture",
            "meta": {"title": title, "output": "diagram.html", "quality_profile": "standard",
                     "legend": {"entries": {k: {"label": v} for k, v in LEGEND.items() if k in used}}},
            "layout": {"mode": "grid", "cols": cols + (1 if prs else 0), "gapX": 90, "gapY": 100, "cellW": 170, "cellH": 64},
            "components": comps, "connections": conns}


# ================= 상자 크기 (긴 모듈 이름 대응) =================
MIN_W, MAX_W, PAD = 150, 260, 36


# 라벨 폭 추정용 (글자 수가 아니라 화면 폭): 영문·숫자 6.7px, 한글 13.5px.
def _vis(text: str) -> float:
    """Archify 라벨 폭 추정(px): 영문·숫자 약 6.7, 한글 등 넓은 글자 약 13.5."""
    return sum(13.5 if ord(ch) > 0x1100 else 6.7 for ch in str(text))


# 라벨이 너무 길면 줄인다 (렌더가 실패하면 단계적으로 호출됨 — _slim).
def _short(label: str) -> str:
    if _vis(label) + PAD <= MAX_W:
        return label
    out = ""
    for ch in label:  # 앞부분 + … (너무 긴 이름만)
        if _vis(out + ch + "…") + PAD > MAX_W:
            break
        out += ch
    return out + "…"


# 모든 상자 폭을 가장 긴 이름에 맞춰 통일한다 (Before/After 비교에서 배치가 흔들리지 않게).
def fit_sizes(*specs: dict) -> None:
    """모든 상자 폭을 가장 긴 이름에 맞춰 통일 (Before/After 비교 시 배치가 흔들리지 않도록 같은 폭 사용)."""
    comps = [c for sp in specs for c in sp["components"]]
    for c in comps:
        c["label"] = _short(c["label"])
    for c in comps:
        if c.get("sublabel"):
            c["sublabel"] = _short(c["sublabel"])
    w = max([MIN_W] + [min(MAX_W, int(max(_vis(c["label"]), _vis(c.get("sublabel", "")) * 0.8) + PAD)) for c in comps])
    for sp in specs:
        for c in sp["components"]:
            c["size"] = [w, 64]
        sp["layout"]["cellW"] = w


# ================= Archify 실행 =================
# Archify 설치 위치: tools/archify (git 에는 올리지 않음).
def archify_dir(base) -> Path:
    return Path(os.environ.get('GAILAB_TOOLS_ROOT', str(Path(base).resolve() / 'tools'))) / 'archify'


# Archify 가 설치돼 있는지 (실행 파일 존재 여부).
def archify_ready(base) -> bool:
    return (archify_dir(base) / "bin" / "archify.mjs").exists()


# git 없이 파이썬으로 내려받아 압축을 푼다 (test·examples 폴더는 제외).
def install_archify(base) -> str:
    """GitHub에서 Archify(고정 커밋)를 받아 tools/archify 에 설치 (git 없이, 파이썬으로 압축 해제)."""
    url = f"https://codeload.github.com/tt-a1i/archify/zip/{ARCHIFY_COMMIT}"
    req = urllib.request.Request(url, headers={"User-Agent": "gailab-work-automation"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = r.read()
    except urllib.error.URLError as e:
        raise CodemapError(f"Archify 다운로드 실패: {e}")
    dest = archify_dir(base)
    tmp = Path(tempfile.mkdtemp())
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = z.namelist()[0].split("/")[0]
        for n in z.namelist():
            rel = n[len(root) + 1:]
            if not rel.startswith("archify/") or rel.endswith("/"):
                continue
            sub = rel[len("archify/"):]
            if sub.split("/")[0] in ("test", "examples"):
                continue
            out = tmp / sub
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(z.read(n))
    shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(dest))
    return ARCHIFY_COMMIT


# 렌더가 실패하면 3번까지 점점 단순하게 다시 시도 (render 의 for attempt).
def _slim(s: dict, attempt: int) -> dict:
    """렌더 실패 시 단계적으로 단순화: 1) 연결선 라벨 제거 2) 간격 넓힘·영역 제거 3) 약한 연결 줄이기"""
    if s["diagram_type"] == "sequence":
        if attempt >= 1:
            for m in s["messages"]:
                m.pop("note", None)
                m["label"] = _short(m["label"])
            s["meta"]["viewBox"][0] += 240
        if attempt >= 2:
            s.pop("segments", None)
            s["meta"].pop("subtitle", None)
        return s
    if attempt >= 1:
        for c in s["connections"]:
            c.pop("label", None)
    if attempt >= 2:
        s.pop("boundaries", None)
        keep = [c for c in s["connections"] if c.get("variant") == "security"]
        main = [c for c in s["connections"] if c.get("variant") != "security"][:MAX_EDGES]
        s["connections"] = main + keep
        s["layout"]["gapX"], s["layout"]["gapY"] = 110, 120
    return s


# PR 안내 문구를 제목 안에서 작고 빨갛게 보이게 하는 CSS.
PR_TITLE_STYLE = "font-size:calc(1em - 10pt);color:#e03131;font-weight:600"


# Archify 가 만든 HTML 의 제목을 후처리한다 (Archify 자체는 부분 색을 지원하지 않음).
def style_pr_title(html_path: Path) -> None:
    """제목의 PR 부분(' + 미병합 #PR 1 · 작성자 …')만 10pt 작게 + 빨간색으로."""
    t = html_path.read_text(encoding="utf-8")
    m = re.search(r"<h1>(.*?)</h1>", t, re.S)
    if not m or " + " not in m.group(1):
        return
    head, tail = m.group(1).split(" + ", 1)
    if not re.search(r"PR|미병합", tail):
        return
    new = f'<h1>{head} <span class="pr-suffix" style="{PR_TITLE_STYLE}">+ {tail}</span></h1>'
    html_path.write_text(t[:m.start()] + new + t[m.end():], encoding="utf-8")


# 그림 폭을 모든 그림에서 같게 고정한다. Archify 의 읽기 화면은 그림의 가로세로 비율과 화면 높이에 따라 그림 폭을 따로 정해서,
# 같은 창에서도 아키텍처와 핵심 흐름의 크기가 달라졌다 (폭 = 창 폭 안에서 최대 PIN_WIDTH_PX). 같은 값을 두 그림에 같이 넣어 폭을 맞춘다.
PIN_WIDTH_PX = 1920


def pin_reader_width(html_path: Path) -> None:
    t = html_path.read_text(encoding="utf-8")
    if 'id="gailab-fit"' in t or t.count("</head>") != 1:
        return
    css = f'<style id="gailab-fit">html{{--archify-reader-width:{PIN_WIDTH_PX}px!important}}</style></head>'
    html_path.write_text(t.replace("</head>", css), encoding="utf-8")


# Archify(Node)로 JSON → HTML. Node·Archify 가 없으면 설치 안내 오류, 렌더가 실패하면 3단계로 단순화해 재시도한다. 임시 폴더에서 실행.
def render(base, spec: dict, out_html: Path) -> Path:
    from .kordoc import find_node

    node = find_node()
    if not node:
        raise CodemapError("Node.js가 필요합니다 (연결 설정 → Kordoc 카드의 Node.js 설치).")
    if not archify_ready(base):
        raise CodemapError("Archify가 설치되어 있지 않습니다. 개발 구조 화면의 'Archify 설치'를 누르세요.")
    out_html.parent.mkdir(parents=True, exist_ok=True)
    spec = json.loads(json.dumps(spec))
    kind = spec.get("diagram_type", "architecture")
    if kind == "architecture":
        fit_sizes(spec)
    last = ""
    for attempt in range(3):
        s = _slim(json.loads(json.dumps(spec)), attempt)
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "diagram.json"
            s["meta"]["output"] = "diagram.html"
            src.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([node, str(archify_dir(base) / "bin" / "archify.mjs"), "render", kind,
                                str(src), str(Path(d) / "diagram.html")], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120, cwd=d)
            made = Path(d) / "diagram.html"
            if r.returncode == 0 and made.exists():
                shutil.copyfile(made, out_html)
                style_pr_title(out_html)
                pin_reader_width(out_html)
                return out_html
            last = (r.stderr or r.stdout)[-700:]
    raise CodemapError("다이어그램 생성 실패:\n" + last)


# GitHub 확인. 호출 한도·연결 문제면 오류를 던지지 않고 마지막 성공 결과(last.json)를 stale 사유와 함께 돌려준다 (그림을 계속 볼 수 있게).
def _load(repo: str, cache_dir: Path, force: bool, token, llm) -> tuple[dict, str | None]:
    """GitHub 확인. 호출 한도에 걸리거나 연결이 안 되면 마지막 결과(stale)를 씀."""
    try:
        return collect(repo, cache_dir, GitHub(token), force=force, llm=llm), None
    except CodemapError as e:
        last = cache_dir / "last.json"
        if not last.exists():
            raise
        data = json.loads(last.read_text(encoding="utf-8"))
        if data.get("repo") != repo or "arch" not in data.get("graph", {}):
            raise
        return data, str(e)


# 화면에 그릴 PR: 'all' 이면 최근 5건, 번호면 그 PR 하나, 'main' 이면 없음.
def _shown_prs(data: dict, pr_filter: str) -> list[dict]:
    if pr_filter == "main":
        return []
    if pr_filter in ("all", "", None):
        return data["prs"][:5]
    return [p for p in data["prs"] if str(p["number"]) == str(pr_filter)]


# 보기(view)와 PR 선택에 맞는 그림 JSON 선택: 폴더 구조 / 핵심 흐름 / 아키텍처. PR 하나만 고르면 병합 후 모습(merged)과 변화(diff)를 반영한다.
def build_view(cache_dir: Path, data: dict, view: str, pr_filter: str, entry: int = 0) -> dict:
    arch = data["graph"]["arch"]
    prs = _shown_prs(data, pr_filter)
    single = len(prs) == 1
    d = pr_diff(cache_dir, data, prs[0]) if single and view in ("arch", "flow") else None
    if view == "flow":
        flows = arch.get("flows") or []
        if d and flows:
            fl = flows[max(0, min(entry, len(flows) - 1))]
            mf = next((f for f in d["flows"] if f["entry"] == fl["entry"]), None)
            if mf:
                return build_flow_spec(data, arch, entry, prs, merged=mf, diff=d)
        return build_flow_spec(data, arch, entry, prs)
    if view == "folder":
        return build_spec(data, pr_filter)
    if single:
        suffix = f" + 미병합 #PR {prs[0]['number']} · {prs[0]['author']} 반영 시"
        if d:
            return build_arch_spec(data, merged_arch(arch, d), prs, suffix, diff=d)
    elif prs:
        suffix = f" + 미병합 PR {len(prs)}건" + (f" (전체 {len(data['prs'])}건 중 최근)" if len(data["prs"]) > len(prs) else "")
    else:
        suffix = " (병합된 코드만)"
    return build_arch_spec(data, arch, prs, suffix)


# 개발 구조 화면의 진입점: GitHub 확인 → 같은 입력(main 커밋·PR·보기)이면 이미 그린 HTML 을 재사용, 바뀌었을 때만 다시 그린다.
# 해시(sig)에 SPEC_VERSION 과 분석 버전이 들어 있어 코드 쪽 변경도 자동 반영된다.
def update(base, repo: str, cache_dir: Path, pr_filter: str = "all", force: bool = False, token: str | None = None,
           view: str = "arch", entry: int = 0, llm=None) -> dict:
    """GitHub 확인 → 바뀌었으면 다시 그림. view: arch(아키텍처) | flow(핵심 흐름) | folder(폴더 구조)"""
    data, stale = _load(repo, cache_dir, force, token, llm)
    sig = hashlib.md5(json.dumps([SPEC_VERSION, archmap.VERSION, data["sha"], bool(data["graph"]["arch"].get("ai")),
                                  [(p["number"], p["head_sha"]) for p in data["prs"]], pr_filter, view, entry]).encode()).hexdigest()[:12]
    stem = f"diagram-{view}-{pr_filter}-{entry}"
    out = cache_dir / f"{stem}-{sig}.html"
    changed = not out.exists()
    if changed or force:
        render(base, build_view(cache_dir, data, view, pr_filter, entry), out)
        for old in cache_dir.glob(f"{stem}-*.html"):
            if old != out:
                old.unlink(missing_ok=True)
    if not stale:
        (cache_dir / "last.json").write_text(json.dumps(data, ensure_ascii=False, default=list), encoding="utf-8")
    diff = None
    impacts = {}
    for p in data["prs"][:MAX_PRS]:
        try:
            impacts[p["number"]] = impact(cache_dir, data, p)
        except Exception:  # noqa: BLE001 — 분석 실패해도 그림은 보여 줌
            impacts[p["number"]] = None
    shown = _shown_prs(data, pr_filter)
    if len(shown) == 1:
        try:
            d = pr_diff(cache_dir, data, shown[0])
            diff = d and d["summary"]
        except Exception:  # noqa: BLE001
            diff = None
    return {**data, "html": str(out), "changed": changed, "stale": stale, "diff": diff, "impacts": impacts}


# ================= PR 병합 전/후 비교 (Archify compare) =================
# main 모듈을 종류별 행으로 나눠 격자(행×열)로 배치한다.
def _main_grid(g: dict) -> tuple[list[list[str]], int]:
    rows: dict[int, list[str]] = defaultdict(list)
    for m, info in sorted(g["modules"].items(), key=lambda kv: -kv[1]["files"]):
        rows[ROW_OF.get(info["kind"], 1)].append(m)
    cols = max(3, min(5, max((len(v) for v in rows.values()), default=3)))
    grid = []
    for r in sorted(rows):
        for i in range(0, len(rows[r]), cols):
            grid.append(rows[r][i:i + cols])
    return grid, cols


# 비교용 폴더 구조: PR 이 없으면 현재 main(Before), 있으면 병합 후(After). 두 그림이 같은 ID·같은 칸을 써야 compare 에서 변화가 정확히 보인다.
def build_structure(data: dict, pr: dict | None = None) -> dict:
    """PR 없이 = 지금 main 구조(Before), PR 있으면 = 그 PR을 병합한 뒤 구조(After). 두 쪽 모두 같은 ID·같은 칸을 씀."""
    g = data["graph"]
    grid, cols = _main_grid(g)
    kinds = {m: i["kind"] for m, i in g["modules"].items()}
    removed_mods = set()
    if pr:
        for m, n in (pr.get("removed") or {}).items():
            if m in g["modules"] and n >= g["modules"][m]["files"]:
                removed_mods.add(m)
    comps, pos, occupied = [], {}, set()
    for ri, items in enumerate(grid):
        for ci, m in enumerate(items):
            occupied.add((ri, ci))
            if m in removed_mods:
                continue
            info = g["modules"][m]
            sub = f"파일 {info['files']}개"
            if pr and m in pr["touched"]:
                sub += f" · 수정 {pr['touched'][m]}"
            comps.append({"id": _id(m), "type": info["kind"], "label": m, "sublabel": sub, "row": ri, "col": ci})
            pos[m] = (ri, ci)
    if pr:  # PR이 만든 새 모듈은 빈 칸에 (Before 쪽 배치를 건드리지 않도록)
        free = [(r, c) for r in range(len(grid)) for c in range(cols) if (r, c) not in occupied]
        extra_row = len(grid)
        for m in pr.get("new_modules", []):
            if free:
                r, c = free.pop(0)
            else:
                r, c = extra_row, len([x for x in pos.values() if x[0] == extra_row])
            kind = kind_of(m, [])
            kinds[m] = kind
            comps.append({"id": _id(m), "type": kind, "label": m, "sublabel": f"새 모듈 · 파일 {pr['touched'].get(m, 0)}개",
                          "row": r, "col": c})
            pos[m] = (r, c)
    conns, seen = [], set()
    main_edges = [e for e in g["edges"] if kinds.get(e[0]) != "external" and kinds.get(e[1]) != "external"]
    for a, b, n in main_edges[:MAIN_EDGES]:
        if a in pos and b in pos:
            conns.append({"id": f"e-{_id(a)}-{_id(b)}", "from": _id(a), "to": _id(b)})
            seen.add((a, b))
    if pr:
        for a, b, n in pr.get("new_edges", [])[:6]:
            if a in pos and b in pos and (a, b) not in seen:
                conns.append({"id": f"e-{_id(a)}-{_id(b)}", "from": _id(a), "to": _id(b)})
                seen.add((a, b))
    title = (f"{data['repo']} · {data['branch']} {data['sha'][:7]} (지금)" if not pr
             else f"#PR {pr['number']} 병합 후 · {pr['author']}")
    used = {c["type"] for c in comps}
    return {"schema_version": 1, "diagram_type": "architecture",
            "meta": {"title": title, "output": "compare.html", "quality_profile": "standard",
                     "legend": {"entries": {k: {"label": v} for k, v in LEGEND.items() if k in used}}},
            "layout": {"mode": "grid", "cols": cols, "gapX": 90, "gapY": 100, "cellW": 170, "cellH": 64},
            "components": comps, "connections": conns}


# Archify compare 로 Before / Delta / After 세 장을 한 HTML 로 만든다.
def compare_render(base, before: dict, after: dict, out_html: Path) -> dict:
    """node archify.mjs compare architecture before.json after.json → Before / Delta / After HTML + 요약."""
    from .kordoc import find_node

    node = find_node()
    if not node:
        raise CodemapError("Node.js가 필요합니다.")
    if not archify_ready(base):
        raise CodemapError("Archify가 설치되어 있지 않습니다.")
    before, after = json.loads(json.dumps(before)), json.loads(json.dumps(after))
    fit_sizes(before, after)
    last = ""
    for attempt in range(3):  # 1) 그대로 2) 간격 넓힘 3) main 연결선 줄임
        b, a = json.loads(json.dumps(before)), json.loads(json.dumps(after))
        if attempt >= 1:
            for s in (b, a):
                s["layout"]["gapX"], s["layout"]["gapY"] = 120, 130
        if attempt >= 2:
            keep = {c["id"] for c in b["connections"][:MAIN_EDGES // 2]}
            new = {c["id"] for c in a["connections"]} - {c["id"] for c in b["connections"]}
            b["connections"] = [c for c in b["connections"] if c["id"] in keep]
            a["connections"] = [c for c in a["connections"] if c["id"] in keep or c["id"] in new]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "before.json").write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
            (Path(d) / "after.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([node, str(archify_dir(base) / "bin" / "archify.mjs"), "compare", "architecture",
                                "before.json", "after.json", "compare.html", "--json"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180, cwd=d)
            made = Path(d) / "compare.html"
            if r.returncode == 0 and made.exists():
                out_html.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(made, out_html)
                try:
                    rec = json.loads(r.stdout)
                except json.JSONDecodeError:
                    rec = {}
                summ = rec.get("summary") or {}
                return {"components": summ.get("components", {}), "connections": summ.get("connections", {}),
                        "changes": (rec.get("changes") or {}).get("components", [])}
            last = (r.stdout or r.stderr)[-700:]
    raise CodemapError("비교 화면 생성 실패:\n" + last)


def arch_compare_specs(cache_dir: Path, data: dict, pr: dict) -> tuple[dict, dict]:
    before_arch = data["graph"]["arch"]
    after = after_arch(cache_dir, data, pr)
    if not after:
        raise CodemapError("PR 파일 내용이 아직 없어요. '지금 확인'을 눌러 다시 불러온 뒤 비교하세요.")
    before = build_arch_spec(data, before_arch, [], " (지금 main)")
    pos = {c["id"]: (c["row"], c["col"]) for c in before["components"]}
    new = {k for k in after["nodes"] if k not in before_arch["nodes"]}
    after_spec = build_arch_spec(data, after, [], f" · #PR {pr['number']} 병합 후 · {pr['author']}", pos_override=pos)
    before.pop("boundaries", None)
    for c in after_spec["components"]:
        if c["id"] in new and c["type"] != "external":
            c["sublabel"] = f"새 파일 · #PR {pr['number']}"
    return before, after_spec


# PR 하나의 병합 전/후 비교 그림과 변화 요약(추가·삭제·수정 수)을 만든다.
def update_compare(base, repo: str, cache_dir: Path, pr_number, token: str | None = None, view: str = "arch") -> dict:
    data, _stale = _load(repo, cache_dir, False, token, None)
    pr = next((p for p in data["prs"] if str(p["number"]) == str(pr_number)), None)
    if not pr:
        raise CodemapError(f"#PR {pr_number}이(가) 열린 PR 목록에 없습니다 (이미 병합·종료됐을 수 있어요).")
    view = "folder" if view == "folder" else "arch"
    sig = hashlib.md5(json.dumps([SPEC_VERSION, archmap.VERSION, data["sha"], pr["head_sha"], view]).encode()).hexdigest()[:12]
    out = cache_dir / f"compare-{view}-{pr['number']}-{sig}.html"
    summ_file = out.with_suffix(".json")
    if out.exists() and summ_file.exists():
        summ = json.loads(summ_file.read_text(encoding="utf-8"))
        changed = False
    else:
        b, a = arch_compare_specs(cache_dir, data, pr) if view == "arch" else (build_structure(data), build_structure(data, pr))
        summ = compare_render(base, b, a, out)
        summ_file.write_text(json.dumps(summ, ensure_ascii=False), encoding="utf-8")
        for old in cache_dir.glob(f"compare-{view}-{pr['number']}-*"):
            if old not in (out, summ_file):
                old.unlink(missing_ok=True)
        changed = True
    return {"html": str(out), "summary": summ, "pr": pr, "sha": data["sha"], "changed": changed}


# ================= 아키텍처 구조 / 핵심 흐름 (archmap 분석 결과 → Archify JSON) =================
# 아키텍처 그림 범례.
ARCH_LEGEND = {"frontend": "실행 진입점", "backend": "핵심 로직", "database": "데이터·설정", "messagebus": "입력·통신·병렬",
               "external": "외부 라이브러리·장치", "security": "미병합 PR · PR로 추가", "cloud": "PR로 삭제"}
# 아키텍처 그림 배치 값: 폴더 하나가 한 층에서 가로로 차지하는 칸 수의 상한.
FOLDER_W = 2  # 한 폴더가 한 층에서 쓰는 최대 칸 수 (넘치면 아래 줄로)


# 파일 경로 → 그 파일을 고치는 PR 번호 목록.
def _pr_touch(prs: list[dict]) -> dict[str, list[dict]]:
    """파일 경로 → 그 파일을 고치는 PR 목록"""
    out: dict[str, list[dict]] = defaultdict(list)
    for p in prs:
        for path, _st in p.get("changed", []):
            out[path].append(p)
    return out


# 아키텍처 그림 배치: 층(위→아래)×폴더(좌→우) 격자. 반환: {노드ID: (행, 열)}, 전체 열 수, 폴더 영역 목록.
def arch_layout(arch: dict) -> tuple[dict[str, tuple[int, int]], int, list[dict]]:
    """층(위→아래) × 폴더(좌→우) 격자 배치. 반환: {id: (row, col)}, 전체 열 수, 폴더 영역 목록"""
    nodes, depth = arch["nodes"], arch["depth"]
    entries = [n for n in nodes.values() if n["kind"] == "entry"]
    eidx = {n["id"]: i for i, n in enumerate(entries)}
    adj = defaultdict(list)
    for a, b, _ in arch["edges"]:
        adj[a].append(b)
    users: dict[str, set] = defaultdict(set)
    for e in entries:
        seen, stack = {e["id"]}, [e["id"]]
        while stack:
            x = stack.pop()
            users[x].add(eidx[e["id"]])
            for y in adj[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
    local = [n for n in nodes.values() if n["kind"] != "ext"]
    folders: dict[str, list[dict]] = defaultdict(list)
    for n in local:
        folders[n["folder"]].append(n)

    def fkey(f):
        us = [u for n in folders[f] for u in users[n["id"]]]
        has_entry = any(n["kind"] == "entry" for n in folders[f])
        return (sum(us) / len(us) if us else 0, 0 if has_entry else 1, f)
    order = sorted(folders, key=fkey)
    layers = sorted({min(depth.get(n["id"], 1), 3) for n in local})
    cells: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for n in local:
        cells[(n["folder"], min(depth.get(n["id"], 1), 3))].append(n)
    width = {f: max(1, min(FOLDER_W, max(len(cells[(f, L)]) for L in layers))) for f in order}
    col0, c = {}, 0
    for f in order:
        col0[f] = c
        c += width[f]
    cols = max(c, 1)
    pos: dict[str, tuple[int, int]] = {}
    row = 0
    for L in layers:
        sub = max(-(-len(cells[(f, L)]) // width[f]) for f in order)
        for f in order:
            items = sorted(cells[(f, L)], key=lambda n: (n["kind"] != "entry", n["label"]))
            for i, n in enumerate(items):
                pos[n["id"]] = (row + i // width[f], col0[f] + i % width[f])
        row += max(sub, 1)
    # 외부 라이브러리는 맨 아래 줄, 쓰는 쪽 아래에
    ext = [n for n in nodes.values() if n["kind"] == "ext"]
    taken = set()
    want = []
    for n in ext:
        us = [pos[a][1] for a, b, _ in arch["edges"] if b == n["id"] and a in pos]
        want.append((sum(us) / len(us) if us else 0, n["id"]))
    for w, nid in sorted(want):
        cands = sorted(range(max(cols, len(ext))), key=lambda x: (abs(x - w), x))
        col = next(x for x in cands if x not in taken)
        taken.add(col)
        pos[nid] = (row, col)
    cols = max(cols, max((p[1] for p in pos.values()), default=0) + 1)
    regions = []
    if len(order) >= 2:
        for f in order:
            regions.append({"kind": "region", "label": "루트" if f == "(루트)" else f, "wraps": [n["id"] for n in folders[f]]})
    return pos, cols, regions


# 그림에 저장소 링크를 붙인다 (소스 링크 기능은 로컬 체크아웃이 필요해서 쓰지 않음).
def _with_repo(spec: dict, data: dict) -> dict:
    """Archify의 소스 링크는 로컬 git 체크아웃이 있어야 검증되므로 쓰지 않음."""
    for c in spec.get("components", []) + spec.get("participants", []):
        c.pop("sources", None)
    return spec


# main 아키텍처 + PR 로 생기는 상자·연결. 삭제되는 것은 지우지 않고 표시만 바꿔서 Before/After 가 한 그림에 보이게 한다.
def merged_arch(before: dict, d: dict) -> dict:
    """main 아키텍처 + PR로 생기는 상자·연결 (삭제되는 것도 남겨 두고 표시만 바꿈)"""
    after = d["after"]
    m = json.loads(json.dumps(before))
    for k in d["added"]:
        m["nodes"][k] = after["nodes"][k]
        m["depth"][k] = after["depth"].get(k, 1)
    have = {(a, b) for a, b, _ in m["edges"]}
    m["edges"] += [e for e in after["edges"] if (e[0], e[1]) not in have]
    return m


# 아키텍처 그림 JSON: 진입점 → 쓰는 파일 → 외부 역할 상자를 층별로 배치하고, PR 이 건드리는 상자·연결은 빨강/주황으로 표시한다.
def build_arch_spec(data: dict, arch: dict, prs: list[dict], title_suffix: str = "", pos_override: dict | None = None,
                    diff: dict | None = None) -> dict:
    nodes = arch["nodes"]
    pos, cols, regions = arch_layout(arch)
    if pos_override:  # Before/After 비교: 원래 있던 상자는 같은 칸에, 새 상자는 빈 칸에
        placed = {}
        used = set()
        for nid, p in pos_override.items():
            if nid in nodes:
                placed[nid] = tuple(p)
                used.add(tuple(p))
        maxr = max([p[0] for p in used] + [0])
        for nid, p in sorted(pos.items(), key=lambda kv: kv[1]):
            if nid in placed:
                continue
            free = sorted(((r, c) for r in range(maxr + 3) for c in range(cols + 1) if (r, c) not in used),
                          key=lambda rc: (abs(rc[0] - p[0]) + abs(rc[1] - p[1]), rc))
            placed[nid] = free[0]
            used.add(free[0])
        pos = placed
        cols = max(p[1] for p in pos.values()) + 1
        regions = []
    touch = _pr_touch(prs)
    overview = len(prs) > 1
    comps = []
    for nid, n in nodes.items():
        r, c = pos[nid]
        sub = n.get("desc") or ("· ".join(n.get("classes", [])[:2]) if n.get("classes") else "")
        comp = {"id": nid, "type": n["type"], "label": n["label"], "row": r, "col": c}
        if sub:
            comp["sublabel"] = sub
        hit = touch.get(n.get("file", ""), [])
        if hit and not overview:
            comp["tag"] = f"#PR {hit[0]['number']} 수정"
        if diff:
            dp = diff["pr"]
            if nid in diff["added"]:
                comp["type"] = "security"
                comp["sublabel"] = f"새로 추가 · #PR {dp['number']} · {dp['author']}"
                comp.pop("tag", None)
            elif nid in diff["removed"]:
                comp["type"] = "cloud"
                comp["sublabel"] = f"PR에서 삭제 · #PR {dp['number']}"
                comp["tag"] = "삭제"
            elif nid in diff["modified"]:
                comp["tag"] = f"#PR {dp['number']} 수정"
        if n.get("file"):
            comp["sources"] = [{"path": n["file"]}]
        comps.append(comp)
    conns = []
    for a, b, lab in arch["edges"]:
        if a not in pos or b not in pos:
            continue
        c = {"id": f"e-{a}-{b}"[:120], "from": a, "to": b}
        if lab and lab != nodes[b]["label"] and _vis(lab) <= 130:
            c["label"] = lab
        if diff and [a, b] in [list(x) for x in diff["added_edges"]]:
            c["variant"] = "security"
            c["label"] = ("+ " + lab) if c.get("label") else "+ 새 연결"
        elif diff and [a, b] in [list(x) for x in diff["removed_edges"]]:
            c["variant"] = "dashed"
            c["label"] = "삭제"
        conns.append(c)
    # 미병합 PR 노드: 오른쪽 열
    pr_col = cols
    for i, p in enumerate(prs[:5] if overview else prs):
        pid = f"pr-{p['number']}"
        hits = []
        for path, _st in p.get("changed", []):
            nid = archmap.fid(path)
            if nid in nodes and nid not in hits:
                hits.append(nid)
        outside = len([x for x in p.get("changed", []) if archmap.fid(x[0]) not in nodes])
        sub = f"{p['author']} · 파일 {p['files']}개" + (" · 초안" if p["draft"] else "")
        if not hits:
            sub += " · 구조 밖 변경"
        comps.append({"id": pid, "type": "security", "label": f"#PR {p['number']}", "sublabel": sub, "row": i, "col": pr_col})
        for nid in hits[: 3 if overview else 8]:
            conns.append({"id": f"{pid}-{nid}"[:120], "from": pid, "to": nid, "variant": "security"})
        _ = outside
    used = {c["type"] for c in comps}
    title = f"{data['repo']} · {data['branch']} {data['sha'][:7]} — 아키텍처" + title_suffix
    spec = {"schema_version": 1, "diagram_type": "architecture",
            "meta": {"title": title, "output": "diagram.html", "quality_profile": "standard",
                     "legend": {"entries": {k: {"label": v} for k, v in ARCH_LEGEND.items() if k in used}}},
            "layout": {"mode": "grid", "cols": pr_col + (1 if prs else 0), "gapX": 70, "gapY": 90, "cellW": 180, "cellH": 64},
            "components": comps, "connections": conns}
    if regions:
        spec["boundaries"] = regions
    notes = []
    if arch.get("other_entries"):
        notes.append(f"다른 실행 파일 {len(arch['other_entries'])}개: " + ", ".join(posixpath.basename(x) for x in arch["other_entries"][:4]))
    if arch.get("excluded"):
        notes.append(f"학습·예제·테스트·레거시 코드 {arch['excluded']}개 파일은 구조에서 뺐어요")
    if arch.get("dropped"):
        notes.append(f"덜 중요한 파일 {arch['dropped']}개 생략")
    if notes:
        spec["meta"]["subtitle"] = " · ".join(notes)[:200]
    return _with_repo(spec, data)


# 핵심 흐름 그림에서 PR 변화를 표시하는 범례 문구.
FLOW_LEGEND_PR = {"default": "호출", "dashed": "외부 라이브러리·장치 호출", "security": "PR로 추가되는 호출",
                  "return": "PR로 삭제되는 호출 (✕)", "emphasis": "PR이 바꾸는 호출"}


# 핵심 흐름 그림(시퀀스) JSON: 참여자 + 호출 순서, 반복 구간 구분. PR 비교면 same/added/removed/changed 를 색으로 표시한다.
def build_flow_spec(data: dict, arch: dict, entry: int, prs: list[dict], merged: dict | None = None,
                    diff: dict | None = None) -> dict:
    flows = arch.get("flows") or []
    if not flows and not merged:
        raise CodemapError("실행 진입점(if __name__ == \"__main__\", main 함수 등)을 찾지 못해 흐름을 그릴 수 없어요.")
    if merged:
        fl = {"entry": merged["entry"], "title": merged["title"], "participants": merged["participants"],
              "steps": [it["step"] for it in merged["items"]]}
        status = [it for it in merged["items"]]
    else:
        fl = flows[max(0, min(entry, len(flows) - 1))]
        status = [None] * len(fl["steps"])
    if not fl["steps"]:
        raise CodemapError(f"{fl['title']}에서 다른 파일을 호출하는 흐름을 찾지 못했어요.")
    touch = _pr_touch(prs)
    nodes_all = dict(arch["nodes"])
    if diff:
        nodes_all.update({k: v for k, v in diff["after"]["nodes"].items() if k not in nodes_all})
    by_file = {n.get("file"): n for n in nodes_all.values() if n.get("file")}
    dp = diff["pr"] if diff else None
    modified_files = {nodes_all[k].get("file") for k in diff["modified"]} if diff else set()
    parts = []
    for p in fl["participants"]:
        sub = p.get("sub") or ""
        if p.get("file") and p["id"] != "p-entry":
            d = by_file.get(p["file"], {}).get("desc")
            sub = f"{d} · {posixpath.basename(p['file'])}" if d else sub
        if p["id"] == "p-entry":
            sub = by_file.get(p.get("file"), {}).get("desc") or "실행 진입점"
        typ = p["type"]
        pst = p.get("status")
        if dp and pst == "added":
            typ, sub = "security", f"새로 추가 · #PR {dp['number']} · {dp['author']}"
        elif dp and pst == "removed":
            typ, sub = "cloud", f"PR에서 빠짐 · #PR {dp['number']}"
        elif dp and p.get("file") in modified_files:
            sub = f"#PR {dp['number']} 수정 · " + sub
        elif not dp and touch.get(p.get("file") or ""):
            hit = touch[p["file"]]
            typ, sub = "security", f"#PR {hit[0]['number']} · {hit[0]['author']} 수정"
        item = {"id": p["id"], "type": typ, "label": p["label"]}
        if sub:
            item["sublabel"] = _short(sub)
        parts.append(item)
    ids = {p["id"] for p in parts}
    msgs, y = [], 200
    init_rng, loop_rng = [], []
    prev_loop = None
    counts = Counter()
    for i, (st, it) in enumerate(zip(fl["steps"], status)):
        if st["from"] not in ids or st["to"] not in ids:
            continue
        if prev_loop is not None and st["loop"] != prev_loop:
            y += 30  # 구간 사이 여백
        prev_loop = st["loop"]
        m = {"id": f"m{i}", "from": st["from"], "to": st["to"], "y": y, "label": st["label"]}
        if st["to"].startswith("p-x-"):
            m["variant"] = "dashed"
        if len(st.get("all", [])) > 1:
            m["note"] = ", ".join(st["all"][:6])[:120]
        kind = it["status"] if it else None
        if kind:
            counts[kind] += 1
        if kind == "added":
            m["variant"], m["label"] = "security", f"+ {st['label']} · #PR {dp['number']}"
        elif kind == "removed":
            m["variant"], m["label"] = "return", f"✕ {st['label']} (삭제)"
        elif kind == "changed":
            m["variant"] = "emphasis"
            ch = [f"+{x}" for x in it["plus"]] + [f"−{x}" for x in it["minus"]]
            m["label"] = f"{st['label']} ({', '.join(ch)[:40]})"
        elif not dp:
            tgt = next((p for p in fl["participants"] if p["id"] == st["to"]), {})
            if touch.get(tgt.get("file") or ""):
                m["variant"] = "security"
        msgs.append(m)
        (loop_rng if st["loop"] else init_rng).append(y)
        y += 46
    segs = []
    if init_rng:
        segs.append({"from": init_rng[0] - 26, "to": init_rng[-1] + 18, "label": "초기화 · 한 번 실행"})
    if loop_rng:
        segs.append({"from": loop_rng[0] - 26, "to": loop_rng[-1] + 18, "label": "반복 루프 (while / for)"})
    h = max(520, y + 90)
    w = max(FLOW_MIN_WIDTH, 160 * len(parts) + 120)
    title = f"{data['repo']} — 핵심 흐름: {fl['title']}"
    sub = f"{fl['entry']} 실행 순서대로 누가 무엇을 호출하는지 (점선 = 외부 라이브러리·장치)"
    if dp:
        title += f" + #PR {dp['number']} 반영 시"
        sub = (f"#PR {dp['number']} · {dp['author']} 병합하면 — 추가 {counts['added']} · 삭제 {counts['removed']} · 변경 {counts['changed']}"
               + (" (새 실행 파일)" if merged.get("new_entry") else ""))
    spec = {"schema_version": 1, "diagram_type": "sequence",
            "meta": {"title": title, "output": "diagram.html",
                     "quality_profile": "standard", "column_fit": "spread", "subtitle": sub,
                     "viewBox": [w, h]},
            "participants": parts, "messages": msgs}
    if dp:
        used = {m.get("variant", "default") for m in msgs}
        spec["meta"]["legend"] = {"entries": {k: {"label": v} for k, v in FLOW_LEGEND_PR.items() if k in used}}
    if segs:
        spec["segments"] = segs
    return _with_repo(spec, data)
