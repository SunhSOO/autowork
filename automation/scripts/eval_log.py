"""AI 평가용 로그 파일을 쉽게 남기는 도우미 (파이썬 표준 라이브러리만 사용, 앱과 따로 쓴다).

모델을 개발·테스트하는 코드에서 요청마다 입력·정답·출력·응답 시간을 한 줄씩 남기면, 앱의 'AI 평가'가 그 로그를 읽어 지표를 계산한다.
로그 파일이나 폴더가 없으면 알아서 만든다 (이미 있으면 뒤에 이어서 쓴다).

사용 예 1) 내 테스트 코드에 넣기 — 이 파일을 복사하거나 `sys.path` 에 scripts 폴더를 넣고 import 한다.

    from eval_log import EvalLog
    log = EvalLog("logs/run.jsonl")                      # 폴더·파일이 없으면 만든다
    for x, y in test_data:
        pred = log.call(model, x, label=y)               # model(x) 시간을 재서 label·pred·latency_ms 를 한 줄로 남긴다 (오류가 나면 error 로 남기고 계속)
    # 칸을 직접 정하고 싶으면:
    with log.timer() as t:
        out = model(x)
    log.write(label=y, pred=out, latency_ms=t.ms)

  종류별 칸 (앱 'AI 평가'의 '로그 형식'과 같다):
    분류·이미지 분류 label · pred (이미지 분류는 ranked: 확률 높은 순 목록도 가능)    회귀 label · pred (숫자)
    자연어·음성       label(정답 문장) · pred(출력 문장) · (자연어) logprob · tokens
    생성형            output · logprob · tokens · human_score
    추천              ranked(추천 순위 목록) · relevant(실제 관련 항목 목록) · rating(실제 평점) + pred(예측 평점)
    객체 탐지         gt=[{box:[x1,y1,x2,y2], label}] · pred=[{box, label, score}]
    강화학습          reward · success(true/false) · episode_length
    공통(선택)        ts(자동) · latency_ms · error · cpu_pct · mem_mb

사용 예 2) 샘플 로그 만들기 (화면·계산 시험용 가짜 데이터, 모델은 돌리지 않는다)

    python scripts/eval_log.py sample classification "C:/내폴더/logs/sample.jsonl"
    python scripts/eval_log.py sample all "C:/내폴더/logs"        # 종류별 파일을 한꺼번에
    python scripts/eval_log.py kinds                              # 종류 이름 보기
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import time
from pathlib import Path

KINDS = ["classification", "regression", "nlp", "recommender", "image_classification",
         "object_detection", "speech_recognition", "generative", "reinforcement_learning"]


class _Timer:
    """with log.timer() as t: ... → t.ms 에 걸린 시간(밀리초)."""

    def __enter__(self):
        self._t0 = time.perf_counter()
        self.ms = 0.0
        return self

    def __exit__(self, *exc):
        self.ms = round((time.perf_counter() - self._t0) * 1000, 2)
        return False


class EvalLog:
    """로그 한 줄(= 요청 한 건)씩 JSON 으로 이어 쓴다. 폴더·파일이 없으면 만든다."""

    def __init__(self, path: str | Path):
        p = Path(path)
        if not p.suffix:   # 폴더 이름만 주면 그 안의 run.jsonl 을 쓴다
            p = p / "run.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch(exist_ok=True)
        self.path = p
        self.count = 0

    def timer(self) -> _Timer:
        return _Timer()

    def write(self, **fields) -> dict:
        """한 줄 남기기. ts(시각)는 자동으로 채운다. error 를 안 주면 false."""
        rec = {"ts": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
        rec.update({k: v for k, v in fields.items() if v is not None})
        rec.setdefault("error", False)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        self.count += 1
        return rec

    def call(self, fn, x, **fields):
        """fn(x) 를 실행해 결과(pred)와 걸린 시간을 한 줄로 남기고 결과를 돌려준다. 오류가 나면 error 로 남기고 None 을 돌려준다 (평가가 멈추지 않게)."""
        with self.timer() as t:
            try:
                out = fn(x)
            except Exception as e:  # noqa: BLE001
                self.write(input=_short(x), latency_ms=t.ms or None, error=f"{type(e).__name__}: {e}", **fields)
                return None
        self.write(input=_short(x), pred=out, latency_ms=t.ms, **fields)
        return out


def _short(x, n=200):
    s = x if isinstance(x, str) else repr(x)
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- 샘플(가짜) 로그
def _sample_rows(kind: str, n: int, rnd: random.Random) -> list[dict]:
    words = "오늘 날씨 회의 일정 보고서 납기 작업 진행 확인 검토 결과 문서 팀 프로젝트 데이터 모델 평가 개선 요청 완료".split()
    sent = lambda k: " ".join(rnd.choice(words) for _ in range(k))  # noqa: E731
    now = dt.datetime.now().astimezone()
    rows = []
    for i in range(n):
        r = {"ts": (now - dt.timedelta(minutes=n - i)).isoformat(timespec="seconds"),
             "latency_ms": round(rnd.uniform(60, 300), 1), "error": False,
             "cpu_pct": round(rnd.uniform(10, 70), 1), "mem_mb": round(rnd.uniform(300, 900), 1)}
        if kind == "classification":
            lab = rnd.choice(["spam", "ham", "ham"])
            r.update(input=f"문장 {i + 1}", label=lab, pred=lab if rnd.random() < 0.88 else ("ham" if lab == "spam" else "spam"))
        elif kind == "regression":
            y = rnd.uniform(0, 5)
            r.update(input=f"문장쌍 {i + 1}", label=round(y, 2), pred=round(y + rnd.gauss(0, 0.4), 2))
        elif kind in ("nlp", "speech_recognition"):
            ref = sent(rnd.randint(6, 12)).split()
            hyp = [w if rnd.random() < 0.85 else rnd.choice(words) for w in ref]
            r.update(input=f"입력 {i + 1}", label=" ".join(ref), pred=" ".join(hyp))
            if kind == "nlp":
                tk = len(hyp)
                r.update(logprob=round(-tk * rnd.uniform(1.5, 3.5), 2), tokens=tk)
        elif kind == "generative":
            tk = rnd.randint(8, 24)
            r.update(input=f"요청 {i + 1}", output=sent(tk), logprob=round(-tk * rnd.uniform(2.0, 4.5), 2), tokens=tk,
                     human_score=rnd.choice([3, 4, 4, 5, 2]))
        elif kind == "recommender":
            items = [f"item{k}" for k in range(1, 21)]
            rel = rnd.sample(items, 3)
            ranked = rnd.sample(items, 10)
            if rnd.random() < 0.6:
                ranked[rnd.randint(0, 4)] = rel[0]
            r.update(user=f"u{i + 1}", ranked=ranked, relevant=rel, rating=round(rnd.uniform(1, 5), 1), pred=round(rnd.uniform(1, 5), 1))
        elif kind == "image_classification":
            cls = ["고양이", "강아지", "자동차", "비행기", "배", "새"]
            lab = rnd.choice(cls)
            rk = rnd.sample(cls, len(cls))
            if rnd.random() < 0.8:
                rk.remove(lab)
                rk.insert(0 if rnd.random() < 0.7 else 2, lab)
            r.update(input=f"이미지 {i + 1}.jpg", label=lab, pred=rk[0], ranked=rk[:5])
        elif kind == "object_detection":
            gt, pr = [], []
            for _ in range(rnd.randint(1, 3)):
                x, y = rnd.randint(0, 200), rnd.randint(0, 200)
                w, h = rnd.randint(30, 90), rnd.randint(30, 90)
                lab = rnd.choice(["사람", "차", "자전거"])
                gt.append({"box": [x, y, x + w, y + h], "label": lab})
                if rnd.random() < 0.85:
                    j = lambda v: v + rnd.randint(-8, 8)  # noqa: E731
                    pr.append({"box": [j(x), j(y), j(x + w), j(y + h)], "label": lab, "score": round(rnd.uniform(0.5, 0.99), 2)})
            r.update(input=f"프레임 {i + 1}.jpg", gt=gt, pred=pr)
        elif kind == "reinforcement_learning":
            ok = rnd.random() < 0.7
            r.update(episode=i + 1, reward=round(rnd.uniform(150, 200) if ok else rnd.uniform(20, 140), 1), success=ok,
                     episode_length=rnd.randint(180, 200) if ok else rnd.randint(20, 160))
        else:
            raise SystemExit(f"알 수 없는 종류: {kind} (python scripts/eval_log.py kinds 로 확인)")
        if i in (n // 4, n // 2):   # 오류 몇 건 (에러율·다운타임 확인용)
            r["error"] = "timeout"
        rows.append(r)
    return rows


def make_sample(kind: str, path: str | Path, n: int = 60, seed: int = 7) -> Path:
    """종류에 맞는 샘플 로그를 만든다. 있으면 덮어쓴다."""
    rows = _sample_rows(kind, n, random.Random(seed))
    p = Path(path)
    if not p.suffix:
        p = p / f"{kind}_sample.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return p


def main() -> None:
    ap = argparse.ArgumentParser(description="AI 평가용 로그 도우미")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="샘플(가짜) 로그 만들기")
    s.add_argument("kind", help="모델 종류 또는 all")
    s.add_argument("out", help="만들 파일(.jsonl) 또는 폴더")
    s.add_argument("-n", type=int, default=60, help="줄 수 (기본 60)")
    sub.add_parser("kinds", help="모델 종류 이름 보기")
    a = ap.parse_args()
    if a.cmd == "kinds":
        print("\n".join(KINDS))
        return
    kinds = KINDS if a.kind == "all" else [a.kind]
    for k in kinds:
        out = Path(a.out) / f"{k}_sample.jsonl" if a.kind == "all" else a.out
        print(f"{k}: {make_sample(k, out, a.n)}")


if __name__ == "__main__":
    main()
