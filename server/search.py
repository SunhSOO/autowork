"""위쪽 찾기 칸(Ctrl+K, docs/ux-improvement.md 2순위 D): 프로젝트·작업·기록·표준양식을 한 번에 찾는다.

GET /api/search?q=… → {'items': [{kind, title, sub, project, id}]}
- 일봄 노트는 잠금 없이 읽기만 한다. 노트를 매번 다 읽지 않도록 30초 동안 목록을 기억한다.
- 결과 맨 아래 「대표에게 묻기」는 화면이 붙인다.
"""
import threading
import time
from pathlib import Path

from fastapi import Request

from .db import connection
from .security import authenticate

KINDS = {'mail': '메일', 'meeting': '회의록', 'call': '통화', 'kakao': '카카오톡', 'note': '메모', 'sow': '과업지시서', 'weekly': '주간보고'}
STATUS = {'todo': '시작 전', 'in_progress': '진행 중', 'done': '완료'}
PER_KIND = 6
_CACHE = {}   # 일봄 폴더마다 {'at', 'rows'}
_LOCK = threading.Lock()


def _index(runtime):
    """[(kind, 찾을 글자, 결과)] — 프로젝트·작업·기록."""
    rows = []
    if runtime is None: return rows
    runtime.activate()
    from gailab_automation.domain.vault import DELETED, Project, project_status
    vault = Path(runtime.root) / 'vault'
    if not vault.is_dir(): return rows
    for d in sorted(x for x in vault.iterdir() if x.is_dir() and not x.name.startswith('.')):
        try:
            if project_status(d) == DELETED: continue
            p = Project(vault, d.name, {})
            tasks, sources = p.notes('tasks'), p.notes('sources')
        except Exception:
            continue
        rows.append(('project', d.name, {'kind': 'project', 'title': d.name, 'sub': f'작업 {len(tasks)}건', 'project': d.name}))
        for tid, m, _ in tasks:
            name = str(m.get('name') or tid); owner = str(m.get('owner') or '')
            sub = ' · '.join(x for x in (d.name, f'담당 {owner}' if owner else '', STATUS.get(m.get('status'), ''), f"기한 {str(m.get('due'))[:10]}" if m.get('due') else '') if x)
            rows.append(('task', f'{tid} {name} {owner}', {'kind': 'task', 'title': f'{tid} {name}', 'sub': sub, 'project': d.name, 'id': tid}))
        for sid, m, body in sources:
            subject = str(m.get('subject') or '').strip() or (body.strip().splitlines() or [''])[0].lstrip('# ').strip()[:80] or sid
            kind = KINDS.get(m.get('kind') or '', '기록'); day = str(m.get('received') or '')[:10]
            rows.append(('record', f"{subject} {m.get('from') or ''}", {'kind': 'record', 'title': subject[:100], 'sub': ' · '.join(x for x in (d.name, kind, day) if x), 'project': d.name, 'id': sid}))
    return rows


def _forms():
    try:
        from .standard_forms import catalog
        return [('form', f"{f['code']} {f['title']}", {'kind': 'form', 'title': f"{f['code']} {f['title']}", 'sub': f"표준양식 · {f.get('stage_name') or ''}".rstrip(' ·'), 'code': f['code']})
                for f in catalog()['forms']]
    except Exception:
        return []


def _rank(item, q):
    """정확 3 → 이름 앞부분 2(작업은 번호를 뺀 이름도 본다) → 부분 1 (docs/ux-navigation-spec-2026-12-14.md 6.2)."""
    title = str(item.get('title') or '').lower()
    names = {title}
    if item['kind'] == 'task' and ' ' in title: names.add(title.split(' ', 1)[1])
    if item['kind'] == 'form' and ' ' in title: names.add(title.split(' ', 1)[1])
    if q in names: return 3
    if any(n.startswith(q) for n in names): return 2
    return 1


def search(runtime, q, hide=frozenset(), project=''):
    """종류마다 이름이 더 잘 맞는 것 → 지금 보고 있는 프로젝트 것 → 원래 순서로 PER_KIND개."""
    q = ' '.join(str(q or '').split()).lower()
    if not q: return []
    key = str(getattr(runtime, 'root', ''))
    with _LOCK:
        hit = _CACHE.get(key)
        if not hit or time.time() - hit['at'] > 30:
            hit = _CACHE[key] = {'rows': _index(runtime) + _forms(), 'at': time.time()}
        rows = hit['rows']
    words = q.split()
    found = []
    for i, (kind, text, item) in enumerate(rows):
        low = text.lower()
        if not all(w in low for w in words): continue
        if kind == 'record' and (item.get('project'), item.get('id')) in hide: continue   # 직원에게 관리자 메일함 메일은 보이지 않는다
        found.append((-_rank(item, q), 0 if project and item.get('project') == project else 1, i, item))
    order = {'project': 0, 'task': 1, 'record': 2, 'form': 3}
    out, count = [], {}
    for *_, item in sorted(found, key=lambda x: x[:3]):
        k = item['kind']
        if count.get(k, 0) >= PER_KIND: continue
        count[k] = count.get(k, 0) + 1; out.append(item)
    return sorted(out, key=lambda x: order[x['kind']])   # 안정 정렬이라 종류 안의 순위는 그대로


def mount_search(app, db_path):
    @app.get('/api/search')
    def find(q: str, request: Request, p: str = ''):
        with connection(db_path) as c:
            u = authenticate(c, request)
        from .mail_privacy import search_hidden
        return {'items': search(getattr(app.state, 'automation', None), q[:100], search_hidden(db_path, u), p[:200])}
