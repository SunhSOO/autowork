// 에이전트 오피스 앞단 (지아이랩 업무자동화 안에 오피스를 띄우기 위한 것).
//
// 오피스(agent-office v0.1.211)는 다른 페이지 안에 뜨지 못하게(X-Frame-Options: DENY) 되어 있고 디자인이 따로 논다.
// 이 앞단은 오피스 바로 앞에서
//   1) 업무자동화 주소(GAILAB_FRAME_ANCESTORS)에서만 오피스를 화면 안에 띄울 수 있게 하고,
//   2) 오피스의 CSS 색·글꼴·굵은 테두리를 업무자동화 디자인으로 바꾸고 디자인 파일(office.css)을 덧붙이며,
//   3) 그 밖의 요청·웹소켓은 그대로 넘긴다 (Host 머리글도 그대로라 오피스 로그인 쿠키·같은 출처 검사가 그대로 동작한다).
// 오피스 코드는 고치지 않는다. 오피스는 --trust-proxy 로 띄워 접속한 사람의 IP(X-Forwarded-For)를 보게 한다.
//
//   GAILAB_GATEWAY_PORT=4600 GAILAB_OFFICE_PORT=4601 GAILAB_FRAME_ANCESTORS="http://192.168.0.115:18765" node gateway.mjs
import http from 'node:http';
import net from 'node:net';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const LISTEN_HOST = process.env.GAILAB_GATEWAY_HOST || '127.0.0.1';
const LISTEN_PORT = Number(process.env.GAILAB_GATEWAY_PORT || 4600);
const OFFICE_HOST = process.env.GAILAB_OFFICE_HOST || '127.0.0.1';
const OFFICE_PORT = Number(process.env.GAILAB_OFFICE_PORT || 4601);
// 오피스를 화면 안에 띄울 수 있는 업무자동화 주소 (공백으로 여러 개). 비우면 아무 곳에서도 띄울 수 없다.
const ANCESTORS = (process.env.GAILAB_FRAME_ANCESTORS || '').split(/\s+/).filter(x => /^https?:\/\/[^\s'";]+$/.test(x));
const DESIGN = fs.readFileSync(path.join(HERE, 'office.css'));
// 오피스 로그인 화면(/login) 대신 업무자동화의 자동 로그인으로 보낼 주소 (예: http://192.168.0.115:18765/api/agent-office/enter).
// 자동 로그인이 실패해 다시 /login 으로 오면(1분 안) 오피스 로그인 화면을 그대로 보여 준다 — 서로 계속 보내는 일이 없게.
const SIGNIN_URL = /^https?:\/\/[^\s'";]+$/.test(process.env.GAILAB_SIGNIN_URL || '') ? process.env.GAILAB_SIGNIN_URL : '';

// 오피스 CSS를 업무자동화 디자인으로: 굵은 검은 테두리 → 얇은 회색, 그림자 → 옅게, 주황·크림색 → 보라·흰색, 둥근 글꼴 → 맑은 고딕.
const CSS_RULES = [
  [/(border(?:-top|-right|-bottom|-left)?):(?:1\.5|2|3|4)px solid var\(--ink\)/g, '$1:1px solid var(--gl-line)'],
  [/box-shadow:0 (?:1|2|3|4|6)px 0 var\(--ink\)/g, 'box-shadow:var(--gl-shadow)'],
  [/#2b2d42/gi, '#292638'], [/#fffaf3/gi, '#ffffff'], [/#fff1de/gi, '#f6f5f9'], [/#ff8a5b/gi, '#57458a'], [/#f1e4d3/gi, '#e6e3ee'],
  [/"Nunito",\s*ui-rounded,\s*"SF Pro Rounded",/g, "'Segoe UI','Malgun Gothic',"],
];
const restyle = text => CSS_RULES.reduce((s, [re, to]) => s.replace(re, to), text);
const DESIGN_LINK = '<link rel="stylesheet" href="/__gailab/office.css"><meta name="theme-color" content="#57458a">';

function frameHeaders(headers) {
  const out = { ...headers };
  delete out['x-frame-options'];
  delete out['content-length'];
  const csp = out['content-security-policy'];
  const ancestors = `frame-ancestors 'self' ${ANCESTORS.join(' ')}`.trim();
  out['content-security-policy'] = csp ? csp.replace(/frame-ancestors[^;]*/i, '').replace(/;\s*$/, '') + '; ' + ancestors : ancestors;
  return out;
}

function forwardHeaders(req) {
  const headers = { ...req.headers };
  delete headers['accept-encoding'];   // 바꿔 써야 하는 HTML·CSS를 압축 없이 받는다
  const ip = req.socket.remoteAddress || '';
  headers['x-forwarded-for'] = headers['x-forwarded-for'] ? headers['x-forwarded-for'] + ', ' + ip : ip;
  return headers;
}

const server = http.createServer((req, res) => {
  if (req.url === '/__gailab/office.css') {
    res.writeHead(200, { 'content-type': 'text/css; charset=utf-8', 'cache-control': 'no-cache', 'x-content-type-options': 'nosniff' });
    return res.end(DESIGN);
  }
  if (SIGNIN_URL && req.method === 'GET' && /^\/login(?:\?|$)/.test(req.url) && !/(?:^|;\s*)gl_tried=1/.test(req.headers.cookie || '') && !/[?&]manual=1/.test(req.url)) {
    res.writeHead(302, { location: SIGNIN_URL, 'set-cookie': 'gl_tried=1; Max-Age=60; Path=/; HttpOnly; SameSite=Lax', 'cache-control': 'no-store' });
    return res.end();
  }
  const up = http.request({ host: OFFICE_HOST, port: OFFICE_PORT, method: req.method, path: req.url, headers: forwardHeaders(req) }, office => {
    const type = String(office.headers['content-type'] || '');
    const rewrite = req.method === 'GET' && office.statusCode === 200 && (type.startsWith('text/html') || type.startsWith('text/css'));
    if (!rewrite) {
      res.writeHead(office.statusCode, frameHeaders(office.headers));
      return office.pipe(res);
    }
    const chunks = [];
    office.on('data', c => chunks.push(c));
    office.on('end', () => {
      let body = Buffer.concat(chunks).toString('utf8');
      body = type.startsWith('text/css') ? restyle(body) : body.replace('</head>', DESIGN_LINK + '</head>').replace('<title>Agent Office</title>', '<title>에이전트 오피스 · 지아이랩</title>');
      const headers = frameHeaders(office.headers);
      if (type.startsWith('text/css')) headers['cache-control'] = 'no-cache';   // 디자인 규칙을 바꾸면 바로 반영되게
      res.writeHead(200, headers);
      res.end(body);
    });
  });
  up.on('error', () => { if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' }); res.end('에이전트 오피스가 응답하지 않습니다.'); });
  req.pipe(up);
});

// 웹소켓(/ws, 서비스 터널)은 요청 그대로 오피스에 이어 준다.
server.on('upgrade', (req, socket, head) => {
  const office = net.connect(OFFICE_PORT, OFFICE_HOST, () => {
    const headers = forwardHeaders(req);
    const lines = [`${req.method} ${req.url} HTTP/1.1`, ...Object.entries(headers).flatMap(([k, v]) => (Array.isArray(v) ? v : [v]).map(x => `${k}: ${x}`))];
    office.write(lines.join('\r\n') + '\r\n\r\n');
    if (head?.length) office.write(head);
    office.pipe(socket); socket.pipe(office);
  });
  const close = () => { socket.destroy(); office.destroy(); };
  office.on('error', close); socket.on('error', close);
});

server.listen(LISTEN_PORT, LISTEN_HOST, () => console.log(`gailab office gateway http://${LISTEN_HOST}:${LISTEN_PORT} → ${OFFICE_HOST}:${OFFICE_PORT} (frame: ${ANCESTORS.join(' ') || '없음'})`));
