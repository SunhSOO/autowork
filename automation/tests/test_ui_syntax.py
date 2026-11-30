"""화면(index.html) 스크립트의 문법 검사 — 한 줄 주석이 뒤의 코드를 삼키는 것 같은 실수를 바로 잡는다 (Node.js 가 없으면 건너뜀).

    python tests/test_ui_syntax.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    node = shutil.which("node")
    if not node:
        print("Node.js 가 없어 건너뜀")
        return
    html = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    a = html.index("<script>") + len("<script>")
    b = html.index("</script>", a)
    with tempfile.TemporaryDirectory() as d:
        js = Path(d) / "ui.js"
        js.write_text(html[a:b], encoding="utf-8")
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, "화면 스크립트에 문법 오류가 있어요:\n" + r.stderr[-600:]
    print("화면 스크립트 문법 OK")
    print("모두 통과")


if __name__ == "__main__":
    main()
