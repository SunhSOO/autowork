"""일봄 웹 대화창의 첨부: 파일을 그 프로젝트의 01_수신원본에 원본 그대로 저장하고, 저장한 경로를 돌려준다.

대화창은 보낼 메시지에 「[첨부] 프로젝트 「이름」에 올린 파일: 01_수신원본/…」 줄을 붙이고,
대표 에이전트가 그 파일을 읽거나(work_read_file) 양식으로 쓰거나(work_form_outline) 자료로 등록한다(work_record_file).
자료(메일과 기록)로 바로 넣지 않는 것은 양식·참고 파일처럼 기록이 아닌 첨부도 있기 때문이다.
"""
import base64
import binascii
import datetime as dt
import re
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connection
from .security import authenticate

FORMATS = {'.eml', '.txt', '.md', '.csv', '.docx', '.pdf', '.xlsx', '.xls', '.hwp', '.hwpx', '.pptx', '.json', '.png', '.jpg', '.jpeg', '.gif', '.webp'}   # 그림은 회사 AI가 읽는다(work_read_file)
MB = 1024 * 1024
FILE_MAX, TOTAL_MAX, COUNT_MAX = 20 * MB, 40 * MB, 10
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_name(name):
    name = BAD.sub('_', str(name or '').replace('\\', '/').rsplit('/', 1)[-1]).strip().strip('.')
    return name[:120] or '첨부'


def save(runtime, project, files, today=None):
    if not isinstance(files, list) or not 0 < len(files) <= COUNT_MAX: raise HTTPException(422, f'파일은 한 번에 {COUNT_MAX}개까지 올릴 수 있어요.')
    blobs, total = [], 0
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get('data'), str): raise HTTPException(422, '파일 내용을 받지 못했어요.')
        name = safe_name(f.get('name'))
        if Path(name).suffix.lower() not in FORMATS:
            raise HTTPException(422, f'「{name}」은 올릴 수 없는 형식이에요. (가능: 한글·Word·PDF·엑셀·PPT·텍스트·CSV·메일·사진)')
        try: data = base64.b64decode(f['data'], validate=True)
        except (binascii.Error, ValueError): raise HTTPException(422, f'「{name}」 내용을 읽지 못했어요.')
        if len(data) > FILE_MAX: raise HTTPException(413, f'「{name}」이 20MB를 넘어요.')
        total += len(data)
        if total > TOTAL_MAX: raise HTTPException(413, '한 번에 올리는 파일 합계가 40MB를 넘어요. 나눠서 올려 주세요.')
        blobs.append((name, data))
    w = runtime.activate()
    day = (today or dt.date.today()).isoformat()
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        if w.core.vault_readonly(w.CFG): raise HTTPException(400, '지금은 자료를 넣을 수 없어요(조회 전용).')
        p = runtime.project(w, project)
        folder = runtime.file(w, p, '01_수신원본'); folder.mkdir(parents=True, exist_ok=True)
        out = []
        for name, data in blobs:
            stem, ext = Path(name).stem, Path(name).suffix
            target, n = folder / f'{day}_{stem}{ext}', 1
            while target.exists(): target = folder / f'{day}_{stem} ({n}){ext}'; n += 1
            target.write_bytes(data)
            out.append({'name': name, 'file': f'01_수신원본/{target.name}', 'size': len(data)})
        p.log(f"대화창 첨부: {', '.join(x['file'] for x in out)}", dt.date.today())
    return {'project': project, 'files': out}


def mount_attach(app, db_path):
    @app.post('/api/chat-attach')
    async def chat_attach(request: Request):
        body = await request.json()
        import asyncio
        def run():
            with connection(db_path) as c: authenticate(c, request)   # 로그인한 직원만
            return save(app.state.automation, (body or {}).get('project') or '', (body or {}).get('files'))
        return await asyncio.to_thread(run)
