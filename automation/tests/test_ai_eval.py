"""AI 자동 평가 시험 — 지표 공식(손으로 계산한 값과 비교), 로그 읽기, 목표 비교, 평가 노트 저장·히스토리·볼트 동기화 대상 (임시 폴더에서만 동작).

    python tests/test_ai_eval.py
"""
import datetime as dt
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.features import ai_eval as ae
from gailab_automation.domain import core
from gailab_automation.integrations import vault_sync
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def near(a, b, tol=0.01):
    assert a is not None and abs(a - b) <= tol, (a, b)


def bad(fn, word):
    try:
        fn()
    except SystemExit as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError("거절돼야 함: " + word)


UP_DEFAULT = 6


def main():
    global UP_DEFAULT
    UP_DEFAULT, ae.UP_LEVELS = ae.UP_LEVELS, 0   # 시험용 폴더들은 한 부모(TMP) 아래라 위쪽 logs 찾기가 다른 시험의 로그를 잡으므로 끄고, 10-1 에서만 켠다
    # 1) 매핑표: 사용자가 준 9종류 × 지표가 그대로 들어 있고, 모든 지표에 이름·단위가 있다
    assert list(ae.KIND_METRICS) == ["classification", "regression", "nlp", "recommender", "image_classification", "object_detection",
                                     "speech_recognition", "generative", "reinforcement_learning"]
    assert ae.KIND_METRICS["nlp"] == ["f1", "bleu", "rouge", "perplexity"]
    for k, ms in ae.KIND_METRICS.items():
        assert k in ae.KIND_LABELS and all(m in ae.METRICS for m in ms), k
    print("1) 매핑표 OK")

    # 2) 분류: 정답 a,a,b,b,c / 예측 a,b,b,b,a → 정확도 60, 정밀도 (0.5+2/3+0)/3, 재현율 (0.5+1+0)/3, F1 (0.5+0.8+0)/3
    recs = [{"label": t, "pred": p} for t, p in zip("aabbc", "abbba")]
    v, why = ae.compute("classification", recs)
    near(v["accuracy"], 60)
    near(v["precision"], 38.8889)
    near(v["recall"], 50)
    near(v["f1"], 43.3333)
    print("2) 분류 지표 OK")

    # 3) 회귀: 정답 1,2,3,4 / 예측 1,2,3,6 → MSE 1, RMSE 1, MAE 0.5, R² 0.2
    v, _ = ae.compute("regression", [{"label": t, "pred": p} for t, p in zip([1, 2, 3, 4], [1, 2, 3, 6])])
    near(v["mse"], 1)
    near(v["rmse"], 1)
    near(v["mae"], 0.5)
    near(v["r2"], 0.2)
    print("3) 회귀 지표 OK")

    # 4) 자연어: 같은 문장은 100, 'a b c d' vs 'a b x d' 는 단어 F1·ROUGE-L 모두 75, perplexity = exp(-logprob/tokens)
    v, _ = ae.compute("nlp", [{"label": "the cat sat", "pred": "the cat sat", "logprob": -4.0, "tokens": 4}])
    near(v["f1"], 100)
    near(v["bleu"], 100)
    near(v["rouge"], 100)
    near(v["perplexity"], math.e, 0.001)
    v, why = ae.compute("nlp", [{"label": "a b c d", "pred": "a b x d"}])
    near(v["f1"], 75)
    near(v["rouge"], 75)
    assert "perplexity" not in v and "perplexity" in why, "logprob 칸이 없으면 측정 못 함 + 이유"
    print("4) 자연어 지표 OK")

    # 5) 음성: 'a b c d' → 'a x c' 는 단어 2/4, 글자(공백 제외 abcd → axc) 2/4 → 둘 다 50
    v, _ = ae.compute("speech_recognition", [{"label": "a b c d", "pred": "a x c"}])
    near(v["wer"], 50)
    near(v["cer"], 50)
    print("5) 음성 지표 OK")

    # 6) 추천·이미지 분류: ranked [x,y,z] 에서 관련 항목 y → NDCG 1/log2(3)=63.09, HitRate 100 / Top-1 50, Top-5 100
    v, _ = ae.compute("recommender", [{"ranked": ["x", "y", "z"], "relevant": ["y"], "rating": 4, "pred": 3}])
    near(v["ndcg"], 63.09)
    near(v["hit_rate"], 100)
    near(v["rmse"], 1)
    near(v["mae"], 1)
    v, _ = ae.compute("image_classification", [{"label": "cat", "ranked": ["dog", "cat", "bird"]}, {"label": "cat", "ranked": ["cat", "dog"], "pred": "cat"}])
    near(v["top1_accuracy"], 50)
    near(v["top5_accuracy"], 100)
    print("6) 추천·이미지 분류 OK")

    # 7) 객체 탐지: 정답 상자 2개 중 1개만 맞히고 헛 예측 1개 → 재현율 50, IoU 100, mAP = 0.5
    def box(x):
        return {"box": [x, x, x + 10, x + 10], "label": "a"}

    v, _ = ae.compute("object_detection", [
        {"gt": [box(0)], "pred": [{**box(0), "score": 0.9}, {**box(20), "score": 0.8}]},
        {"gt": [box(50)], "pred": []}])
    near(v["recall"], 50)
    near(v["iou"], 100)
    near(v["map"], 50)
    print("7) 객체 탐지 OK")

    # 8) 강화학습·생성형
    v, _ = ae.compute("reinforcement_learning", [{"reward": 1, "success": True, "episode_length": 10}, {"reward": 3, "success": False, "episode_length": 20}])
    near(v["reward"], 2)
    near(v["success_rate"], 50)
    near(v["episode_length"], 15)
    v, _ = ae.compute("generative", [{"output": "a b c", "human_score": 4}, {"output": "a b d", "human_score": 2}])
    near(v["diversity"], 75)   # 2-gram: ab, bc, ab, bd → 고유 3/4
    near(v["human_eval"], 3)
    print("8) 강화학습·생성형 OK")

    # 9) 운영 지표: 응답 시간 평균 250·95% 400, 에러율 50%(2/4), 연속 오류 구간(60초→180초) = 다운타임 2분, CPU 평균, 메모리 최대
    ops = [{"ts": 0, "latency_ms": 100, "cpu_pct": 10, "mem_mb": 500}, {"ts": 60, "latency_ms": 200, "error": "timeout", "cpu_pct": 20, "mem_mb": 700},
           {"ts": 120, "latency_ms": 300, "error": True, "cpu_pct": 30, "mem_mb": 600}, {"ts": 180, "latency_ms": 400, "error": False, "cpu_pct": 40, "mem_mb": 650}]
    o, _ = ae.ops_metrics(ops)
    near(o["latency_ms"], 250)
    near(o["latency_p95_ms"], 400)
    near(o["error_rate"], 50)
    near(o["downtime_min"], 2)
    near(o["cpu_pct"], 25)
    near(o["mem_mb"], 700)
    o, why = ae.ops_metrics([{"label": 1}])
    assert "latency_ms" in why and "downtime_min" in why and o["error_rate"] == 0
    print("9) 운영 지표 OK")

    # 10) 로그 읽기: jsonl(깨진 줄 건너뜀)·csv(숫자·참거짓 변환)·json 목록, 최근 N일 필터, model.json 제외
    d = TMP / "logs"
    d.mkdir()
    (d / "a.jsonl").write_text('{"label":"a","pred":"a","latency_ms":10}\nnot json\n{"label":"b","pred":"a","latency_ms":30}\n', encoding="utf-8")
    (d / "b.csv").write_text("label,pred,latency_ms,error\nb,b,20,false\nb,a,40,true\n", encoding="utf-8")
    (d / "c.json").write_text(json.dumps([{"label": "a", "pred": "a"}]), encoding="utf-8")
    (d / "model.json").write_text('{"kind":"classification"}', encoding="utf-8")
    recs, info = ae.read_logs(d)
    assert len(recs) == 5 and info == {"files": 3, "bad": 1}, (len(recs), info)
    assert any(r.get("latency_ms") == 20.0 for r in recs) and any(r.get("error") is True for r in recs)
    old = {"ts": "2020-01-01T00:00:00+00:00", "label": "a", "pred": "a"}
    (d / "d.jsonl").write_text(json.dumps(old) + "\n" + json.dumps({"label": "a", "pred": "a"}) + "\n", encoding="utf-8")
    assert len(ae.read_logs(d, days=7)[0]) == 6, "시각이 오래된 줄만 빠지고, 시각 칸이 없는 줄은 남는다"
    # logs/ 폴더가 있으면 거기만 읽는다 (모델 파일 옆의 config.json·tokenizer.json 은 로그가 아님)
    m = TMP / "hfmodel"
    (m / "model").mkdir(parents=True)
    (m / "model" / "config.json").write_text('{"architectures":["X"]}', encoding="utf-8")
    (m / "model" / "tokenizer.json").write_text('{"version":"1.0"}', encoding="utf-8")
    (m / "logs").mkdir()
    (m / "logs" / "run.jsonl").write_text('{"label":"a","pred":"a"}\n', encoding="utf-8")
    assert len(ae.read_logs(m)[0]) == 1 and ae.read_logs(m)[1]["files"] == 1, "logs/ 안의 파일만"
    (m / "logs" / "run.jsonl").unlink()
    (m / "logs").rmdir()
    assert ae.read_logs(m) == ([], {"files": 0, "bad": 0}), "logs/ 가 없어도 config.json 같은 모델 설정 파일은 로그로 읽지 않음"
    print("10) 로그 읽기 OK")

    # 10-1) 모델 파일을 깊은 폴더(허깅페이스 캐시 snapshots/<해시>/)에서 골라도, 위쪽 작업 폴더의 logs 를 찾는다
    work = TMP / "감성작업"
    snap = work / "model" / "models--org--name" / "snapshots" / "abc123"
    snap.mkdir(parents=True)
    (snap / "model.safetensors").write_bytes(b"x")
    (snap / "config.json").write_text('{"architectures":["X"]}', encoding="utf-8")
    (work / "logs").mkdir()
    (work / "logs" / "run.jsonl").write_text('{"label":"a","pred":"a"}' + chr(10) + '{"label":"b","pred":"a"}' + chr(10), encoding="utf-8")
    ae.UP_LEVELS = UP_DEFAULT   # 이 시험만 위쪽 찾기를 켠다
    assert [x.name for x in ae.log_files(snap)] == ["run.jsonl"] and len(ae.read_logs(snap)[0]) == 2, "위쪽 폴더의 logs 를 찾는다"
    (snap / "logs").mkdir()   # 모델 폴더 안에 logs 가 생기면(비어 있어도) 거기만 본다 — 위쪽 것으로 넘어가지 않음
    assert ae.log_files(snap) == []
    (snap / "logs").rmdir()
    ae.UP_LEVELS = 2   # 단계 수 제한: 너무 멀리 있으면 찾지 않는다 (엉뚱한 폴더의 로그를 읽지 않게)
    assert ae.log_files(snap) == []
    ae.UP_LEVELS = 0
    print("10-1) 깊은 폴더의 모델 → 위쪽 logs 찾기 OK")

    # 11) 목표: 검사·WBS 글에서 찾기·비교
    t = ae.clean_targets("classification", [{"metric": "accuracy", "op": ">=", "value": "90"}, {"metric": "latency_ms", "op": "<=", "value": 1000}, {"metric": "", "op": ">=", "value": 1}])
    assert t == [{"metric": "accuracy", "op": ">=", "value": 90}, {"metric": "latency_ms", "op": "<=", "value": 1000}], t
    bad(lambda: ae.clean_targets("classification", [{"metric": "bleu", "op": ">=", "value": 1}]), "쓰는 지표가 아니에요")
    bad(lambda: ae.clean_targets("classification", [{"metric": "accuracy", "op": "=", "value": 1}]), "이상")
    bad(lambda: ae.clean_targets("classification", [{"metric": "accuracy", "op": ">=", "value": "많이"}]), "숫자")
    got = ae.parse_targets("추론 서버 구축: 정확도 90% 이상, 응답 시간 1초 이내, 에러율 2% 이하, 재현율 ≥ 85%")
    assert {(g["metric"], g["op"], g["value"]) for g in got} == {("accuracy", ">=", 90), ("latency_ms", "<=", 1000), ("error_rate", "<=", 2), ("recall", ">=", 85)}, got
    assert ae.parse_targets("정확도를 높인다") == []
    cmp = ae.compare([{"metric": "accuracy", "op": ">=", "value": 90}, {"metric": "latency_ms", "op": "<=", "value": 1000}, {"metric": "r2", "op": ">=", "value": 1}], {"accuracy": 91, "latency_ms": 1500})
    assert [c["ok"] for c in cmp] == [True, False, None]
    print("11) 목표 OK")

    # 12) 통합: 모델 폴더 가져오기 → 설정 저장 → 평가 실행 → evals 노트(파일 이름·필수 기록) → 같은 날 다시 → _2 → 히스토리
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    files = webapp.CFG["files_dir"]
    mdir = ae.model_root(files, p.name) / "감성분류"
    mdir.mkdir(parents=True)
    lines = [json.dumps({"ts": f"2026-10-13T10:0{i}:00+09:00", "label": t, "pred": q, "latency_ms": 100 + i}) for i, (t, q) in enumerate(zip("aabbc", "abbba"))]
    (mdir / "inference.jsonl").write_text("\n".join(lines), encoding="utf-8")
    (ae.model_root(files, p.name) / "빈폴더").mkdir()
    r = webapp.act("/api/ai/scan", {"p": "정수장A", "today": "2026-10-13"})
    assert "감성분류" in r["message"] and "빈폴더" in r["message"]
    assert "새로 등록할 모델 폴더가 없어요" in webapp.act("/api/ai/scan", {"p": "정수장A"})["message"], "이미 등록한 폴더는 다시 만들지 않음"
    bad(lambda: webapp.act("/api/ai/run", {"p": "정수장A", "model": "감성분류"}), "모델 종류를 정하고")
    tid = next(iter(p.tasks()))
    webapp.act("/api/ai/model", {"p": "정수장A", "name": "감성분류", "kind": "classification", "wbs": tid, "today": "2026-10-13",
                                 "targets": [{"metric": "accuracy", "op": ">=", "value": 90}, {"metric": "latency_ms", "op": "<=", "value": 1000}]})
    bad(lambda: webapp.act("/api/ai/model", {"p": "정수장A", "name": "감성분류", "kind": "classification", "wbs": "없는작업"}), "WBS")
    r = webapp.act("/api/ai/run", {"p": "정수장A", "model": "감성분류", "today": "2026-10-13"})
    assert r["note"] == "classification_2026-10-13" and r["passed"] == 1 and r["total"] == 2 and r["records"] == 5, r
    meta, body = p.get("evals", "classification_2026-10-13")
    assert meta["model"] == "감성분류" and meta["model_kind"] == "classification" and meta["timezone"].startswith("UTC") and meta["time"][:10], meta
    near(meta["metrics"]["accuracy"], 60)
    assert "| 정확도 |" in body and "❌ 미달" in body and "✅ 달성" in body
    synced = vault_sync.local_notes(Path(webapp.CFG["vault_dir"]))
    assert "정수장A/evals/classification_2026-10-13.md" in synced, "평가 노트는 동기화 대상"
    assert "정수장A/models/감성분류.md" in synced
    r2 = webapp.act("/api/ai/run", {"p": "정수장A", "model": "감성분류", "today": "2026-10-13"})
    assert r2["note"] == "classification_2026-10-13_2", "같은 날 다시 평가하면 이름 뒤에 _2"
    v = webapp.state({"p": "정수장A", "today": "2026-10-13"})["ai"]
    m = next(x for x in v["models"] if x["name"] == "감성분류")
    assert len(m["history"]) == 2 and m["latest"]["note"].endswith("_2") and m["latest"]["passed"] == 1 and m["log_files"] == 1, m
    assert next(x for x in v["models"] if x["name"] == "빈폴더")["kind"] == "", "종류를 안 정한 모델은 비어 있음"
    assert "AI 평가" in (p.root / "log.md").read_text(encoding="utf-8")
    print("12) 평가 실행·노트·히스토리·동기화 대상 OK")

    # 13) 로그가 없으면 안내, 조회 전용이면 평가를 막는다
    (mdir / "inference.jsonl").unlink()
    bad(lambda: webapp.act("/api/ai/run", {"p": "정수장A", "model": "감성분류"}), "읽을 수 있는 로그가 없어요")
    orig = core.vault_readonly
    core.vault_readonly = lambda cfg: True
    try:
        bad(lambda: webapp.act("/api/ai/run", {"p": "정수장A", "model": "감성분류"}), "조회 전용")
    finally:
        core.vault_readonly = orig
    print("13) 로그 없음·조회 전용 OK")

    # 14) 어디에 있든 고른 모델 파일로: 등록(이름 기본값=파일 이름) → 경로는 이 PC 설정에만 저장(노트에는 없음) → 로그는 모델 파일 폴더의 logs → 평가 → 팀원 PC(연결 없음)에서는 '모델 없음' → 연결하면 평가
    import subprocess
    from gailab_automation.server import settings as ls
    far = TMP / "다른 드라이브" / "내 모델들" / "음성모델"
    (far / "weights").mkdir(parents=True)
    (far / "weights" / "config.json").write_text('{"x":1}', encoding="utf-8")
    (far / "logs").mkdir()
    (far / "logs" / "r.jsonl").write_text("\n".join(json.dumps({"label": "a b c d", "pred": "a x c", "latency_ms": 50}) for _ in range(3)), encoding="utf-8")
    (far / "model.json").write_text('{"kind":"speech_recognition"}', encoding="utf-8")
    mfile = far / "whisper-small.onnx"
    mfile.write_bytes(b"fake-model")
    r = webapp.act("/api/ai/add", {"p": "정수장A", "path": str(mfile), "name": "음성모델", "today": "2026-10-13"})
    assert r["name"] == "음성모델"
    meta, body = p.get("models", "음성모델")
    assert meta["kind"] == "speech_recognition" and str(far) not in body and str(far) not in json.dumps(meta, ensure_ascii=False), "경로는 공유 노트에 넣지 않음"
    assert ls.load(webapp.CFG["_base"])["ai_models"]["정수장A"]["음성모델"] == str(mfile)
    bad(lambda: webapp.act("/api/ai/add", {"p": "정수장A", "path": str(mfile), "name": "음성모델"}), "이미 있어요")
    bad(lambda: webapp.act("/api/ai/add", {"p": "정수장A", "path": str(TMP / "없는모델.pt"), "name": "x"}), "찾을 수 없어요")
    r = webapp.act("/api/ai/run", {"p": "정수장A", "model": "음성모델", "today": "2026-10-13"})
    assert r["note"] == "speech_recognition_2026-10-13" and r["records"] == 3, r
    near(p.get("evals", r["note"])[0]["metrics"]["wer"], 50)
    ai = webapp.state({"p": "정수장A", "today": "2026-10-13"})["ai"]
    m = next(x for x in ai["models"] if x["name"] == "음성모델")
    assert m["folder"] == str(far) and m["model_file"] == str(mfile) and m["linked"] and m["folder_exists"] and m["log_files"] == 1
    # 팀원 PC 처럼 연결 정보가 없으면 폴더가 없다고 알리고 평가를 막는다 → 폴더를 연결하면 된다
    data = ls.load(webapp.CFG["_base"])
    saved = data["ai_models"]["정수장A"].pop("음성모델")
    ls.save(webapp.CFG["_base"], data)
    webapp._reload()
    m = next(x for x in webapp.state({"p": "정수장A"})["ai"]["models"] if x["name"] == "음성모델")
    assert not m["folder_exists"] and not m["linked"]
    bad(lambda: webapp.act("/api/ai/run", {"p": "정수장A", "model": "음성모델"}), "모델 변경")
    webapp.act("/api/ai/link", {"p": "정수장A", "name": "음성모델", "path": saved})
    assert webapp.act("/api/ai/run", {"p": "정수장A", "model": "음성모델", "today": "2026-10-14"})["records"] == 3
    bad(lambda: webapp.act("/api/ai/link", {"p": "정수장A", "name": "없는모델", "path": saved}), "등록된 모델이 아니에요")
    # 폴더 선택 창: 고른 경로를 돌려주고, 창을 닫으면 빈 경로
    real = subprocess.run
    subprocess.run = lambda *a, **k: type("R", (), {"stdout": str(mfile) + "\n", "stderr": "", "returncode": 0})()
    try:
        assert webapp.ai_pick({}) == {"path": str(mfile), "name": "whisper-small"}, "이름 기본값은 파일 이름(확장자 뺀 것)"
        subprocess.run = lambda *a, **k: type("R", (), {"stdout": "\n", "stderr": "", "returncode": 0})()
        assert webapp.ai_pick({}) == {"path": "", "name": ""}
    finally:
        subprocess.run = real
    # 아무 폴더나 골라도 이 PC 를 다 뒤지지 않는다: 로그 파일이 너무 많으면 안내, 숨김·패키지 폴더는 건너뜀
    big = TMP / "큰폴더"
    (big / "node_modules").mkdir(parents=True)
    (big / "node_modules" / "x.json").write_text("{}", encoding="utf-8")
    for i in range(ae.MAX_LOG_FILES + 1):
        (big / f"f{i}.json").write_text("{}", encoding="utf-8")
    bad(lambda: ae.log_files(big), "넘어요")
    assert [f.name for f in ae.log_files(far)] == ["r.jsonl"], "logs/ 가 있으면 거기만"
    # 모델 파일 이름 기본값, 폴더 이름에 점이 있어도 폴더로 취급
    nm, _ = ae.add_model(p, str(mfile), "", dt.date(2026, 10, 13))
    assert nm == "whisper-small"
    dotted = TMP / "model.v2"
    dotted.mkdir()
    assert ae.folder_of(files, p, "x", {}, {"x": str(dotted)}) == dotted
    deep = TMP / "린케우스모델" / "model" / "snapshots" / "abc"
    deep.mkdir(parents=True)
    (deep / "model.safetensors").write_bytes(b"x")
    (TMP / "린케우스모델" / "logs").mkdir()
    assert ae.folder_of(files, p, "x", {}, {"x": str(deep / "model.safetensors")}) == TMP / "린케우스모델", "깊은 곳의 모델 파일은 위쪽의 logs 폴더를 찾아감"
    assert ae.folder_of(files, p, "x", {}, {"x": str(mfile)}) == far
    print("14) 어느 위치든 모델 선택 OK")

    # 15) 이 PC 에서 직접 고른 로그(파일 또는 폴더)로 평가: 모델 폴더에 로그가 없어도 된다
    day = dt.date(2026, 10, 13)
    ae.save_model(p, nm, "classification", "", [], day)
    nolog = TMP / "로그없는모델" / "a" / "b" / "c"   # 위쪽 3단계 안에 logs 폴더가 없게 깊이 둔다
    nolog.mkdir(parents=True)
    (nolog / "model.bin").write_bytes(b"x")
    mfile = nolog / "model.bin"   # 이 아래 시험은 로그가 없는 모델 폴더로
    bad(lambda: ae.run(files, p, nm, day, links={nm: str(mfile)}), "읽을 수 있는 로그가 없어요")
    picked = TMP / "다른곳" / "결과.jsonl"
    picked.parent.mkdir()
    picked.write_text('{"label":"a","pred":"a"}' + chr(10) + '{"label":"b","pred":"a"}' + chr(10), encoding="utf-8")
    assert [x.name for x in ae.picked_log_files(picked)] == ["결과.jsonl"] and [x.name for x in ae.picked_log_files(picked.parent)] == ["결과.jsonl"]
    assert ae.picked_log_files(mfile) == [] and ae.picked_log_files(TMP / "없는곳") == [], "로그 확장자가 아니거나 없으면 빈 목록"
    r = ae.run(files, p, nm, day, links={nm: str(mfile)}, log_links={nm: str(picked)})
    assert r["records"] == 2, r
    r = ae.run(files, p, nm, day, links={nm: str(mfile)}, log_links={nm: str(picked.parent)})
    assert r["records"] == 2, "폴더를 골라도 읽음"
    bad(lambda: ae.run(files, p, nm, day, links={nm: str(mfile)}, log_links={nm: str(TMP / "사라진.jsonl")}), "고른 로그를 찾을 수 없어요")
    v = [m for m in ae.view(files, p, {nm: str(mfile)}, {nm: str(picked)})["models"] if m["name"] == nm][0]
    assert v["log_path"] == str(picked) and v["log_path_exists"] and v["log_files"] == 1, v
    v = [m for m in ae.view(files, p, {nm: str(mfile)})["models"] if m["name"] == nm][0]
    assert v["log_path"] == "" and v["log_files"] == 0
    # 15-1) 모델 설정 파일(config.json)이나 칸이 하나도 맞지 않는 JSON 을 로그로 고르면 평가하지 않고 이유를 알려 준다
    cfgf = TMP / "다른곳" / "config.json"
    cfgf.write_text('{"architectures":["X"],"vocab_size":50257}', encoding="utf-8")
    assert ae.picked_log_files(cfgf) == [], "config.json 같은 모델 설정 파일은 로그로 인정하지 않음"
    odd = TMP / "다른곳" / "odd.json"
    odd.write_text('{"vocab_size":1}', encoding="utf-8")
    bad(lambda: ae.run(files, p, nm, day, links={nm: str(mfile)}, log_links={nm: str(odd)}), "로그가 아닌 파일")
    print("15) 로그 직접 지정 OK")


main()
print("ALL OK")
