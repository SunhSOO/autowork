// ---- 오른쪽 아래 대화창: 일봄의 모든 기능을 대화로 (server/chat_scope.py가 연결 대화와 같은 도구를 붙인다) ----
// 처음 열면 무엇을 할 수 있는지 예시를 보여 주고, 누르면 바로 보낸다. 표·달력이 많아 넓게 보기 단추를 둔다.
const CHAT_EXAMPLES=[
  ['현황·일정',['이번 주 현황 요약해 줘','이번 달 일정 달력 보여 줘','기한 지난 작업 담당자별로 정리해 줘']],
  ['작업',['WBS-2.3 완료로 바꿔 줘','새 작업 등록해 줘: 3.4 통합 시험, 담당 나, 12-20까지','WBS-1.2 진행 메모 남겨 줘: 고객 검토 대기']],
  ['자료·검토',['검토 대기 변경 후보 보여 줘','회의록 넣을게 (붙여 넣기)','파일 올릴 링크 줘']],
  ['문서',['보고서 초안 써 줘','최종보고서 한글 파일로 받게 해 줘','WBS 엑셀 만들어 줘','표준용역 양식 착수계 찾아 줘']],
  ['주간보고',['이번 주 내 주간보고 초안 써 줘','내 주간보고 지금 상태 보여 줘']],
  ['에이전트',['내 팀 현황 알려 줘','일정관리팀에 이번 주 마감 위험 점검 맡겨 줘']],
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
  const who=LEADNAME||'대표 에이전트';
  return `<div class="chat-empty"><p style="margin:0 0 6px"><b>${esc(who)}</b>에게 말로 시키세요. 일봄 화면에서 하는 일 대부분을 여기서 할 수 있어요.</p>
    <p class="muted" style="margin:0 0 10px;font-size:12.5px">조회·달력·문서 만들기·파일 받기·주간보고·팀에 맡기기까지. 작업 변경은 카드의 <b>실행</b>을, 확정·제출은 “실행해”라고 답해야 진행돼요.</p>
    <div class="chat-ex">${CHAT_EXAMPLES.map(([g,xs])=>`<div class="g"><b>${esc(g)}</b>${xs.map(x=>`<button onclick="chatExample(this)">${esc(x)}</button>`).join('')}</div>`).join('')}</div></div>`;
};
// 예시: 바로 보내되, 내용을 이어 적어야 하는 것(“…할게”, “:”로 끝나는 것)은 입력칸에만 넣는다.
function chatExample(b){
  const text=b.textContent,q=$('#chatQ');
  if(/(붙여 넣기\)|넣을게)/.test(text)||text.endsWith(':')){if(q){q.value=text.replace(' (붙여 넣기)','')+'\n';q.focus();}return;}
  sendChat(text);
}
const companyChatPanelTop=chatPanelTop;
chatPanelTop=function(){
  companyChatPanelTop();
  const p=$('#cpProj');if(p)p.textContent=`${S?.title||S?.project||''} 기준 · 다른 프로젝트·주간보고도 물어보세요`;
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
