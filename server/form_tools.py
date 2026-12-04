"""양식에 맞춰 문서 쓰기 도구: 양식(HWPX)을 읽어 구조를 보여 주고(work_form_outline), 쓴 내용을 양식 문단 모양 그대로 넣는다(work_form_write).

양식은 프로젝트 폴더의 파일(자료 넣기·첨부로 올린 것, 이전에 만든 작업본)이나 표준용역체계 양식을 쓴다.
- 문단 복제·들여쓰기 보존: server/form_writer.py
- 짧은 칸 값(이름·날짜·금액 등 「라벨 │ 값」 칸): kordoc fill (원본 서식 보존)
- 결과 검사: kordoc validate (한글이 거부하는 구조를 미리 막는다)
결과는 프로젝트의 02_작업본/<이름>.hwpx 에 저장하고, 같은 이름이 있으면 이전 것은 _이전버전 으로 옮긴다.
"""
import json
import re
import tempfile
from pathlib import Path

from fastapi import HTTPException

from .automation_tools import PROJECT, file_name, tool
from .form_writer import Form, FormError

SOURCE = {
    'file': {'type': 'string', 'description': '프로젝트 폴더 안의 양식 파일 경로(.hwpx). 발주처 양식은 work_list_forms의 client_forms[].file(00_발주처양식/…), '
             '그 밖에는 work_list_documents의 files[].file. 예: 00_발주처양식/착수보고서_양식.hwpx. 첨부·작업본 파일은 사용자가 그 파일을 양식으로 쓰라고 가리켰을 때만 쓴다(다른 계약의 완성본을 바탕으로 덮어쓰지 않는다).'},
    'standard': {'type': 'string', 'description': '표준용역체계 양식 번호. work_list_forms의 code. 예: 02-1(과업지시서), 02-8(용역계약서). '
                 '과업지시서·계약서·착수계·검수조서 같은 회사 문서는 이것으로 빈 표준양식에 쓴다.'},
}
HOW = ('쓰는 법: 1) 바꿀 범위(from~to 문단 번호)마다 lines에 줄을 넣는다. 2) 줄 앞에는 위 목록의 부호만 쓴다(번호 1. 가. ①은 차례대로 바꿔 써도 된다). '
       '단계는 공백이 아니라 부호로 나타낸다 — 줄 앞 공백·들여쓰기는 양식 문단이 정한다. 3) 한 항목은 한 줄로 쓴다. 손으로 줄을 끊지 않는다(내어쓰기가 줄을 맞춘다). '
       '4) 양식에 「(라벨) 내용」·「키워드 : 설명」 모양이 있으면 같은 모양으로 쓰면 라벨·키워드 글자 모양도 따라간다. 5) 표·그림이 든 문단은 범위에 넣지 않는다. '
       '6) 표 칸은 칸마다 따로 범위를 잡는다. 이름·날짜·금액 같은 짧은 칸 값은 fields로 채워도 된다. 7) 작성 안내·예시 문구가 남지 않게 그 문단까지 범위에 넣어 바꾼다.')


def _source(ctx, w, name, a):
    """양식 파일 바이트와 보여 줄 이름."""
    file, standard = (a.get('file') or '').strip(), (a.get('standard') or '').strip()
    if bool(file) == bool(standard):
        raise HTTPException(422, 'file(프로젝트 폴더의 양식)과 standard(표준양식 번호) 중 하나만 지정하세요.')
    if file:
        p = ctx.runtime.project(w, name)
        path = ctx.runtime.file(w, p, file.replace('\\', '/'))
        if not path.is_file():
            raise HTTPException(404, '양식 파일이 없습니다. work_list_documents의 files에서 경로를 확인하세요. 아직 없으면 work_attach_files로 올려 받으세요.')
        label = path.name
    else:
        from .standard_forms import catalog, form_path
        hit = [f for f in catalog()['forms'] if f['code'] == standard or standard in f['title']]
        if len(hit) != 1 or 'hwpx' not in hit[0]['files']:
            raise HTTPException(404, '표준양식을 하나로 찾지 못했습니다. work_list_forms로 code를 확인하세요.' if len(hit) != 1 else '이 표준양식은 한글(hwpx) 파일이 없습니다.')
        path = form_path(hit[0]['files']['hwpx']); label = f"{hit[0]['code']} {hit[0]['title']}"
    if path.suffix.lower() != '.hwpx':
        raise HTTPException(422, '한글 양식은 .hwpx만 쓸 수 있어요. .hwp 양식은 한글에서 「다른 이름으로 저장 → HWPX」로 바꿔 올려 주세요.' if path.suffix.lower() == '.hwp'
                            else '양식은 한글 파일(.hwpx)이어야 해요.')
    return path.read_bytes(), label


