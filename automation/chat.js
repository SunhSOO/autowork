// ---- 대화창: 왼쪽 대화 목록(세션) + 오른쪽 대화, 입력칸 아래 AI·모델 고르기 ----
// 일봄의 모든 기능을 대화로 쓴다(server/chat_scope.py가 연결 대화와 같은 도구를 붙인다).
// 대화 목록·다시 열기·지우기는 server/chat_sessions.py(/api/chat-sessions). 대화 하나 = CHAT.cid(대화 번호).
// [글, 바로 보내기]: 조회만 하는 예시는 바로 보내고, 기록·파일을 만들거나 바꾸는 예시는 입력칸에만 넣어 내용을 채워 보내게 한다.
const CHAT_EXAMPLES=[
  ['현황·일정',[['이번 주 현황 요약해 줘',1],['이번 달 일정 달력 보여 줘',1],['기한 지난 작업 담당자별로 정리해 줘',1]]],
  ['작업',[['새 작업 등록해 줘: ',0],['완료로 바꿔 줘: 작업 번호 ',0],['진행 메모 남겨 줘: 작업 번호 ',0]]],
  ['자료·검토',[['검토 대기 변경 후보 보여 줘',1],['회의록 넣을게',0],['파일 올릴 링크 줘',1]]],
  ['문서',[['보고서 초안 써 줘',0],['한글 파일로 받게 해 줘: 문서 이름 ',0],['WBS 엑셀 만들어 줘',0],['표준용역 양식 착수계 찾아 줘',1]]],
  ['주간보고',[['이번 주 내 주간보고 초안 써 줘',0],['내 주간보고 지금 상태 보여 줘',1]]],
  ['에이전트',[['내 팀 현황 알려 줘',1],['팀에 맡겨 줘: ',0]]],
];
let CXLIST=[],CXQ='',CXOPT=null,CXSIDE=null;
(()=>{
  const st=document.createElement('style');
  st.textContent=`.cpanel{width:min(900px,calc(100vw - 32px))}.cpanel.wide{width:min(1260px,calc(100vw - 32px))}
  #chatPanelBody{padding:0}
  .cx{display:flex;flex:1;height:100%;min-height:0}
  .cx-side{width:236px;flex:none;border-right:1px solid var(--ln);background:#faf9fc;display:flex;flex-direction:column;min-height:0}
  .cx.noside .cx-side{display:none}
  .cx-side .top{padding:12px 12px 8px;display:flex;flex-direction:column;gap:8px;flex:none}
  .cx-side .top .btn{width:100%;justify-content:center}
  .cx-side input{width:100%;box-sizing:border-box;border:1px solid var(--ln2);border-radius:7px;padding:6px 9px;font:inherit;font-size:12.5px;background:#fff}
  .cx-list{flex:1;overflow:auto;padding:0 8px 10px}
  .cx-grp{font-size:11px;color:var(--mu);font-weight:700;margin:12px 6px 4px;letter-spacing:.4px}.cx-grp:first-child{margin-top:4px}
  .cx-item{position:relative;padding:7px 28px 7px 9px;border-radius:7px;cursor:pointer;margin:1px 0}
  .cx-item:hover{background:#efedf5}.cx-item.on{background:var(--ac-bg)}
  .cx-item .t{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#2b2838}
  .cx-item.on .t{color:var(--ac);font-weight:600}
  .cx-item .s{font-size:11px;color:var(--mu);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px}
  .cx-item .del{position:absolute;right:4px;top:7px;border:0;background:none;color:#a19cae;cursor:pointer;font-size:13px;padding:2px 5px;border-radius:5px;display:none}
  .cx-item:hover .del{display:block}.cx-item .del:hover{background:#e3dfec;color:var(--wa)}
  .cx-item .busy{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ac);margin-right:5px;vertical-align:1px;animation:agp 1s infinite alternate}
  .cx-none{font-size:12.5px;color:var(--mu);padding:14px 8px;line-height:1.6}
  .cx-main{flex:1;min-width:0;display:flex;flex-direction:column;padding:12px 16px 14px;min-height:0}
  .cx-main .cp-head{display:flex;align-items:flex-start;gap:8px;margin-bottom:8px}
  .cx-main .cp-head .who{flex:1;min-width:0}.cx-main .cp-head .who b{font-size:14.5px}
  .cx-tog{border:1px solid var(--ln2);background:#fff;border-radius:7px;width:30px;height:30px;cursor:pointer;color:#5f5a70;flex:none;font-size:15px;line-height:1}
  .cx-tog:hover{border-color:var(--ac);color:var(--ac)}
  .cx-main .chat-log{flex:1;min-height:0;overflow:auto;padding:4px 2px}
  .cx-box{border:1px solid var(--ln2);border-radius:12px;background:#fff;margin-top:10px;padding:8px 10px 8px}
  .cx-box:focus-within{border-color:var(--ac);box-shadow:0 0 0 3px var(--ac-bg)}
  .cx-box textarea{width:100%;box-sizing:border-box;border:0;outline:0;resize:none;font:inherit;font-size:14px;min-height:46px;max-height:180px;padding:4px 2px;background:transparent}
  .cx-bar{display:flex;align-items:center;gap:8px;margin-top:4px}
  .cx-bar select{border:1px solid var(--ln2);border-radius:7px;padding:4px 8px;font:inherit;font-size:12.5px;background:#faf9fc;max-width:240px}
  .cx-bar .hint{font-size:11.5px;color:var(--mu);flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .cx-bar .hint.warn{color:#a86b12}
  .cx-main .msg.a{background:transparent;padding:4px 2px;max-width:100%}
  .cx-main .msg.u{border-radius:14px 14px 4px 14px;max-width:80%}
  .cx-main .msg.a table{font-size:12.5px}.cx-main .msg.a{overflow-x:auto}
  .cx-copy{border:0;background:none;color:var(--mu);font-size:11.5px;cursor:pointer;padding:2px 0;margin-top:4px}.cx-copy:hover{color:var(--ac)}
  .chat-ex{display:flex;flex-direction:column;gap:9px;margin-top:6px}.chat-ex .g{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .chat-ex .g b{font-size:11.5px;color:var(--mu);width:62px;flex:none}
  .chat-ex button{border:1px solid var(--ln2);background:#fff;border-radius:14px;padding:3px 10px;font-size:12px;color:#4f4a61;cursor:pointer;text-align:left}
  .chat-ex button:hover{border-color:var(--ac);color:var(--ac)}
  @keyframes agp{to{opacity:.25}}`;
  document.head.appendChild(st);
})();
// ---- 대화 번호·AI·모델 ----
function cxNewId(){const b=new Uint8Array(16);crypto.getRandomValues(b);return [...b].map(x=>x.toString(16).padStart(2,'0')).join('');}
function cxSel(){
  let v=null;try{v=JSON.parse(localStorage.getItem('gailab-chat-ai')||'null');}catch(e){}
  if(CHAT.ai)v=CHAT.ai;   // 다시 연 대화는 그 대화의 AI·모델로 잇는다(바꾸면 바뀐다)
  return v&&v.engine?v:(CXOPT?.default||{engine:'claude',model:''});
}
function chatExtra(){if(!CHAT.cid)CHAT.cid=cxNewId();const s=cxSel();return {conversation:CHAT.cid,engine:s.engine,model:s.model||''};}
async function cxLoadOptions(){try{const r=await fetch('/api/chat-sessions/options');if(r.ok)CXOPT=await r.json();}catch(e){}cxDrawPicker();}
function cxDrawPicker(){
  const sel=$('#cxModel');if(!sel||!CXOPT)return;const cur=cxSel(),pcOn=CXOPT.engines.some(x=>x.ready);   // PC가 꺼져 있으면 막지 않고 위의 연결 안내만
  sel.innerHTML=CXOPT.engines.map(e=>`<optgroup label="${esc(e.name)}${e.ready||!pcOn?'':' — 이 PC에서 준비 안 됨'}">${e.models.map(m=>{
    const off=(pcOn&&!e.ready)||(m.key&&!CXOPT.model_choice);
    return `<option value="${e.key}|${esc(m.key)}" ${off?'disabled':''} ${cur.engine===e.key&&(cur.model||'')===m.key?'selected':''}>${esc(e.name)} · ${esc(m.name)}${m.key&&!CXOPT.model_choice?' (새 연결 프로그램 필요)':''}</option>`;}).join('')}</optgroup>`).join('');
  const e=CXOPT.engines.find(x=>x.key===cur.engine),h=$('#cxHint');if(!h)return;
  if(!pcOn){h.className='hint';h.textContent='내 PC 연결이 켜지면 답해요';}
  else if(e&&!e.ready){h.className='hint warn';h.textContent=`${e.name}는 이 PC에서 준비가 안 됐어요: ${e.help}`;}
  else if(!CXOPT.model_choice){h.className='hint';h.textContent=`모델 고르기는 연결 프로그램 ${CXOPT.model_connector}부터 돼요 (내 정보에서 다시 받기)`;}
  else{h.className='hint';h.textContent='대화마다 AI·모델을 바꿀 수 있어요';}
}
function cxPick(v){const [engine,model]=v.split('|');const s={engine,model:model||''};CHAT.ai=s;try{localStorage.setItem('gailab-chat-ai',JSON.stringify(s));}catch(e){}cxDrawPicker();}
// ---- 대화 목록 ----
async function cxLoadList(){
  try{const r=await fetch('/api/chat-sessions'+(CXQ?'?q='+encodeURIComponent(CXQ):''));if(r.ok)CXLIST=(await r.json()).sessions;}catch(e){}
  cxDrawList();
}
function cxDrawList(){
  const box=$('#cxList');if(!box)return;
  if(!CXLIST.length){box.innerHTML=`<div class="cx-none">${CXQ?'찾는 대화가 없어요.':'아직 대화가 없어요.<br>오른쪽 아래 칸에 물어보면 여기에 쌓여요.'}</div>`;return;}
  const now=new Date(),day=d=>{const x=new Date(d*1000);return Math.floor((new Date(now.getFullYear(),now.getMonth(),now.getDate())-new Date(x.getFullYear(),x.getMonth(),x.getDate()))/86400000);};
  const grp=s=>{const d=day(s.last);return d<=0?'오늘':d===1?'어제':d<7?'지난 7일':'그 전';};
  const hm=s=>{const x=new Date(s*1000);return day(s)<=0?`${String(x.getHours()).padStart(2,'0')}:${String(x.getMinutes()).padStart(2,'0')}`:`${x.getMonth()+1}-${x.getDate()}`;};
  let last='';box.innerHTML=CXLIST.map(s=>{const g=grp(s),head=g!==last?`<div class="cx-grp">${g}</div>`:'';last=g;
    return `${head}<div class="cx-item ${s.id===CHAT.cid?'on':''}" onclick="cxOpen('${esc(s.id)}')" title="${esc(s.title)}"><div class="t">${s.busy?'<i class="busy"></i>':''}${esc(s.title)}</div>
      <div class="s">${esc(s.project||'모든 프로젝트')} · ${esc(s.ai)} · ${hm(s.last)}</div><button class="del" title="대화 지우기" onclick="event.stopPropagation();cxDelete('${esc(s.id)}')">✕</button></div>`;}).join('');
}
let CXT=null;function cxSearch(v){CXQ=v.trim();clearTimeout(CXT);CXT=setTimeout(cxLoadList,250);}
async function cxOpen(id){
  if(CHAT.busy)return toast('답하는 중에는 다른 대화를 열 수 없어요.',true);
  if(id===CHAT.cid)return;
  let d;try{const r=await fetch('/api/chat-sessions/'+encodeURIComponent(id));if(!r.ok)throw 0;d=await r.json();}catch(e){return toast('대화를 열지 못했어요.',true);}
  const msgs=[];d.turns.forEach(t=>{msgs.push({role:'u',text:t.q});msgs.push({role:'a',text:t.a||'',tools:t.tools||[],err:t.status==='done'?'':(t.err||(t.status==='error'?'답을 받지 못했어요':''))});});
  CHAT={sid:d.session||'',cid:d.id,proj:d.project||'',msgs,busy:false,note:'',ai:{engine:d.engine,model:d.model||''}};
  chatPanelRender();if(window.innerWidth<760)cxSide(false);
}
async function cxDelete(id){
  const s=CXLIST.find(x=>x.id===id);if(!confirm(`'${s?.title||'이 대화'}' 대화를 지울까요? 대화 내용이 목록에서 사라지고 되돌릴 수 없어요. (대화로 바꾼 작업·문서는 그대로 남아요)`))return;
  const r=await fetch('/api/chat-sessions/'+encodeURIComponent(id),{method:'DELETE'});
  if(!r.ok){const j=await r.json().catch(()=>({}));return toast(j.detail||'지우지 못했어요.',true);}
  if(id===CHAT.cid)newChat();toast('대화를 지웠어요.');cxLoadList();
}
function cxSide(show){
  CXSIDE=show===undefined?!(CXSIDE??true):show;try{localStorage.setItem('gailab-chat-side',CXSIDE?'1':'0');}catch(e){}
  $('#chatPanelBody .cx')?.classList.toggle('noside',!CXSIDE);
}
try{const v=localStorage.getItem('gailab-chat-side');CXSIDE=v===null?window.innerWidth>=760:v==='1';}catch(e){CXSIDE=true;}
// ---- 패널 그리기 (원래 패널을 두 칸으로) ----
newChat=function(){if(CHAT.busy)return;CHAT={sid:'',cid:'',msgs:[],busy:false,note:''};chatPanelRender();setTimeout(()=>$('#chatQ')?.focus(),0);};
chatPanelRender=function(){
  const keep=$('#chatQ')?.value||'';
  $('#chatPanelBody').innerHTML=`<div class="cx ${CXSIDE?'':'noside'}">
    <aside class="cx-side"><div class="top"><button class="btn pri sm" onclick="newChat()" ${CHAT.busy?'disabled':''}>+ 새 대화</button>
      <input type="search" placeholder="대화 찾기" value="${esc(CXQ)}" oninput="cxSearch(this.value)"></div><div class="cx-list" id="cxList"></div></aside>
    <section class="cx-main"><div class="cp-head"><button class="cx-tog" onclick="cxSide()" title="대화 목록 보기·숨기기" aria-label="대화 목록">☰</button>
      <div class="who"><b>${esc(LEADNAME||'대표 에이전트')}</b><div class="muted" id="cpProj"></div></div>
      <div class="row" style="gap:6px"><button class="btn sm" onclick="newChat()" ${CHAT.busy?'disabled':''} title="새 대화">새 대화</button><button class="btn sm" onclick="closeChat()" aria-label="닫기">✕</button></div></div>
      <div id="cpSetup"></div><div id="chatLog" class="chat-log">${chatHtml()}</div>
      <div class="cx-box"><textarea id="chatQ" rows="2" onkeydown="chatKey(event)"></textarea>
        <div class="cx-bar"><select id="cxModel" onchange="cxPick(this.value)" title="답할 AI와 모델"></select><span class="hint" id="cxHint"></span>
        <button class="btn pri sm" id="chatSend" onclick="sendChat()">${CHAT.busy?'답하는 중…':'보내기'}</button></div></div></section></div>`;
  $('#chatQ').value=keep;chatPanelTop();cxDrawList();cxDrawPicker();
  const el=$('#chatLog');if(el)el.scrollTop=el.scrollHeight;
  if(!CXOPT)cxLoadOptions();
};
// 대화 목록은 패널을 열 때와 답이 끝날 때 새로 읽는다.
const companyOpenChat=openChat;
openChat=function(){companyOpenChat();cxLoadList();cxLoadOptions();};
const companySendChat=sendChat;
sendChat=async function(text){
  const before=CHAT.msgs.length;const run=companySendChat(text);
  if(CHAT.msgs.length>before)setTimeout(cxLoadList,600);   // 보내자마자 목록에 올린다
  await run;cxLoadList();
};
const companyChatHtml=chatHtml;
chatHtml=function(){
  if(CHAT.msgs.length){
    // 답마다 「복사」 단추를 붙인다.
    const html=companyChatHtml(),box=document.createElement('div');box.innerHTML=html;
    [...box.querySelectorAll('.msg.a')].forEach((el,i)=>{const m=CHAT.msgs.filter(x=>x.role==='a')[i];if(m&&m.text&&!m.busy)el.insertAdjacentHTML('beforeend',`<button class="cx-copy" onclick="cxCopy(${CHAT.msgs.indexOf(m)})">복사</button>`);});
    return box.innerHTML;
  }
  if(!chatReady())return '';   // 준비 전에는 위의 연결 안내만 보인다(예시는 연결 뒤에)
  const who=LEADNAME||'대표 에이전트',home=(CHAT.proj===undefined?chatContext():CHAT.proj)==='';
  return `<div class="chat-empty"><p style="margin:0 0 6px"><b>${esc(who)}</b>에게 말로 시키세요. 일봄 화면에서 하는 일 대부분을 여기서 할 수 있어요.</p>
    <p class="muted" style="margin:0 0 10px;font-size:12.5px">${home?'기록을 바꾸는 일은 바꿀 내용을 먼저 보여 드려요. “실행해”라고 답해야 진행돼요.':'작업 변경은 카드의 <b>실행</b>을, 확정·제출은 “실행해”라고 답해야 진행돼요.'}</p>
    <div class="chat-ex">${CHAT_EXAMPLES.map(([g,xs])=>`<div class="g"><b>${esc(g)}</b>${xs.map(([x,go])=>`<button onclick="chatExample(this)" title="${go?'누르면 바로 물어봐요':'입력칸에 넣어요. 내용을 채워 보내세요'}">${esc(x.trim())}${go?'':' …'}</button>`).join('')}</div>`).join('')}</div></div>`;
};
function cxCopy(i){const m=CHAT.msgs[i];if(m)navigator.clipboard?.writeText(m.text).then(()=>toast('답을 복사했어요.'),()=>toast('복사하지 못했어요.',true));}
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
  st.textContent=`body:has(#landing.show) #landing .cpanel{display:block;position:static;width:auto;height:min(620px,calc(100vh - 150px));box-shadow:none;border-radius:12px;margin:0 0 30px;z-index:auto}
  #landing .cpanel .cp-head [data-wide],#landing .cpanel .cp-head [aria-label="닫기"]{display:none}
  #landing .cpanel .msg.u{max-width:70%}
  #landing .lbody .page-head h1{font-size:20px}`;
  document.head.appendChild(st);
})();
function homeDock(){
  const panel=$('#chatPanel'),body=$('#landing .lbody');if(!panel||!body)return;
  if(panel.parentElement!==body){body.prepend(panel);}
  if(!$('#cpProj'))chatPanelRender();else chatPanelTop();
  cxLoadList();if(!CXOPT)cxLoadOptions();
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
