// ---- 오른쪽 아래 대화창: 일봄의 모든 기능을 대화로 (server/chat_scope.py가 연결 대화와 같은 도구를 붙인다) ----
// 처음 열면 무엇을 할 수 있는지 예시를 보여 준다. 표·달력이 많아 넓게 보기 단추를 둔다.
// [글, 바로 보내기]: 조회만 하는 예시는 바로 보내고, 기록·파일을 만들거나 바꾸는 예시는 입력칸에만 넣어 내용을 채워 보내게 한다.
const CHAT_EXAMPLES=[
  ['현황·일정',[['이번 주 현황 요약해 줘',1],['이번 달 일정 달력 보여 줘',1],['기한 지난 작업 담당자별로 정리해 줘',1]]],
  ['작업',[['새 작업 등록해 줘: ',0],['완료로 바꿔 줘: 작업 번호 ',0],['진행 메모 남겨 줘: 작업 번호 ',0]]],
  ['자료·검토',[['검토 대기 변경 후보 보여 줘',1],['회의록 넣을게',0],['파일 올릴 링크 줘',1]]],
  ['문서',[['보고서 초안 써 줘',0],['한글 파일로 받게 해 줘: 문서 이름 ',0],['WBS 엑셀 만들어 줘',0],['표준용역 양식 착수계 찾아 줘',1]]],
  ['주간보고',[['이번 주 내 주간보고 초안 써 줘',0],['내 주간보고 지금 상태 보여 줘',1]]],
  ['에이전트',[['내 팀 현황 알려 줘',1],['팀에 맡겨 줘: ',0]]],
];
(()=>{
  const st=document.createElement('style');
  st.textContent=`.cpanel.wide{width:min(980px,calc(100vw - 32px))}
  .chat-ex{display:flex;flex-direction:column;gap:9px;margin-top:6px}.chat-ex .g{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .chat-ex .g b{font-size:11.5px;color:var(--mu);width:62px;flex:none}
  .chat-ex button{border:1px solid var(--ln2);background:#fff;border-radius:14px;padding:3px 10px;font-size:12px;color:#4f4a61;cursor:pointer;text-align:left}
  .chat-ex button:hover{border-color:var(--ac);color:var(--ac)}
  .cpanel .msg.a table{font-size:12.5px}.cpanel .msg.a{overflow-x:auto}`;
  document.head.appendChild(st);
})();
const companyChatHtml=chatHtml;
chatHtml=function(){
  if(CHAT.msgs.length)return companyChatHtml();
  if(!chatReady())return '';   // 준비 전에는 위의 연결 안내만 보인다(예시는 연결 뒤에)
  const who=LEADNAME||'대표 에이전트',home=(CHAT.proj===undefined?chatContext():CHAT.proj)==='';
  return `<div class="chat-empty"><p style="margin:0 0 6px"><b>${esc(who)}</b>에게 말로 시키세요. 일봄 화면에서 하는 일 대부분을 여기서 할 수 있어요.</p>
    <p class="muted" style="margin:0 0 10px;font-size:12.5px">${home?'기록을 바꾸는 일은 바꿀 내용을 먼저 보여 드려요. “실행해”라고 답해야 진행돼요.':'작업 변경은 카드의 <b>실행</b>을, 확정·제출은 “실행해”라고 답해야 진행돼요.'}</p>
    <div class="chat-ex">${CHAT_EXAMPLES.map(([g,xs])=>`<div class="g"><b>${esc(g)}</b>${xs.map(([x,go])=>`<button onclick="chatExample(this)" title="${go?'누르면 바로 물어봐요':'입력칸에 넣어요. 내용을 채워 보내세요'}">${esc(x.trim())}${go?'':' …'}</button>`).join('')}</div>`).join('')}</div></div>`;
};
function chatExample(b){
  const [text,go]=CHAT_EXAMPLES.flatMap(([,xs])=>xs).find(([x])=>b.textContent.startsWith(x.trim()))||[b.textContent,0];
  if(go)return sendChat(text);
  const q=$('#chatQ');if(q){q.value=text.endsWith(' ')?text:text+'\n';q.focus();q.setSelectionRange(q.value.length,q.value.length);}
}
const companyChatPanelTop=chatPanelTop;
chatPanelTop=function(){
  companyChatPanelTop();
  // 대화가 묶인 곳(처음 화면에서 시작하면 모든 프로젝트). 아직 보내기 전이면 지금 화면 기준.
  const proj=CHAT.proj===undefined?chatContext():CHAT.proj;
  const name=proj&&(proj===S?.project?S?.title||proj:proj);
  const p=$('#cpProj');if(p)p.textContent=proj?`「${name}」 기준 · 다른 프로젝트·주간보고도 물어보세요`:'모든 프로젝트와 주간보고를 다뤄요';
  const q=$('#chatQ');if(q&&chatReady())q.placeholder='무엇이든 말하세요. 예: 이번 달 일정 달력 보여 줘  (Enter 보내기 · Shift+Enter 줄바꿈)';
  const head=document.querySelector('#chatPanelBody .cp-head .row');
  if(head&&!head.querySelector('[data-wide]')){
    const b=document.createElement('button');b.className='btn sm';b.dataset.wide='1';
    const panel=$('#chatPanel'),set=()=>{b.textContent=panel.classList.contains('wide')?'좁게':'넓게';b.title=panel.classList.contains('wide')?'대화창을 원래 크기로':'표·달력을 넓게 보기';};
    b.onclick=()=>{panel.classList.toggle('wide');try{localStorage.setItem('gailab-chat-wide',panel.classList.contains('wide')?'1':'');}catch(e){}set();};
    set();head.prepend(b);
  }
};
try{if(localStorage.getItem('gailab-chat-wide'))$('#chatPanel')?.classList.add('wide');}catch(e){}

