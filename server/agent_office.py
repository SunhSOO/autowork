"""WBS 작업 → GitHub 이슈 (업무자동화 「일정과 업무」의 「이슈로」 단추).

프로젝트에 연결한 저장소에 `[WBS-1.1] 작업명` 이슈를 만들고, 작업 노트의 github(번호·주소)에 남겨 GitHub 후보에 같은 일이 다시 나오지 않게 한다.
PR 설명에 `Closes #번호`를 적으면 병합할 때 이슈가 닫히고 「개발 구조」에서 확인할 수 있다.
이슈를 만들려면 연결 설정 → GitHub 토큰에 이슈 쓰기 권한이 있어야 한다.
"""
import json
import os
import urllib.error
import urllib.request

from fastapi import HTTPException


def github_post(path, data):
    token = os.environ.get('GITHUB_TOKEN') or ''
    if not token: raise HTTPException(400, '연결 설정 → GitHub에 이슈 쓰기 권한이 있는 토큰을 넣어 주세요.')
    req = urllib.request.Request('https://api.github.com' + path, data=json.dumps(data, ensure_ascii=False).encode(), method='POST',
                                 headers={'Accept': 'application/vnd.github+json', 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise HTTPException(400, f'GitHub 인증 실패({e.code}): 토큰에 이 저장소의 이슈 쓰기 권한이 있는지 확인하세요.') from None
        if e.code == 404: raise HTTPException(400, 'GitHub 저장소를 찾을 수 없습니다. 연결 설정의 저장소 이름과 토큰 권한을 확인하세요.') from None
        if e.code == 410: raise HTTPException(400, '이 저장소는 이슈 기능이 꺼져 있습니다. GitHub 저장소 설정에서 Issues를 켜 주세요.') from None
        raise HTTPException(400, f'GitHub 오류 {e.code}') from None
    except urllib.error.URLError as e:
        raise HTTPException(400, f'GitHub에 연결할 수 없습니다: {e.reason}') from None


def issue_body(p, tid, meta, body):
    status = {'todo': '시작 전', 'in_progress': '진행 중', 'done': '완료'}.get(meta.get('status'), meta.get('status') or '')
    period = ' ~ '.join(x for x in [str(meta.get('start') or ''), str(meta.get('due') or '')] if x)
    lines = [f'업무자동화 **{p.name}** 프로젝트의 WBS 작업 `{tid}`에서 보낸 이슈입니다.', '',
             f'- 담당: {meta.get("owner") or "미정"}', f'- 기간: {period or "미정"}', f'- 상태: {status}']
    if meta.get('decision_ref'): lines.append(f'- 근거 결정: {meta["decision_ref"]}')
    history = [l for l in (body or '').splitlines() if l.startswith('- ')][-8:]
    if history: lines += ['', '<details><summary>작업 이력</summary>', '', *history, '', '</details>']
    lines += ['', f'PR 설명에 `Closes #이 이슈 번호`를 적으면 병합할 때 이 이슈가 닫히고, 업무자동화 「개발 구조」에서 확인할 수 있습니다.']
    return '\n'.join(lines)


def send_issue(w, p, tid, by, today, post=github_post):
    """WBS 작업 하나를 GitHub 이슈로 만든다. 이미 이슈·PR이 연결된 작업은 그 주소를 돌려준다."""
    from gailab_automation.domain.vault import link
    repo = w.core.github_repo(w.CFG, p)
    if not repo: raise HTTPException(400, '이 프로젝트에 연결된 GitHub 저장소가 없습니다. 연결 설정 → GitHub에서 저장소를 연결하세요.')
    if not isinstance(tid, str) or tid not in p.tasks(): raise HTTPException(404, '작업을 찾을 수 없습니다.')
    meta, body = p.get('tasks', tid)
    linked = meta.get('github') if isinstance(meta.get('github'), dict) else None
    if linked and linked.get('url'):
        return {'message': f'이미 GitHub에 연결된 작업입니다: {linked["url"]}', 'url': linked['url'], 'number': linked.get('number'), 'existing': True}
    name = str(meta.get('name') or tid)
    issue = post(f'/repos/{repo}/issues', {'title': f'[{tid}] {name}'[:250], 'body': issue_body(p, tid, meta, body)})
    number, url = int(issue['number']), str(issue['html_url'])
    meta['github'], meta['link'] = {'number': number, 'url': url, 'kind': 'issue'}, url
    p.put('tasks', tid, meta, (body or '') + f'- {today} GitHub 이슈 #{number}로 보냄 by {by} ({url})\n')
    p.log(f'{link(tid)} GitHub 이슈 #{number}로 보냄 (by {by})', today)
    return {'message': f'GitHub 이슈 #{number}를 만들었습니다.', 'url': url, 'number': number}