def _kordoc(w, *args, timeout=120):
    node = w.kordoc._need(w.CFG['_base'])
    return w.kordoc._run([node, str(w.kordoc.cli_path(w.CFG['_base'])), *args], timeout=timeout)


def _fields(w, path):
    """kordoc fill --dry-run: 「라벨 │ 값」 칸 목록."""
    try:
        r = _kordoc(w, 'fill', str(path), '--dry-run', '--silent')
        return [f['label'] for f in json.loads(r.stdout).get('fields', []) if f.get('label')]
    except Exception:   # 칸 목록은 덤이다 — 못 읽어도 개요는 준다
        return []


@tool('work_form_outline', '양식(한글 hwpx)에 맞춰 문서를 쓰기 전에 양식 구조를 봅니다: 부호(□ ○ - ※ 1. 가. …)별 문단 모양, 문단 번호가 붙은 본문·표 칸, 값을 채울 칸(fields). '
      '사용자가 "이 양식에 맞춰 써 줘"라고 하면 이것부터 부르고, 내용을 정한 뒤 work_form_write로 씁니다. '
      '과업지시서·계약서처럼 회사 문서를 쓰라고 하면 work_list_forms(project 포함)로 찾습니다: 수주 프로젝트에 발주처 양식(client_forms)이 있으면 그 file, 없으면 standard(표준양식 번호).',
      {'project': PROJECT, **SOURCE}, ['project'])
def form_outline(ctx, a):
    name = ctx.project(a)
    def run(w):
        data, label = _source(ctx, w, name, a)
        form = Form(data)
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'form.hwpx'; src.write_bytes(data)
            fields = _fields(w, src)
        return {'project': name, 'form': label, 'paragraphs': len(form.paras), 'tables': len(form.tables),
                'outline': form.outline(), 'fields': fields[:60], 'how_to_write': HOW}
    try:
        return ctx.locked(run)
    except FormError as e:
        raise HTTPException(422, str(e)) from None


@tool('work_form_write', '양식(한글 hwpx)에 내용을 넣어 새 한글 파일을 만듭니다. 줄마다 양식에서 같은 부호를 쓴 문단을 복제해 들여쓰기·내어쓰기·글꼴·크기를 양식 그대로 지킵니다. '
      '먼저 work_form_outline으로 문단 번호와 부호를 확인하세요. 결과는 02_작업본에 저장하고 받기 링크를 돌려줍니다(같은 이름이 있으면 이전 것은 보관).',
      {'project': PROJECT, **SOURCE,
       'name': {'type': 'string', 'minLength': 1, 'maxLength': 80, 'description': '만들 파일 이름(확장자 없이). 예: 소상공인_AI에이전트_사업계획서'},
       'edits': {'type': 'array', 'minItems': 1, 'maxItems': 200, 'description': '바꿀 곳. from~to 문단을 지우고 그 자리에 lines를 양식 모양으로 넣는다. lines가 빈 목록이면 지운다.',
                 'items': {'type': 'object', 'properties': {
                     'from': {'type': 'string', 'description': '시작 문단 번호. 예: p34'},
                     'to': {'type': 'string', 'description': '끝 문단 번호(같은 칸·본문 안). 비우면 from 한 문단'},
                     'lines': {'type': 'array', 'items': {'type': 'string', 'maxLength': 4000}, 'maxItems': 400,
                               'description': '넣을 줄. 줄 앞 부호로 단계를 나타낸다. 예: "○ (사업기간) 2027년 1월 ~ 12월", "- 대상 업종 : 음식점·소매점", "**굵게**"'}},
                     'required': ['from', 'lines'], 'additionalProperties': False}},
       'fields': {'type': 'object', 'additionalProperties': {'type': 'string', 'maxLength': 2000},
                  'description': '「라벨 │ 값」 칸 채우기 (work_form_outline의 fields 라벨 → 값). 예: {"성 명": "홍길동", "사업 기간": "2027.1.1. ~ 2027.12.31."}'}},
      ['project', 'name', 'edits'], write=True)
