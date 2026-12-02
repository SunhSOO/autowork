"""표준용역체계 양식 연동: 양식함(86종 내려받기·안내서)과 종합보고 → 「05-1 주간보고」 한글 양식.

양식 파일은 저장소의 `표준용역체계_양식/`(kordoc scripts/표준용역 으로 만든 산출물)을 그대로 쓴다.
05-1 은 같은 생성기(server/standard/hwpx_gen.py 사본)에 내용을 채운 md 를 넣어 만든다.
"""
import io
import os
import re
import zipfile
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent / 'standard'
STAGES = {'00': '사전 검토', '01': '제안·업체 선정', '02': '계약', '03': '착수', '04': '분석·설계', '05': '개발·수행',
          '06': '시험·검수', '07': '완료', '08': '하자·유지보수', '90': '공통 관리', '99': '대장'}
GUIDE_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
             "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def sides(use):
    """양식의 「사용」 칸 → 그 양식을 쓰는 우리 역할. 예: '수주 (발주 시 업체에 요구)' → ['수주', '발주'], '공통' → 둘 다."""
    use = (use or '').strip()
    if use.startswith('수주'): return ['수주'] + (['발주'] if '발주 시' in use else [])
    if use.startswith('발주'): return ['발주'] + (['수주'] if '수주 시' in use else [])
    return ['수주', '발주']   # 공통·내부·적지 않음


def forms_dir():
    return Path(os.environ.get('WEEKNOTE_FORMS_DIR') or ROOT / '표준용역체계_양식')


@lru_cache(maxsize=4)
def _catalog(base):
    base = Path(base)
    out = []
    for md in sorted((base / 'md').glob('*.md'), key=lambda p: [int(x) for x in p.stem.split('_')[0].split('-')]):
        stem = md.stem
        code = stem.split('_')[0]
        text = md.read_text(encoding='utf-8')
        title = next((l[2:].strip() for l in text.splitlines() if l.startswith('# ')), stem)
        meta = next((l for l in text.splitlines() if l.startswith('> ')), '')
        use = re.search(r'사용:\s*([^·]+)', meta)
        files = {}
        for kind, rel in [('hwp', f'한글/{stem}.hwp'), ('hwpx', f'한글/_hwpx/{stem}.hwpx'), ('pdf', f'한글/_pdf/{stem}.pdf'),
                          ('xlsx', f'엑셀/{stem}.xlsx'), ('xlsx', f'엑셀/{stem}_별지.xlsx'), ('md', f'md/{stem}.md')]:
            if (base / rel).is_file() and kind not in files: files[kind] = rel
        out.append({'code': code, 'title': title, 'stage': code.split('-')[0], 'stage_name': STAGES.get(code.split('-')[0], ''),
                    'use': use.group(1).strip() if use else '', 'sides': sides(use.group(1) if use else ''), 'files': files,
                    'extra': '별지' if files.get('xlsx', '').endswith('_별지.xlsx') else ''})
    return out


def catalog():
    base = forms_dir()
    if not (base / 'md').is_dir(): raise HTTPException(404, '표준양식 파일이 서버에 없어요.')
    stat = (base / 'md').stat().st_mtime
    return {'stages': STAGES, 'forms': _catalog(str(base)), 'version': int(stat)}


def form_path(rel):
    """양식 폴더 안의 파일만 돌려준다(상위 경로·숨김 파일 차단)."""
    base = forms_dir().resolve()
    if not rel or '\\' in rel or any(part in ('', '.', '..') or part.startswith('.') for part in rel.split('/')):
        raise HTTPException(404)
    path = (base / rel).resolve()
    if base not in path.parents or not path.is_file() or path.suffix.lower() not in ('.html', '.hwp', '.hwpx', '.pdf', '.xlsx', '.md'):
        raise HTTPException(404)
    return path


# ---------- 종합보고 → 05-1 주간보고 ----------

