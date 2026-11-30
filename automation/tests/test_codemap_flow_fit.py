"""핵심 흐름·아키텍처 그림 크기 시험 — (1) 흐름 그림의 가로가 아키텍처 그림과 비슷한 최소 가로(FLOW_MIN_WIDTH) 아래로 내려가지 않는지,
(2) 모든 그림 HTML 에 같은 폭 고정 CSS(pin_reader_width)가 한 번만 들어가는지 (두 그림이 같은 폭으로 보이게 하는 장치).

    python tests/test_codemap_flow_fit.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gailab_automation.integrations import codemap  # noqa: E402


def graph(n_parts: int, n_steps: int) -> dict:
    parts = [{"id": "p-entry", "label": "main", "sub": "실행 진입점", "type": "frontend", "file": "main.py"}]
    parts += [{"id": f"p{i}", "label": f"m{i}", "sub": f"m{i}.py", "type": "backend", "file": f"m{i}.py"} for i in range(1, n_parts)]
    steps = [{"from": "p-entry", "to": f"p{1 + i % (n_parts - 1)}", "label": f"f{i}()", "loop": i % 2 == 0, "all": []} for i in range(n_steps)]
    flow = {"entry": "main.py", "title": "main", "participants": parts, "steps": steps}
    return {"repo": "a/b", "sha": "0" * 12, "branch": "main", "prs": [],
            "graph": {"arch": {"flows": [flow], "nodes": {}, "edges": []}, "modules": {}}}


def main():
    for parts, steps in ((3, 4), (8, 12), (14, 40)):
        d = graph(parts, steps)
        spec = codemap.build_flow_spec(d, d["graph"]["arch"], 0, [])
        w, h = spec["meta"]["viewBox"]
        assert w >= codemap.FLOW_MIN_WIDTH and w >= 160 * parts + 120, (parts, steps, w, h)
    print("1) 흐름 그림 최소 가로 OK")

    import tempfile
    d = Path(tempfile.mkdtemp())
    for name in ("arch.html", "flow.html"):
        f = d / name
        f.write_text("<html><head><title>x</title></head><body></body></html>", encoding="utf-8")
        codemap.pin_reader_width(f)
        codemap.pin_reader_width(f)   # 두 번 불러도 한 번만
        t = f.read_text(encoding="utf-8")
        assert t.count('id="gailab-fit"') == 1 and f"--archify-reader-width:{codemap.PIN_WIDTH_PX}px!important" in t and "</head><body>" in t
    print("2) 폭 고정 CSS OK")


main()
print("ALL OK")
