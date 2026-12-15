"""기능 탐색 3.0.0(docs/ux-navigation-spec-2026-12-14.md): 기능 목록 한 벌·찾기 순위·대화 도구·통합 화면에 넣기."""
import json
import re
from pathlib import Path

from server import features as F
from server.chat_scope import LABELS
from test_app import env
from test_work_tools import connect, ok

ROOT = Path(__file__).resolve().parents[1]
ADMIN, STAFF = {'role': 'admin'}, {'role': 'member'}


def test_registry_is_consistent():
    ids = [f['id'] for f in F.FEATURES]
    assert len(ids) == len(set(ids))                       # 즐겨찾기·최근 기록이 id를 기억하므로 겹치면 안 된다
    groups = {g for g, _ in F.GROUPS} | {'help'}
    for f in F.FEATURES:
        assert f['group'] in groups and f['scope'] in F.SCOPES, f['id']
        assert f['label'] and f['desc'] and f['keywords'], f['id']
        assert set(f['target']) <= {'go', 'wk', 'do', 'part'} and ('go' in f['target']) != ('do' in f['target']), f['id']
        assert not (f.get('admin') and f.get('staff')), f['id']
        assert not re.search(r'[A-Za-z_]+\(|work_|nav-', f['label'] + f['desc']), f['id']   # 화면 글에 내부 이름이 보이지 않게
    # 화면 동작 이름은 automation/navigation.js NAV_DO에 모두 있어야 한다
    js = (ROOT / 'automation' / 'navigation.js').read_text(encoding='utf-8')
    block = js[js.index('const NAV_DO={'):js.index('};', js.index('const NAV_DO={'))]
    for f in F.FEATURES:
        if 'do' in f['target']:
            assert re.search(r'\b' + f['target']['do'] + r':', block), f['target']['do']
    # 옛 메뉴 이름으로도 찾을 수 있게 동의어에 남겨 둔다(6.3)
    for old, new in [('받은 자료함', 'records'), ('자료 폴더', 'folder'), ('문서 작성', 'docs'), ('검토·확정', 'review'),
                     ('연결 설정', 'settings'), ('에이전트 오피스', 'agent-team'), ('표준양식', 'forms')]:
        assert F.find(ADMIN, old)[0]['id'] == new, old


def test_admin_and_staff_see_their_own_menu():
    admin = {f['id'] for f in F.visible(ADMIN)}
    staff = {f['id'] for f in F.visible(STAFF)}
    assert {'users', 'settings', 'weekly-collect', 'contrib', 'weekly-summary'} <= admin - staff
    assert 'weekly-history' in staff - admin
    # 「엑셀」은 관리자에게 취합·다운로드, 직원에게 제출 이력 — 같은 말이 각자 쓸 수 있는 화면으로
    assert F.find(ADMIN, '엑셀')[0]['id'] == 'weekly-collect'
    assert F.find(STAFF, '엑셀')[0]['id'] == 'weekly-history'
    assert all(not f.get('admin') for f in F.find(STAFF, '설정'))
    assert F.path_of(next(f for f in F.FEATURES if f['id'] == 'pc-ai')) == '왼쪽 메뉴 › 관리·설정 › 내 PC·AI 연결'


def test_score_order_exact_then_prefix_then_synonym_then_partial():
    tasks = next(f for f in F.FEATURES if f['id'] == 'tasks')
    assert F.score(tasks, '일정과 업무') == 4
    assert F.score(tasks, '일정') == 3
    assert F.score(tasks, 'WBS') == 2
    assert F.score(tasks, '담당') == 2
    assert F.score(tasks, '진행률') == 1          # 설명에만 있는 말
    assert F.score(tasks, '없는말') == 0 and F.score(tasks, '  ') == 0
    assert [f['id'] for f in F.find(ADMIN, '회의록')][:2] == ['records', 'upload']
    assert F.find(ADMIN, '주간보고')[0]['id'] == 'weekly-write'
    assert len(F.find(ADMIN, '보고', limit=3)) == 3


def test_find_feature_tool_and_label(env):
    app, a, e, *_ = env
    assert LABELS['work_find_feature'] == '기능 찾기'
    b = connect(app, a)
    got = ok(b, 'find_feature', query='회의록 올리기')
    assert got['features'][0]['name'] == '자료 올리기' and got['features'][0]['needs_project'] is True
    assert got['features'][0]['path'].startswith('왼쪽 메뉴 › 자료·문서')
    assert ok(b, 'find_feature', query='아무것도없는말')['features'] == []


