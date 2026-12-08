"""큰 파일 올리기: 파일 하나를 요청 본문 그대로 받아 디스크에 바로 쓴다(메모리에 올리지 않음). 한 파일 3GB까지.

예전 길(대화창 첨부·자료 넣기)은 base64 를 JSON 에 담아 20MB·100MB에서 막혔다. 이 길은 브라우저가 파일을 그대로 흘려보내고
서버는 1MB씩 받아 프로젝트의 01_수신원본/YYYY-MM-DD_이름 으로 저장한다. 다 받기 전에는 숨은 임시 이름(.올리는중-…)이라
자료 폴더·공유 폴더에 보이지 않고, 끊기거나 3GB를 넘으면 지운다.

나눠 올리기: Cloudflare(https://ilbomi.com 앞단)는 요청 하나를 100MB까지만 넘긴다. 그래서 화면(chat.js cxUpload)은 큰 파일을
48MB씩 같은 upload 번호·offset·total 로 여러 번 보내고, 서버는 같은 임시 파일에 이어 붙이다 total 에 닿으면 저장한다.
한 조각이 끊기면 그 조각만 되돌리고(앞 조각은 남김) 화면이 같은 offset 으로 다시 보낸다. 하루 넘게 멈춘 조각 파일은 지운다.
"""
import datetime as dt
import re
import time
import uuid
from pathlib import Path

from fastapi import HTTPException, Request

from .chat_attach import safe_name
from .db import connection
from .security import authenticate

GB = 1024 ** 3
MAX = 3 * GB
CHUNK = 1024 * 1024
PIECE_MAX = 96 * 1024 * 1024   # 나눠 올릴 때 한 조각의 최대(Cloudflare 100MB 밑)
UPLOAD_ID = re.compile(r'[0-9a-f]{32}')
STALE = 86400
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


def _sweep(folder):
    """하루 넘게 이어지지 않은 나눠 올리기 조각 파일을 지운다."""
    for old in folder.glob('.올리는중-*'):
        try:
            if old.stat().st_mtime < time.time() - STALE: old.unlink()
        except OSError:
            pass


def mount_big_upload(app, db_path):
    @app.post('/api/upload-file')
    async def upload_file(request: Request, project: str, name: str, mode: str = 'chat', upload: str = '', offset: int = 0, total: int = 0):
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
        if upload:
            return await _piece(request, w, p, folder, user, name, mode, upload, offset, total, size)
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
            target = await asyncio.to_thread(_place, w, p, folder, tmp, name, mode, got, user)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return {'name': name, 'file': f'01_수신원본/{target.name}', 'size': got, 'project': p.name}


def _place(w, p, folder, tmp, name, mode, got, user):
    """다 받은 임시 파일을 01_수신원본/YYYY-MM-DD_이름 으로 옮기고 프로젝트 기록에 남긴다."""
    day = dt.date.today().isoformat()
    stem, ext = Path(name).stem, Path(name).suffix
    with w.LOCK:
        target, n = folder / f'{day}_{stem}{ext}', 1
        while target.exists(): target = folder / f'{day}_{stem} ({n}){ext}'; n += 1
        tmp.replace(target)
        p.log(f"{MODES.get(mode, '파일 올리기')}: 01_수신원본/{target.name} ({round(got / 1048576, 1)}MB, {user['name']})", dt.date.today())
    return target


async def _piece(request, w, p, folder, user, name, mode, upload, offset, total, size):
    """나눠 올리기 한 조각: offset 자리부터 이어 붙이고, total 에 닿으면 저장한다."""
    import asyncio
    if not UPLOAD_ID.fullmatch(upload): raise HTTPException(422, '올리기 번호가 올바르지 않아요.')
    if not 0 < total <= MAX: raise HTTPException(413 if total > MAX else 422, f'「{name}」이 3GB를 넘어요.' if total > MAX else '파일 크기를 알려 주세요.')
    if size.isdigit() and int(size) > PIECE_MAX: raise HTTPException(413, '한 번에 보내는 조각이 너무 커요.')
    tmp = folder / f'.올리는중-{upload}'
    if offset == 0 and not tmp.exists(): await asyncio.to_thread(_sweep, folder)
    have = tmp.stat().st_size if tmp.exists() else 0
    if offset != have:
        raise HTTPException(409, {'message': f'「{name}」 이어 올리기 위치가 맞지 않아요.', 'have': have})
    got = 0
    out = open(tmp, 'ab')
    try:
        async for chunk in request.stream():
            got += len(chunk)
            if got > PIECE_MAX or offset + got > total: raise HTTPException(413, f'「{name}」 조각이 알린 크기보다 커요.')
            await asyncio.to_thread(out.write, chunk)
        if size.isdigit() and got != int(size): raise HTTPException(400, f'「{name}」 조각을 다 받지 못했어요.')
    except BaseException:
        out.close()
        with open(tmp, 'r+b') as back: back.truncate(offset)   # 이 조각만 되돌린다. 앞 조각은 남아 같은 offset 으로 다시 받는다
        raise
    out.close()
    done = offset + got
    if done < total:
        return {'next': done, 'total': total}
    target = await asyncio.to_thread(_place, w, p, folder, tmp, name, mode, done, user)
    return {'name': name, 'file': f'01_수신원본/{target.name}', 'size': done, 'project': p.name}