// ---- 처음 화면은 대화가 중심: 오른쪽 아래 대화창을 처음 화면 맨 위에 붙여 놓는다 ----
// 같은 대화창(같은 대화)을 옮겨 붙이므로 처음 화면에서 시작한 대화를 프로젝트 안의 대화 버튼으로 이어 갈 수 있다.
(()=>{
  const st=document.createElement('style');
  st.textContent=`body:has(#landing.show) #landing .cpanel{display:block;position:static;width:auto;height:auto;box-shadow:none;border-radius:12px;margin:0 0 30px;z-index:auto}
  #landing .cpanel .chat-log{min-height:0;max-height:max(320px,calc(100vh - 330px))}
  #landing .cpanel .cp-head [data-wide],#landing .cpanel .cp-head [aria-label="닫기"]{display:none}
  #landing .cpanel .msg{max-width:860px}
  #landing .lbody .page-head h1{font-size:20px}`;
  document.head.appendChild(st);
})();
function homeDock(){
  const panel=$('#chatPanel'),body=$('#landing .lbody');if(!panel||!body)return;
  if(panel.parentElement!==body){body.prepend(panel);}
  if(!$('#cpProj'))chatPanelRender();else chatPanelTop();
}
function homeUndock(){
  const panel=$('#chatPanel');if(!panel||!panel.closest('#landing'))return;
  $('#chatFab').before(panel);panel.classList.toggle('on',CHATOPEN);chatPanelTop();
}
const companyDrawLanding=drawLanding;
drawLanding=function(){
  const panel=$('#chatPanel'),focused=document.activeElement?.id==='chatQ';
  if(panel?.closest('#landing'))$('#chatFab').before(panel);   // 처음 화면을 다시 그리기 전에 빼 두었다가 다시 붙인다(쓰던 글·대화 유지)
  companyDrawLanding();homeDock();
  if(focused)$('#chatQ')?.focus();
};
// 처음 화면에서 나가면 대화창을 원래 자리(오른쪽 아래)로 돌려 놓는다.
new MutationObserver(()=>{if(!$('#landing').classList.contains('show'))homeUndock();}).observe($('#landing'),{attributes:true,attributeFilter:['class']});
if($('#landing')?.classList.contains('show')&&$('#landing .lbody'))homeDock();
