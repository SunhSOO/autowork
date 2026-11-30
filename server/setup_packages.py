"""Build a private, preconfigured connector in memory for the signed-in user."""
import io
import json
import zipfile
import struct
from urllib.parse import urlsplit
from fastapi import HTTPException

# 지금 배포하는 연결 프로그램 버전. connectors/bridge.mjs·windows/Setup.cs 의 serverInfo 버전과 같아야 한다(시험이 확인한다).
# 연결 프로그램은 요청마다 X-Gailab-Connector 머리글로 자기 버전을 알리고, 이보다 낮거나 알리지 않으면(예전 프로그램) 다시 설치하라고 안내한다.
CONNECTOR_VERSION='2.6.0'


def version_tuple(text):
    try: return tuple(int(x) for x in str(text).split('.'))[:3] if text else ()
    except ValueError: return ()


def connector_outdated(version):
    return version_tuple(version)<version_tuple(CONNECTOR_VERSION)


def windows_installer(root, server_url, username, desktop, code):
    parsed=urlsplit(server_url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(422,'보고 서버 주소 설정을 확인해 주세요.')
    binary=(root/'connectors/windows/GailabSetup.exe').read_bytes()
    payload=json.dumps({'url':server_url.rstrip('/'),'username':username,
        'desktopToken':desktop['token'],'desktopId':desktop['id'],
        'codeToken':code['token'],'codeId':code['id']},ensure_ascii=False).encode('utf-8')
    return binary+payload+struct.pack('<I',len(payload))+b'GAILABSETUP1'

LAUNCHER = '''@echo off
setlocal
chcp 65001 >nul
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js 18 이상을 먼저 설치해 주세요.
  pause
  exit /b 1
)
where claude >nul 2>&1
if errorlevel 1 (
  echo Claude Code가 설치되어 있지 않습니다. 설치 후 다시 실행해 주세요.
  pause
  exit /b 1
)
echo 지아이랩 주간보고가 연결된 Claude Code를 엽니다.
echo Claude에서 본인 계정으로 로그인하고 주간보고 연결 확인을 요청하세요.
call claude --plugin-dir "%~dp0weeknote"
pause
'''


CODEX_LAUNCHER = '''@echo off
setlocal
chcp 65001 >nul
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js 18 이상을 먼저 설치해 주세요.
  pause
  exit /b 1
)
node "%~dp0setup-codex.mjs"
pause
'''


def personal_package(root, kind, server_url, token):
    parsed=urlsplit(server_url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(422,'보고 서버 주소 설정을 확인해 주세요.')
    settings={'WEEKNOTE_URL':server_url.rstrip('/'),'WEEKNOTE_TOKEN':token}
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        if kind=='desktop':
            manifest=json.loads((root/'connectors/manifest.json').read_text(encoding='utf-8'))
            manifest.pop('user_config',None)
            manifest['server']['mcp_config']['env']=settings
            manifest['description']='본인 전용 주간보고·업무자동화 연결입니다. 서버 주소와 연결 키가 설정되어 있습니다. 파일을 다른 사람에게 전달하지 마세요.'
            z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            z.write(root/'connectors/bridge.mjs','bridge.mjs')
        elif kind=='codex':
            z.writestr('weeknote-settings.json',json.dumps({'url':settings['WEEKNOTE_URL'],'token':token},ensure_ascii=False,indent=2))
            z.write(root/'connectors/codex/setup-codex.mjs','setup-codex.mjs')
            z.write(root/'connectors/bridge.mjs','bridge.mjs')
            z.writestr('setup-codex.cmd',CODEX_LAUNCHER.replace('\n','\r\n').encode('utf-8'))
            z.writestr('사용방법.txt',('1. 압축을 모두 풉니다.\n2. setup-codex.cmd를 실행합니다. (macOS·Linux: node setup-codex.mjs)\n'
                '   Codex 설정 파일(사용자 폴더의 .codex/config.toml)에 주간보고·업무자동화 연결이 등록됩니다. 기존 설정은 같은 폴더에 백업합니다.\n'
                '3. 실행 중인 Codex(터미널·VS Code 확장·앱)를 모두 종료하고 다시 엽니다.\n'
                '4. Codex에서 “주간보고 연결을 확인해 줘”라고 요청한 뒤, 웹에서 복사한 Codex 작성 요청문을 붙여넣습니다.\n'
                '   업무자동화는 “업무자동화 프로젝트 현황 알려 줘”, “WBS-2.3 완료로 바꿔 줘”처럼 말로 요청합니다.\n'
                'Node.js 18 이상과 Codex 설치가 필요합니다. 등록 후 이 폴더와 ZIP 파일은 삭제해도 됩니다.\n'
                '이 파일에는 본인 연결 키가 포함되어 있습니다. 공유하거나 Git에 올리지 마세요. 연결 키는 90일 후 만료되며 웹에서 연결 해제할 수 있습니다.\n').encode('utf-8-sig'))
        else:
            for p in (root/'connectors/plugin').rglob('*'):
                if p.is_file() and p.name!='.mcp.json': z.write(p,'weeknote/'+p.relative_to(root/'connectors/plugin').as_posix())
            config={'mcpServers':{'weeknote':{'command':'node','args':['${CLAUDE_PLUGIN_ROOT}/bridge.mjs'],'env':settings}}}
            z.writestr('weeknote/.mcp.json',json.dumps(config,ensure_ascii=False,indent=2))
            z.write(root/'connectors/bridge.mjs','weeknote/bridge.mjs')
            z.writestr('start-claude.cmd',LAUNCHER.replace('\n','\r\n').encode('utf-8'))
            z.writestr('사용방법.txt',('1. 압축을 모두 풉니다.\n2. start-claude.cmd를 실행합니다.\n3. Claude에서 본인 계정으로 로그인하고 “주간보고 연결을 확인해 줘”라고 요청합니다.\n'
                '웹에서 복사한 주간보고 작성 요청문을 이 대화에 붙여넣으세요. 매번 이 실행 파일로 열면 주간보고 플러그인이 함께 실행됩니다.\n'
                '업무자동화는 “업무자동화 프로젝트 현황 알려 줘”, “WBS-2.3 완료로 바꿔 줘”처럼 말로 요청합니다.\n'
                '기존 작업 폴더에서 사용하려면 claude --plugin-dir "압축을 푼 폴더의 weeknote 경로"로 실행하세요.\n'
                'Node.js 18 이상과 Claude Code 설치가 필요합니다.\n'
                '이 파일에는 본인 연결 키가 포함되어 있습니다. 공유하거나 Git에 올리지 마세요. 연결 키는 90일 후 만료되며 웹에서 연결 해제할 수 있습니다.\n').encode('utf-8-sig'))
    return out.getvalue(), 'mcpb' if kind=='desktop' else 'zip'
