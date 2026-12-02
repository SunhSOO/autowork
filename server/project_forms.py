"""「이 프로젝트에 필요한 양식」(docs/ux-improvement.md 2순위 H).

GET /api/project-forms?project=… → 프로젝트의 우리 역할(수주·발주)에 맞는 표준양식과 양식마다 상태.
- 상태: 03_제출본에 그 양식 파일이 있으면 「확정」, 02_작업본에 있으면 「작성 중」, 없으면 「미작성」.
- 파일 이름에 양식 번호(예: 03-1)가 앞에 붙었거나 양식 이름이 들어 있으면 그 양식으로 본다.
  화면의 「이 양식으로 쓰기」는 AI에게 파일 이름을 「번호_이름」으로 정하게 한다.
"""
import re
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connection
from .security import authenticate

SPACE = re.compile(r'[\s_\-·()（）]+')


def _norm(s):
    return SPACE.sub('', str(s or '')).lower()


def _files(base):
    out = []
    for folder, state in (('03_제출본', 'done'), ('02_작업본', 'doing')):
        d = base / folder
        if not d.is_dir(): continue
        for f in d.iterdir():
            if f.is_file() and not f.name.startswith(('.', '~$')):
                out.append((state, f.stem, f'{folder}/{f.name}'))
    return out


def _state(form, files):
    code, title = form['code'], _norm(form['title'])
    for state in ('done', 'doing'):
        for st, stem, rel in files:
            if st != state: continue
            if re.match(rf'^{re.escape(code)}(?![\d-])', stem) or (len(title) >= 3 and title in _norm(stem)):
                return state, rel
    return 'todo', ''


def project_forms(runtime, name):
    from .standard_forms import catalog
    w = runtime.activate()
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        p = runtime.project(w, name)
        base = Path(w.CFG['files_dir']) / p.name
    from gailab_automation.domain.vault import project_role
    role = project_role(Path(runtime.root) / 'vault' / name)
    cat = catalog(); files = _files(base)
    forms = []
    for f in cat['forms']:
        if role and role not in (f.get('sides') or []): continue
        state, rel = _state(f, files)
        forms.append({'code': f['code'], 'title': f['title'], 'stage': f['stage'], 'stage_name': f['stage_name'], 'use': f['use'],
                      'state': state, 'file': rel, 'hwpx': f['files'].get('hwpx') or ''})
    return {'project': name, 'role': role, 'stages': cat['stages'], 'forms': forms,
            'count': {k: sum(1 for x in forms if x['state'] == k) for k in ('todo', 'doing', 'done')}}


def mount_project_forms(app, db_path):
    @app.get('/api/project-forms')
    def forms_for_project(project: str, request: Request):
        with connection(db_path) as c:
            authenticate(c, request)
        runtime = getattr(app.state, 'automation', None)
        if runtime is None: raise HTTPException(404, '일봄이 켜져 있지 않아요.')
        return project_forms(runtime, project)