def form_write(ctx, a):
    name = ctx.project(a)
    stem = file_name(a['name'], '양식문서').removesuffix('.hwpx')
    def run(w):
        if w.core.vault_readonly(w.CFG): raise HTTPException(403, '조회 전용에서는 문서를 만들 수 없습니다.')
        data, label = _source(ctx, w, name, a)
        form = Form(data)
        report = form.write(a['edits'])
        unknown = sorted({s for r in report for s in r.get('unknown_symbols', [])})
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d) / f'{stem}.hwpx'; tmp.write_bytes(form.save())
            filled = []
            if a.get('fields'):
                out = Path(d) / 'filled.hwpx'
                r = _kordoc(w, 'fill', str(tmp), '--json', str(_json(d, a['fields'])), '-o', str(out), '--silent')
                if r.returncode != 0 or not out.exists():
                    raise HTTPException(400, '칸 채우기(kordoc fill)에 실패했습니다: ' + (r.stderr or r.stdout)[-400:])
                out.replace(tmp); filled = list(a['fields'])
            check = _kordoc(w, 'validate', str(tmp), '--json')
            try: verdict = json.loads(check.stdout)
            except ValueError: verdict = {'ok': check.returncode == 0, 'issues': [check.stderr[-300:]]}
            if not verdict.get('ok'):
                raise HTTPException(400, '만든 한글 파일 구조에 문제가 있어 저장하지 않았습니다: ' + json.dumps(verdict.get('issues'), ensure_ascii=False)[:400])
            p = ctx.runtime.project(w, name)
            target = ctx.runtime.file(w, p, f'02_작업본/{stem}.hwpx')
            kept = w.core.save_version(tmp, target)
        left = Form(target.read_bytes()).leftovers()
        lines = sum(r['lines'] for r in report)
        shape = (f'새로 쓴 {lines}줄 모두 양식에서 같은 부호를 쓴 문단의 들여쓰기·내어쓰기·글꼴·글자 크기를 그대로 따랐어요.' if not unknown else
                 f'새로 쓴 {lines}줄 중 양식에 없는 부호({" ".join(unknown)})를 쓴 줄은 부호 없는 문단 모양을 따랐어요. 양식에 있는 부호로 바꿔 다시 쓰면 모양이 맞아요.')
        return {'message': f"'{label}' 양식으로 {stem}.hwpx를 만들었습니다." + (f' 이전 파일 {kept}개는 보관했습니다.' if kept else ''), 'shape_check': shape,
                'download': ctx.download(name, f'02_작업본/{stem}.hwpx'), 'file': f'02_작업본/{stem}.hwpx', 'edits': report,
                **({'filled_fields': filled} if filled else {}),
                **({'unknown_symbols': f"양식에 없는 부호라 글자로 남겼어요: {' '.join(unknown)}"} if unknown else {}),
                **({'leftover_guides': left[:20]} if left else {})}
    try:
        return ctx.locked(run)
    except FormError as e:
        raise HTTPException(422, str(e)) from None


# 대화창은 영상·압축·도면처럼 글로 읽을 수 없는 파일도 3GB까지 보관만 한다(server/big_upload.py).
STORED_ONLY = {'.mp4', '.mov', '.avi', '.mkv', '.wmv', '.webm', '.mp3', '.wav', '.m4a', '.zip', '.7z', '.rar', '.tar', '.gz', '.alz', '.egg',
               '.dwg', '.dxf', '.psd', '.ai', '.iso', '.bin', '.img', '.tif', '.tiff', '.bmp', '.heic', '.raw'}


@tool('work_read_file','프로젝트 폴더의 문서 파일(한글 hwp·hwpx, Word, PDF, 엑셀, md·txt)을 kordoc으로 읽어 글(Markdown)로 돌려줍니다. '
      '그림(png·jpg·gif·webp, 대화창에 붙인 사진·화면 캡처)은 회사 AI가 그림을 보고 글자·표·화면 내용을 글로 적어 돌려줍니다(kind=image). '
      '초안 파일을 양식에 옮겨 쓸 때 내용을 읽는 데 씁니다. 길면 offset으로 이어서 읽습니다.',
      {'project': PROJECT, 'file': {'type': 'string', 'description': 'work_list_documents의 files[].file'},
       'offset': {'type': 'integer', 'minimum': 0, 'description': '이어 읽을 글자 위치 (기본 0)'},
       'question': {'type': 'string', 'maxLength': 500, 'description': '그림일 때: 사용자가 그림에 대해 물은 것(읽을 때 참고)'}}, ['project', 'file'])
