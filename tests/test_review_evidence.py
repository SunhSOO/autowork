"""검토·확정(docs/ux-improvement.md F): 변경 후보에 근거 원문 문장이 같이 온다."""
from pathlib import Path
from test_app import env


def test_pending_candidates_carry_evidence_quotes(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '검토 시험'})
    inbox = Path(app.state.automation.root) / 'vault' / '검토 시험' / 'inbox'; inbox.mkdir(parents=True, exist_ok=True)
    (inbox / '후보-납기-2026-12-20.md').write_text("""---
type: candidate
status: pending
topic: 납기
title: 최종보고서 납기
old: '2026-12-10'
new: '2026-12-20'
status_hint: confirmed
sources: ['[[meeting-1]]', '[[mail-2]]']
created: '2026-12-01'
---
# 결정 후보: 최종보고서 납기

## 근거
- 2026-12-01 [[meeting-1]] (confirmed) — "최종보고서는 12월 20일까지 제출하기로 합의함"
- 2026-12-02 근거 추가: [[mail-2]] (request) — "납기를 12/20으로 미뤄 주세요"
- 2026-12-02 근거 추가: [[mail-3]] (request) — ""
""", encoding='utf-8')
    st = e.get('/automation/api/state', params={'p': '검토 시험'}).json()
    ev = st['pending'][0]['evidence']
    assert [(x['source'], x['hint'], x['quote']) for x in ev] == [('meeting-1', 'confirmed', '최종보고서는 12월 20일까지 제출하기로 합의함'),
                                                               ('mail-2', 'request', '납기를 12/20으로 미뤄 주세요')]
