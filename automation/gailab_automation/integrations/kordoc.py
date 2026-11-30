"""Kordoc 연동: Markdown 보고서 → 한글(HWPX).

Kordoc (MIT, https://github.com/chrisryugj/kordoc) 은 폴더 안 tools/kordoc 에 설치되어 있고
Node.js 20 이상으로 실행합니다.
  - 변환:     node tools/kordoc/node_modules/kordoc/dist/cli.js generate 입력.md -o 출력.hwpx --preset 보고서
  - 회사 양식: node ... profile 회사양식.hwpx  → 표 서식 JSON → generate --profile 로 재현
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# 설치하는 Kordoc 버전 (고정). 올리면 양식·변환 결과가 달라질 수 있으니 변환 시험 후에 바꾼다.
VERSION = "4.16.0"
PDFJS_VERSION = "4.10.38"  # PDF 읽기 (Kordoc 4.16.0 의 선택 의존성 ^4.10.38)
# 한글 문서 양식 8가지. 화면의 양식 고르기와 같은 목록이다.
PRESETS = ["보고서", "개조식", "계획서", "회의록", "기안문", "통지", "업무보고", "보도자료"]
# 초안 종류별 기본 양식. 문서에 직접 고른 양식이 있으면 그것이 우선 (preset_for).
KIND_PRESET = {"회의록": "회의록", "주간보고": "업무보고", "월간보고": "업무보고"}  # 초안 종류 → 기본 한글 양식


# '내 양식': 기본 8가지 틀 위에 글꼴·크기·표지·결재란 같은 옵션을 얹어 이름을 붙인 것 (연결 설정 → Kordoc → 내 양식에서 만든다).
# 저장 위치: local_settings.yaml 의 kordoc.forms.<이름>. Kordoc 안에 새 양식을 넣는 게 아니라, 변환할 때 기본 틀 이름과 옵션을 함께 넘기는 방식이다.
# 빈 칸은 '기본 틀 그대로'. 예: {"base": "보고서", "font": "gothic", "pt": 11, "approval": "담당,팀장", "page_numbers": "on"}
ONOFF = ("", "on", "off")
HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}")


def forms(cfg: dict) -> dict:
    """저장된 내 양식 {이름: 옵션}."""
    return dict((cfg.get("kordoc") or {}).get("forms") or {})


def preset_names(cfg: dict) -> list[str]:
    """고를 수 있는 양식 이름: 기본 8가지 + 내 양식."""
    return PRESETS + [n for n in forms(cfg) if n not in PRESETS]


# 화면에서 받은 값을 검사해 깨끗한 옵션으로 만든다. 잘못된 값은 무엇을 고칠지 알려 주는 SystemExit.
def clean_form(name: str, f: dict) -> tuple[str, dict]:
    name = (name or "").strip()
    if not name or len(name) > 20 or any(ord(c) < 32 for c in name):
        raise SystemExit("양식 이름은 1~20자로 적어 주세요.")
    if name in PRESETS:
        raise SystemExit(f"'{name}'은 기본 양식 이름이라 쓸 수 없어요. 다른 이름을 정해 주세요.")
    f = f or {}
    out = {"base": f.get("base") or "보고서"}
    if out["base"] not in PRESETS:
        raise SystemExit("기본 틀은 8가지 중에서 고르세요.")
    font = (f.get("font") or "").strip()
    if font not in ("", "myeongjo", "gothic"):
        raise SystemExit("글꼴은 함초롬바탕(명조) 또는 맑은 고딕(고딕) 중에서 고르세요.")
    out["font"] = font
    for key, label, lo, hi in (("pt", "글자 크기", 8, 20), ("line_spacing", "줄간격", 100, 250)):
        raw = str(f.get(key) if f.get(key) is not None else "").strip()
        if raw:
            try:
                v = float(raw)
            except ValueError:
                raise SystemExit(f"{label}은 숫자로 입력하세요.") from None
            if not lo <= v <= hi:
                raise SystemExit(f"{label}은 {lo}~{hi} 사이로 입력하세요.")
            out[key] = int(v) if v == int(v) else round(v, 1)
        else:
            out[key] = ""
    out["org"] = (f.get("org") or "").strip()[:40]
    labels = [x.strip() for x in re.split(r"[,，]", f.get("approval") or "") if x.strip()]
    if len(labels) > 6 or any(len(x) > 10 for x in labels):
        raise SystemExit("결재란은 쉼표로 나눠 6칸까지, 칸마다 10자 이내로 적어 주세요. 예: 담당,팀장,과장")
    out["approval"] = ",".join(labels)
    for key, label in (("cover", "표지"), ("toc", "목차"), ("page_numbers", "쪽번호")):
        v = (f.get(key) or "").strip()
        if v not in ONOFF:
            raise SystemExit(f"{label}은 기본·켜기·끄기 중에서 고르세요.")
        out[key] = v
    for key, label in (("band_color", "제목 띠 색"), ("band_text_color", "제목 띠 글자색")):
        v = (f.get(key) or "").strip()
        if v and not HEX_RE.fullmatch(v):
            raise SystemExit(f"{label}은 #003366 같은 색 번호(#과 6자리)로 입력하세요.")
        out[key] = v
    return name, out


# 내 양식 옵션 → kordoc generate 옵션 목록 (빈 칸은 넘기지 않아 기본 틀 그대로).
def form_args(f: dict) -> list[str]:
    args: list[str] = []
    for key, flag in (("font", "--font"), ("pt", "--pt"), ("line_spacing", "--line-spacing"), ("org", "--org"),
                      ("approval", "--approval"), ("band_color", "--band-color"), ("band_text_color", "--band-text-color")):
        if f.get(key) not in (None, ""):
            args += [flag, str(f[key])]
    for key, on, off in (("cover", "--cover", "--no-cover"), ("toc", "--toc", "--no-toc"),
                         ("page_numbers", "--page-numbers", "--no-page-numbers")):
        if f.get(key) == "on":
            args.append(on)
        elif f.get(key) == "off":
            args.append(off)
    return args


# 예: 문서에 양식이 없고 종류가 '주간보고' → '업무보고'. 종류도 모르면 연결 설정의 기본 양식, 그것도 없으면 '보고서'.
def preset_for(cfg: dict, meta: dict) -> str:
    """문서에 고른 양식 → 초안 종류에 맞는 양식 → 연결 설정의 기본 양식 순."""
    p = meta.get("preset")
    if p in preset_names(cfg):   # 지운 '내 양식'이 문서에 남아 있으면 아래 기본값으로 넘어간다
        return p
    return KIND_PRESET.get(meta.get("kind") or "") or (cfg.get("kordoc") or {}).get("preset") or "보고서"


# Kordoc 설치 위치: tools/kordoc (프로젝트 폴더 안, git 에는 올리지 않음).
def tools_dir(base) -> Path:
    return Path(base).resolve() / "tools" / "kordoc"


def cli_path(base) -> Path:
    root=Path(os.environ['GAILAB_TOOLS_ROOT'])/'kordoc' if os.getenv('GAILAB_TOOLS_ROOT') else tools_dir(base)
    return root / "node_modules" / "kordoc" / "dist" / "cli.js"


# node 위치. 설치 직후에는 PATH 가 아직 갱신되지 않았을 수 있어 윈도우 기본 설치 폴더도 확인한다.
def find_node() -> str | None:
    """PATH에서 node를 찾고, 없으면 윈도우 기본 설치 위치도 확인 (설치 직후 PATH가 갱신되지 않은 경우)."""
    found = shutil.which("node")
    if found:
        return found
    for p in [r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\nodejs\node.exe")]:
        if os.path.exists(p):
            return p
    return None


# npm 위치: PATH → node 와 같은 폴더.
def find_npm(node: str | None) -> str | None:
    found = shutil.which("npm")
    if found:
        return found
    if node:
        for name in ("npm.cmd", "npm"):
            p = Path(node).parent / name
            if p.exists():
                return str(p)
    return None


# 외부 프로그램 실행 공통 (출력은 글자로 받고 깨진 글자는 대체). 시간 초과는 호출한 쪽 timeout 으로.
def _run(args: list[str], timeout=180, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, cwd=cwd)


# 연결 설정 화면용 상태: Node 20 이상 + Kordoc 설치 여부 → ready.
def status(base) -> dict:
    node = find_node()
    node_ver = None
    if node:
        try:
            node_ver = _run([node, "--version"], timeout=15).stdout.strip()
        except Exception:  # noqa: BLE001
            node_ver = None
    pkg = cli_path(base).parent.parent / "package.json"
    kver = json.loads(pkg.read_text(encoding="utf-8")).get("version") if pkg.exists() else None
    ok_node = bool(node_ver and int(re.sub(r"\D.*", "", node_ver.lstrip("v")) or 0) >= 20)
    return {"node": node_ver, "node_ok": ok_node, "kordoc": kver, "ready": ok_node and bool(kver)}


# 변환 전 준비 확인. 없으면 사용자가 눌러야 할 버튼을 안내하는 SystemExit.
def _need(base) -> str:
    node = find_node()
    if not node:
        raise SystemExit("Node.js가 없습니다. 연결 설정 → Kordoc에서 'Node.js 설치'를 누르거나 https://nodejs.org 에서 LTS를 설치한 뒤, 프로그램을 다시 실행하세요.")
    if not cli_path(base).exists():
        raise SystemExit("Kordoc이 설치되어 있지 않습니다. 연결 설정 → Kordoc에서 'Kordoc 설치'를 누르세요.")
    return node


# 한글로 바꾸기 전에 관리용 머리말(---)을 떼고 [[링크]]는 이름만 남긴다. 예: '[[최종보고서-납기]]' → '최종보고서-납기'
def strip_front(md: str) -> str:
    """노트 맨 위 --- 관리용 정보 --- 제거 + [[링크]] 표기 정리."""
    md = re.sub(r"^---\n.*?\n---\n", "", md, flags=re.S)
    return re.sub(r"\[\[([^\]]+)\]\]", r"\1", md)


# MD → HWPX. 설정에 command 가 있으면 그 명령을 쓰고(입력·출력 경로를 {input} {output} 으로 치환), 없으면 설치된 Kordoc 으로 변환한다.
# 회사 양식(profile)이 있으면 표 서식을 그 모양으로 재현한다. 결과 파일이 없으면 오류.
def convert(cfg: dict, md_path: Path, out_path: Path, preset: str | None = None, form: dict | None = None) -> Path:
    """Markdown 파일 → HWPX. config.kordoc(preset, org, profile, command) 사용. form 을 주면 저장하지 않은 '내 양식' 옵션으로 변환 (미리보기용)."""
    k = cfg.get("kordoc") or {}
    base = cfg["_base"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "input.md"
        src.write_text(strip_front(Path(md_path).read_text(encoding="utf-8")), encoding="utf-8")
        if k.get("command"):  # 직접 지정한 명령이 있으면 그대로 사용
            import shlex
            args = shlex.split(k["command"].format(input=src, output=out_path), posix=os.name != "nt")
            exe = shutil.which(args[0]) or args[0]
            r = _run([exe, *args[1:]])
        else:
            node = _need(base)
            use = preset or k.get("preset") or "보고서"
            mine = form or forms(cfg).get(use)   # '내 양식'이면 기본 틀 + 저장한 옵션으로 변환 (기관명은 양식에 적은 것이 먼저)
            args = [node, str(cli_path(base)), "generate", str(src), "-o", str(out_path), "--preset", mine["base"] if mine else use]
            if mine:
                args += form_args(mine)
            if k.get("org") and not (mine and mine.get("org")):
                args += ["--org", k["org"]]
            prof = k.get("profile")
            if prof and (Path(base) / prof).exists():
                args += ["--profile", str(Path(base) / prof)]
            r = _run(args)
    if r.returncode != 0 or not out_path.exists():
        raise SystemExit("한글 변환 실패:\n" + (r.stderr or r.stdout)[-800:])
    return out_path


# 파일 형식 분류: Kordoc 이 읽는 것 / 직접 읽는 글자 파일 / 한글 파일(변환 대상에서 제외).
KORDOC_EXT = {".docx", ".pdf", ".xlsx", ".xls", ".hwp", ".hwpx", ".hml"}  # Kordoc이 읽는 문서 형식
TEXT_EXT = {".md", ".txt", ".csv"}
HANGUL_EXT = {".hwp", ".hwpx"}
CONVERTIBLE = (KORDOC_EXT | TEXT_EXT) - HANGUL_EXT  # 한글로 바꿀 수 있는 형식


# CSV 를 마크다운 표로. 칸 안의 | 와 줄바꿈을 정리하고, 줄마다 칸 수를 맞춘다 (과업지시서 표를 읽는 extract._table_tasks 의 입력 형태).
def _csv_md(text: str) -> str:
    import csv
    import io

    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if not rows:
        return ""
    w = max(len(r) for r in rows)
    cell = lambda c: c.replace("|", "\\|").replace("\n", " ").strip()  # noqa: E731
    rows = [[cell(c) for c in r] + [""] * (w - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * w]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


# 문서 → 마크다운 글. 글자 파일은 utf-8(BOM 포함) → cp949 순으로 해독, Word·PDF·엑셀·한글은 Kordoc 으로.
# 읽지 못하면 파일이 열려 있거나 암호가 걸렸는지 확인하라고 안내한다.
def file_to_md(cfg: dict, path: Path) -> str:
    """문서 파일 → Markdown. Word·PDF·엑셀·한글은 Kordoc으로, md·txt·csv는 직접 읽음."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in TEXT_EXT:
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp949"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8", errors="replace")
        if ext == ".csv":
            return f"# {path.stem}\n\n" + _csv_md(text)
        return text if ext == ".md" or text.lstrip().startswith("#") else f"# {path.stem}\n\n" + text
    if ext not in KORDOC_EXT:
        raise SystemExit(f"{ext} 파일은 한글로 바꿀 수 없어요. (가능: Word·PDF·엑셀·CSV·텍스트)")
    base = cfg["_base"]
    node = _need(base)
    with tempfile.TemporaryDirectory() as d:
        src, md = Path(d) / ("input" + ext), Path(d) / "input.md"
        src.write_bytes(path.read_bytes())
        r = _run([node, str(cli_path(base)), str(src), "-o", str(md)], cwd=d)
        text = md.read_text(encoding="utf-8") if md.exists() else ""
        if r.returncode != 0 or not text.strip():
            raise SystemExit(f"{path.name} 내용을 읽지 못했어요 (파일이 열려 있거나 암호가 걸려 있는지 확인하세요).\n" + (r.stderr or r.stdout)[-400:])
        return text


