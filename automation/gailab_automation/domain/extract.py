"""원문(메일·회의록 등)에서 '결정 후보'를 뽑는 부분.

LLM이 있으면 LLM이 뽑고, 없으면 날짜 규칙으로 뽑습니다.
어느 쪽이든 결과는 '후보'일 뿐이고, 담당자가 confirm 해야 결정이 됩니다.
"""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import re
from email.utils import parsedate_to_datetime
from pathlib import Path

from .vault import to_date

# 원문에서 날짜를 찾는 패턴 (앞쪽이 우선, 겹치면 먼저 찾은 것만 인정).
# 예: '2026-11-06', '2026년 11월 6일', '11/6', '11월 6일' (연도가 없으면 기준 날짜의 연도).
DATE_PATTERNS = [
    re.compile(r"(?P<y>\d{4})[-.](?P<m>\d{1,2})[-.](?P<d>\d{1,2})"),
    re.compile(r"(?P<y>\d{4})년\s*(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일"),
    re.compile(r"(?<![\d/])(?P<m>\d{1,2})/(?P<d>\d{1,2})(?![\d/])"),
    re.compile(r"(?<!\d)(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일"),
]


# 글 속의 날짜를 나온 순서대로 돌려준다. 예: '납기를 11/6로 변경 (기존 10/30)' → [11-06, 10-30]
# 존재하지 않는 날짜(2월 31일 등)와 이미 잡힌 구간 안의 숫자는 건너뛴다.
def find_dates(text: str, base: dt.date) -> list[dt.date]:
    found, taken = [], []
    for pat in DATE_PATTERNS:
        for m in pat.finditer(text):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue
            y = int(m.group("y")) if m.groupdict().get("y") else base.year
            try:
                d = dt.date(y, int(m.group("m")), int(m.group("d")))
            except ValueError:
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), d))
    return [d for _, d in sorted(found)]


