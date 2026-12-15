"""회사 공용 메일함(메일함 0) 메일 빼기·되돌리기 (scripts/mail_box_remove.py, 3.1.0).

관리자 연결 설정에 개인 메일을 넣어 들어온 메일을 빼되, 직원 메일함에도 같이 온 메일은 직원 쪽 기록을 남기고,
지운 것은 removed/ 아래로 옮겨 그대로 되돌릴 수 있어야 한다.
"""
import datetime as dt
import importlib.util
import json
import os
import sqlite3
from pathlib import Path

from test_app import env, client  # noqa: F401
from test_mail_triage import _eml
from server import mail_triage

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'mail_box_remove.py'


def _load(data, db_name):
    os.environ['ILBOM_DATA'] = str(data); os.environ['ILBOM_DB'] = db_name
    os.environ['ILBOM_SOURCE'] = str(Path(__file__).resolve().parent.parent / 'automation')
    spec = importlib.util.spec_from_file_location('mail_box_remove', SCRIPT)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_company_box_mails_are_moved_out_and_restorable(env):
    app, a, e, f, p, ids = env
    a.post('/automation/api/project/create', json={'name': '정수장'})
    runtime = app.state.automation; db = runtime.db_path; inbox = runtime.root / 'mail_inbox'
    today = dt.date.today()
    fake = lambda item, projects: {'project': '정수장', 'summary': '자료 전달', 'todos': ['확인'], 'notify': True}
    # 메일함 0 에만 온 메일, 메일함 0 과 alice 메일함에 같이 온 메일
    solo = mail_triage.triage_one(runtime, db, _eml(inbox, 'solo.eml', '정수장 개인 메일', '개인적으로 받은 정수장 자료'), today, ai=fake)
    both0 = _eml(inbox, 'both.eml', '정수장 공동 메일', '함께 받은 정수장 자료')
    shared = mail_triage.triage_one(runtime, db, both0, today, ai=fake)
    mine = inbox / 'people' / str(ids['alice']); mine.mkdir(parents=True)
    (mine / 'both.eml').write_bytes(both0.read_bytes())
    mail_triage.triage_one(runtime, db, mine / 'both.eml', today, ai=fake, box=ids['alice'])
    vault = runtime.root / 'vault' / '정수장'
    assert (vault / 'sources' / f"{solo['source']}.md").exists() and (vault / 'sources' / f"{shared['source']}.md").exists()
    # 이 메일만 근거인 대기 후보 하나
    (vault / 'inbox').mkdir(exist_ok=True)
    (vault / 'inbox' / '후보-납기.md').write_text(f"---\ntype: candidate\nstatus: pending\nsources:\n- '[[{solo['source']}]]'\n---\n# 후보\n", encoding='utf-8')

    mod = _load(Path(db).parent, Path(db).name)
    plan = mod.plan()
    assert len(plan['only']) == 1 and len(plan['shared']) == 1 and len(plan['emls']) == 2
    assert [n.stem for n in plan['notes']] == [solo['source']] and [n.name for n in plan['cands']] == ['후보-납기.md']
    before = sqlite3.connect(db).execute('SELECT count(*) FROM mail_triage').fetchone()[0]

    dest = mod.apply(plan)
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    assert c.execute('SELECT count(*) FROM mail_triage WHERE id=?', (solo['id'],)).fetchone()[0] == 0
    left = c.execute('SELECT box,file FROM mail_triage WHERE id=?', (shared['id'],)).fetchone()
    assert left['box'] == ids['alice'] and left['file'].startswith('people/'), '같이 온 메일은 직원 메일함 것으로 남는다'
    assert c.execute('SELECT count(*) FROM mail_copy WHERE box=0').fetchone()[0] == 0
    assert not (vault / 'sources' / f"{solo['source']}.md").exists() and (vault / 'sources' / f"{shared['source']}.md").exists()
    assert not (vault / 'inbox' / '후보-납기.md').exists() and not list(inbox.glob('*.eml')) and (mine / 'both.eml').exists()
    files = json.loads((dest / 'files.json').read_text(encoding='utf-8'))
    assert all((dest / r).exists() for r in files['moved']), '지우지 않고 removed/ 아래로 옮긴다'
    assert dest.is_relative_to(Path(db).parent / 'removed')
    c.close()
    # 다시 돌려도 더 뺄 것이 없다
    again = mod.plan()
    assert not again['only'] and not again['notes'] and not again['emls']

    mod.restore(dest.name)
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    assert c.execute('SELECT count(*) FROM mail_triage').fetchone()[0] == before
    assert c.execute('SELECT box FROM mail_triage WHERE id=?', (shared['id'],)).fetchone()['box'] == 0
    assert (vault / 'sources' / f"{solo['source']}.md").exists() and (vault / 'inbox' / '후보-납기.md').exists() and (inbox / 'solo.eml').exists()
    c.close()


def test_admin_can_disconnect_company_mail(env):
    """연결 설정 「회사 메일 연결 끊기」: 아이디·비밀번호(환경변수 포함)를 지워 자동 가져오기가 멈춘다. 직원은 못 한다."""
    app, a, e, f, p, ids = env
    runtime = app.state.automation
    w = runtime.activate()
    w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))   # 이 시험의 서버 폴더 설정으로
    w.local_settings.update(w.CFG['_base'], {'mail': {'user': 'someone@gailab.test'}, 'secrets': {'HIWORKS_PASSWORD': 'pw-test'}})
    w._reload()
    assert w.mail_ready()
    assert e.post('/automation/api/settings/mail-off', json={}).status_code == 403
    r = a.post('/automation/api/settings/mail-off', json={})
    assert r.status_code == 200 and '끊었어요' in r.json()['message']
    w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
    assert not w.mail_ready() and not os.environ.get('HIWORKS_PASSWORD')
    saved = w.local_settings.load(w.CFG['_base'])
    assert not (saved.get('mail') or {}).get('user') and 'HIWORKS_PASSWORD' not in (saved.get('secrets') or {})
    assert '회사 메일 연결 끊기' in a.get('/automation/').text