# 한글 파일을 쪽 모양 그대로의 HTML 로 그린다 (미리보기 창용, 저장 전에 양식을 확인).
def render_html(cfg: dict, hwpx: Path, out_html: Path) -> Path:
    """한글(.hwpx) → 페이지 모양 그대로의 HTML (미리보기용, kordoc render)."""
    node = _need(cfg["_base"])
    r = _run([node, str(cli_path(cfg["_base"])), "render", str(hwpx), "--format", "html", "-o", str(out_html), "--silent"])
    if r.returncode != 0 or not out_html.exists():
        raise SystemExit("미리보기를 그리지 못했어요.\n" + (r.stderr or r.stdout)[-400:])
    return out_html


# 회사 표준 양식(.hwpx)에서 표 서식을 뽑아 tools/kordoc/profile.json 으로 저장. 이후 변환에서 --profile 로 쓴다.
def make_profile(cfg: dict, hwpx_bytes: bytes, name: str) -> str:
    """회사 표준 양식(HWPX)에서 표 서식 프로필 추출 → tools/kordoc/profile.json"""
    base = cfg["_base"]
    node = _need(base)
    tdir = tools_dir(base)
    tdir.mkdir(parents=True, exist_ok=True)
    form = tdir / ("company_form" + (Path(name).suffix or ".hwpx"))
    form.write_bytes(hwpx_bytes)
    out = tdir / "profile.json"
    made = form.with_name(form.stem + ".profile.json")  # kordoc profile 은 <양식>.profile.json 파일로 저장
    made.unlink(missing_ok=True)
    r = _run([node, str(cli_path(base)), "profile", str(form)])
    if r.returncode != 0 or not made.exists():
        raise SystemExit("양식 서식 추출 실패 (HWPX 파일인지 확인하세요):\n" + (r.stderr or r.stdout)[-600:])
    out.write_text(made.read_text(encoding="utf-8"), encoding="utf-8")
    made.unlink(missing_ok=True)
    return "tools/kordoc/profile.json"


