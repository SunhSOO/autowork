"""회사 공용 메일함(메일함 0)에서 가져온 메일을 일봄에서 빼는 한 번짜리 운영 스크립트 (3.1.0, 2026-12-15).

왜: 관리자 「연결 설정」의 회사 메일에 개인 메일 주소를 넣어 두어, 그 메일이 프로젝트 기록·결정 후보·알림으로 들어갔다.
연결은 「연결 끊기」(연결 설정)로 끊고, 이미 들어온 것은 이 스크립트로 뺀다.

지우지 않고 옮긴다(되돌릴 수 있게):
- 파일(원문 eml·원문 노트·첨부·근거가 이 메일뿐인 대기 후보) → <data>/removed/<시각>/ 아래 같은 상대 경로로.
  <data>/removed 는 사내 공유(Samba)에 보이지 않는 도커 볼륨 안이다.
- DB 행(mail_triage·mail_copy·mail_person·mail_claim·mail_log·admin_notices) → 같은 폴더의 db.json 에 적고 지운다.
- 직원 메일함에도 같이 온 메일은 직원 쪽 기록을 남긴다(메일함 0 의 사본 줄만 뺀다).
- 확정된 결정·작업·변경 기록(log.md)은 사람이 한 일이라 건드리지 않는다(근거 링크만 끊긴다).

쓰는 법(서버, 컨테이너 안에서 — 먼저 DB 백업):
  docker exec -i <web> python - --dry-run            < scripts/mail_box_remove.py   # 무엇을 뺄지 세기만
  docker exec -i <web> python - --apply              < scripts/mail_box_remove.py
  docker exec -i <web> python - --restore <시각>     < scripts/mail_box_remove.py   # 되돌리기
"""
import datetime as dt
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

import os

DATA = Path(os.environ.get('ILBOM_DATA', '/app/data'))       # 시험은 임시 폴더를 준다
DB = DATA / os.environ.get('ILBOM_DB', 'weeknote.sqlite3')
ROOT = DATA / 'automation'
REMOVED = DATA / 'removed'
sys.path.insert(0, os.environ.get('ILBOM_SOURCE', '/app/automation'))

TABLES = ('mail_triage', 'mail_copy', 'mail_person', 'mail_claim', 'mail_log', 'admin_notices')


def _db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args)]


def _att(files_root, project, a):
    """원문 노트 머리말의 첨부 '[이름](file:///경로)' → 지금 서버의 파일 경로(없으면 None)."""
    m = re.match(r'^\[(.+?)\]\((?:file://)?(.+)\)$', str(a))
    if not m: return None
    for p in (Path(m.group(2)), files_root / project / '01_수신원본' / m.group(1)):
        try:
            if p.is_file() and p.resolve().is_relative_to(files_root.resolve()): return p.resolve()
        except OSError: pass
    return None


