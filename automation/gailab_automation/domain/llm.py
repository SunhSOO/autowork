"""LLM 연결부. 쓸 수 있는 AI가 없거나 호출이 실패하면 None을 돌려주고, 호출하는 쪽이 규칙 기반으로 처리합니다.

provider
  auto        : API 키가 있으면 그 키 → 없으면 이 PC의 Claude Code 로그인 → 둘 다 없으면 규칙 기반
  claude-code : 이 PC에 로그인된 Claude Code(개인 Claude 구독)를 `claude -p`로 호출. API 키·요금 불필요
  anthropic / openai : API 키 사용 (키를 쓴 만큼 요금)
  none        : AI 끄기 (규칙 기반)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# 한 번 묻는 최대 시간. 과업지시서처럼 긴 글도 끝나도록 넉넉히 둔다.
CLAUDE_TIMEOUT = 180  # 초. 과업지시서처럼 긴 글도 처리할 수 있게 넉넉히
# 로그인 확인 결과 캐시 (확인 때마다 claude 를 실행하면 느리므로).
_login_cache: dict = {}  # {"at": 확인 시각, "ok": 로그인 여부}


# claude 실행 파일 위치: PATH 에 없어도 기본 설치 폴더까지 찾는다. 없으면 None → AI 는 꺼진 것으로 취급.
def claude_cli() -> str | None:
    """이 PC의 claude 실행 파일 경로 (PATH에 없어도 기본 설치 위치까지 확인)."""
    home = Path.home()
    return shutil.which("claude") or next(
        (str(p) for p in (home / ".local" / "bin" / "claude.exe", home / ".local" / "bin" / "claude") if p.exists()), None)


# API 키가 환경에 있으면 Claude Code 가 구독 대신 키로 과금하므로, 자식 프로세스에서는 키를 뺀다.
def _child_env() -> dict:
    # API 키가 환경변수에 있으면 Claude Code가 구독 대신 키로 과금하므로 빼고 실행
    return {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}


# 로그인 여부 확인. 로그인된 상태는 5분, 안 된 상태는 10초만 기억해서 방금 로그인한 경우를 빨리 알아챈다.
def claude_login(refresh: bool = False) -> bool:
    """Claude Code에 로그인돼 있는지 (`claude auth status`). 매 요청마다 확인하지 않도록 5분 캐시."""
    ttl = 300 if _login_cache.get("ok") else 10  # 로그인 안 됨은 금방 다시 확인 (방금 로그인했을 수 있음)
    if not refresh and _login_cache and time.time() - _login_cache["at"] < ttl:
        return _login_cache["ok"]
    ok, cli = False, claude_cli()
    if cli:
        try:
            r = subprocess.run([cli, "auth", "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=20, env=_child_env(), **_no_window())
            ok = bool(json.loads(r.stdout or "{}").get("loggedIn"))
        except (OSError, ValueError, subprocess.SubprocessError):
            ok = False
    _login_cache.update(at=time.time(), ok=ok)
    return ok


# 윈도우에서 자식 프로세스가 검은 창을 띄우지 않게 하는 옵션 (다른 OS 는 빈 값).
def _no_window() -> dict:
    # Windows에서 start.bat 뒤로 검은 창이 잠깐씩 뜨지 않게
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


# AI 호출 창구. 호출이 실패하면 예외 대신 None 을 돌려주고, 부르는 쪽(extract·core)이 규칙 기반으로 대신한다.
# 그래서 AI 가 없거나 느려도 수집·보고서가 멈추지 않는다.
class LLM:
    def __init__(self, cfg: dict):
        cfg = cfg or {}
        provider = cfg.get("provider", "auto")
        # auto 우선순위: Anthropic 키 → OpenAI 키 → 이 PC 의 Claude Code 로그인 → 없음(규칙 기반).
        if provider == "auto":
            if os.getenv("ANTHROPIC_API_KEY"):
                provider = "anthropic"
            elif os.getenv("OPENAI_API_KEY"):
                provider = "openai"
            elif claude_cli() and claude_login():
                provider = "claude-code"
            else:
                provider = "none"
        self.provider = provider
        self.cfg = cfg
        self.error: str | None = None  # claude-code 호출 실패 이유 (연결 테스트에서 보여 줌)

    # AI 를 쓸 수 있는 상태인가 (none 이 아니면 True). 키가 유효한지는 실제 호출해 봐야 안다.
    @property
    def enabled(self) -> bool:
        return self.provider != "none"

    # 글 한 덩어리를 요청한다. provider 별로 호출 방식만 다르고 반환은 항상 글 또는 None.
    def text(self, system: str, user: str, max_tokens: int = 2000) -> str | None:
        if self.provider == "claude-code":
            return self._claude_code(system, user)
        if self.provider == "anthropic":
            import anthropic

            client = anthropic.Anthropic()
            r = client.messages.create(
                model=self.cfg.get("anthropic_model", "claude-sonnet-4-5"),
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        if self.provider == "openai":
            from openai import OpenAI

            r = OpenAI().chat.completions.create(
                model=self.cfg.get("openai_model", "gpt-4.1-mini"),
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            )
            return r.choices[0].message.content
        return None

    # claude -p 로 한 번 묻고 답만 받는다. 도구·MCP·스킬을 모두 끄고, 빈 임시 폴더에서 실행해 프로젝트 파일이나 CLAUDE.md 를 읽지 않게 한다.
    def _claude_code(self, system: str, user: str) -> str | None:
        """`claude -p`로 한 번 묻고 답만 받음. 도구·MCP·스킬은 모두 끄고 글만 주고받음 (파일을 건드리지 않음).
        실패하면 None → 호출한 쪽이 규칙 기반으로 처리."""
        self.error = None
        cli = claude_cli()
        if not cli:
            self.error = "이 PC에서 Claude Code(claude)를 찾지 못했어요."
            return None
        cmd = [cli, "-p", "--output-format", "text", "--system-prompt-file", "system.txt", "--tools", "",
               "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
        if self.cfg.get("claude_code_model"):
            cmd += ["--model", self.cfg["claude_code_model"]]
        try:
            with tempfile.TemporaryDirectory(prefix="gailab-ai-") as cwd:  # 빈 폴더에서 실행: 프로젝트 파일·CLAUDE.md를 읽지 않게
                # 지침은 파일로 전달 (여러 줄 글자를 명령줄로 넘기면 Windows에서 깨질 수 있음)
                Path(cwd, "system.txt").write_text(system, encoding="utf-8")
                # 긴 본문은 명령줄 길이 제한(Windows)을 피하려고 표준입력으로 전달
                r = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=CLAUDE_TIMEOUT, cwd=cwd, env=_child_env(), **_no_window())
        except subprocess.TimeoutExpired:
            self.error = f"Claude Code 응답이 {CLAUDE_TIMEOUT}초 안에 오지 않았어요."
            return None
        except OSError as e:
            self.error = f"Claude Code 실행 실패: {e}"
            return None
        out = (r.stdout or "").strip()
        if r.returncode != 0 or not out:
            msg = ((r.stderr or "") + "\n" + out).strip()
            self.error = msg[-300:] or f"Claude Code 종료 코드 {r.returncode}"
            if re.search(r"log ?in|auth|credential|/login", msg, re.I):
                _login_cache.clear()
                self.error = "Claude Code 로그인이 필요해요. 명령 프롬프트에서 claude 를 실행해 로그인하세요."
            return None
        return out

    # AI 에게 JSON 객체 하나만 답하게 하고, 응답에서 {...} 부분만 뽑아 dict 로 읽는다. 읽을 수 없으면 None.
    # 예: '네, 결과입니다 {"candidates": []}' → {'candidates': []}
    def json(self, system: str, user: str) -> dict | None:
        out = self.text(system + "\n\n반드시 JSON 객체 하나만 출력하세요. 설명 문장 금지.", user)
        if not out:
            return None
        m = re.search(r"\{.*\}", out, re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
