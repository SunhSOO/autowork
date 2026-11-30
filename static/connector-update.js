// 예전 Claude 연결 프로그램을 쓰는 직원에게 다시 설치하라고 팝업으로 알린다 (업무자동화·주간보고 화면 공통).
// 서버(/api/connector-status)는 연결 프로그램이 요청마다 보내는 버전으로 예전 연결을 찾는다.
// 「나중에」를 누르면 그날은 다시 띄우지 않는다. 다시 설치하면 그 PC의 이전 연결 키는 새 프로그램이 해제한다.
(function(){
'use strict';
if(window.top!==window)return;   // 업무자동화 안에 들어간 주간보고 화면에서는 띄우지 않는다(바깥 화면이 띄운다)
var KEY='gailab-connector-later', shown=false;
function today(){var d=new Date();return d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate()}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function el(html){var d=document.createElement('div');d.innerHTML=html;return d.firstElementChild}
var APP={desktop:'Claude Desktop',code:'Claude Code',codex:'Codex'};
var CSS='position:fixed;inset:0;z-index:2147483000;background:rgba(15,23,42,.45);display:flex;align-items:center;justify-content:center;font-family:"맑은 고딕","Malgun Gothic",system-ui,sans-serif';
function close(box){box.remove();shown=false}
function later(box,latest){try{localStorage.setItem(KEY,latest+'|'+today())}catch(e){}close(box)}
function account(box){
  close(box);
  if(typeof window.go==='function'&&location.pathname.indexOf('/automation')===0){window.go('weekly','nav-account')}
  else location.hash='#/account';
}
async function windowsSetup(box,button){
  button.disabled=true;button.textContent='준비 중…';
  try{
    var res=await fetch('/api/connections/windows',{method:'POST',headers:{'X-Requested-With':'Weeknote'},credentials:'same-origin'});
    if(!res.ok){var err={};try{err=await res.json()}catch(e){}throw Error(err.detail||'연결 프로그램을 준비하지 못했습니다.')}
    var blob=await res.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');
    a.href=url;a.download='Gailab-Claude-Setup.exe';document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url)},60000);
    box.querySelector('[data-body]').innerHTML='<p style="margin:0 0 10px"><b>다운로드 폴더의 Gailab-Claude-Setup.exe를 실행하세요.</b></p>'+
      '<ol style="margin:0;padding-left:20px;line-height:1.8"><li>Claude가 켜져 있으면 작업을 저장하고 「Claude 종료 후 설정」을 누릅니다.</li>'+
      '<li>프로그램이 이전 연결을 새것으로 바꾸고 Claude Desktop을 다시 엽니다.</li><li>「연결 완료」가 나오면 Claude에서 <b>새 대화</b>를 열어 쓰세요.</li></ol>'+
      '<p style="margin:12px 0 0;color:#6b7280;font-size:13px">다른 PC에서도 Claude를 쓰면 그 PC에서도 한 번 받아 실행해 주세요.</p>';
    box.querySelector('[data-foot]').innerHTML='';
    var ok=el('<button style="'+BTN+';background:#2563eb;border-color:#2563eb;color:#fff">확인</button>');ok.onclick=function(){close(box)};
    box.querySelector('[data-foot]').appendChild(ok);
    try{localStorage.setItem(KEY,'installing|'+today())}catch(e){}
  }catch(e){button.disabled=false;button.textContent='새 연결 프로그램 받기';alert(e.message)}
}
var BTN='font:inherit;font-size:14px;padding:8px 16px;border-radius:8px;border:1px solid #d1d5db;background:#fff;color:#1f2937;cursor:pointer';
function show(s){
  if(shown)return; shown=true;
  var windows=s.outdated.some(function(c){return c.windows});
  var rows=s.outdated.map(function(c){return '<li>'+esc(c.label)+' <span style="color:#6b7280">· '+esc(APP[c.app]||c.app)+' · '+(c.client_version?'버전 '+esc(c.client_version):'예전 버전')+(c.last_seen?' · 최근 사용 '+esc(String(c.last_seen).slice(0,10)):'')+'</span></li>'}).join('');
  var box=el('<div role="dialog" aria-modal="true" aria-labelledby="gailab-upd-title" style="'+CSS+'"><div style="background:#fff;color:#1f2937;border-radius:14px;max-width:520px;width:calc(100% - 32px);box-shadow:0 20px 50px rgba(0,0,0,.25);padding:24px 26px">'+
    '<h2 id="gailab-upd-title" style="margin:0 0 6px;font-size:18px">Claude 연결 프로그램을 새로 설치해 주세요</h2>'+
    '<div data-body><p style="margin:0 0 12px;color:#4b5563;line-height:1.6">새 버전 <b>'+esc(s.latest)+'</b>이 나왔습니다. 다시 설치하면 이 PC의 이전 연결이 새것으로 바뀌고, 이전 연결 키는 자동으로 해제됩니다.</p>'+
    '<div style="background:#f3f4f6;border-radius:10px;padding:10px 14px;margin-bottom:12px"><b style="font-size:13px">새로 되는 것</b><ul style="margin:6px 0 0;padding-left:18px;line-height:1.7">'+s.changes.map(function(x){return '<li>'+esc(x)+'</li>'}).join('')+'</ul></div>'+
    '<b style="font-size:13px">다시 설치가 필요한 연결</b><ul style="margin:6px 0 0;padding-left:18px;line-height:1.7;font-size:14px">'+rows+'</ul></div>'+
    '<div data-foot style="display:flex;gap:8px;justify-content:flex-end;margin-top:20px;flex-wrap:wrap"></div></div></div>');
  var foot=box.querySelector('[data-foot]');
  var no=el('<button style="'+BTN+'">나중에</button>');no.onclick=function(){later(box,s.latest)};foot.appendChild(no);
  if(windows||!s.outdated.length){
    var other=el('<button style="'+BTN+'">다른 앱(Codex 등) 연결</button>');other.onclick=function(){account(box)};
    if(s.outdated.some(function(c){return !c.windows}))foot.appendChild(other);
    var get=el('<button style="'+BTN+';background:#2563eb;border-color:#2563eb;color:#fff">새 연결 프로그램 받기</button>');get.onclick=function(){windowsSetup(box,get)};foot.appendChild(get);
  }else{
    var go=el('<button style="'+BTN+';background:#2563eb;border-color:#2563eb;color:#fff">내 정보에서 다시 받기</button>');go.onclick=function(){account(box)};foot.appendChild(go);
  }
  box.addEventListener('keydown',function(e){if(e.key==='Escape')later(box,s.latest)});
  document.body.appendChild(box);foot.lastChild.focus();
}
async function check(){
  if(shown)return;
  try{
    var res=await fetch('/api/connector-status',{credentials:'same-origin'});
    if(!res.ok)return;   // 로그인 전
    var s=await res.json(); if(!s.outdated||!s.outdated.length)return;
    var saved='';try{saved=localStorage.getItem(KEY)||''}catch(e){}
    if(saved===s.latest+'|'+today()||saved==='installing|'+today())return;
    show(s);
  }catch(e){}
}
window.gailabConnectorCheck=check;
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(check,800)});else setTimeout(check,800);
window.addEventListener('hashchange',function(){setTimeout(check,500)});   // 로그인한 뒤 화면이 바뀔 때 다시 확인
})();
