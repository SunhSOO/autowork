"""2.32.0 회사 서버 로컬 저장·저장 규칙·옵시디언 현황 노트 최신화."""
import base64

from test_app import env, client


def _meeting(e, proj, text, title='회의'):
    return e.post('/automation/api/upload', json={'p': proj, 'kind': 'meeting', 'filename': f'{title}.txt', 'title': title,
                                                  'data': base64.b64encode(text.encode()).decode()})


def test_project_overview_note_follows_latest_records_and_decisions(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '현황 시험'})
    vault = app.state.automation.root / 'vault'
    ov = vault / '현황 시험' / '00_현황.md'
    assert ov.is_file() and '# 현황 시험 현황' in ov.read_text(encoding='utf-8')   # 프로젝트를 만들면 바로 생긴다
    idx = (vault / '00_전체현황.md').read_text(encoding='utf-8')
    assert '[[현황 시험/00_현황' in idx and (vault / '00_저장규칙.md').is_file()
    r = _meeting(e, '현황 시험', '회의 결과 최종보고서 납기를 2026-12-20에서 2026-12-27로 변경하기로 합의함.', '납기 회의')
    assert r.status_code == 200, r.text
    text = ov.read_text(encoding='utf-8')
    assert '납기 회의' in text   # 최근 들어온 자료
    state = e.get('/automation/api/state', params={'p': '현황 시험'}).json()
    if state['pending']:   # 규칙 기반 후보가 나오면 확정 전 최신 변경에 보이고, 확정하면 현재 기준으로 옮겨 간다
        assert '확정 전 최신 변경' in text and state['pending'][0]['title'][:6] in text
        c = state['pending'][0]
        ok = a.post('/automation/api/confirm', json={'p': '현황 시험', 'id': c['id'], 'reason': '시험', 'tasks': []})
        assert ok.status_code == 200, ok.text
        after = ov.read_text(encoding='utf-8')
        assert after.split('## 현재 기준')[1].split('##')[0].count('|') > 6
    # 내용이 그대로면 다시 쓰지 않는다
    before = ov.stat().st_mtime_ns
    e.get('/automation/api/state', params={'p': '현황 시험'})
    from gailab_automation.features import overview
    w = app.state.automation.activate()
    assert overview.write_project(w.CFG, '현황 시험') is False and ov.stat().st_mtime_ns == before


def test_storage_rules_audit_fix_and_server_is_local_only(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '규칙 시험'})
    files = app.state.automation.root / 'files' / '규칙 시험'
    (files / '아무데나.txt').write_text('x', encoding='utf-8')
    (files / '01_수신원본' / '날짜없음.txt').write_text('y', encoding='utf-8')
    s = a.get('/automation/api/settings').json()
    assert s['local_only'] is True and '규칙 시험/아무데나.txt' in s['storage']['outside'] and '규칙 시험/01_수신원본/날짜없음.txt' in s['storage']['undated']
    assert e.post('/automation/api/storage/fix', json={}).status_code == 403   # 관리자만
    r = a.post('/automation/api/storage/fix', json={}).json()
    assert len(r['moved']) == 1 and not (files / '아무데나.txt').exists()
    assert any(f.name.endswith('_아무데나.txt') for f in (files / '01_수신원본').iterdir())
    assert (files / '01_수신원본' / '날짜없음.txt').exists()   # 링크가 깨지지 않게 그대로
    # 구글 드라이브·볼트 동기화는 서버에서 켤 수 없다
    for path in ('/automation/api/settings/drive', '/automation/api/settings/vault-sync', '/automation/api/drive-pull'):
        r = a.post(path, json={'folder': 'x', 'on': True})
        assert r.status_code == 400 and '로컬' in r.text, (path, r.text)
    assert 'storageCard' in a.get('/automation/').text