def test_integrated_screen_gets_feature_list_and_navigation(env):
    app, a, *_ = env
    page = a.get('/automation/').text
    m = re.search(r'const NAV_FEATURES=(\{.*?\});\n', page)
    assert m, 'NAV_FEATURES가 화면에 없어요'
    data = json.loads(m.group(1))
    assert [g['id'] for g in data['groups']] == [g for g, _ in F.GROUPS]
    assert {f['id'] for f in data['features']} == {f['id'] for f in F.FEATURES}
    assert all(f['path'] for f in data['features'])
    assert 'function navOpen(' in page and 'function navSearchOpen(' in page and 'id="navMenu"' in page
    # 원래 화면 함수를 덮어쓰지 않는다(CLAUDE.md 6장): 메뉴 모듈은 navXxx 함수와 V.mine만 정의한다
    js = (ROOT / 'automation' / 'navigation.js').read_text(encoding='utf-8')
    assert not re.search(r'^\s*(go|render|setTop|showLanding|enterProject|applyUser|upload)\s*=', js, re.M)
    assert not re.search(r'\b(confirm|prompt|alert)\(', js)
    assert "'/api'+" not in js


def test_search_ranks_exact_and_prefix_first_and_current_project(env):
    app, a, e, *_ = env
    for name in ('갑 사업', '을 사업'):
        assert e.post('/automation/api/project/create', json={'name': name}).status_code == 200
    rows = [('갑 사업', 'WBS-1', '보고서 검토 회의'), ('갑 사업', 'WBS-2', '보고서'), ('을 사업', 'WBS-1', '보고서 초안')]
    for p, tid, name in rows:
        assert e.post('/automation/api/task-add', json={'p': p, 'id': tid, 'name': name, 'owner': 'alice', 'by': 'alice'}).status_code == 200
    tasks = [x for x in e.get('/api/search', params={'q': '보고서'}).json()['items'] if x['kind'] == 'task']
    assert tasks[0]['title'].endswith('보고서')                        # 이름이 정확히 같은 작업이 먼저
    # 같은 순위면 지금 보고 있는 프로젝트의 것이 먼저
    tasks = [x for x in e.get('/api/search', params={'q': '보고서 ', 'p': '을 사업'}).json()['items'] if x['kind'] == 'task']
    first_prefix = [x for x in tasks if '보고서 검토' in x['title'] or '보고서 초안' in x['title']]
    assert first_prefix[0]['project'] == '을 사업'


def test_form_write_feature_and_screen():
    """3.1.0 내 양식으로 쓰기: 기능 목록·찾기·새로 쓰기 메뉴·문서 작성 화면·초안 만들기 창에서 열리고,
    올린 양식과 내용으로 대화창 AI에게 양식 도구(work_form_outline → work_form_write) 순서를 적어 보낸다."""
    for q in ('양식 채우기', '내 양식', '양식에 맞춰'):
        assert F.find(ADMIN, q)[0]['id'] == 'form-write', q
        assert F.find(STAFF, q)[0]['id'] == 'form-write', q
    page = (ROOT / 'automation' / 'gailab_automation' / 'server' / 'web' / 'index.html').read_text(encoding='utf-8')
    assert "['form-write','내 양식으로 쓰기'" in page and "fwCard()" in page and 'onclick="fwOpen()"' in page
    js = (ROOT / 'automation' / 'formwrite.js').read_text(encoding='utf-8')
    assert 'work_form_outline' in js and 'work_form_write' in js and "cxUploadAll(proj,files,'chat')" in js
    assert not re.search(r'\b(confirm|prompt|alert)\(', js)
    loader = (ROOT / 'server' / 'automation.py').read_text(encoding='utf-8')
    assert loader.index("'chat.js'") < loader.index("'formwrite.js'") < loader.index("'navigation.js'")   # 대화창 함수를 쓰므로 그 뒤에


def test_integrated_page_has_form_write(env):
    app, a, *_ = env
    page = a.get('/automation/').text
    assert 'function fwOpen' in page and '"id": "form-write"' in page
