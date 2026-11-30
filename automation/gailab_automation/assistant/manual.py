"""사용 방법 메뉴얼(메뉴얼.md) 찾기 — AI 질문하기가 "이거 어떻게 해?"에 답할 때 쓴다 (mcp_server 의 get_manual 도구).

메뉴얼은 `## 질문 형태의 제목` 단위로 나뉘어 있고, 물어본 말과 가장 잘 맞는 몇 개 항목의 전문을 돌려준다.
LLM 이 아니라 단어 겹침으로 고르므로 항상 같은 결과가 나오고, 고른 항목을 AI 가 읽고 답한다.
"""
from __future__ import annotations

import re
from pathlib import Path

MANUAL_NAME = "메뉴얼.md"
TOP = 3   # 한 번에 돌려줄 항목 수
# 질문에 흔히 들어가지만 항목을 가리는 데 도움이 안 되는 말
STOP = {"어떻게", "어떡해", "하는", "하려면", "하면", "해요", "해야", "할까", "알려줘", "알려", "방법", "사용", "사용법", "이거", "그거", "뭐야", "무엇", "어디", "어디서", "있어", "있나요",
        "좀", "것", "수", "때", "위해", "대해", "관련", "기능", "화면", "메뉴", "해줘", "주세요", "설명"}
# 사용자가 흔히 쓰는 다른 말 → 메뉴얼의 표기 (질문에서 먼저 바꾼다)
SYNONYMS = {"깃허브": "github", "깃헙": "github", "깃": "github", "비번": "비밀번호", "패스워드": "비밀번호", "엑셀파일": "엑셀", "한글파일": "한글", "hwp": "한글", "hwpx": "한글",
            "지우기": "삭제", "지우": "삭제", "일정표": "wbs", "간트": "일정", "드라이브": "드라이브", "구글드라이브": "드라이브", "ai대화": "질문하기", "챗봇": "질문하기", "채팅": "질문하기"}
JOSA = ("에서", "으로", "에게", "까지", "부터", "하고", "이랑", "을", "를", "은", "는", "이", "가", "에", "로", "의", "도", "만", "와", "과")


# 메뉴얼 파일 위치: 프로젝트 폴더(cfg['_base'])의 메뉴얼.md, 없으면 코드 폴더 옆.
def manual_path(base: str | Path | None = None) -> Path:
    for b in (base, Path(__file__).resolve().parent.parent.parent):
        for rel in (Path("docs") / MANUAL_NAME, Path(MANUAL_NAME)):   # docs/메뉴얼.md, 없으면 예전 위치
            if b and (Path(b) / rel).is_file():
                return Path(b) / rel
    return Path(__file__).resolve().parent.parent.parent / "docs" / MANUAL_NAME


# '## ' 제목 단위로 나눈다. 예: [('처음 시작하려면 어떻게 해요?', '1. ...'), ...]. 맨 앞 소개글은 제외.
def sections(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            out[-1][1].append(line)
    return [(t, "\n".join(b).strip()) for t, b in out]


# 질문에서 찾을 말을 뽑는다. 조사를 떼고(삭제를→삭제) 흔한 말은 뺀다. 예: '작업 삭제는 어떻게 해?' → ['작업', '삭제']
def keywords(q: str) -> list[str]:
    out: list[str] = []
    for w in re.findall(r"[0-9A-Za-z가-힣.]+", q or ""):
        w = SYNONYMS.get(w.lower(), w)
        cands = [w]
        for j in JOSA:
            if w.endswith(j) and len(w) - len(j) >= 2:
                cands.append(w[: -len(j)])
        w = min(cands, key=len) if len(cands) > 1 else w
        if len(w) >= 2 and w not in STOP and w not in out:
            out.append(w)
    return out


# 항목 점수: 제목에 있으면 3점, 본문에 있으면 1점 (단어마다). 점수 높은 순.
def search(text: str, q: str, top: int = TOP) -> list[tuple[str, str]]:
    secs = sections(text)
    ks = keywords(q)
    scored = []
    for i, (title, body) in enumerate(secs):
        s = sum((3 if k.lower() in title.lower() else 0) + (1 if k.lower() in body.lower() else 0) for k in ks)
        if s:
            scored.append((-s, i, title, body))
    scored.sort()
    return [(t, b) for _, _, t, b in scored[:top]]


# AI 도구가 돌려줄 값: 맞는 항목 전문 + 전체 목차. 맞는 것이 없으면 목차만 (AI 가 목차에서 고르거나 '메뉴얼에 없다'고 답한다).
def lookup(base, question: str | None = None) -> dict:
    p = manual_path(base)
    if not p.is_file():
        return {"error": "메뉴얼 파일(메뉴얼.md)을 찾지 못했어요."}
    text = p.read_text(encoding="utf-8")
    toc = [t for t, _ in sections(text)]
    hits = search(text, question or "")
    return {"sections": [{"title": t, "text": b} for t, b in hits], "toc": toc,
            "note": "sections 가 비어 있으면 toc 에서 가까운 제목을 골라 get_manual 을 다시 부르거나, 메뉴얼에 없다고 답하세요."}