# ---------------- 메일 파일 읽기 ----------------
# 메일 파일(.eml)을 앱 공통 형식으로 읽는다: 본문(plain 우선), 첨부(파일명+내용), 받은 시각(시간대 제거).
def parse_eml(path: Path) -> dict:
    msg = email.message_from_bytes(Path(path).read_bytes(), policy=email.policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = body.get_content() if body else ""
    attachments = []
    for part in msg.iter_attachments():
        attachments.append({"filename": part.get_filename(), "data": part.get_payload(decode=True)})
    received = parsedate_to_datetime(msg["Date"]) if msg["Date"] else dt.datetime.now()
    return {
        "kind": "mail",
        "subject": str(msg["Subject"] or ""),
        "from": str(msg["From"] or ""),
        "to": str(msg["To"] or ""),
        "cc": str(msg["Cc"] or ""),
        "received": received.replace(tzinfo=None),
        "text": text,
        "attachments": attachments,
    }


# ---------------- 규칙 기반 추출 ----------------
# 이 결정과 관련 있는 메일인지 판단할 단어들. 예: topic '최종보고서-납기' → ['최종보고서', ...제목 속 3자 이상 단어]
def _subject_word(topic: str, meta: dict) -> list[str]:
    words = [topic.split("-")[0]]
    words += [w for w in str(meta.get("title", "")).split() if len(w) >= 3 and w not in ("제출", "납기")]
    return list(dict.fromkeys(words))


# AI 없이 날짜 규칙으로 변경 후보를 뽑는다 (기한 종류 결정만).
# 조건: 줄에 날짜가 있고 + 결정 주제 단어가 있고 + '납기·제출·일정·기한·마감' 말이 있고 + 현재 값과 다른 날짜.
# 예: '최종보고서 제출 일정을 11/6로 조정 요청' → {topic: 최종보고서-납기, old: 10-30, new: 11-06, status_hint: request}
# '확정'이 들어 있으면 confirmed, 아니면 request. 같은 주제는 마지막 날짜 하나만 남긴다.
def rule_extract(text: str, base: dt.date, decisions: dict[str, dict]) -> list[dict]:
    lines = [l.strip(" -•\t") for l in text.splitlines() if l.strip()]
    reason = next((l for l in lines if re.search(r"반영|위해|때문|사유", l) and not find_dates(l, base)), "")
    out = {}
    for line in lines:
        dates = find_dates(line, base)
        if not dates:
            continue
        for topic, meta in decisions.items():
            if meta.get("kind") != "deadline":
                continue
            if not any(w in line or w in text[:200] for w in _subject_word(topic, meta)):
                continue
            if not re.search(r"납기|제출|일정|기한|마감", line):
                continue
            current = to_date(meta.get("value"))
            new = [d for d in dates if d != current]
            if not new:
                continue
            out[topic] = {
                "topic": topic,
                "title": meta.get("title", topic),
                "kind": "deadline",
                "old": current.isoformat() if current else None,
                "new": new[-1].isoformat(),
                "status_hint": "confirmed" if "확정" in line else "request",
                "reason": reason or line,
                "evidence": line,
            }
    return list(out.values())


# ---------------- LLM 추출 ----------------
# AI에게 주는 지시문. 출력 JSON 형식을 바꾸면 llm_extract 와 core.ingest 의 후보 처리도 맞춰야 한다.
SYSTEM = """당신은 공공 SI 프로젝트의 PM 보조입니다.
원문에서 프로젝트 '기준'을 바꾸는 내용(납기·일정, 범위, 산출물, 담당자 변경)만 결정 후보로 뽑습니다.
단순 인사, 이미 알고 있는 내용과 같은 값은 제외합니다.
기존 결정 목록에 같은 주제가 있으면 그 topic 값을 그대로 쓰고, 없으면 '<대상>-<항목>' 형태로 새로 만듭니다.
출력 형식:
{"candidates":[{"topic":"최종보고서-납기","title":"최종보고서 제출 납기","kind":"deadline|scope|deliverable|owner|other",
"old":"기존 값 또는 null","new":"새 값(날짜는 YYYY-MM-DD)","status_hint":"request|confirmed",
"reason":"변경 이유 한 문장","evidence":"원문에서 근거가 되는 문장 그대로"}],
"todos":[{"what":"할 일","owner":"담당 또는 null","due":"YYYY-MM-DD 또는 null"}]}
request = 상대가 요청만 한 상태, confirmed = 회의 등에서 합의·확정된 상태."""


# AI로 후보를 뽑는다. 기존 결정 목록을 같이 줘서 같은 주제는 같은 topic 이름을 쓰게 한다. AI 응답을 못 읽으면 None.
def llm_extract(llm, text: str, base: dt.date, decisions: dict[str, dict]) -> list[dict] | None:
    existing = "\n".join(f"- {t}: {m.get('title')} = {m.get('value')}" for t, m in decisions.items()) or "(없음)"
    user = f"기준 날짜: {base.isoformat()}\n\n[기존 결정]\n{existing}\n\n[원문]\n{text}"
    data = llm.json(SYSTEM, user)
    if data is None:
        return None
    return data.get("candidates", [])


# 후보 추출의 입구: AI가 켜져 있고 결과가 있으면 그것을, 아니면 규칙 기반 결과를 쓴다 (AI 오류가 수집을 막지 않음).
def extract(llm, text: str, base: dt.date, decisions: dict[str, dict]) -> list[dict]:
    if llm and llm.enabled:
        r = llm_extract(llm, text, base, decisions)
        if r is not None:
            return r
    return rule_extract(text, base, decisions)


# ---------------- 과업지시서 → 초기 결정 ----------------
# 과업지시서의 '<산출물>을 YYYY년 M월 D일까지 제출' 문장 패턴. 예: '최종보고서를 2026년 10월 30일까지 제출'
SOW_PAT = re.compile(r"(\S+?)[을를]\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일까지\s*제출")


# 과업지시서에서 제출 기한을 초기 결정으로 만든다. 예: 위 문장 → {topic: '최종보고서-납기', value: '2026-10-30', clause: '제7조'}
# '#' 제목의 '제N조'를 조항으로 기억해 붙인다.
def sow_deadlines(text: str) -> list[dict]:
    out, clause = [], ""
    for line in text.splitlines():
        h = re.match(r"#+\s*(제\d+조)", line)
        if h:
            clause = h.group(1)
        for m in SOW_PAT.finditer(line):
            name = m.group(1)
            out.append({
                "topic": f"{name}-납기",
                "title": f"{name} 제출 납기",
                "kind": "deadline",
                "value": dt.date(int(m.group(2)), int(m.group(3)), int(m.group(4))).isoformat(),
                "clause": clause,
                "evidence": line.strip(),
            })
    return out