def read_file(ctx, a):
    name = ctx.project(a)
    def where(w):
        p = ctx.runtime.project(w, name)
        path = ctx.runtime.file(w, p, a['file'].replace('\\', '/'))
        if not path.is_file(): raise HTTPException(404, '파일이 없습니다. work_list_documents의 files에서 경로를 확인하세요.')
        return path
    path = ctx.locked(where)
    from . import local_ai
    if path.suffix.lower() in local_ai.IMAGE_EXT:   # 그림은 잠금 밖에서 회사 AI가 본다(오래 걸린다)
        try:
            text, model = local_ai.see_image(path, a.get('question') or '')
        except SystemExit as e:
            raise HTTPException(422, f'{e} 사용자에게 그림 속 내용을 글로 알려 달라고 하세요.') from None
        return {'project': name, 'file': a['file'], 'kind': 'image', 'read_by': f'회사 AI({model})', 'text': text[:30000],
                'note': '그림을 직접 본 것이 아니라 회사 AI가 그림을 읽어 적은 글이에요. 답할 때 필요하면 그렇게 밝히세요.'}
    size_mb = path.stat().st_size / 1048576
    if size_mb > 50 or path.suffix.lower() in STORED_ONLY:
        return {'project': name, 'file': a['file'], 'kind': 'stored', 'size_mb': round(size_mb, 1), 'text': '',
                'note': '글로 읽을 수 없는 파일(50MB 넘음, 또는 영상·압축·도면 등)이라 원본만 보관했어요. 사용자에게 그렇게 알리고, 필요한 내용은 말로 알려 달라고 하세요.'}
    text = ctx.locked(lambda w: w.kordoc.file_to_md(w.CFG, path))
    start, size = a.get('offset') or 0, 30000
    part = text[start:start + size]
    return {'project': name, 'file': a['file'], 'chars': len(text), 'offset': start, 'text': part,
            **({'next_offset': start + size} if start + size < len(text) else {})}


def _json(d, fields):
    path = Path(d) / 'fields.json'
    path.write_text(json.dumps({str(k): str(v) for k, v in fields.items()}, ensure_ascii=False), encoding='utf-8')
    return path


@tool('work_client_form_add', '프로젝트 폴더에 있는 파일(대화창에 첨부한 파일 등)을 그 프로젝트의 「발주처 양식」으로 등록합니다(00_발주처양식에 복사). '
      '수주 프로젝트에서 발주처가 준 양식이라고 사용자가 말했을 때 부릅니다. 자료(메일과 기록)로는 읽지 않습니다.',
      {'project': PROJECT, 'file': {'type': 'string', 'description': '프로젝트 폴더 안 경로. 예: 01_수신원본/2026-12-04_착수보고서_양식.hwpx'},
       'name': {'type': 'string', 'maxLength': 120, 'description': '등록할 이름(확장자 포함, 비우면 원래 이름에서 앞의 날짜를 뺀 것)'}},
      ['project', 'file'], write=True)
def client_form_add(ctx, a):
    name = ctx.project(a)
    def run(w):
        if w.core.vault_readonly(w.CFG): raise HTTPException(403, '조회 전용에서는 양식을 등록할 수 없습니다.')
        p = ctx.runtime.project(w, name)
        path = ctx.runtime.file(w, p, a['file'].replace('\\', '/'))
        if not path.is_file(): raise HTTPException(404, '파일이 없습니다. 첨부 줄의 경로를 확인하세요.')
        shown = (a.get('name') or '').strip() or re.sub(r'^\d{4}-\d{2}-\d{2}_', '', path.name)
        if not Path(shown).suffix: shown += path.suffix
        try:
            r = w.core.add_client_form(w.CFG, p, shown, path.read_bytes())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {'message': f"「{r['name']}」을 발주처 양식으로 {'바꿔 ' if r['replaced'] else ''}등록했어요. {r['note']}.", **r,
                'screen': f'[문서 작성](ilbom:docs?p={name})'}
    return ctx.locked(run)
