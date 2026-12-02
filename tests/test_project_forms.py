"""「이 프로젝트에 필요한 양식」(server/project_forms.py): 우리 역할에 맞는 양식과 미작성·작성 중·확정."""
from pathlib import Path
import pytest
from test_app import env
from server.standard_forms import catalog


def test_project_forms_follow_role_and_files(env):
    app, a, e, *_ = env
    try: forms = catalog()['forms']
    except Exception: pytest.skip('표준양식 파일이 없는 환경')
    assert e.post('/automation/api/project/create', json={'name': '양식 시험', 'role': '수주'}).status_code == 200
    w = app.state.automation.activate()
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(app.state.automation.root / 'config/config.yaml'))
        base = Path(w.CFG['files_dir']) / '양식 시험'
    mine = [f for f in forms if '수주' in f['sides']]
    a1, a2 = mine[0], mine[1]
    (base / '02_작업본').mkdir(parents=True, exist_ok=True); (base / '03_제출본').mkdir(parents=True, exist_ok=True)
    (base / '02_작업본' / f"{a1['code']}_초안.hwpx").write_bytes(b'x')
    (base / '03_제출본' / f"최종_{a2['title']}.hwpx").write_bytes(b'x')
    d = e.get('/api/project-forms', params={'project': '양식 시험'}).json()
    assert d['role'] == '수주' and len(d['forms']) == len(mine)
    by = {f['code']: f for f in d['forms']}
    assert by[a1['code']]['state'] == 'doing' and by[a1['code']]['file'] == f"02_작업본/{a1['code']}_초안.hwpx"
    assert by[a2['code']]['state'] == 'done'
    assert d['count']['doing'] >= 1 and d['count']['done'] >= 1
    assert e.get('/api/project-forms', params={'project': '없는 프로젝트'}).status_code == 404
