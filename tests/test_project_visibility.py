import io
import json
import zipfile
from datetime import date, timedelta
from openpyxl import load_workbook
from test_app import env, client, save, submit, WEEK

NEXT_WEEK = (date.fromisoformat(WEEK) + timedelta(days=7)).isoformat()


def cells(response):
    wb = load_workbook(io.BytesIO(response.content))
    return {str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for v in row if v is not None}


def hide(c, p, user_id=None, visible=False, week=WEEK):
    body = {'week': week, 'project_id': p['id'], 'visible': visible}
    if user_id is not None: body['user_id'] = user_id
    return c.put('/api/reporting/visibility', json=body)


def test_hidden_project_leaves_reports_but_keeps_history(env):
    app, a, e, f, p, ids = env
    q = a.post('/api/projects', json={'name': '전시회 지원', 'members': [ids['alice']]}).json()
    r = save(e, p).json(); assert submit(e, p, r['version']).status_code == 200
    url = f'/api/reporting/export?week={WEEK}&format=individual'
    assert any('전시회 지원' in v for v in cells(e.get(url)))

    assert hide(e, q).status_code == 200
    targets = {t['project_id']: t for t in e.get(f'/api/reporting?week={WEEK}').json()['targets']}
    assert targets[q['id']]['visible'] is False and targets[p['id']]['visible'] is True
    assert not any('전시회 지원' in v for v in cells(e.get(url)))
    both = cells(a.get(f'/api/reporting/export?week={WEEK}&format=both'))
    assert not any('전시회 지원' in v for v in both) and any('프로젝트 A' in v for v in both)
    # Visibility does not remove the project or the employee's membership.
    assert e.get(f"/api/projects/{q['id']}").json()['is_member']

    # The choice carries into later weeks until it is switched back on.
    assert {t['project_id']: t['visible'] for t in e.get(f'/api/reporting?week={NEXT_WEEK}').json()['targets']}[q['id']] is False
    assert hide(e, q, visible=True, week=NEXT_WEEK).status_code == 200
    assert {t['project_id']: t['visible'] for t in e.get(f'/api/reporting?week={NEXT_WEEK}').json()['targets']}[q['id']] is True
    assert {t['project_id']: t['visible'] for t in e.get(f'/api/reporting?week={WEEK}').json()['targets']}[q['id']] is False


def test_submitted_project_always_shown_and_only_owner_or_admin_can_toggle(env):
    app, a, e, f, p, ids = env
    assert hide(f, p, ids['alice']).status_code == 403
    assert hide(e, p, visible='no').status_code == 422
    assert hide(e, {'id': 9999}).status_code == 404
    assert hide(a, p, ids['alice']).status_code == 200
    # Submitting work brings a hidden project back into the report.
    r = save(e, p).json(); assert submit(e, p, r['version']).status_code == 200
    target = next(t for t in a.get(f'/api/reporting?week={WEEK}').json()['targets'] if t['user_id'] == ids['alice'])
    assert target['visible'] is True
    assert hide(e, p).status_code == 409


def test_project_delete_clears_visibility(env):
    app, a, e, f, p, ids = env
    assert hide(e, p).status_code == 200
    assert a.request('DELETE', f"/api/projects/{p['id']}", json={'confirm_name': p['name']}).status_code == 200


def test_codex_package_registers_personal_connection(env):
    app, a, e, f, p, ids = env
    response = e.post('/api/connections/package', json={'app': 'codex'})
    assert response.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(response.content))
    assert {'setup-codex.cmd', 'setup-codex.mjs', 'bridge.mjs', 'weeknote-settings.json'} <= set(z.namelist())
    assert 'WEEKNOTE_TOKEN' not in z.read('setup-codex.cmd').decode('utf-8')
    settings = json.loads(z.read('weeknote-settings.json'))
    assert settings['url'] == 'http://127.0.0.1'
    c = client(app); c.headers['Authorization'] = 'Bearer ' + settings['token']
    assert c.post('/api/mcp/whoami', json={}).json()['user']['id'] == ids['alice']
    assert [x['app'] for x in e.get('/api/connections').json()] == ['codex']


def test_writing_request_offers_codex_prompt(env):
    app, a, e, f, p, ids = env
    request = e.post(f"/api/projects/{p['id']}/claude-request", json={'week': WEEK}).json()
    assert f'request_id="{request["id"]}"' in request['codex_prompt']
    assert 'Codex' in request['codex_prompt'] and 'Codex' not in request['prompt']
