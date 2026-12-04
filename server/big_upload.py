"""큰 파일 올리기: 파일 하나를 요청 본문 그대로 받아 디스크에 바로 쓴다(메모리에 올리지 않음). 한 파일 3GB까지.

예전 길(대화창 첨부·자료 넣기)은 base64 를 JSON 에 담아 20MB·100MB에서 막혔다. 이 길은 브라우저가 파일을 그대로 흘려보내고
서버는 1MB씩 받아 프로젝트의 01_수신원본/YYYY-MM-DD_이름 으로 저장한다. 다 받기 전에는 숨은 임시 이름(.올리는중-…)이라
자료 폴더·공유 폴더에 보이지 않고, 끊기거나 3GB를 넘으면 지운다.
"""
import datetime as dt
import uuid
from pathlib import Path

from fastapi import HTTPException, Request

from .chat_attach import safe_name
from .db import connection
from .security import authenticate

GB = 1024 ** 3
MAX = 3 * GB
CHUNK = 1024 * 1024
# 서버에서 실행될 수 있는 파일은 받지 않는다(내려받기도 첨부로만 주지만, 공유 폴더에서 열릴 수 있다).
BLOCKED = {'.exe', '.msi', '.bat', '.cmd', '.com', '.scr', '.ps1', '.vbs', '.js', '.jse', '.wsf', '.hta', '.lnk', '.dll', '.sh'}
MODES = {'chat': '대화창 첨부', 'drop': '자료 넣기(큰 파일)', 'folder': '자료 폴더 올리기'}


def _where(runtime, project):
    """요청 전에 프로젝트·조회 전용을 확인하고 01_수신원본 폴더를 돌려준다."""
    w = runtime.activate()
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        if w.core.vault_readonly(w.CFG): raise HTTPException(400, '지금은 자료를 넣을 수 없어요(조회 전용).')
        p = runtime.project(w, project)
        folder = runtime.file(w, p, '01_수신원본'); folder.mkdir(parents=True, exist_ok=True)
        return w, p, folder


def mount_big_upload(app, db_path):
    @app.post('/api/upload-file')
    async def upload_file(request: Request, project: str, name: str, mode: str = 'chat'):
        import asyncio
        def who():
            with connection(db_path) as c: return authenticate(c, request)
        user = await asyncio.to_thread(who)
        name = safe_name(name)
        if Path(name).suffix.lower() in BLOCKED: raise HTTPException(422, f'「{name}」은 실행 파일이라 올릴 수 없어요.')
        size = request.headers.get('content-length', '')
        if size.isdigit() and int(size) > MAX: raise HTTPException(413, f'「{name}」이 3GB를 넘어요.')
        runtime = app.state.automation
        w, p, folder = await asyncio.to_thread(_where, runtime, project)
        tmp = folder / f'.올리는중-{uuid.uuid4().hex}'
        got = 0
        try:
            with open(tmp, 'wb') as out:
                async for chunk in request.stream():
                    got += len(chunk)
                    if got > MAX: raise HTTPException(413, f'「{name}」이 3GB를 넘어요.')
                    await asyncio.to_thread(out.write, chunk)
            if not got: raise HTTPException(422, f'「{name}」 내용을 받지 못했어요.')
            if size.isdigit() and got != int(size): raise HTTPException(400, f'「{name}」을 다 받지 못했어요. 다시 올려 주세요.')
            day = dt.date.today().isoformat()
            def place():
                stem, ext = Path(name).stem, Path(name).suffix
                with w.LOCK:
                    target, n = folder / f'{day}_{stem}{ext}', 1
                    while target.exists(): target = folder / f'{day}_{stem} ({n}){ext}'; n += 1
                    tmp.replace(target)
                    p.log(f"{MODES.get(mode, '파일 올리기')}: 01_수신원본/{target.name} ({round(got / 1048576, 1)}MB, {user['name']})", dt.date.today())
                return target
            target = await asyncio.to_thread(place)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return {'name': name, 'file': f'01_수신원본/{target.name}', 'size': got, 'project': p.name}
