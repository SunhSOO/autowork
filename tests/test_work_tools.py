import base64
import io
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from openpyxl import Workbook

from test_app import env, client

ROOT = Path(__file__).resolve().parents[1]
SOW = '# 제7조 산출물\n최종보고서를 2026년 10월 30일까지 제출한다.\n'
MEETING = '운영시험 결과 반영을 위해 조정이 필요함\n최종보고서 제출 일정을 2026-11-06로 조정 요청\n'


def connect(app, c):
    token = c.post('/api/connections', json={'app': 'code', 'label': '업무자동화'}).json()['token']
    b = client(app); b.headers['Authorization'] = 'Bearer ' + token
    return b


def call(b, tool, **args):
    return b.post('/api/mcp/work_' + tool, json=args)


def ok(b, tool, **args):
    response = call(b, tool, **args)
    assert response.status_code == 200, response.text
    return response.json()


def sent(name, content):
    # What the connector sends after reading a file on the employee's PC.
    return {'name': name, 'data': base64.b64encode(content if isinstance(content, bytes) else content.encode('utf-8')).decode()}


def tasks(b, **args):
    return {t['id']: t for t in ok(b, 'list_tasks', project='업무', include_done=True, **args)['tasks']}


def test_connection_lists_work_tools_by_role(env):
    app, a, e, f, p, ids = env
    assert e.post('/api/connector/tools', json={}).status_code == 401
    assert call(e, 'list_projects').status_code == 401
    employee = {t['name']: t for t in connect(app, e).post('/api/connector/tools', json={}).json()['tools']}
    admin = {t['name'] for t in connect(app, a).post('/api/connector/tools', json={}).json()['tools']}
    assert {'work_list_projects', 'work_task_action', 'work_add_record', 'work_export_hwpx'} <= set(employee)
    assert admin - set(employee) == {'work_review_change', 'work_team_contribution', 'work_weekly_standard_hwpx', 'work_company_info_save', 'work_connector_status', 'work_company_board', 'work_list_reset_requests'}   # 회사 전체 현황은 관리자·대표(3.2.0), 비밀번호 초기화 요청(3.4.0)
    action = employee['work_task_action']
    assert 'delete_task' in action['inputSchema']['properties']['action']['enum']
    assert 'add_task (작업 등록)' in action['description'] and '{actions}' not in action['description']
    assert all(name.startswith('work_') and 'handler' not in t for name, t in employee.items())
    assert employee['work_list_tasks']['annotations']['readOnlyHint'] and not action['annotations']['readOnlyHint']