def _cell(text):
    """md 표 칸: 줄바꿈은 <br>, 칸 구분자와 굵게 표시는 비슷한 글자로 바꾼다."""
    lines = [' '.join(str(x).split()) for x in str(text or '').splitlines()]
    return '<br>'.join(x for x in lines if x).replace('|', '｜').replace('**', '＊＊').replace('`', "'")


def _md_date(day):
    return f'{day.month}. {day.day}.'


def _who(item):
    names = [item.get('author') or '']
    for person in item.get('collaborators') or []:
        if person.get('name') and person['name'] not in names[0]: names.append(person['name'])
    names = [n.strip() for x in names for n in x.split(',') if n.strip()]
    # 좁은 담당 칸에서 이름이 글자 단위로 끊기지 않게 한 줄에 한 명씩 쓴다
    return '<br>'.join(names)


def _last_date(item):
    dates = sorted(item.get('dates') or [])
    return _md_date(date.fromisoformat(dates[-1])) if dates else ''


def _rows(md, heading, rows):
    """`## heading` 아래 첫 표의 빈 입력 줄을 rows 로 바꾼다(없으면 빈 줄 그대로)."""
    if not rows: return md
    start = md.index(heading)
    lines = md[start:].split('\n')
    table = [i for i, l in enumerate(lines) if l.startswith('|')]
    first, sep = table[0], table[1]
    end = sep + 1
    while end < len(lines) and lines[end].startswith('|'): end += 1
    body = ['| ' + ' | '.join(_cell(v) for v in row) + ' |' for row in rows]
    return md[:start] + '\n'.join(lines[:sep + 1] + body + lines[end:])


def weekly_markdown(summary):
    p = summary['project_snapshot']
    week = date.fromisoformat(summary['week'])
    friday = week + timedelta(days=4)
    sections = {s['key']: s['items'] for s in summary['sections']}
    md = (HERE / '05-1_주간보고.md').read_text(encoding='utf-8')
    md = md.split('\n---\n\n## 작성 예시')[0].rstrip() + '\n'
    period = f'{week.year}. {week.month}. {week.day}. ~ {friday.month}. {friday.day}.'
    md = md.replace('| | 20  .  .  . ~   .  . | | |', '| ' + ' | '.join([_cell(p.get('name')), period, _cell(p.get('owner_name')), '']) + ' |', 1)
    details = lambda item: '<br>'.join(_cell(x) for x in item.get('details') or [])
    done = [[item['title'], _who(item), details(item)] for item in sections.get('done', [])]
    done += [[item['title'], _who(item), '진행 중' + ('<br>' + details(item) if item.get('details') else '')] for item in sections.get('progress', [])]
    done += [[item['title'], _who(item), '기타 업무' + ('<br>' + details(item) if item.get('details') else '')] for item in sections.get('other', [])]
    plans = [[item['title'] + ('<br>' + details(item) if item.get('details') else ''), _who(item), _last_date(item)] for item in sections.get('next', [])]
    issues = [[f'I-{n:02d}', item['title'], details(item), _who(item), _last_date(item), ''] for n, item in enumerate(sections.get('issues', []), 1)]
    md = _rows(md, '## 2. 이번 주 완료', done)
    md = _rows(md, '## 3. 다음 주 계획', plans)
    md = _rows(md, '## 4. 이슈·위험', issues)
    return md, friday


def weekly_hwpx(summary):
    from PIL import Image
    from .standard import hwpx_gen
    md, friday = weekly_markdown(summary)
    header = zipfile.ZipFile(HERE / 'template.hwpx').read('Contents/header.xml').decode('utf-8')
    logo = HERE / 'logo.png'
    form = {'code': '05-1', 'stem': '05-1_주간보고', 'md': md}
    sec, hdr, title = hwpx_gen.render_form(form, {'tool': '한글'}, header, Image.open(logo).size)
    out = io.BytesIO()
    hwpx_gen.write_hwpx(out, HERE / 'template.hwpx', sec, hdr, logo, title)
    return out.getvalue(), friday