def plan():
    from gailab_automation.domain import core
    from gailab_automation.domain.extract import parse_eml
    from gailab_automation.domain.vault import link, read_note, slug
    cfg = core.load_config(ROOT / 'config/config.yaml')
    inbox = Path(cfg['_base']) / (cfg.get('mail') or {}).get('save_dir', 'mail_inbox')
    vault, files_root = Path(cfg['vault_dir']), Path(cfg.get('files_dir') or ROOT / 'files')

    c = _db()
    tids = {r['id'] for r in c.execute('SELECT id FROM mail_triage WHERE box=0')} | {r['triage_id'] for r in c.execute('SELECT triage_id FROM mail_copy WHERE box=0')}
    only, shared = [], []
    for t in sorted(tids):
        others = _rows(c, 'SELECT box,file FROM mail_copy WHERE triage_id=? AND box<>0 ORDER BY created', (t,))
        (shared if others else only).append((t, others))
    tri = {r['id']: r for r in _rows(c, 'SELECT * FROM mail_triage')}
    keep_src = {(tri[t]['project'], tri[t]['source']) for t, _ in shared if tri.get(t) and tri[t]['source']}
    keep_names = {s for _, s in keep_src}

    # 원문 노트: 표에 적힌 것 + 메일함 0 eml 에서 이름을 다시 만들어 찾은 것(표 없이 들어간 예전 메일)
    names = {tri[t]['source'] for t, _ in only if tri.get(t) and tri[t]['source']}
    emls = sorted(inbox.glob('*.eml')) if inbox.is_dir() else []
    for f in emls:
        try:
            it = parse_eml(f)
        except Exception:
            continue
        rec = it.get('received')
        rdate = rec.date() if isinstance(rec, dt.datetime) else None
        if rdate:
            names.add(slug(f"mail-{rdate}-{it.get('subject') or 'note'}"))
    names -= keep_names

    projects = [d for d in vault.iterdir() if d.is_dir() and not d.name.startswith('.')] if vault.is_dir() else []
    notes, atts, cands, cand_fix, decs = [], [], [], [], []
    used_att = set()
    for d in projects:   # 남는 원문 노트가 쓰는 첨부는 옮기지 않는다
        for n in (d / 'sources').glob('*.md'):
            if n.stem in names: continue
            try: meta, _ = read_note(n)
            except Exception: continue
            for a in meta.get('attachments') or []:
                f = _att(files_root, d.name, a)
                if f: used_att.add(f)
    for d in projects:
        for n in list((d / 'sources').glob('*.md')) + list((d / '.옮긴메일').glob('*.md')):
            if n.stem not in names: continue
            notes.append(n)
            try: meta, _ = read_note(n)
            except Exception: meta = {}
            for a in meta.get('attachments') or []:
                f = _att(files_root, d.name, a)
                if f and f not in used_att: atts.append(f)
        gone = {link(x) for x in names}
        for n in (d / 'inbox').glob('*.md'):
            try: meta, _ = read_note(n)
            except Exception: continue
            srcs = [str(s) for s in meta.get('sources') or []]
            hit = [s for s in srcs if s in gone]
            if not hit: continue
            if meta.get('status') != 'pending': continue   # 확정·반려된 후보는 사람이 판단한 기록이라 그대로 둔다
            if len(hit) == len(srcs): cands.append(n)
            else: cand_fix.append((n, hit))
        for n in (d / 'decisions').glob('*.md'):
            try: meta, body = read_note(n)
            except Exception: continue
            if any(link(x) in body or link(x) in json.dumps(meta, ensure_ascii=False, default=str) for x in names): decs.append(n)

    subjects = [tri[t]['subject'] for t, _ in only if tri.get(t) and tri[t]['subject']]
    has_notices = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_notices'").fetchone()
    notices = [r for r in _rows(c, "SELECT * FROM admin_notices WHERE kind='mail_change'") if any(f'「{s}」' in r['title'] for s in subjects)] if has_notices else []
    c.close()
    return {'inbox': inbox, 'emls': emls, 'only': only, 'shared': shared, 'notes': notes, 'atts': sorted(set(atts)), 'cands': cands,
            'cand_fix': cand_fix, 'decs': decs, 'notices': notices, 'projects': sorted({n.parent.parent.name for n in notes})}


def show(p):
    print(f"메일함 0 원문 eml {len(p['emls'])}통")
    print(f"정리 기록: 메일함 0 에만 온 것 {len(p['only'])}건(지움) · 직원 메일함에도 온 것 {len(p['shared'])}건(직원 쪽 남김)")
    print(f"원문 노트 {len(p['notes'])}개 · 첨부 파일 {len(p['atts'])}개 · 근거가 이 메일뿐인 대기 후보 {len(p['cands'])}개")
    print(f"근거 링크만 빠지는 대기 후보 {len(p['cand_fix'])}개 · 근거로 이 메일을 적은 확정 결정 {len(p['decs'])}개(건드리지 않음)")
    print(f"알림 {len(p['notices'])}개 · 프로젝트 {len(p['projects'])}곳: {', '.join(p['projects'])}")


def _move(src, dest_root):
    rel = src.relative_to(DATA)
    dst = dest_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return rel.as_posix()


