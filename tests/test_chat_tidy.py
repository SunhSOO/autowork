"""대화창 답 다듬기(automation/chat.js cxTidy·cxNoteName·cxAddText): 붙은 소제목 나누기, 도구 이름 → 한국어, 근거 노트 칩 이름.
Node.js 가 없으면 건너뛴다."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

JS = r"""
const fs=require('fs');const s=fs.readFileSync(process.argv[1],'utf8');
const pick=name=>{const i=s.indexOf('function '+name+'(');let d=0,j=s.indexOf('{',i);for(let k=j;k<s.length;k++){if(s[k]==='{')d++;else if(s[k]==='}'){d--;if(!d)return s.slice(i,k+1);}}};
const CX_TOOL_KO={work_form_write:'양식에 맞춰 쓰기',work_list_decisions:'확정된 결정'};
const CX_TOOL_RE=/\b(?:work|report|team)_[a-z0-9_]+\b/;
eval(pick('cxTool')+pick('cxTidy')+pick('cxNoteName')+pick('cxAddText'));
const m={text:'',afterTool:false};cxAddText(m,'확인할게요.');m.afterTool=true;cxAddText(m,'### 결');cxAddText(m,'론');
console.log(JSON.stringify({
  glued:cxTidy('먼저 확인할게요.### 결론\n본문'),
  tools:cxTidy('`work_form_write`가 없어요. 결정([[work_list_decisions]] 결과 0건), work_unknown_x 그대로'),
  code:cxTidy('```\na.### b work_form_write\n```'),
  table:cxTidy('| 칸 | ### |'),
  names:[cxNoteName('weekly-2026-11-16-7'),cxNoteName('weekly-project-info'),cxNoteName('2026-12-07_회의록_착수.md'),cxNoteName('D-12')],
  joined:m.text,
}));
"""


def test_chat_tidy():
    node = shutil.which('node')
    if not node: pytest.skip('Node.js 없음')
    out = subprocess.run([node, '-e', JS, str(ROOT / 'automation' / 'chat.js')], capture_output=True, text=True, encoding='utf-8', check=True).stdout
    r = json.loads(out)
    assert r['glued'] == '먼저 확인할게요.\n\n### 결론\n본문'
    assert r['tools'] == '「양식에 맞춰 쓰기」가 없어요. 결정(결과 0건), work_unknown_x 그대로'
    assert r['code'] == '```\na.### b work_form_write\n```'          # 코드 블록 안은 그대로
    assert r['table'] == '| 칸 | ### |'                               # 표 칸은 나누지 않음
    assert r['names'] == ['11-16 주간보고', '주간보고 프로젝트 정보', '12-07 회의록 착수', 'D-12']
    assert r['joined'] == '확인할게요.\n\n### 결론'
