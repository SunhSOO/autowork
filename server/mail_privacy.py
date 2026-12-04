"""관리자(회사 공용) 메일함 메일은 직원에게 공유하지 않는다 (2026-12-04 사용자 결정 「내 관리자에 등록된 메일은 공유하지마」).

메일은 프로젝트에 원문 노트(sources)와 첨부(01_수신원본)로 들어가므로, 알림뿐 아니라 프로젝트 화면·대화 도구로도 보인다.
직원에게는 그 메일이 내 메일함(내 메일 연결)에 왔거나 나에게 내린 업무 지시일 때만 보이고, 나머지는
받은 자료함 목록·노트 보기·자료 폴더·첨부 받기/미리보기·검색에서 뺀다. 관리자는 전부 본다.
자료 넣기로 직원이 직접 올린 메일(정리 기록이 없는 것)은 올린 사람이 공유하려고 넣은 것이라 그대로 보인다.
사내 공유 폴더(Samba)는 한 계정을 같이 쓰므로 메일 원문·수신원본을 아예 내보내지 않는다(deploy/share/smb.conf).
"""
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException

from .db import connection

DENY = '관리자 메일함으로 온 메일이라 볼 수 없어요. 내 메일함에도 왔다면 「내 메일 연결」을 해 두세요.'


def hidden_sources(db_path, user, project):
    """이 사람에게 숨길 메일 원문 노트 이름."""
    if not db_path or not project or (user or {}).get('role') == 'admin':
        return set()
    from .mail_triage import _boxes, _mine
    out = set()
    with connection(db_path) as c:
        try:
            rows = c.execute("SELECT * FROM mail_triage WHERE project=? AND COALESCE(source,'')!=''", (project,)).fetchall()
        except sqlite3.OperationalError:   # 메일 정리를 아직 한 번도 안 돌린 DB
            return out
        for r in rows:
            if not _mine(r, user, _boxes(c, r['id'])):
                out.add(r['source'])
    return out


def hidden_files(p, names):
    """숨길 메일의 첨부 파일(프로젝트 폴더 안 상대 경로)."""
    rels = set()
    marker = '/files/' + p.name + '/'
    for n in names:
        got = p.get('sources', n)
        if not got: continue
        for a in got[0].get('attachments') or []:
            m = re.fullmatch(r'\[(.*?)\]\((file://.*?)\)', str(a))
            loc = unquote(m[2]).replace('\\', '/') if m else ''
            if marker in loc:
                rels.add(loc.split(marker, 1)[1])
    return rels


def _rel(rel):
    return str(Path(str(rel or '')).as_posix()).lstrip('./')


def guard(runtime, path, q, user):
    """요청 전: 숨긴 메일 노트·첨부를 직접 열려고 하면 막는다. 돌려주는 값: 결과 걸러내기에 쓸 (숨길 노트, 숨길 첨부) 또는 None.
    api/state 는 프로젝트를 안 주면 첫 프로젝트를 보여 주므로 결과를 받은 뒤(after) 거른다."""
    if (user or {}).get('role') == 'admin' or path not in ('api/note', 'api/folder', 'download', 'file-preview'):
        return None
    name = str(q.get('p') or '')
    names = hidden_sources(getattr(runtime, 'db_path', None), user, name)
    if not names:
        return None
    if path == 'api/note' and q.get('kind') in ('sources', 'auto', None) and str(q.get('name') or '') in names:
        raise HTTPException(403, DENY)
    files = set()
    if path != 'api/note':
        w = runtime.activate()
        with w.LOCK:
            w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
            files = hidden_files(runtime.project(w, name), names)
    if path in ('download', 'file-preview') and _rel(q.get('rel')) in files:
        raise HTTPException(403, DENY)
    return names, files


def after(runtime, path, result, user):
    """api/state 결과의 프로젝트로 숨길 메일을 정한다."""
    if path != 'api/state' or (user or {}).get('role') == 'admin' or not isinstance(result, dict) or not result.get('folder'):
        return None
    names = hidden_sources(getattr(runtime, 'db_path', None), user, result.get('folder'))
    return (names, set()) if names else None


def scrub(path, result, hidden):
    """요청 뒤: 목록에서 숨긴 메일을 뺀다."""
    if not hidden or not isinstance(result, dict):
        return result
    names, files = hidden
    if path == 'api/state':
        if isinstance(result.get('records'), list):
            result['records'] = [r for r in result['records'] if r.get('name') not in names]
        for x in result.get('pending') or []:
            src = [s for s in x.get('sources') or [] if s not in names]
            if len(src) != len(x.get('sources') or []):
                x['sources'] = src
                if not src: x['evidence'] = []   # 근거가 관리자 메일뿐이면 원문 인용도 보여 주지 않는다
        for x in result.get('decisions') or []:
            if x.get('sources'): x['sources'] = [s for s in x['sources'] if s not in names]
    if path == 'api/folder' and files:
        for d in result.get('folders') or []:
            d['files'] = [f for f in d.get('files') or [] if f.get('rel') not in files]
            d['count'] = len(d['files'])
        if isinstance(result.get('other'), list):
            result['other'] = [f for f in result['other'] if f.get('rel') not in files]
        result['total'] = sum(d['count'] for d in result.get('folders') or []) + len(result.get('other') or [])
        result['size'] = sum(f.get('size') or 0 for d in result.get('folders') or [] for f in d['files']) + sum(f.get('size') or 0 for f in result.get('other') or [])
    return result


def search_hidden(db_path, user):
    """검색(Ctrl+K)에서 뺄 (프로젝트, 노트) — 직원이면 모든 프로젝트에 걸쳐."""
    if not db_path or (user or {}).get('role') == 'admin':
        return set()
    from .mail_triage import _boxes, _mine
    out = set()
    with connection(db_path) as c:
        try:
            rows = c.execute("SELECT * FROM mail_triage WHERE COALESCE(source,'')!='' AND COALESCE(project,'')!=''").fetchall()
        except sqlite3.OperationalError:
            return out
        for r in rows:
            if not _mine(r, user, _boxes(c, r['id'])):
                out.add((r['project'], r['source']))
    return out