def apply(p):
    from gailab_automation.domain.vault import link, read_note, write_note
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    dest = REMOVED / f'mail-box0-{stamp}'
    dest.mkdir(parents=True)
    moved = []
    c = _db()
    dump = {t: [] for t in TABLES}
    dump['box_moves'] = []
    with c:
        for t, _ in p['only']:
            for tb, col in (('mail_triage', 'id'), ('mail_copy', 'triage_id'), ('mail_person', 'triage_id'), ('mail_claim', 'triage_id'), ('mail_log', 'triage_id')):
                dump[tb] += _rows(c, f'SELECT * FROM {tb} WHERE {col}=?', (t,))
                c.execute(f'DELETE FROM {tb} WHERE {col}=?', (t,))
        for t, others in p['shared']:
            dump['mail_copy'] += _rows(c, 'SELECT * FROM mail_copy WHERE triage_id=? AND box=0', (t,))
            c.execute('DELETE FROM mail_copy WHERE triage_id=? AND box=0', (t,))
            r = c.execute('SELECT box,file FROM mail_triage WHERE id=?', (t,)).fetchone()
            if r and r['box'] == 0:
                dump['box_moves'].append({'id': t, 'box': 0, 'file': r['file']})
                c.execute('UPDATE mail_triage SET box=?, file=? WHERE id=?', (others[0]['box'], others[0]['file'], t))
        for r in p['notices']:
            dump['admin_notices'].append(r)
            c.execute('DELETE FROM admin_notices WHERE id=?', (r['id'],))
    c.close()
    gone = {link(n.stem) for n in p['notes']}
    fixed = []
    for n, hit in p['cand_fix']:
        meta, body = read_note(n)
        old = list(meta.get('sources') or [])
        meta['sources'] = [s for s in old if s not in gone]
        if meta['sources'] == old: continue
        keep = dest / 'cand_before' / n.relative_to(DATA)
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(n, keep)
        write_note(n, meta, body)
        fixed.append(n.relative_to(DATA).as_posix())
    for f in p['notes'] + p['atts'] + p['cands'] + p['emls']:
        if f.exists(): moved.append(_move(f, dest))
    (dest / 'db.json').write_text(json.dumps(dump, ensure_ascii=False, default=str), encoding='utf-8')
    (dest / 'files.json').write_text(json.dumps({'moved': moved, 'cand_fixed': fixed}, ensure_ascii=False), encoding='utf-8')
    _refresh(p['projects'])
    print(f'옮긴 파일 {len(moved)}개, 근거를 고친 후보 {len(fixed)}개, 지운 DB 행 {sum(len(v) for k, v in dump.items() if k != "box_moves")}개 → {dest}')
    return dest


def _refresh(projects):
    """프로젝트 00_현황 노트를 다시 쓴다(빠진 메일이 「최근 자료」에 남지 않게)."""
    try:
        from gailab_automation.domain import core
        from gailab_automation.features import overview
        cfg = core.load_config(ROOT / 'config/config.yaml')
        for name in projects:
            try: overview.refresh(cfg, name, dt.date.today())
            except Exception as e: print('현황 갱신 실패', name, e)
    except Exception as e:
        print('현황 갱신 건너뜀', e)


def restore(stamp):
    from gailab_automation.domain.vault import read_note  # noqa: F401 — 같은 환경인지 확인
    dest = REMOVED / (stamp if stamp.startswith('mail-box0-') else f'mail-box0-{stamp}')
    files = json.loads((dest / 'files.json').read_text(encoding='utf-8'))
    for rel in files['moved']:
        src, dst = dest / rel, DATA / rel
        if src.exists() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.move(str(src), str(dst))
    for rel in files['cand_fixed']:
        src = dest / 'cand_before' / rel
        if src.exists(): shutil.copy2(src, DATA / rel)
    dump = json.loads((dest / 'db.json').read_text(encoding='utf-8'))
    c = _db()
    with c:
        for tb in TABLES:
            for r in dump.get(tb, []):   # 지운 행만 다시 넣는다(없던 표는 dump 도 비어 있다)
                c.execute(f"INSERT OR IGNORE INTO {tb}({','.join(r)}) VALUES({','.join('?' * len(r))})", tuple(r.values()))
        for m in dump.get('box_moves', []):
            c.execute('UPDATE mail_triage SET box=?, file=? WHERE id=?', (m['box'], m['file'], m['id']))
    c.close()
    _refresh(sorted({Path(r).parts[2] for r in files['moved'] if r.startswith('automation/vault/')}))
    print('되돌렸어요:', dest)


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['--restore'] and len(args) == 2:
        restore(args[1])
    elif args[:1] == ['--apply']:
        p = plan(); show(p); apply(p)
    else:
        show(plan())
