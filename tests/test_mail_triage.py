"""메일이 오면 대표 에이전트(회사 AI)가 보낸 사람·프로젝트·요약·할 일·업무 지시를 정리하고 알린다 (server/mail_triage.py)."""
import datetime as dt
import time
from email.message import EmailMessage

from test_app import env, client
from server import mail_triage


def _eml(folder, name, subject, body, sender='김발주 <client@buyer.kr>'):
    m = EmailMessage(); m['From'] = sender; m['To'] = 'gailab_biz_1@gailab.co.kr'; m['Subject'] = subject
    m['Date'] = dt.datetime.now().strftime('%a, %d %b %Y %H:%M:%S +0900'); m.set_content(body)
    folder.mkdir(parents=True, exist_ok=True); (folder / name).write_bytes(bytes(m)); return folder / name


def test_mail_is_triaged_filed_and_notified_with_agent_note(env):
    app, a, e, f, *_ = env
    for n in ('디지털트윈 개발', '정수장'):
        a.post('/automation/api/project/create', json={'name': n})
    for c in (a, e, f): c.get('/api/notices')          # 처음 읽으면 지금부터 센다
    time.sleep(1.1)
    runtime = app.state.automation; db = runtime.db_path; inbox = runtime.root / 'mail_inbox'
    # 1) 키워드로는 못 찾는 메일 → 회사 AI가 고른 프로젝트로, 업무 지시는 담당자에게
    mail = _eml(inbox, 'a.eml', 'DSTwin 개발 현황 보고 요청', 'bob 연구원님, 금요일까지 DSTwin 화면 개발 현황을 정리해 보내 주세요.')
    fake = lambda item, projects: {'project': '디지털트윈 개발', 'reason': 'DSTwin은 디지털트윈 솔루션이에요.', 'summary': '금요일까지 개발 현황 보고를 요청했어요.',
                                   'todos': ['DSTwin 화면 개발 현황 정리', '금요일까지 회신'], 'instruction': True, 'assignee': 'bob', 'notify': True, 'teams': ['개발팀', '없는팀']}
    row = mail_triage.triage_one(runtime, db, mail, dt.date.today(), ai=fake)
    assert row['project'] == '디지털트윈 개발' and row['how'] == 'ai' and row['status'] == 'filed' and row['notify'] == 1
    w = runtime.activate(); p = w.core.project(w.core.load_config(runtime.root / 'config/config.yaml'), '디지털트윈 개발')
    meta, _ = p.get('sources', row['source'])
    assert meta['agent']['from'] == '김발주' and meta['agent']['todos'][0].startswith('DSTwin') and meta['agent']['instruction'] is True
    assert '디지털트윈 개발' in (runtime.root / 'vault/디지털트윈 개발/00_현황.md').read_text(encoding='utf-8')
    # 2) 아무 데도 안 맞고 AI도 모르면 버리지 않고 「미분류」, 관리자가 넣는다
    other = _eml(inbox, 'b.eml', '견적 문의', '견적서 부탁드립니다.')
    row2 = mail_triage.triage_one(runtime, db, other, dt.date.today(), ai=lambda i, p: None)
    assert row2['status'] == 'unassigned' and row2['summary'].startswith('견적서')
    # 3) 인증번호 같은 자동 메일은 알리지 않는다
    noise = _eml(inbox, 'c.eml', '[eformsign] 이메일 인증번호 안내', '인증번호 123456', sender='no-reply@eformsign.com')
    assert mail_triage.triage_one(runtime, db, noise, dt.date.today(), ai=lambda i, p: None)['notify'] == 0
    # 알림: 관리자는 업무 지시·미분류 메일을 정리와 함께, bob 은 자기에게 온 업무 지시만, alice 는 없음
    got = a.get('/api/notices').json()['items']
    order = next(x for x in got if x['title'] == 'DSTwin 개발 현황 보고 요청')
    assert order['label'] == '업무 지시' and order['detail']['summary'].startswith('금요일') and order['detail']['assignee'] == 'bob' and order['detail']['teams'] == ['개발팀']
    assert any(x['label'] == '미분류 메일' for x in got) and not any('인증번호' in x['title'] for x in got)
    assert [x['label'] for x in f.get('/api/notices').json()['items'] if x['kind'] == 'mail'] == ['업무 지시']
    assert not [x for x in e.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    # 동그라미를 눌러 「봤음」이 돼도 「일봄 대화」 창 맨 위에는 최근 알림(정리 포함)이 남는다
    f.post('/api/notices/seen'); assert f.get('/api/notices').json()['count'] == 0
    recent = f.get('/api/notices', params={'recent': 1}).json()['items']
    assert recent and recent[0]['detail']['todos'] and 'cxNoticesDraw' in a.get('/automation/').text
    # 미분류 메일을 관리자가 프로젝트에 넣는다 (직원은 못 함)
    tid = next(x['detail']['id'] for x in got if x['label'] == '미분류 메일')
    assert e.post(f'/api/mail-triage/{tid}/assign', json={'project': '정수장'}).status_code == 403
    r = a.post(f'/api/mail-triage/{tid}/assign', json={'project': '정수장'})
    assert r.status_code == 200, r.text
    assert a.get('/api/mail-triage').json()['items'] == []
    # 넣을 곳이 없으면 미분류로 둔다(관리자): 목록·알림에서 빠지고 기록은 남는다
    other2 = _eml(inbox, 'd.eml', '안부 인사', '잘 지내시죠?')
    row4 = mail_triage.triage_one(runtime, db, other2, dt.date.today(), ai=lambda i, p: None)
    kid = a.get('/api/mail-triage').json()['items'][0]['id']
    assert e.post(f'/api/mail-triage/{kid}/keep').status_code == 403
    assert a.post(f'/api/mail-triage/{kid}/keep').status_code == 200 and a.get('/api/mail-triage').json()['items'] == []
    assert a.get('/api/mail-triage', params={'status': 'kept'}).json()['items'][0]['subject'] == '안부 인사'
    assert 'cxDigest' in a.get('/automation/').text and 'bellKeep' in a.get('/automation/').text
    # 이미 정리한 메일은 다시 하지 않는다
    assert mail_triage.pending_files(runtime, db, dt.date.today()) == []


def test_task_assignment_sends_work_order_notice(env):
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '배정 시험'})
    f.get('/api/notices'); time.sleep(1.1)
    r = e.post('/automation/api/task-add', json={'p': '배정 시험', 'name': '센서 시험', 'owner': 'bob', 'due': '2026-12-20'})
    assert r.status_code == 200, r.text
    items = f.get('/api/notices').json()['items']
    hit = [x for x in items if x['kind'] == 'assign']
    assert hit and hit[0]['label'] == '업무 지시' and '센서 시험' in hit[0]['title'] and 'alice' in hit[0]['title']