def test_tasks_change_by_chat_and_destructive_steps_wait_for_confirmation(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    assert ok(b, 'create_project', name='업무 자동화 시험')['name'] == '업무 자동화 시험'
    listed = ok(b, 'list_projects')
    assert [x['name'] for x in listed['projects']] == ['업무 자동화 시험'] and 'confirmed=true' in listed['guide']
    assert call(b, 'list_tasks', project='없는 프로젝트').status_code == 404

    assert ok(b, 'task_action', project='업무', action='add_task', params={'id': 'WBS2.1'})['status'] == 'missing'
    added = ok(b, 'task_action', project='업무', action='add_task', params={'id': 'WBS2.1', 'name': '인터페이스 설계', 'owner': 'alice', 'due': '2026-10-01'})
    assert added['status'] == 'done' and 'WBS-2.1' in added['message']
    # A similar name is a warning: nothing is created until the employee agrees.
    similar = {'project': '업무', 'action': 'add_task', 'params': {'name': '인터페이스 설계'}}
    assert ok(b, 'task_action', **similar)['status'] == 'needs_confirmation' and len(tasks(b)) == 1
    assert ok(b, 'task_action', **similar, confirmed=True)['status'] == 'done' and len(tasks(b)) == 2

    assert ok(b, 'task_action', project='업무', action='set_status', params={'id': '2.1', 'status': '진행 중'})['status'] == 'done'
    row = tasks(b, owner='alice')['WBS-2.1']
    assert row['status'] == '진행 중' and row['late'] and row['owner'] == 'alice'
    assert [t['id'] for t in ok(b, 'get_status', project='업무')['overdue']] == ['WBS-2.1']
    assert ok(b, 'task_action', project='업무', action='set_status', params={'id': 'WBS-9', 'status': '완료'})['status'] == 'invalid'

    ok(b, 'add_task_note', project='업무', task_id='wbs 2.1', note='PR #18 병합')
    history = ok(b, 'get_note', project='업무', name='[[WBS-2.1]]', kind='tasks')['body']
    assert 'PR #18 병합' in history and 'by alice' in history
    assert call(b, 'add_task_note', project='업무', task_id='WBS-9', note='없음').status_code == 400

    preview = ok(b, 'task_action', project='업무', action='delete_task', params={'id': 'WBS-2.1'})
    assert preview['status'] == 'needs_confirmation' and preview['destructive'] and 'WBS-2.1' in tasks(b)
    assert ok(b, 'task_action', project='업무', action='delete_task', params={'id': 'WBS-2.1'}, confirmed=True)['status'] == 'done'
    assert 'WBS-2.1' not in tasks(b)
    assert call(b, 'task_action', project='업무', action='add_task', params={'name': 'x'}, by='다른 사람').status_code == 422
    assert ok(b, 'set_project_status', project='업무', status='paused').get('message')
    assert ok(b, 'list_projects')['projects'][0]['status_label'] == '중단'
    audit = __import__('sqlite3').connect(app.state.automation.root.parent / 'test.sqlite3').execute("SELECT target FROM audit WHERE action='automation_action' AND target LIKE 'mcp:%'").fetchall()
    # Only real changes are recorded: 2 added tasks, 1 status change and 1 deletion (previews and questions are not).
    assert audit.count(('mcp:work_task_action',)) == 4 and ('mcp:work_list_tasks',) not in audit


def test_records_become_candidates_and_only_admin_confirms(env):
    app, a, e, f, p, ids = env
    b, admin = connect(app, e), connect(app, a)
    ok(b, 'create_project', name='정수장')
    sow = ok(b, 'add_record', project='정수장', kind='sow', title='과업지시서', text=SOW)
    assert sow['candidates'] == ['최종보고서-납기']
    assert call(b, 'add_record', project='정수장', kind='meeting', title='회의', text=MEETING, date='10월 17일').status_code == 422
    meeting = ok(b, 'add_record', project='정수장', kind='meeting', title='주간회의', text=MEETING, date='2026-10-17')
    assert len(meeting['candidates']) == 1
    records = ok(b, 'list_records', project='정수장', kind='meeting')['records']
    assert records[0]['received'].startswith('2026-10-17') and records[0]['cands'][0]['id'] == meeting['candidates'][0]
    assert '조정 요청' in ok(b, 'get_note', project='정수장', name=meeting['source'])['body']
    # A mail (.eml text) about the same change joins the existing candidate as a second source.
    eml = (ROOT / 'automation/sample_data/mail_2026-10-16.eml').read_text(encoding='utf-8')
    mail = ok(b, 'add_record', project='정수장', kind='mail', title='일정 조정 요청 메일', text=eml)
    assert mail['candidates'] == meeting['candidates']
    received = ok(b, 'list_records', project='정수장', kind='mail')['records'][0]
    assert received['attachments'] == 1 and '발주처' in received['from']
    pending = ok(b, 'list_pending', project='정수장')['pending']
    assert [(x['old'], x['new'], len(x['sources'])) for x in pending] == [('2026-10-30', '2026-11-06', 2)]
    cid = pending[0]['id']

    assert call(b, 'review_change', project='정수장', id=cid, decision='confirm', confirmed=True).status_code == 403
    assert call(b, 'team_contribution', project='정수장').status_code == 403
    assert call(admin, 'review_change', project='정수장', id='없는 후보', decision='reject', confirmed=True).status_code == 404
    waiting = ok(admin, 'review_change', project='정수장', id=cid, decision='confirm')
    assert waiting['status'] == 'needs_confirmation' and waiting['candidate']['id'] == cid
    assert ok(b, 'list_decisions', project='정수장')['decisions'][0]['value'] == '2026-10-30'
    done = ok(admin, 'review_change', project='정수장', id=cid, decision='confirm', confirmed=True)
    assert done['status'] == 'done' and done['new'] == '2026-11-06'
    decision = ok(b, 'list_decisions', project='정수장', topic='최종보고서')['decisions'][0]
    assert decision['value'] == '2026-11-06' and decision['previous'] == '2026-10-30' and decision['by'] == '관리자'
    assert ok(b, 'list_pending', project='정수장')['pending'] == []
    assert ok(b, 'get_manual', question='자료 넣기는 어떻게 해?')['sections']
    assert ok(b, 'ai_eval_status', project='정수장')['models'] == []
    # GitHub is not connected: the employee gets an explanation, not a server error.
    assert call(b, 'github_candidates', project='정수장').status_code == 400


def test_documents_are_drafted_exported_and_downloaded(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    ok(b, 'create_project', name='문서')
    ok(b, 'add_record', project='문서', kind='sow', title='과업지시서', text=SOW)
    ok(b, 'task_action', project='문서', action='add_task', params={'name': '최종보고서 작성', 'due': '2026-10-30'})
    draft = ok(b, 'draft_report', project='문서')
    assert draft['document'].startswith('주간보고') and '최종보고서 제출 납기' in draft['content']
    saved = ok(b, 'save_document', project='문서', title='작업 결과', content='## 1. 결과\n\n- [[최종보고서-납기]] 기준으로 작성함\n')
    listed = {d['name']: d for d in ok(b, 'list_documents', project='문서')['documents']}
    assert listed[saved['document']]['origin'] == 'ai' and listed[saved['document']]['by'] == 'alice'
    assert listed[draft['document']]['hwpx'] is None
    assert call(b, 'export_hwpx', project='문서').status_code == 422
    assert call(b, 'submit_document', project='문서', document='없는 문서', confirmed=True).status_code == 404
    assert ok(b, 'submit_document', project='문서', document=draft['document'])['status'] == 'needs_confirmation'
    assert listed[draft['document']]['status'] == 'draft'

    excel = ok(b, 'make_wbs_excel', project='문서')
    assert excel['file'].endswith('.xlsx') and excel['version']
    link = urlsplit(excel['download'])
    assert link.netloc == '127.0.0.1' and link.path.startswith('/dl/')
    # A chat link is personal and signed: it opens without a web login, a changed letter breaks it.
    assert client(app).get(link.path).content.startswith(b'PK')
    broken = client(app).get(link.path[:-2] + ('AA' if not link.path.endswith('AA') else 'BB'))
    assert broken.status_code == 404 and 'PK' not in broken.text

    if not shutil.which('node') or not (ROOT / 'automation/tools/kordoc/node_modules').is_dir():
        pytest.skip('한글 변환 도구(Kordoc)가 설치되지 않은 환경')
    made = ok(b, 'export_hwpx', project='문서', document=draft['document'])
    link = urlsplit(made['download'])
    hwpx = e.get(link.path + '?' + link.query).content
    assert hwpx.startswith(b'PK')
    # A Hangul file is read into text before it becomes a record.
    sheet = io.BytesIO(); book = Workbook(); book.active.append(['항목', '변경']); book.active.append(['화면 설계 담당', '박대리']); book.save(sheet)
    added = ok(b, 'add_files', project='문서', kind='meeting', files=[sent('지난 주간보고.hwpx', hwpx), sent('담당 변경.xlsx', sheet.getvalue())])
    assert added['added'] == 2, added
    assert '최종보고서' in ok(b, 'get_note', project='문서', name=added['results'][0]['source'])['body']
    assert '박대리' in ok(b, 'get_note', project='문서', name=added['results'][1]['source'])['body']
    assert ok(b, 'submit_document', project='문서', document=draft['document'], confirmed=True)['status'] == 'done'
    after = {d['name']: d for d in ok(b, 'list_documents', project='문서')['documents']}[draft['document']]
    assert after['status'] == 'submitted' and after['submitted']['by'] == 'alice' and after['hwpx']


def test_slow_work_tool_does_not_block_other_requests(env, monkeypatch):
    import threading
    from server import automation_tools
    app, a, e, f, p, ids = env
    b = connect(app, e)
    started, release, result = threading.Event(), threading.Event(), {}

    def slow(ctx, args):
        started.set(); release.wait(20)
        return {'ok': True}
    monkeypatch.setitem(automation_tools.TOOLS['work_get_manual'], 'handler', slow)
    thread = threading.Thread(target=lambda: result.update(response=call(b, 'get_manual')))
    thread.start()
    try:
        assert started.wait(10)
        # A long document conversion or GitHub lookup must not hold the report database.
        assert f.post('/api/connections', json={'app': 'desktop', 'label': '다른 직원'}).status_code == 200
    finally:
        release.set(); thread.join(10)
    assert result['response'].json() == {'ok': True}


def test_many_files_are_added_at_once_with_a_result_for_each(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    ok(b, 'create_project', name='정수장')
    spec = next(t for t in b.post('/api/connector/tools', json={}).json()['tools'] if t['name'] == 'work_add_files')
    assert spec['localFiles'] == 'files' and spec['inputSchema']['properties']['files']['items'] == {'type': 'string'}
    # A connector that cannot read files forwards the paths untouched: explain instead of storing the path as content.
    forwarded = call(b, 'add_files', project='정수장', files=[r'C:\회의록.txt'])
    assert forwarded.status_code == 400 and '최신 연결 프로그램' in forwarded.json()['detail']
    eml = (ROOT / 'automation/sample_data/mail_2026-10-16.eml').read_bytes()
    result = ok(b, 'add_files', project='정수장', date='2026-10-17', files=[
        sent('과업지시서.txt', SOW), sent(r'C:\Users\kim\주간회의.md', MEETING), sent('일정 조정 요청.eml', eml),
        sent('설치.exe', b'MZ'), sent('메모', '확장자 없음')])
    assert (result['added'], result['failed']) == (3, 2), result
    by_file = {r['file']: r for r in result['results']}
    assert by_file['과업지시서.txt']['candidates'] == ['최종보고서-납기']
    assert len(by_file['주간회의.md']['candidates']) == 1 and by_file['일정 조정 요청.eml']['candidates'] == by_file['주간회의.md']['candidates']
    assert '형식' in by_file['설치.exe']['error'] and not by_file['메모']['ok']
    records = ok(b, 'list_records', project='정수장')['records']
    assert sorted(r['kind'] for r in records) == ['mail', 'meeting', 'sow']
    assert next(r for r in records if r['kind'] == 'meeting')['received'].startswith('2026-10-17')
    assert ok(b, 'add_files', project='정수장', files=[sent('사진.png', b'x')])['added'] == 0
    # A file the connector could not read arrives with its reason and is reported, not stored.
    unread = ok(b, 'add_files', project='정수장', files=[{'name': '회의.txt', 'error': '이 PC에서 파일을 찾을 수 없습니다.'}])
    assert unread['added'] == 0 and '찾을 수 없' in unread['results'][0]['error']
    assert call(b, 'add_files', project='정수장', files=[{'data': 'eA=='}]).status_code == 422
    db = sqlite3.connect(app.state.automation.root.parent / 'test.sqlite3')
    assert db.execute("SELECT COUNT(*) FROM audit WHERE target='mcp:work_add_files'").fetchone() == (1,)