# tools/kordoc 에 npm 으로 Kordoc 설치 (선택 의존성 제외, 최대 10분).
# 단, PDF 읽기에 필요한 pdfjs-dist 는 Kordoc 의 선택 의존성이라 --omit=optional 로 빠지므로 직접 함께 설치한다.
def install(base) -> str:
    node = find_node()
    npm = find_npm(node)
    if not npm:
        raise SystemExit("Node.js(npm)가 없습니다. 먼저 'Node.js 설치'를 누르세요.")
    tdir = tools_dir(base)
    tdir.mkdir(parents=True, exist_ok=True)
    if not (tdir / "package.json").exists():
        (tdir / "package.json").write_text('{"name":"gailab-kordoc","private":true}', encoding="utf-8")
    r = _run([npm, "install", f"kordoc@{VERSION}", f"pdfjs-dist@{PDFJS_VERSION}", "--omit=optional", "--no-audit", "--no-fund"], timeout=600, cwd=str(tdir))
    if r.returncode != 0:
        raise SystemExit("Kordoc 설치 실패:\n" + (r.stderr or r.stdout)[-800:])
    return VERSION


# 윈도우 전용: winget 으로 Node.js LTS 설치. 이미 설치돼 있으면 성공으로 본다.
def install_node() -> str:
    """윈도우: winget으로 Node.js LTS 설치."""
    if os.name != "nt":
        raise SystemExit("윈도우에서만 자동 설치를 지원합니다. https://nodejs.org 에서 설치하세요.")
    winget = shutil.which("winget")
    if not winget:
        raise SystemExit("winget을 찾을 수 없습니다. https://nodejs.org 에서 LTS 버전을 설치하세요.")
    r = _run([winget, "install", "-e", "--id", "OpenJS.NodeJS.LTS", "--accept-source-agreements",
              "--accept-package-agreements", "--silent"], timeout=900)
    if r.returncode != 0 and "already installed" not in (r.stdout + r.stderr).lower() and "이미 설치" not in (r.stdout + r.stderr):
        raise SystemExit("Node.js 설치 실패 (관리자 권한이 필요할 수 있어요). https://nodejs.org 에서 직접 설치하세요.\n" + (r.stdout + r.stderr)[-500:])
    return "Node.js 설치 완료. 검은 창을 닫고 start.bat을 다시 실행하세요."
