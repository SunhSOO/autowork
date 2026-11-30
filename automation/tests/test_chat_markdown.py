"""AI 질문하기 답(마크다운)이 화면에서 읽기 좋게 변환되는지 — 번호/점 목록(안쪽 목록), 표, 코드 블록, 인용, 구분선, 링크, HTML 차단 (Node.js 가 없으면 건너뜀).

    python tests/test_chat_markdown.py
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

JS = r"""
const fs=require('fs');
const h=fs.readFileSync(process.argv[2],'utf8');
const esc=eval(h.match(/const esc = (s => [^\n]+);/)[1]);
const chatMd=eval('('+h.slice(h.indexOf('function chatMd(t){'), h.indexOf('// 대화창 준비 여부'))+')');
const cases={
 steps:"1. 첫째\n   - 안쪽 가\n   - 안쪽 나\n2. 둘째\n사이 글\n3. 셋째",
 table:"| 칸 | 값 |\n|---|---|\n| 주소 | `pop3s.hiworks.com` |",
 code:"```python\nlog = EvalLog(\"a.jsonl\")\n```\n뒤 글",
 mix:"### 제목\n> ⚠ 주의 [[노트]]\n---\n[링크](https://example.com) <script>alert(1)</script>",
 open_code:"```\n아직 오는 중"
};
const out={}; for(const k in cases) out[k]=chatMd(cases[k]);
console.log(JSON.stringify(out));
"""


def main():
    node = shutil.which("node")
    if not node:
        print("Node.js 가 없어 건너뜀")
        return
    import json
    with tempfile.TemporaryDirectory() as d:
        js = Path(d) / "t.js"
        js.write_text(JS, encoding="utf-8")
        r = subprocess.run([node, str(js), str(ROOT / "gailab_automation" / "server" / "web" / "index.html")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr[-600:]
    o = json.loads(r.stdout)
    s = o["steps"]
    assert s.startswith("<ol><li>첫째<ul><li>안쪽 가</li><li>안쪽 나</li></ul></li><li>둘째</li></ol>"), "번호 목록 안에 들여쓴 점 목록이 안쪽 목록이 된다: " + s
    assert '<ol start="3"><li>셋째</li></ol>' in s and "<div>사이 글</div>" in s, "중간에 글이 끼어도 번호가 1로 돌아가지 않는다"
    assert '<div class="tw"><table class="ct"><tr><th>칸</th><th>값</th></tr><tr><td>주소</td><td><code>pop3s.hiworks.com</code></td></tr></table></div>' in o["table"]
    assert '<pre class="cb">log = EvalLog(&quot;a.jsonl&quot;)</pre>' in o["code"] and o["code"].endswith("<div>뒤 글</div>")
    m = o["mix"]
    assert '<div class="ch">제목</div>' in m and '<div class="cq">⚠ 주의' in m and "<hr>" in m
    assert '<a href="https://example.com" target="_blank" rel="noopener">링크</a>' in m
    assert "<script>" not in m and "&lt;script&gt;" in m, "AI 답에 섞인 HTML 은 실행되지 않는다"
    assert o["open_code"] == '<pre class="cb">아직 오는 중</pre>', "닫는 줄 없이 끝나도(글이 오는 중) 보여 준다"
    print("대화 마크다운 변환 OK")
    print("모두 통과")


if __name__ == "__main__":
    main()
