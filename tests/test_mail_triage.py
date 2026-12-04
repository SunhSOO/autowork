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


def test_company_mailbox_is_admin_only(env):
    """직원은 회사 공용 메일함(관리자 메일)을 보지 않는다 — 내가 참여하는 프로젝트 메일이어도. 나에게 내린 업무 지시만 예외.
    관리자는 전부 본다. 내 메일 연결을 안 한 직원은 관리자 현황에 「안 함」."""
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
    assert not [x for x in e.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    assert not [x for x in f.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    assert e.get('/api/mail-triage?status=filed').json()['items'] == []
    admin = {x['project']: x['detail']['member'] for x in a.get('/api/notices').json()['items'] if x['kind'] == 'mail'}
    assert admin == {'참여 시험': False, '남의 프로젝트': False}
    tid = next(x['detail']['id'] for x in a.get('/api/notices').json()['items'] if x['kind'] == 'mail')
    assert e.post(f'/api/mail-triage/{tid}/assign', json={'project': '참여 시험'}).status_code == 403
    m = _eml(inbox, 'p3.eml', '센서 연동 일정 당겨 주세요', 'alice 님 센서 연동을 다음 주까지 해 주세요.')
    mail_triage.triage_one(runtime, db, m, dt.date.today(), ai=lambda i, p: {'project': '참여 시험', 'summary': '센서 연동 앞당김', 'instruction': True, 'assignee': 'alice', 'notify': True})
    got = [x for x in e.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    assert [x['label'] for x in got] == ['업무 지시']
    assert e.get('/api/mail-box/people').status_code == 403
    ppl = {p['name']: p['connected'] for p in a.get('/api/mail-box/people').json()['people']}
    assert ppl.get('alice') is False


def _copy(folder, name, mid='<same-1@buyer.kr>', subject='견적서 회신 요청', body='견적서를 금요일까지 회신해 주세요. 일정도 확인 부탁드려요.'):
    m = EmailMessage(); m['From'] = '김발주 <client@buyer.kr>'; m['To'] = 'alice <alice@gailab.co.kr>'; m['Cc'] = 'bob <bob@gailab.co.kr>'
    m['Subject'] = subject; m['Message-ID'] = mid; m['Date'] = 'Fri, 04 Dec 2026 10:00:00 +0900'; m.set_content(body)
    folder.mkdir(parents=True, exist_ok=True); (folder / name).write_bytes(bytes(m)); return folder / name


def test_same_mail_in_many_boxes_is_one_case_and_anyone_corrects_it(env):
    """참조로 여러 사람이 받은 같은 메일은 한 건: 분류는 하나(누가 고치면 모두에게, 이력·알림), 「나와는 상관없음」은 나만, 「내가 맡을게요」는 모두에게 보인다."""
    app, a, e, f, p, ids = env
    for n in ('프로젝트 A', '다른 일'):
        a.post('/automation/api/project/create', json={'name': n})
    for c in (a, e, f): c.get('/api/notices')
    time.sleep(1.1); mail_triage._OWNERS['at'] = 0
    runtime = app.state.automation; db = runtime.db_path; inbox = runtime.root / 'mail_inbox'; today = dt.date(2026, 12, 4)
    ma = _copy(inbox / 'people' / str(ids['alice']), 'x.eml'); mb = _copy(inbox / 'people' / str(ids['bob']), 'y.eml')
    assert sorted(b for _, b, _ in mail_triage.pending_files(runtime, db, today)) == sorted([ids['alice'], ids['bob']])
    fake = lambda item, projects: {'project': '프로젝트 A', 'summary': '견적서 회신을 요청했어요.', 'todos': ['견적서 회신', '일정 확인'], 'notify': True}
    r1 = mail_triage.triage_one(runtime, db, ma, today, ai=fake, box=ids['alice'])
    def boom(*_): raise AssertionError('같은 메일은 다시 정리하지 않는다')
    r2 = mail_triage.triage_one(runtime, db, mb, today, ai=boom, box=ids['bob'])
    assert r1['status'] == 'filed' and r2['duplicate'] and r2['id'] == r1['id']
    assert mail_triage.pending_files(runtime, db, today) == []
    tid = r1['id']
    def mails(c): return [x for x in c.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    na, nb = mails(e), mails(f)
    assert len(na) == 1 and na[0]['detail']['with'] == ['bob'] and nb[0]['detail']['with'] == ['alice'] and na[0]['detail']['can_decide']
    assert na[0]['detail']['choices'] == ['프로젝트 A']   # 직원은 자기가 참여하는 프로젝트로만
    # 내가 맡을게요: alice 가 첫 할 일을 맡으면 bob 은 못 맡는다. 할 일이 남아 있으면 그대로, 모두 남이 맡으면 bob 에게 「참고」로 낮아진다
    assert e.post(f'/api/mail-triage/{tid}/claim', json={'todo': 0}).status_code == 200
    assert f.post(f'/api/mail-triage/{tid}/claim', json={'todo': 0}).status_code == 409
    nb = mails(f)
    assert nb[0]['label'] != '참고' and nb[0]['detail']['claims'] == [{'todo': 0, 'name': 'alice', 'mine': False}]
    assert e.post(f'/api/mail-triage/{tid}/claim', json={'todo': 1}).status_code == 200 and mails(f)[0]['label'] == '참고'
    assert e.post(f'/api/mail-triage/{tid}/claim', json={'todo': 1, 'off': True}).status_code == 200
    assert f.post(f'/api/mail-triage/{tid}/claim', json={'todo': 0, 'off': True}).status_code == 400
    # 직원은 참여하지 않는 프로젝트로 못 옮긴다. 관리자가 옮기면 원문 노트가 따라가고 받은 사람에게 알린다
    assert f.post(f'/api/mail-triage/{tid}/assign', json={'project': '다른 일'}).status_code == 403
    r = a.post(f'/api/mail-triage/{tid}/assign', json={'project': '다른 일'}); assert r.status_code == 200, r.text
    vault = runtime.root / 'vault'
    assert not (vault / '프로젝트 A' / 'sources' / f"{r1['source']}.md").exists() and list((vault / '프로젝트 A' / '.옮긴메일').glob('*.md'))
    assert (vault / '다른 일' / 'sources' / f"{r.json()['source']}.md").exists()
    assert any(x['label'] == '메일 분류 바뀜' for x in e.get('/api/notices').json()['items'])
    # 사람이 정한 것을 다른 사람이 다시 바꾸면 관리자에게 「분류가 엇갈려요」
    assert f.post(f'/api/mail-triage/{tid}/assign', json={'project': '프로젝트 A'}).status_code == 200
    assert any(x['label'] == '메일 분류 엇갈림' for x in a.get('/api/notices').json()['items'])
    hist = [h['action'] for h in mails(e)[0]['detail']['history']]
    assert hist[:2] == ['move', 'move'] and 'claim' in hist and 'copy' in hist
    # 나와는 상관없음: bob 알림에서만 빠지고 분류·alice 알림은 그대로
    assert f.post(f'/api/mail-triage/{tid}/dismiss').status_code == 200
    assert not mails(f) and mails(e)[0]['project'] == '프로젝트 A'
    # 모두에게 미분류: 프로젝트에서 빠지고 모두의 알림에서 빠진다
    assert e.post(f'/api/mail-triage/{tid}/keep').status_code == 200
    assert not mails(e) and not list((vault / '프로젝트 A' / 'sources').glob('mail-*견적서*.md'))


def test_personal_mail_only_auto_files_into_my_projects(env):
    """개인 메일함 메일은 내가 참여하는 프로젝트에만 저절로 넣고, 아니면 제안과 함께 미분류. 남의 개인 미분류 메일은 관리자도 보지 않는다."""
    app, a, e, f, p, ids = env
    a.post('/automation/api/project/create', json={'name': '남의 일'})
    for c in (a, e, f): c.get('/api/notices')
    time.sleep(1.1); mail_triage._OWNERS['at'] = 0
    runtime = app.state.automation; db = runtime.db_path
    m = _copy(runtime.root / 'mail_inbox' / 'people' / str(ids['bob']), 'z.eml', mid='<other-2@buyer.kr>', subject='남의 일 자료')
    row = mail_triage.triage_one(runtime, db, m, dt.date(2026, 12, 4), ai=lambda i, ps: {'project': '남의 일', 'summary': '자료', 'notify': True}, box=ids['bob'])
    assert row['status'] == 'unassigned' and row['suggest'] == '남의 일'
    nb = [x for x in f.get('/api/notices').json()['items'] if x['kind'] == 'mail']
    assert nb and nb[0]['label'] == '미분류 메일' and nb[0]['detail']['suggest'] == '남의 일'
    assert not [x for x in a.get('/api/notices').json()['items'] if x['kind'] == 'mail']


def test_personal_mailbox_connect_and_fetch(env):
    """내 메일 연결: 접속해 보고 저장, 비밀번호는 암호화해 두고 화면에 내보내지 않는다. 10분마다 내 폴더로 받는다."""
    app, a, e, f, p, ids = env
    from server import mail_boxes
    runtime = app.state.automation; w = runtime.activate()
    class Box:
        def stat(self): return (12, 0)
        def quit(self): pass
    seen = {}
    real = w.core.mail_connect
    w.core.mail_connect = lambda cfg, pw=None: (seen.update(user=cfg['mail']['user'], pw=pw), Box())[1]
    try:
        assert e.post('/api/mail-box', json={'address': 'alice', 'password': 'x'}).status_code == 400
        r = e.post('/api/mail-box', json={'address': 'alice@gailab.co.kr', 'password': 'pw-alice-test', 'days': 5})
        assert r.status_code == 200, r.text
        assert seen == {'user': 'alice@gailab.co.kr', 'pw': 'pw-alice-test'}
        # 비밀번호를 비우면 저장된 것으로 다시 시험한다
        assert e.post('/api/mail-box', json={'address': 'alice@gailab.co.kr', 'days': 3}).status_code == 200 and seen['pw'] == 'pw-alice-test'
    finally:
        w.core.mail_connect = real
    got = e.get('/api/mail-box').json()
    assert got['connected'] and got['address'] == 'alice@gailab.co.kr' and got['days'] == 3 and 'pw-alice-test' not in str(got)
    assert f.get('/api/mail-box').json() == {'connected': False}
    import sqlite3
    raw = sqlite3.connect(runtime.db_path).execute('SELECT secret FROM mail_box').fetchone()[0]
    assert 'pw-alice-test' not in raw
    calls = []
    def fetch(cfg, days=None, password=None):
        calls.append((cfg['mail']['save_dir'], password)); return []
    assert mail_boxes.box_tick(runtime, runtime.db_path, fetch=fetch) == 0
    assert len(calls) == 1 and calls[0][0].endswith(f"mail_inbox/people/{ids['alice']}") and calls[0][1] == 'pw-alice-test'
    assert mail_boxes.box_tick(runtime, runtime.db_path, fetch=fetch) == 0 and len(calls) == 1   # 10분 안에는 다시 안 감
    # 연속 3번 실패하면 멈춘다
    def bad(cfg, days=None, password=None): raise SystemExit('메일 로그인 실패')
    for i in range(4):
        mail_boxes.box_tick(runtime, runtime.db_path, now=time.time() + 700 * (i + 1), fetch=bad)
    st = e.get('/api/mail-box').json()
    assert st['paused'] and '멈췄어요' in st['message']
    assert e.delete('/api/mail-box').status_code == 200 and e.get('/api/mail-box').json() == {'connected': False}


def test_admin_mailbox_mail_is_not_shared_with_employees(env):
    """관리자(회사 공용) 메일함 메일은 직원의 받은 자료함·노트·자료 폴더·첨부·검색에 보이지 않는다. 내 메일함에도 온 메일은 보인다."""
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '비공개 시험'})
    a.post('/automation/api/task-add', json={'p': '비공개 시험', 'name': '센서', 'owner': 'alice', 'due': '2026-12-30'})
    mail_triage._OWNERS['at'] = 0
    rt = app.state.automation; db = rt.db_path; inbox = rt.root / 'mail_inbox'
    fake = lambda i, p: {'project': '비공개 시험', 'summary': '견적', 'notify': True}
    m = EmailMessage(); m['From'] = '김발주 <client@buyer.kr>'; m['To'] = 'gailab_biz_1@gailab.co.kr'; m['Subject'] = '단가 협상 비공개'
    m['Message-ID'] = '<secret-1@buyer.kr>'; m['Date'] = dt.datetime.now().strftime('%a, %d %b %Y %H:%M:%S +0900'); m.set_content('단가는 1,234만 원으로 합니다.')
    m.add_attachment(b'price list', maintype='application', subtype='octet-stream', filename='price.txt')
    inbox.mkdir(parents=True, exist_ok=True); (inbox / 's.eml').write_bytes(bytes(m))
    secret = mail_triage.triage_one(rt, db, inbox / 's.eml', dt.date.today(), ai=fake)
    shared = mail_triage.triage_one(rt, db, _copy(inbox / 'people' / str(_uid(db, 'alice')), 'o.eml', subject='견적서 회신 요청 공개'), dt.date.today(),
                                    ai=fake, box=_uid(db, 'alice'))
    st = lambda c: {r['name'] for r in c.get('/automation/api/state', params={'p': '비공개 시험'}).json()['records']}
    assert secret['source'] in st(a) and shared['source'] in st(a)
    assert secret['source'] not in st(e) and shared['source'] in st(e)
    assert e.get('/automation/api/note', params={'p': '비공개 시험', 'kind': 'sources', 'name': secret['source']}).status_code == 403
    assert a.get('/automation/api/note', params={'p': '비공개 시험', 'kind': 'sources', 'name': secret['source']}).status_code == 200
    files = lambda c: [x['rel'] for d in c.get('/automation/api/folder', params={'p': '비공개 시험'}).json()['folders'] for x in d['files']]
    att = [r for r in files(a) if r.endswith('price.txt')]
    assert att and not [r for r in files(e) if r.endswith('price.txt')]
    assert e.get('/automation/download', params={'p': '비공개 시험', 'rel': att[0]}).status_code == 403
    assert a.get('/automation/download', params={'p': '비공개 시험', 'rel': att[0]}).status_code == 200
    assert not [x for x in e.get('/api/search', params={'q': '단가 협상'}).json()['items'] if x['kind'] == 'record']
    assert [x for x in a.get('/api/search', params={'q': '단가 협상'}).json()['items'] if x['kind'] == 'record']


def _uid(db, username):
    import sqlite3
    with sqlite3.connect(db) as c:
        return c.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()[0]