def test_mail_notices_follow_project_participation(env):
    """직원은 자기가 참여하는(작업 담당이 있는) 프로젝트의 메일을 받고, 정리에 「내가 참여」 표시가 붙는다."""
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '참여 시험'})
    a.post('/automation/api/project/create', json={'name': '남의 프로젝트'})
    a.post('/automation/api/task-add', json={'p': '참여 시험', 'name': '센서 연동', 'owner': 'alice', 'due': '2026-12-30'})
    for c in (a, e, f): c.get('/api/notices')
    time.sleep(1.1)
    mail_triage._OWNERS['at'] = 0
    runtime = app.state.automation; db = runtime.db_path; inbox = runtime.root / 'mail_inbox'
    for n, proj in (('p1.eml', '참여 시험'), ('p2.eml', '남의 프로젝트')):
        m = _eml(inbox, n, f'{proj} 자료 공유', '자료를 보내 드려요.')
        mail_triage.triage_one(runtime, db, m, dt.date.today(), ai=lambda i, p, proj=proj: {'project': proj, 'summary': '자료 공유', 'notify': True})
    mine = [x for x in e.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    assert [x['project'] for x in mine] == ['참여 시험'] and mine[0]['detail']['member'] is True
    assert not [x for x in f.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    admin = {x['project']: x['detail']['member'] for x in a.get('/api/notices').json()['items'] if x['kind'] == 'mail'}
    assert admin == {'참여 시험': False, '남의 프로젝트': False}
