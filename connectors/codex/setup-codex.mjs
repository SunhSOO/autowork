// Register the weekly report and work automation bridge as a Codex MCP server for the current Windows/macOS/Linux user.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const NAME = 'weeknote';

// Drop every [mcp_servers.weeknote] / [mcp_servers.weeknote.*] table and keep the rest verbatim.
export function removeServer(toml, name = NAME) {
  const out = [];
  let skipping = false;
  for (const line of toml.split(/\r?\n/)) {
    const header = line.match(/^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$/);
    if (header) {
      const key = header[1].replace(/\s*\.\s*/g, '.').replace(/"/g, '');
      skipping = key === `mcp_servers.${name}` || key.startsWith(`mcp_servers.${name}.`);
    }
    if (!skipping) out.push(line);
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd();
}

// JSON string escaping is valid TOML basic-string escaping.
const str = value => JSON.stringify(String(value));

export function serverTable({command, bridge, url, token}, name = NAME) {
  return [
    `[mcp_servers.${name}]`,
    `command = ${str(command)}`,
    `args = [${str(bridge)}]`,
    'startup_timeout_sec = 20',
    'tool_timeout_sec = 130',
    '',
    `[mcp_servers.${name}.env]`,
    `WEEKNOTE_URL = ${str(url)}`,
    `WEEKNOTE_TOKEN = ${str(token)}`,
  ].join('\n');
}

export function install({home = process.env.CODEX_HOME || path.join(os.homedir(), '.codex'), source = here, command = process.execPath} = {}) {
  const settings = JSON.parse(fs.readFileSync(path.join(source, 'weeknote-settings.json'), 'utf8'));
  const url = new URL(settings.url);
  if (!['http:', 'https:'].includes(url.protocol) || !settings.token) throw Error('연결 파일이 올바르지 않습니다. 웹에서 Codex 연결 파일을 다시 받아 주세요.');
  // Keep the bridge outside the download folder so deleting the ZIP does not break Codex.
  const target = path.join(home, NAME);
  fs.mkdirSync(target, {recursive: true});
  const bridge = path.join(target, 'bridge.mjs');
  fs.copyFileSync(path.join(source, 'bridge.mjs'), bridge);
  const config = path.join(home, 'config.toml');
  let current = '';
  let backup = null;
  if (fs.existsSync(config)) {
    current = fs.readFileSync(config, 'utf8');
    backup = `${config}.weeknote-backup-${new Date().toISOString().replace(/[:.]/g, '-')}`;
    fs.copyFileSync(config, backup);
  }
  const kept = removeServer(current);
  const table = serverTable({command, bridge, url: settings.url.replace(/\/+$/, ''), token: settings.token});
  fs.writeFileSync(config, (kept ? kept + '\n\n' : '') + table + '\n', 'utf8');
  return {config, bridge, backup};
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const {config, backup} = install();
    console.log('Codex에 지아이랩 주간보고·업무자동화 연결을 등록했습니다.');
    console.log('설정 파일: ' + config);
    if (backup) console.log('기존 설정 백업: ' + backup);
    console.log('실행 중인 Codex(터미널·VS Code 확장·앱)를 모두 종료하고 다시 연 뒤 "주간보고 연결을 확인해 줘" 또는 "업무자동화 프로젝트 현황 알려 줘"라고 요청하세요.');
  } catch (e) {
    console.error('연결 등록에 실패했습니다: ' + e.message);
    process.exitCode = 1;
  }
}
