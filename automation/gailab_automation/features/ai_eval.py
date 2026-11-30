"""AI 모델 자동 평가: 폴더의 모델별 입출력 로그를 읽어 성능 지표를 계산하고, 목표와 비교해 vault 노트(md)로 남긴다.

흐름
  files/<프로젝트>/04_AI모델/<모델 폴더>/ 안의 로그(.jsonl · .csv · .json) → 모델 종류에 맞는 평가지표 + 운영 지표 계산
  → 목표(≥ / ≤)와 비교 → vault/<프로젝트>/evals/<모델종류>_<날짜>.md 저장
  → 화면은 이 md 들을 읽어 최신 수치와 성능 히스토리를 보여 줌 (md 는 볼트 동기화로 팀원에게 공유됨)

모델 정보(종류·WBS 연결·목표)는 vault/<프로젝트>/models/<모델명>.md 에 저장한다.
앱은 모델을 직접 실행하지 않는다. 모델 쪽에서 남긴 입출력 로그만 읽는다 (아래 로그 형식 참고).

로그 형식: 한 줄(레코드) = 요청 한 건. 공통 칸 → ts(시각) · latency_ms · error · cpu_pct · mem_mb
  분류·이미지 분류·추천 …: label(정답) + pred(예측) / ranked(순위 목록) / relevant(관련 항목)
  회귀: label + pred(숫자) · NLP·음성: label(정답 문장) + pred(출력 문장) · 생성형: output · human_score · logprob · tokens
  객체 탐지: gt([{box, label}]) + pred([{box, label, score}]) · 강화학습: reward · success · episode_length
칸 이름이 없으면 그 지표만 '측정 못 함'으로 표시하고 이유를 남긴다 (나머지는 계속 계산).
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

from ..domain.vault import Project, slug

# 모델 폴더가 있는 위치 (프로젝트 파일 폴더 아래). 모델마다 하위 폴더 하나, 안에 로그와 (선택) model.json.
MODEL_DIR = "04_AI모델"
LOG_EXT = {".jsonl", ".ndjson", ".json", ".csv"}
MAX_RECORDS = 200_000   # 이보다 많으면 가장 최근 것만 쓴다 (한 번에 읽는 양 제한)

# 모델 종류 → 평가지표 매핑표 (ai_metrics.json). 종류가 늘면 이 파일에 한 줄만 추가하고 아래 계산·이름 표를 채운다.
KIND_METRICS: dict[str, list[str]] = json.loads(Path(__file__).with_name("ai_metrics.json").read_text(encoding="utf-8"))
KIND_LABELS = {"classification": "분류", "regression": "회귀", "nlp": "자연어 처리", "recommender": "추천",
               "image_classification": "이미지 분류", "object_detection": "객체 탐지", "speech_recognition": "음성 인식",
               "generative": "생성형", "reinforcement_learning": "강화학습"}

# 지표 이름·단위·좋은 방향 (lower=True 면 작을수록 좋음). 비율 지표는 % 로 계산·표시한다 (정확도 0.925 → 92.5).
METRICS = {
    "accuracy": ("정확도", "%", False), "precision": ("정밀도", "%", False), "recall": ("재현율", "%", False), "f1": ("F1 점수", "%", False),
    "mse": ("MSE", "", True), "rmse": ("RMSE", "", True), "mae": ("MAE", "", True), "r2": ("R²", "", False),
    "bleu": ("BLEU", "%", False), "rouge": ("ROUGE-L", "%", False), "perplexity": ("Perplexity", "", True),
    "ndcg": ("NDCG", "%", False), "hit_rate": ("Hit Rate", "%", False),
    "top1_accuracy": ("Top-1 정확도", "%", False), "top5_accuracy": ("Top-5 정확도", "%", False),
    "map": ("mAP@0.5", "%", False), "iou": ("평균 IoU", "%", False),
    "wer": ("단어 오류율(WER)", "%", True), "cer": ("글자 오류율(CER)", "%", True),
    "diversity": ("다양성(distinct-2)", "%", False), "human_eval": ("사람 평가 점수", "", False),
    "reward": ("평균 보상", "", False), "success_rate": ("성공률", "%", False), "episode_length": ("평균 에피소드 길이", "", True),
    # 운영 지표 (모든 모델 공통, 로그의 공통 칸에서 계산)
    "latency_ms": ("응답 시간(평균)", "ms", True), "latency_p95_ms": ("응답 시간(95%)", "ms", True),
    "cpu_pct": ("CPU 사용률(평균)", "%", True), "mem_mb": ("메모리 사용량(최대)", "MB", True),
    "error_rate": ("에러율", "%", True), "downtime_min": ("다운타임", "분", True),
}
OPS_METRICS = ["latency_ms", "latency_p95_ms", "cpu_pct", "mem_mb", "error_rate", "downtime_min"]
OPS = (">=", "<=")


class Missing(Exception):
    """이 지표를 계산하는 데 필요한 로그 칸이 없을 때 (메시지 = 사용자에게 보일 이유)."""


# ---------------------------------------------------------------- 로그 읽기
# 값 꺼내기: 여러 이름 중 처음으로 값이 있는 것. 예: _first({'output': 'a'}, ('pred', 'output')) → 'a'
def _first(rec: dict, keys):
    for k in keys:
        if rec.get(k) not in (None, ""):
            return rec[k]
    return None


PRED = ("pred", "prediction", "output")
TRUTH = ("label", "truth", "target", "expected", "answer")
_NUM_FIELDS = {"latency_ms", "cpu_pct", "mem_mb", "gpu_mem_mb", "reward", "episode_length", "human_score", "logprob", "tokens", "rating"}
_LIST_FIELDS = {"ranked", "relevant", "gt", "pred", "boxes"}
# 평가에 쓰이는 칸 이름 전부. 읽은 줄에 이 중 하나도 없으면 로그가 아니라 다른 JSON(모델 설정 파일 등)을 고른 것이다.
LOG_FIELDS = set(PRED) | set(TRUTH) | _NUM_FIELDS | _LIST_FIELDS | {"ts", "error", "success", "type"}
NOT_LOG = "모델 설정 파일(config.json 같은 것)이라 평가 로그가 아니에요. 모델이 요청마다 남긴 로그(label·pred·latency_ms 같은 칸이 있는 .jsonl · .csv · .json)를 골라 주세요."


# CSV 한 칸은 모두 글자라서 숫자·참거짓·목록 칸만 알맞은 형태로 바꾼다. 예: 'true' → True, '12.5' → 12.5, '["a","b"]' → ['a','b']
def _coerce(rec: dict) -> dict:
    out = {}
    for k, v in rec.items():
        k = (k or "").strip()
        if not isinstance(v, str):
            out[k] = v
            continue
        s = v.strip()
        if k in _NUM_FIELDS:
            try:
                out[k] = float(s)
                continue
            except ValueError:
                pass
        if k in _LIST_FIELDS and s[:1] in "[{":
            try:
                out[k] = json.loads(s)
                continue
            except ValueError:
                pass
        out[k] = {"true": True, "false": False}.get(s.lower(), s)
    return out


# 시각 값을 초(epoch)로. ISO 문자열·숫자(초 또는 밀리초) 모두 받는다. 해석 못 하면 None. 시간대 없는 값은 이 PC 시간으로 본다.
def _ts(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        x = float(v)
        return x / 1000 if x > 1e11 else x
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.fromisoformat(str(v).strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# 모델 폴더에서 로그로 읽을 파일들. 폴더 안에 logs/ 가 있으면 거기만 읽는다 (모델 파일 옆의 config.json·tokenizer.json 같은 JSON 을 로그로 오해하지 않도록).
# logs/ 가 없으면 폴더 전체에서 찾되, 모델 설정 파일로 흔한 이름은 건너뛴다.
MODEL_JSON = {"model.json", "config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
              "vocab.json", "preprocessor_config.json", "added_tokens.json", "adapter_config.json"}


MAX_DEPTH, MAX_LOG_FILES = 5, 500   # 폴더를 훑는 깊이와 로그 파일 수 상한 (아무 폴더나 골라도 이 PC 전체를 뒤지지 않게)
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "site-packages"}


UP_LEVELS = 6   # 모델 파일이 깊은 폴더(예: 허깅페이스 캐시의 snapshots/<해시>/)에 있을 때 위쪽 폴더의 logs 를 찾아 올라가는 단계 수


# 폴더 하나를 훑어 로그 파일을 모은다 (깊이·개수 상한이 있어 아무 폴더나 골라도 이 PC 전체를 뒤지지 않는다).
def _scan(base: Path) -> list[Path]:
    out: list[Path] = []
    stack = [(base, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for f in entries:
            if not f.resolve().is_relative_to(base.resolve()):
                continue
            if f.is_dir():
                if depth < MAX_DEPTH and f.name not in SKIP_DIRS and not f.name.startswith("."):
                    stack.append((f, depth + 1))
            elif f.suffix.lower() in LOG_EXT and f.name.lower() not in MODEL_JSON:
                out.append(f)
                if len(out) > MAX_LOG_FILES:
                    raise SystemExit(f"로그 파일이 {MAX_LOG_FILES}개를 넘어요. 모델 폴더 안에 logs 폴더를 만들어 로그만 넣어 두거나, 더 안쪽 폴더를 고르세요.")
    return sorted(out)


# 로그 찾는 순서: ① 모델 폴더 안의 logs ② 없으면 모델 폴더 전체 ③ 그래도 없으면 위쪽 폴더(최대 UP_LEVELS 단계)의 logs 폴더.
# ③ 은 모델 파일을 깊은 곳(허깅페이스 캐시 snapshots/<해시>/model.safetensors)에서 골랐는데 로그는 모델 작업 폴더의 logs 에 있을 때를 위한 것이다.
# 위쪽 폴더는 'logs' 라는 이름의 폴더만 보고, 폴더 전체를 훑지는 않는다.
def log_files(folder: Path) -> list[Path]:
    own_logs = (folder / "logs").is_dir()
    out = _scan(folder / "logs" if own_logs else folder)
    if not out and not own_logs and not os.environ.get('GAILAB_SHARED_SERVER'):
        for up in list(folder.parents)[:UP_LEVELS]:
            if (up / "logs").is_dir():
                out = _scan(up / "logs")
                if out:
                    break
    return out


# 이 PC 에서 직접 고른 로그(파일 하나 또는 폴더)의 로그 파일들. 폴더면 그 안(하위 폴더 포함)의 .jsonl·.csv·.json 을 모은다.
def picked_log_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() in LOG_EXT and path.name.lower() not in MODEL_JSON else []
    return _scan(path) if path.is_dir() else []


# 모델 폴더의 로그 파일들을 모두 읽는다 → (레코드 목록, 읽은 정보). days 가 있으면 최근 N일(시각 칸이 있는 줄)만.
# log_path 가 있으면(이 PC 에서 직접 고른 로그 파일·폴더) 모델 폴더 대신 그것을 읽는다.
# 읽을 수 없는 줄은 건너뛰고 개수만 센다. 예: read_logs(Path('files/정수장A/04_AI모델/감성분류'), days=7)
def read_logs(folder: Path, days: int | None = None, now: float | None = None, log_path: Path | None = None) -> tuple[list[dict], dict]:
    files = picked_log_files(log_path) if log_path else log_files(folder)
    recs: list[dict] = []
    bad = 0
    for f in files:
        try:
            if f.suffix.lower() == ".csv":
                with f.open(encoding="utf-8-sig", newline="") as fh:
                    recs += [_coerce(r) for r in csv.DictReader(fh)]
            elif f.suffix.lower() == ".json":
                data = json.loads(f.read_text(encoding="utf-8-sig"))
                recs += [_coerce(r) for r in (data if isinstance(data, list) else [data]) if isinstance(r, dict)]
            else:
                for line in f.read_text(encoding="utf-8-sig").splitlines():
                    if not line.strip():
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        bad += 1
                        continue
                    if isinstance(r, dict):
                        recs.append(_coerce(r))
                    else:
                        bad += 1
        except (OSError, ValueError, UnicodeDecodeError):
            bad += 1
    recs = [r for r in recs if r.get("type") != "health"]
    if days:
        cut = (now if now is not None else dt.datetime.now().timestamp()) - days * 86400
        recs = [r for r in recs if _ts(r.get("ts")) is None or _ts(r.get("ts")) >= cut]
    if len(recs) > MAX_RECORDS:
        recs = recs[-MAX_RECORDS:]
    return recs, {"files": len(files), "bad": bad}


# ---------------------------------------------------------------- 평가지표 계산
def _need(pairs, what):
    if not pairs:
        raise Missing(what)
    return pairs


def _truth_pred(recs, numeric=False):
    out = []
    for r in recs:
        t, p = _first(r, TRUTH), _first(r, PRED)
        if t is None or p is None:
            continue
        if numeric:
            try:
                t, p = float(t), float(p)
            except (TypeError, ValueError):
                continue
        out.append((t, p))
    return _need(out, "로그에 정답('label')과 예측('pred' 또는 'output')이 모두 있는 줄이 없어요" + (" (숫자여야 해요)" if numeric else ""))


# 분류 지표: 클래스별 정밀도·재현율·F1 의 평균(macro). 정답·예측에 나온 모든 클래스를 한 번씩 센다. 예: 정답 [a,a,b], 예측 [a,b,b] → 정확도 66.7%
def _prf(pairs):
    pairs = [(str(t), str(p)) for t, p in pairs]
    labels = sorted({t for t, _ in pairs} | {p for _, p in pairs})
    P = R = F = 0.0
    for c in labels:
        tp = sum(1 for t, p in pairs if t == c and p == c)
        fp = sum(1 for t, p in pairs if t != c and p == c)
        fn = sum(1 for t, p in pairs if t == c and p != c)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        P, R, F = P + pr, R + rc, F + (2 * pr * rc / (pr + rc) if pr + rc else 0.0)
    n = len(labels)
    acc = sum(1 for t, p in pairs if t == p) / len(pairs)
    return {"accuracy": 100 * acc, "precision": 100 * P / n, "recall": 100 * R / n, "f1": 100 * F / n}


def _tokens(s) -> list[str]:
    return str(s).split()


def _f1_tokens(t, p) -> float:
    common = Counter(_tokens(t)) & Counter(_tokens(p))
    same = sum(common.values())
    if not same:
        return 0.0
    pr, rc = same / len(_tokens(p)), same / len(_tokens(t))
    return 2 * pr * rc / (pr + rc)


# 문장 BLEU-4: 1~4 단어 묶음 일치율의 기하평균 × 짧은 문장 벌점. 2~4 묶음은 0 이 되지 않게 분자·분모에 1을 더해 완화한다.
def _bleu(ref, hyp) -> float:
    r, h = _tokens(ref), _tokens(hyp)
    if not h:
        return 0.0
    logs = []
    for n in range(1, 5):
        hn = Counter(tuple(h[i:i + n]) for i in range(len(h) - n + 1))
        rn = Counter(tuple(r[i:i + n]) for i in range(len(r) - n + 1))
        match, total = sum((hn & rn).values()), sum(hn.values())
        if n == 1:
            if not match:
                return 0.0
            logs.append(math.log(match / total))
        else:
            logs.append(math.log((match + 1) / (total + 1)))
    bp = 1.0 if len(h) >= len(r) else math.exp(1 - len(r) / max(len(h), 1))
    return bp * math.exp(sum(logs) / 4)


def _lcs(a, b) -> int:
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def _rouge_l(ref, hyp) -> float:
    r, h = _tokens(ref), _tokens(hyp)
    if not r or not h:
        return 0.0
    lcs = _lcs(r, h)
    if not lcs:
        return 0.0
    pr, rc = lcs / len(h), lcs / len(r)
    return 2 * pr * rc / (pr + rc)


# 편집 거리 (바꾸기·넣기·빼기 각 1). 예: _edit('abc', 'abd') → 1
def _edit(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _perplexity(recs) -> float:
    rows = [(float(r["logprob"]), float(r["tokens"])) for r in recs if r.get("logprob") not in (None, "") and r.get("tokens") not in (None, "")]
    _need(rows, "로그에 'logprob'(문장 전체 로그확률)과 'tokens'(토큰 수) 칸이 없어요")
    total = sum(t for _, t in rows)
    if total <= 0:
        raise Missing("'tokens' 합이 0 이에요")
    return math.exp(-sum(lp for lp, _ in rows) / total)


def _ranked_items(rec) -> list:
    v = rec.get("ranked")
    return v if isinstance(v, list) else []


def _relevant(rec) -> set:
    v = rec.get("relevant")
    if isinstance(v, list):
        return {str(x) for x in v}
    one = _first(rec, TRUTH)
    return {str(one)} if one is not None else set()


def _ndcg(recs) -> float:
    vals = []
    for r in recs:
        ranked, rel = _ranked_items(r), _relevant(r)
        if not ranked or not rel:
            continue
        dcg = sum(1 / math.log2(i + 2) for i, x in enumerate(ranked) if str(x) in rel)
        ideal = sum(1 / math.log2(i + 2) for i in range(min(len(rel), len(ranked))))
        vals.append(dcg / ideal)
    _need(vals, "로그에 추천 순위('ranked' 목록)와 관련 항목('relevant' 목록 또는 'label')이 있는 줄이 없어요")
    return 100 * sum(vals) / len(vals)


def _hit_rate(recs) -> float:
    rows = [(_ranked_items(r), _relevant(r)) for r in recs]
    rows = [(a, b) for a, b in rows if a and b]
    _need(rows, "로그에 추천 순위('ranked' 목록)와 관련 항목('relevant' 목록 또는 'label')이 있는 줄이 없어요")
    return 100 * sum(1 for a, b in rows if any(str(x) in b for x in a)) / len(rows)


def _top_k(recs, k) -> float:
    rows = [(r, _first(r, TRUTH)) for r in recs if _first(r, TRUTH) is not None]
    rows = [(r, t) for r, t in rows if _ranked_items(r) or _first(r, PRED) is not None]
    _need(rows, "로그에 정답('label')과 순위 목록('ranked') 또는 예측('pred')이 있는 줄이 없어요")
    if k == 5 and not any(_ranked_items(r) for r, _ in rows):
        raise Missing("Top-5 는 순위 목록('ranked')이 있어야 계산할 수 있어요")
    hit = 0
    for r, t in rows:
        ranked = [str(x) for x in _ranked_items(r)] or [str(_first(r, PRED))]
        hit += str(t) in ranked[:k]
    return 100 * hit / len(rows)


def _iou(a, b) -> float:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


# 객체 탐지: 이미지마다 같은 클래스의 정답 상자와 점수 높은 예측부터 IoU≥0.5 로 짝짓는다 → 재현율, 평균 IoU, 클래스별 AP(전 구간 보간)의 평균 = mAP@0.5
def _detection(recs) -> dict:
    gts: Counter = Counter()
    dets: dict[str, list] = {}
    ious: list[float] = []
    seen = 0
    for r in recs:
        gt, pred = r.get("gt"), r.get("pred")
        if not isinstance(gt, list) or not isinstance(pred, list):
            continue
        seen += 1
        used = set()
        for d in sorted(pred, key=lambda d: -float(d.get("score", 1))):
            cls = str(d.get("label", ""))
            best, bi = 0.0, None
            for i, g in enumerate(gt):
                if i in used or str(g.get("label", "")) != cls:
                    continue
                v = _iou(g["box"], d["box"])
                if v > best:
                    best, bi = v, i
            tp = bi is not None and best >= 0.5
            if tp:
                used.add(bi)
                ious.append(best)
            dets.setdefault(cls, []).append((float(d.get("score", 1)), tp))
        for g in gt:
            gts[str(g.get("label", ""))] += 1
    _need(seen, "로그에 정답 상자('gt' 목록)와 예측 상자('pred' 목록)가 있는 줄이 없어요 (각 상자는 {box:[x1,y1,x2,y2], label, score})")
    total = sum(gts.values())
    aps = []
    for cls, n in gts.items():
        ds = sorted(dets.get(cls, []), key=lambda x: -x[0])
        tp = fp = 0
        pts = []
        for _, ok in ds:
            tp, fp = tp + ok, fp + (not ok)
            pts.append((tp / n, tp / (tp + fp)))
        ap, prev_r = 0.0, 0.0
        for i, (rc, _) in enumerate(pts):
            ap += (rc - prev_r) * max(p for _, p in pts[i:])
            prev_r = rc
        aps.append(ap)
    return {"map": 100 * sum(aps) / len(aps) if aps else 0.0, "recall": 100 * (len(ious) / total if total else 0.0),
            "iou": 100 * (sum(ious) / len(ious) if ious else 0.0)}


def _numeric_col(recs, key, label):
    vals = []
    for r in recs:
        try:
            if r.get(key) not in (None, ""):
                vals.append(float(r[key]))
        except (TypeError, ValueError):
            pass
    _need(vals, f"로그에 '{key}' 칸이 없어요 ({label})")
    return vals


# 지표 하나를 계산한다. ctx 는 한 번 계산한 묶음(분류 지표 등)을 다시 계산하지 않도록 담아 두는 곳.
def _one(metric: str, recs: list[dict], ctx: dict) -> float:
    if metric in ("accuracy", "precision", "recall", "f1") and (ctx["kind"] in ("classification",) or (metric == "f1" and ctx["kind"] == "image_classification")):
        pairs = _truth_pred(recs)
        return ctx.setdefault("prf", _prf(pairs))[metric]
    if ctx["kind"] == "object_detection" and metric in ("map", "iou", "recall"):
        return ctx.setdefault("det", _detection(recs))[metric]
    if metric in ("mse", "rmse", "mae", "r2"):
        pairs = _truth_pred(recs, numeric=True) if ctx["kind"] == "regression" else _need(
            [(float(r["rating"]), float(r["pred"])) for r in recs if r.get("rating") not in (None, "") and r.get("pred") not in (None, "")],
            "로그에 평점('rating')과 예측값('pred')이 있는 줄이 없어요")
        err = [p - t for t, p in pairs]
        if metric == "mse":
            return sum(e * e for e in err) / len(err)
        if metric == "rmse":
            return math.sqrt(sum(e * e for e in err) / len(err))
        if metric == "mae":
            return sum(abs(e) for e in err) / len(err)
        mean = sum(t for t, _ in pairs) / len(pairs)
        tot = sum((t - mean) ** 2 for t, _ in pairs)
        if tot == 0:
            raise Missing("정답이 모두 같은 값이라 R² 를 계산할 수 없어요")
        return 1 - sum(e * e for e in err) / tot
    if metric == "f1":   # 자연어 처리: 단어 단위 F1
        return 100 * sum(_f1_tokens(t, p) for t, p in _truth_pred(recs)) / len(_truth_pred(recs))
    if metric == "bleu":
        pairs = _truth_pred(recs)
        return 100 * sum(_bleu(t, p) for t, p in pairs) / len(pairs)
    if metric == "rouge":
        pairs = _truth_pred(recs)
        return 100 * sum(_rouge_l(t, p) for t, p in pairs) / len(pairs)
    if metric == "perplexity":
        return _perplexity(recs)
    if metric == "ndcg":
        return _ndcg(recs)
    if metric == "hit_rate":
        return _hit_rate(recs)
    if metric == "top1_accuracy":
        return _top_k(recs, 1)
    if metric == "top5_accuracy":
        return _top_k(recs, 5)
    if metric in ("wer", "cer"):
        pairs = _truth_pred(recs)
        cut = (lambda s: _tokens(s)) if metric == "wer" else (lambda s: list(str(s).replace(" ", "")))
        ref_len = sum(len(cut(t)) for t, _ in pairs)
        if not ref_len:
            raise Missing("정답 문장이 비어 있어요")
        return 100 * sum(_edit(cut(t), cut(p)) for t, p in pairs) / ref_len
    if metric == "diversity":
        outs = [str(_first(r, PRED)) for r in recs if _first(r, PRED) is not None]
        _need(outs, "로그에 출력('output')이 없어요")
        grams = [tuple(w[i:i + 2]) for w in map(_tokens, outs) for i in range(len(w) - 1)]
        if not grams:
            raise Missing("출력이 너무 짧아서(단어 2개 미만) 계산할 수 없어요")
        return 100 * len(set(grams)) / len(grams)
    if metric == "human_eval":
        v = _numeric_col(recs, "human_score", "사람 평가 점수")
        return sum(v) / len(v)
    if metric == "reward":
        v = _numeric_col(recs, "reward", "에피소드 보상")
        return sum(v) / len(v)
    if metric == "episode_length":
        v = _numeric_col(recs, "episode_length", "에피소드 길이")
        return sum(v) / len(v)
    if metric == "success_rate":
        v = [r["success"] for r in recs if isinstance(r.get("success"), bool)]
        _need(v, "로그에 'success'(true/false) 칸이 없어요")
        return 100 * sum(v) / len(v)
    raise Missing(f"'{metric}' 은(는) 아직 계산 방법이 없어요")


# 오류가 난 요청인가: error 칸이 true·메시지이거나 status 가 error/fail 또는 400 이상.
def _is_error(r: dict) -> bool:
    e = r.get("error")
    if e not in (None, ""):
        return e is True or str(e).strip().lower() not in ("false", "0", "none", "null", "ok", "no")
    s = r.get("status")
    if isinstance(s, (int, float)):
        return s >= 400
    return str(s or "").strip().lower() in ("error", "fail", "failed")


# 모든 모델 공통 운영 지표. 다운타임 = 연속으로 오류가 난 구간(첫 오류 시각 → 다음 정상 응답 시각, 끝까지 오류면 마지막 오류 시각)의 합(분). 시각 칸이 없으면 계산하지 않는다.
def ops_metrics(recs: list[dict]) -> tuple[dict, dict]:
    out: dict[str, float] = {}
    why: dict[str, str] = {}
    lat = sorted(float(r["latency_ms"]) for r in recs if isinstance(r.get("latency_ms"), (int, float)))
    if lat:
        out["latency_ms"] = sum(lat) / len(lat)
        out["latency_p95_ms"] = lat[min(len(lat) - 1, math.ceil(0.95 * len(lat)) - 1)]
    else:
        why["latency_ms"] = why["latency_p95_ms"] = "로그에 'latency_ms' 칸이 없어요"
    cpu = [float(r["cpu_pct"]) for r in recs if isinstance(r.get("cpu_pct"), (int, float))]
    mem = [float(r["mem_mb"]) for r in recs if isinstance(r.get("mem_mb"), (int, float))]
    if cpu:
        out["cpu_pct"] = sum(cpu) / len(cpu)
    else:
        why["cpu_pct"] = "로그에 'cpu_pct' 칸이 없어요"
    if mem:
        out["mem_mb"] = max(mem)
    else:
        why["mem_mb"] = "로그에 'mem_mb' 칸이 없어요"
    out["error_rate"] = 100 * sum(1 for r in recs if _is_error(r)) / len(recs)
    stamped = sorted(((_ts(r.get("ts")), _is_error(r)) for r in recs if _ts(r.get("ts")) is not None))
    if stamped:
        down, start, last_err = 0.0, None, None
        for t, err in stamped:
            if err:
                start = t if start is None else start
                last_err = t
            elif start is not None:
                down += t - start
                start = None
        if start is not None:
            down += last_err - start
        out["downtime_min"] = down / 60
    else:
        why["downtime_min"] = "로그에 시각('ts') 칸이 없어요"
    return out, why


# 종류에 맞는 평가지표 + 운영 지표를 계산한다 → (지표 값, 못 구한 이유). 값은 소수 넷째 자리에서 반올림.
def compute(kind: str, recs: list[dict]) -> tuple[dict, dict]:
    if kind not in KIND_METRICS:
        raise SystemExit("모델 종류를 먼저 정해 주세요.")
    if not recs:
        raise SystemExit("읽을 수 있는 로그가 없어요.")
    ctx = {"kind": kind}
    vals: dict[str, float] = {}
    why: dict[str, str] = {}
    for m in KIND_METRICS[kind]:
        try:
            vals[m] = _one(m, recs, ctx)
        except Missing as e:
            why[m] = str(e)
    o, ow = ops_metrics(recs)
    vals.update(o)
    why.update(ow)
    return {k: round(v, 4) for k, v in vals.items()}, why


# ---------------------------------------------------------------- 목표
# 화면에서 받은 목표 목록을 검사해 깨끗하게 만든다. 예: [{'metric':'accuracy','op':'>=','value':'90'}] → 정확도 ≥ 90%
def clean_targets(kind: str, items) -> list[dict]:
    allowed = set(KIND_METRICS.get(kind, [])) | set(OPS_METRICS)
    out, seen = [], set()
    for t in (items or [])[:20]:
        m, op = (t.get("metric") or "").strip(), (t.get("op") or "").strip()
        if not m:
            continue
        if m not in allowed:
            raise SystemExit(f"'{METRICS.get(m, (m,))[0]}' 은(는) 이 모델 종류에서 쓰는 지표가 아니에요.")
        if op not in OPS:
            raise SystemExit("목표는 ≥(이상) 또는 ≤(이하) 중에서 고르세요.")
        try:
            v = float(str(t.get("value")).strip())
        except ValueError:
            raise SystemExit(f"'{METRICS[m][0]}' 목표 값은 숫자로 입력하세요.") from None
        if not math.isfinite(v):
            raise SystemExit("목표 값이 올바르지 않아요.")
        if (m, op) in seen:
            continue
        seen.add((m, op))
        out.append({"metric": m, "op": op, "value": int(v) if v == int(v) else round(v, 4)})
    return out


# WBS 작업 글(이름·본문)에서 정량 목표를 찾는다. 예: '정확도 90% 이상, 응답 시간 1초 이내, 에러율 2% 이하' → 정확도 ≥ 90, 응답 시간 ≤ 1000ms, 에러율 ≤ 2
_NAMES = [("accuracy", r"정확도|accuracy"), ("precision", r"정밀도|precision"), ("recall", r"재현율|recall"), ("f1", r"f1(?:\s*점수|\s*score)?"),
          ("latency_ms", r"응답\s*(?:시간|속도)|latency"), ("error_rate", r"에러율|오류율|error\s*rate"), ("downtime_min", r"다운타임|downtime")]


def parse_targets(text: str) -> list[dict]:
    found = []
    for key, name in _NAMES:
        for m in re.finditer(rf"(?:{name})\s*[:은는이가]?\s*(≥|≤|>=|<=)?\s*([0-9]+(?:\.[0-9]+)?)\s*(%|퍼센트|ms|밀리초|초|분|s)?\s*(이상|이하|이내|미만|초과|넘지\s*않)?", text, re.I):
            sign, num, unit, word = m.group(1), float(m.group(2)), (m.group(3) or "").lower(), m.group(4) or ""
            if not sign and not word:
                continue
            up = sign in ("≥", ">=") or word in ("이상", "초과")
            if key == "latency_ms":
                num = num * 1000 if unit in ("초", "s") else num
            elif key == "downtime_min" and unit in ("초", "s"):
                num = num / 60
            found.append({"metric": key, "op": ">=" if up else "<=", "value": int(num) if num == int(num) else round(num, 4)})
            break
    return found


# 측정값과 목표를 비교한다 → [{metric, op, value, actual, ok}] (측정 못 했으면 actual=None, ok=None).
def compare(targets: list[dict], metrics: dict) -> list[dict]:
    out = []
    for t in targets:
        a = metrics.get(t["metric"])
        ok = None if a is None else (a >= t["value"] if t["op"] == ">=" else a <= t["value"])
        out.append({**t, "actual": a, "ok": ok})
    return out


# ---------------------------------------------------------------- 모델·평가 노트
def model_root(files_dir, project: str) -> Path:
    return Path(files_dir) / project / MODEL_DIR


# 모델 폴더의 실제 위치. 이 PC 에서 직접 고른 폴더(links)가 있으면 그것, 없으면 기본 폴더(files/<프로젝트>/04_AI모델/<폴더>).
# 고른 폴더의 경로는 이 PC 의 local_settings.yaml 에만 두고 노트(팀 공유)에는 넣지 않는다 — 경로는 PC 마다 다르고 개인 폴더 이름이 드러나서.
# 고른 것이 모델 파일이면 그 파일이 있는 폴더(없으면 위쪽 3단계까지 logs 폴더가 있는 곳)에서 로그를 찾는다. logs 폴더가 있으면 거기만 읽는다.
def folder_of(files_dir, p: Project, name: str, meta: dict, links: dict | None) -> Path:
    mine = (links or {}).get(name)
    if mine:
        d = Path(mine)
        if os.environ.get('GAILAB_SHARED_SERVER') and not d.resolve().is_relative_to((Path(files_dir)/p.name).resolve()):
            raise SystemExit('이 프로젝트에 업로드한 모델을 선택하세요.')
        if d.is_dir() or not (d.is_file() or d.suffix):
            return d   # 폴더를 그대로 고른 경우 (파일이 아니면 그대로)
        for up in ([d.parent] if os.environ.get('GAILAB_SHARED_SERVER') else [d.parent, *list(d.parents)[1:4]]):
            if (up / "logs").is_dir():
                return up
        return d.parent
    d = model_root(files_dir, p.name) / (meta.get("folder") or name)
    if os.environ.get('GAILAB_SHARED_SERVER') and not d.resolve().is_relative_to((Path(files_dir)/p.name).resolve()):
        raise SystemExit('이 프로젝트에 업로드한 모델을 선택하세요.')
    return d


# 어디에 있든 고른 모델(파일, 또는 모델 폴더)을 등록한다. 이미 있는 이름이면 오류. 같은 폴더의 model.json 이 있으면 종류·WBS 를 미리 채운다.
# 이름 기본값은 파일 이름(확장자 뺀 것). 반환: (모델 이름, 고른 경로). 경로 저장은 부른 쪽(webapp)이 이 PC 설정에 한다.
def add_model(p: Project, path: str, name: str, today: dt.date) -> tuple[str, Path]:
    d = Path(path or "").expanduser()
    if not d.exists():
        raise SystemExit("고른 모델을 찾을 수 없어요.")
    name = slug(name or (d.stem if d.is_file() else d.name)) or d.name
    if p.get("models", name):
        raise SystemExit(f"'{name}' 이름의 모델이 이미 있어요. 다른 이름을 쓰거나, 그 모델 카드의 '모델 변경'으로 파일을 바꾸세요.")
    info = {}
    home = d.parent if d.is_file() else d
    if (home / "model.json").is_file():
        try:
            info = json.loads((home / "model.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            info = {}
    kind = info.get("kind") if info.get("kind") in KIND_METRICS else ""
    p.put("models", name, {"type": "ai_model", "name": name, "folder": "", "kind": kind, "wbs": info.get("wbs") or "", "targets": [], "created": today.isoformat()},
          f"# {name}\n\n모델 파일은 각자 PC 에서 '모델 선택/변경'으로 지정해요 (경로는 노트에 저장하지 않음).\n")
    p.log(f"AI 모델 등록 [[{name}]]", today)
    return name, d


# 모델 폴더를 훑어 아직 등록 안 된 모델은 노트로 등록한다. 폴더 안 model.json({"kind","name","wbs"})이 있으면 그 값을 쓴다.
# 반환: 새로 등록한 모델 이름 목록. 예: scan(cfg['files_dir'], p, today) → ['감성분류']
def scan(files_dir, p: Project, today: dt.date) -> list[str]:
    root = model_root(files_dir, p.name)
    root.mkdir(parents=True, exist_ok=True)
    have = {m.get("folder") or n for n, m, _ in p.notes("models")}
    made = []
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.name.startswith(".")):
        if d.name in have:
            continue
        info = {}
        if (d / "model.json").is_file():
            try:
                info = json.loads((d / "model.json").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                info = {}
        name = slug(info.get("name") or d.name) or d.name
        kind = info.get("kind") if info.get("kind") in KIND_METRICS else ""
        p.put("models", name, {"type": "ai_model", "name": name, "folder": d.name, "kind": kind, "wbs": info.get("wbs") or "",
                               "targets": [], "created": today.isoformat()},
              f"# {name}\n\n폴더: `files/{p.name}/{MODEL_DIR}/{d.name}/`\n")
        made.append(name)
    if made:
        p.log(f"AI 모델 {len(made)}개 등록: " + ", ".join(made), today)
    return made


# 모델 설정 저장 (종류·WBS 연결·목표). 같은 모델의 폴더·생성일은 그대로 둔다.
def save_model(p: Project, name: str, kind: str, wbs: str, targets, today: dt.date) -> dict:
    got = p.get("models", name)
    if not got:
        raise SystemExit("등록된 모델이 아니에요. '폴더에서 모델 가져오기'를 먼저 누르세요.")
    meta, body = got
    if kind not in KIND_METRICS:
        raise SystemExit("모델 종류를 골라 주세요.")
    if wbs and wbs not in p.tasks():
        raise SystemExit("연결할 WBS 작업을 찾을 수 없어요.")
    meta.update({"kind": kind, "wbs": wbs or "", "targets": clean_targets(kind, targets)})
    p.put("models", name, meta, body)
    p.log(f"AI 모델 설정 저장 [[{name}]] ({KIND_LABELS[kind]}, 목표 {len(meta['targets'])}개)", today)
    return meta


# WBS 작업(이름+본문)에서 목표를 찾아 돌려준다 (저장은 하지 않음 — 화면에서 확인 후 저장).
def targets_from_wbs(p: Project, tid: str) -> list[dict]:
    tasks = p.tasks()
    if tid not in tasks:
        raise SystemExit("WBS 작업을 먼저 고르세요.")
    _, body = p.get("tasks", tid) or ({}, "")
    return parse_targets(f"{tasks[tid].get('name') or ''}\n{body}")


# 평가 결과 노트 이름: <모델종류>_<년-월-일>. 같은 이름이 이미 있으면(같은 날 다시 평가·같은 종류의 다른 모델) _2, _3 … 을 붙인다.
def _eval_name(p: Project, kind: str, day: dt.date) -> str:
    base = f"{kind}_{day.isoformat()}"
    name, n = base, 1
    while p.path("evals", name).exists():
        n += 1
        name = f"{base}_{n}"
    return name


# "+09:00" → "UTC+09:00". 시간대 이름이 있으면 괄호로 덧붙인다.
def _tz(now: dt.datetime) -> str:
    off = now.utcoffset() or dt.timedelta()
    mins = int(off.total_seconds() // 60)
    sign = "+" if mins >= 0 else "-"
    return f"UTC{sign}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}" + (f" ({now.tzname()})" if now.tzname() else "")


def _fmt(metric: str, v) -> str:
    if v is None:
        return "측정 못 함"
    unit = METRICS.get(metric, ("", ""))[1]
    return f"{v:.2f}".rstrip("0").rstrip(".") + (unit if unit in ("%",) else (" " + unit if unit else ""))


# 평가 실행: 로그 읽기 → 지표 계산 → 목표 비교 → evals 노트 저장 (이 노트가 볼트 동기화로 팀원에게 공유된다).
# 반환: 화면에 보여 줄 요약. 예: run(cfg, p, '감성분류', today) → {'note': 'classification_2026-10-13', 'passed': 2, 'total': 3, ...}
def run(files_dir, p: Project, model: str, today: dt.date, now: dt.datetime | None = None, days: int | None = None, links: dict | None = None,
        log_links: dict | None = None) -> dict:
    got = p.get("models", model)
    if not got:
        raise SystemExit("등록된 모델이 아니에요.")
    meta, _ = got
    kind = meta.get("kind")
    if kind not in KIND_METRICS:
        raise SystemExit("모델 종류를 정하고 '저장'한 뒤 평가하세요.")
    folder = folder_of(files_dir, p, model, meta, links)
    log_path = Path((log_links or {}).get(model) or "") if (log_links or {}).get(model) else None   # 이 PC 에서 직접 고른 로그
    if log_path and os.environ.get('GAILAB_SHARED_SERVER') and not log_path.resolve().is_relative_to((Path(files_dir)/p.name).resolve()):
        raise SystemExit('이 프로젝트에 업로드한 로그를 선택하세요.')
    if log_path and not log_path.exists():
        raise SystemExit(f"고른 로그를 찾을 수 없어요 ({log_path}). 모델 카드의 '로그 선택'으로 다시 골라 주세요.")
    if not log_path and not folder.is_dir():
        raise SystemExit(f"이 PC에서 모델을 찾을 수 없어요 ({folder}). 모델 카드의 '모델 변경'으로 모델을 골라 주세요.")
    now = now or dt.datetime.now().astimezone()
    recs, info = read_logs(folder, days, now.timestamp(), log_path)
    if not recs:
        raise SystemExit(f"읽을 수 있는 로그가 없어요. 모델 파일이 있는 폴더(또는 그 안·위쪽의 logs 폴더)에 .jsonl · .csv · .json 로그 파일을 넣거나, 모델 카드의 '로그 파일 선택'으로 로그를 직접 골라 주세요 (형식은 화면의 '로그 형식'을 보세요). 찾아본 곳: {folder}")
    if not any(LOG_FIELDS & set(r) for r in recs):
        raise SystemExit(f"읽은 로그 {len(recs)}건에 평가에 쓸 칸이 하나도 없어요. 로그가 아닌 파일을 골랐을 수 있어요. " + NOT_LOG)
    metrics, why = compute(kind, recs)
    results = compare(meta.get("targets") or [], metrics)
    passed, total = sum(1 for r in results if r["ok"]), len(results)
    name = _eval_name(p, kind, today)
    note = {"type": "ai_eval", "model": model, "model_kind": kind, "model_kind_label": KIND_LABELS[kind],
            "date": today.isoformat(), "time": now.isoformat(timespec="seconds"), "timezone": _tz(now),
            "project": p.name, "wbs": meta.get("wbs") or "", "records": len(recs), "period_days": days or 0,
            "metrics": metrics, "targets": results, "passed": passed, "total": total, "unmeasured": why}
    p.put("evals", name, note, _body(model, note, info))
    p.log(f"AI 평가 [[{name}]] {model} — 목표 {passed}/{total} 달성, 로그 {len(recs)}건", today)
    return {"note": name, "passed": passed, "total": total, "records": len(recs), "bad_lines": info["bad"], "unmeasured": why}


# 사람이 옵시디언에서 읽기 좋은 본문 (화면은 머리말의 숫자를 읽고, 이 본문은 읽는 용도).
def _body(model: str, n: dict, info: dict) -> str:
    L = [f"# {model} 평가 ({n['date']})", "",
         f"- 모델 종류: {n['model_kind_label']} (`{n['model_kind']}`)", f"- 평가 시각: {n['time']} · 시간대 {n['timezone']}",
         f"- 로그 {n['records']}건 · 파일 {info['files']}개" + (f" · 읽지 못한 줄 {info['bad']}개" if info["bad"] else "") +
         (f" · 최근 {n['period_days']}일" if n["period_days"] else ""), ""]
    if n["targets"]:
        L += [f"## 목표 대비 ({n['passed']}/{n['total']} 달성)", "", "| 지표 | 목표 | 측정값 | 결과 |", "|---|---|---|---|"]
        for t in n["targets"]:
            mark = "—" if t["ok"] is None else ("✅ 달성" if t["ok"] else "❌ 미달")
            L.append(f"| {METRICS[t['metric']][0]} | {t['op'].replace('>=', '≥').replace('<=', '≤')} {_fmt(t['metric'], t['value'])} | {_fmt(t['metric'], t['actual'])} | {mark} |")
        L.append("")
    L += ["## 측정값", "", "| 지표 | 값 |", "|---|---|"]
    L += [f"| {METRICS[k][0]} | {_fmt(k, v)} |" for k, v in n["metrics"].items()]
    if n["unmeasured"]:
        L += ["", "## 측정하지 못한 지표", ""] + [f"- {METRICS.get(k, (k,))[0]}: {w}" for k, w in n["unmeasured"].items()]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- 화면용 데이터
# 화면(AI 평가)이 쓰는 모든 값: 지표 이름표 + 모델별 설정·최신 결과·히스토리. 평가 md 를 읽어 만들므로 팀원이 올린 평가도 함께 보인다.
def view(files_dir, p: Project, links: dict | None = None, log_links: dict | None = None) -> dict:
    evals: dict[str, list] = {}
    for n, m, _ in p.notes("evals"):
        if m.get("type") != "ai_eval" or not m.get("model"):
            continue
        evals.setdefault(str(m["model"]), []).append({
            "note": n, "date": str(m.get("date") or ""), "time": str(m.get("time") or ""), "timezone": m.get("timezone"),
            "metrics": m.get("metrics") or {}, "targets": m.get("targets") or [], "passed": m.get("passed"), "total": m.get("total"),
            "records": m.get("records"), "unmeasured": m.get("unmeasured") or {}, "kind": m.get("model_kind")})
    for lst in evals.values():
        lst.sort(key=lambda e: (e["time"], e["note"]))
    root = model_root(files_dir, p.name)
    models = []
    for n, m, _ in p.notes("models"):
        if m.get("type") != "ai_model":
            continue
        hist = evals.get(n, [])
        folder = folder_of(files_dir, p, n, m, links)
        picked = (log_links or {}).get(n) or ""
        try:
            files = picked_log_files(Path(picked)) if picked else (log_files(folder) if folder.is_dir() else [])
        except SystemExit:
            files = []
        kind = m.get("kind") or ""
        models.append({"name": n, "kind": kind, "kind_label": KIND_LABELS.get(kind, ""), "wbs": m.get("wbs") or "",
                       "targets": m.get("targets") or [], "folder": str(folder), "model_file": (links or {}).get(n) or "", "linked": n in (links or {}), "log_files": len(files), "log_path": picked, "log_path_exists": bool(picked) and Path(picked).exists(),
                       "folder_exists": folder.is_dir(), "metrics": KIND_METRICS.get(kind, []), "latest": hist[-1] if hist else None,
                       "history": hist[-60:]})
    return {"folder": f"files/{p.name}/{MODEL_DIR}", "models": models,
            "kinds": {k: {"label": KIND_LABELS.get(k, k), "metrics": v} for k, v in KIND_METRICS.items()},
            "metric_info": {k: {"label": v[0], "unit": v[1], "lower": v[2]} for k, v in METRICS.items()}, "ops": OPS_METRICS}
