// 에이전트 오피스 앞단: 업무자동화에서만 화면 안에 띄우고, 디자인을 바꾸고, 웹소켓은 그대로 잇는다.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import net from 'node:net';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const free = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });

test('gateway frames only for the automation site, restyles and passes websockets', async () => {
  const officePort = await free(), gatewayPort = await free();
  const seen = [];
  const office = http.createServer((req, res) => {
    seen.push({ url: req.url, host: req.headers.host, xff: req.headers['x-forwarded-for'], enc: req.headers['accept-encoding'] });
    if (req.url === '/') { res.writeHead(200, { 'content-type': 'text/html', 'x-frame-options': 'DENY' }); return res.end('<html><head><title>Agent Office</title></head><body>office</body></html>'); }
    if (req.url === '/a.css') { res.writeHead(200, { 'content-type': 'text/css', 'x-frame-options': 'DENY' }); return res.end(':root{--accent:#ff8a5b;--font:"Nunito", ui-rounded, "SF Pro Rounded", system-ui}.b{border:3px solid var(--ink);box-shadow:0 4px 0 var(--ink)}'); }
    res.writeHead(302, { location: '/login', 'x-frame-options': 'DENY' }); res.end();
  });
  office.on('upgrade', (req, socket) => {
    socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n');
    socket.on('data', d => socket.write(Buffer.concat([Buffer.from('echo:'), d])));
  });
  await new Promise(r => office.listen(officePort, '127.0.0.1', r));
  const gateway = spawn(process.execPath, [path.join(ROOT, 'deploy/agent-office/gateway.mjs')], {
    env: { ...process.env, GAILAB_GATEWAY_PORT: String(gatewayPort), GAILAB_OFFICE_PORT: String(officePort), GAILAB_FRAME_ANCESTORS: 'http://192.168.0.115:18765 bad;value', GAILAB_SIGNIN_URL: 'http://192.168.0.115:18765/api/agent-office/enter' }, stdio: 'pipe' });
  try {
    await new Promise((r, j) => { gateway.stdout.on('data', r); gateway.on('exit', j); });
    const base = `http://127.0.0.1:${gatewayPort}`;
    const page = await fetch(base + '/', { headers: { 'accept-encoding': 'gzip' } });
    assert.equal(page.headers.get('x-frame-options'), null);
    assert.equal(page.headers.get('content-security-policy'), "frame-ancestors 'self' http://192.168.0.115:18765");
    const html = await page.text();
    assert.match(html, /<link rel="stylesheet" href="\/__gailab\/office.css">/);
    assert.match(html, /<title>에이전트 오피스 · 지아이랩<\/title>/);
    const css = await (await fetch(base + '/a.css')).text();
    assert.match(css, /--accent:#57458a/); assert.match(css, /border:1px solid var\(--gl-line\)/); assert.match(css, /box-shadow:var\(--gl-shadow\)/);
    assert.doesNotMatch(css, /Nunito/);
    assert.match(await (await fetch(base + '/__gailab/office.css')).text(), /--accent:#57458a/);
    const moved = await fetch(base + '/login-needed', { redirect: 'manual' });
    assert.equal(moved.status, 302); assert.equal(moved.headers.get('location'), '/login'); assert.equal(moved.headers.get('x-frame-options'), null);
    // 오피스 로그인 화면 대신 업무자동화 자동 로그인으로. 1분 안에 다시 오면(자동 로그인 실패) 오피스 로그인 화면 그대로.
    const login = await fetch(base + '/login', { redirect: 'manual' });
    assert.equal(login.status, 302); assert.equal(login.headers.get('location'), 'http://192.168.0.115:18765/api/agent-office/enter');
    assert.match(login.headers.get('set-cookie'), /gl_tried=1; Max-Age=60/);
    const again = await fetch(base + '/login', { redirect: 'manual', headers: { cookie: 'gl_tried=1' } });
    assert.equal(again.status, 302); assert.equal(again.headers.get('location'), '/login');   // 가짜 오피스의 응답이 그대로 온다
    assert.equal((await fetch(base + '/login?manual=1', { redirect: 'manual' })).headers.get('location'), '/login');
    assert.equal(seen[0].host, `127.0.0.1:${gatewayPort}`);          // Host 그대로 (오피스 쿠키 이름·같은 출처 검사)
    assert.equal(seen[0].enc, undefined); assert.ok(seen[0].xff);
    const echoed = await new Promise((resolve, reject) => {
      const s = net.connect(gatewayPort, '127.0.0.1', () => s.write(`GET /ws HTTP/1.1\r\nHost: 127.0.0.1:${gatewayPort}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n`));
      let buf = ''; s.on('data', d => { buf += d; if (buf.includes('101') && !buf.includes('echo:')) s.write('ping'); if (buf.includes('echo:ping')) { s.destroy(); resolve(buf); } });
      s.on('error', reject); setTimeout(() => reject(new Error('timeout ' + buf)), 3000);
    });
    assert.match(echoed, /101 Switching Protocols[\s\S]*echo:ping/);
  } finally { gateway.kill(); office.close(); }
});
