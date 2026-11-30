// ---- 내 에이전트: 대표 에이전트 하나 + 분야별로 직접 꾸리는 팀 (server/agents.py) ----
// 왼쪽 메뉴 「내 에이전트」 화면. 대표 에이전트는 오른쪽 아래 대화창(질문하기)과 Claude 연결 대화에서 응대하고 팀원에게 일을 나눠 맡긴다.
// 맡긴 일은 내 PC의 연결 프로그램(본인 Claude)이 차례로 처리한다.
let AG=null,AGFILTER='all',AGTIMER=null,LEADNAME='';
async function ag(path,method='GET',body){
  const r=await fetch('/api/agents'+path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
  let j={};try{j=await r.json();}catch(e){}
  if(!r.ok){toast(typeof j.detail==='string'?j.detail:'처리하지 못했어요',true);throw new Error(j.detail);}
  return j;
}
(()=>{
  const wrap=document.createElement('div');wrap.id='agWrap';wrap.hidden=true;wrap.innerHTML='<main id="agMain"></main>';
  document.querySelector('#wkWrap')?.after(wrap);
  const st=document.createElement('style');
  st.textContent=`#agWrap[hidden]{display:none}#agWrap{flex:1}
  .ag-lead{display:flex;gap:16px;align-items:flex-start;border-left:3px solid var(--ac)}
  .ag-av{width:44px;height:44px;border-radius:50%;background:var(--ac-bg);color:var(--ac);display:grid;place-items:center;font-weight:700;font-size:15px;flex:none}
  .ag-av.sm{width:32px;height:32px;font-size:12px}
  .ag-teams{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:12px}
  .ag-team h3{margin:0;font-size:16px}.ag-team .hd{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px}
  .ag-mem{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-top:1px solid var(--ln)}
  .ag-mem .t{flex:1;min-width:0}.ag-mem .t b{font-size:14px}.ag-mem .t div{font-size:12.5px;color:var(--mu);margin-top:2px}
  .ag-sec{display:flex;justify-content:space-between;align-items:center;margin:26px 0 10px;gap:10px;flex-wrap:wrap}.ag-sec h3{margin:0;font-size:16px}
  .ag-tabs{display:inline-flex;border:1px solid var(--ln2);border-radius:6px;overflow:hidden}.ag-tabs button{border:0;background:#fff;padding:5px 12px;font-size:12.5px;cursor:pointer}.ag-tabs button.on{background:var(--ac);color:#fff}
  .ag-st{font-size:11.5px;font-weight:600;border-radius:4px;padding:2px 8px;white-space:nowrap}
  .ag-st.waiting{background:#f0f2f5;color:#5f6773}.ag-st.running{background:var(--ac-bg);color:var(--ac)}.ag-st.done{background:var(--ok-bg);color:var(--ok)}.ag-st.error{background:var(--wa-bg);color:var(--wa)}.ag-st.canceled{background:#f0f2f5;color:#9aa0a8}
  .ag-pc{font-size:12.5px;border-radius:12px;padding:3px 10px;background:#f0f2f5;color:#5f6773}.ag-pc.on{background:var(--ok-bg);color:var(--ok)}
  .ag-ov{position:fixed;inset:0;background:rgba(28,24,40,.35);z-index:80;display:flex;align-items:center;justify-content:center}
  .ag-box{background:#fff;border-radius:10px;width:min(560px,94vw);max-height:88vh;overflow:auto;padding:22px 24px;box-shadow:0 20px 50px rgba(0,0,0,.2)}
  .ag-box h3{margin:0 0 14px;font-size:17px}.ag-box label{display:block;font-size:12.5px;font-weight:600;color:#4b4859;margin:12px 0 5px}
  .ag-box input[type=text],.ag-box textarea,.ag-box select{width:100%;box-sizing:border-box;border:1px solid var(--ln2);border-radius:6px;padding:8px 10px;font:inherit;font-size:13.5px}
  .ag-box textarea{min-height:90px;resize:vertical}.ag-box .ft{display:flex;justify-content:flex-end;gap:8px;margin-top:18px}
  .ag-box .ck{display:flex;gap:8px;align-items:center;font-weight:500}.ag-res{white-space:pre-wrap;line-height:1.7;font-size:13.5px;background:var(--row);border-radius:6px;padding:12px 14px}
  .ag-eng{font-size:11.5px;border-radius:10px;padding:2px 8px;background:#f0f2f5;color:#87909a;white-space:nowrap}.ag-eng.on{background:var(--ok-bg);color:var(--ok)}
  .ag-eng.sel{background:#efecf6;color:var(--ac);font-weight:600}.ag-eng.sel.off{background:#fff4e5;color:#a86b12}
  .ag-empty{padding:26px;text-align:center;color:var(--mu);border:1px dashed var(--ln2);border-radius:8px}`;
  document.head.appendChild(st);
})();
const companyGo=go;
go=function(t,wk){
  const mine=t==='agents';
  $('#agWrap').hidden=!mine;
  if(!mine){clearInterval(AGTIMER);return companyGo(t,wk);}
  $('#landing').classList.remove('show');TAB='agents';
  document.querySelectorAll('#nav button[data-tab]').forEach(b=>b.classList.toggle('on',b.dataset.tab==='agents'));
  $('#main').hidden=true;$('#wkWrap').hidden=true;$('#nav').classList.remove('open');
  setTop();agLoad();clearInterval(AGTIMER);AGTIMER=setInterval(()=>{if(TAB==='agents'&&AG?.tasks?.some(x=>x.status==='waiting'||x.status==='running'))agLoad();},5000);
};
const companySetTop=setTop;
setTop=function(mode){
  const day=$('#today')?.closest('label');if(day)day.style.display=TAB==='agents'?'none':'';
  if(TAB!=='agents')return companySetTop(mode);
  $('#tcrumb').innerHTML='<span>에이전트</span><span>›</span><strong>내 에이전트</strong>';$('#tmode').hidden=true;
};
(()=>{
  const sep=document.querySelector('#nav .nav-sep');if(!sep||document.querySelector('#nav button[data-tab="agents"]'))return;
  const label=document.createElement('div');label.className='nav-lbl nav-sec';label.textContent='🤖 에이전트';
  const b=document.createElement('button');b.dataset.tab='agents';b.title='대표 에이전트와 분야별 팀';
  b.innerHTML='<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="7" width="16" height="12" rx="2"/><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6"/></svg><span class="lb">내 에이전트</span>';
  b.onclick=()=>go('agents');sep.before(label,b);
})();
async function agLoad(){
  try{AG=await ag('');}catch(e){return;}
  LEADNAME=AG.lead.name;agChatTitle();
  if(TAB==='agents')agRender();
}
// 이 PC에서 쓸 수 있는 AI (연결 프로그램이 알려 준 것). 준비 안 된 AI의 일은 그 AI가 준비된 PC가 켜질 때까지 기다린다.
const agEng=k=>(AG?.engines||[]).find(e=>e.key===k)||{key:k,name:k,help:''};
const agReady=k=>!!AG?.pc_engines?.[k];
const agPc=()=>AG?.pc_ready
  ?`<span class="ag-pc on">● 내 PC 연결됨</span> ${(AG.engines||[]).map(e=>`<span class="ag-eng ${agReady(e.key)?'on':''}" title="${esc(agReady(e.key)?'이 PC에서 쓸 수 있어요':'준비 필요: '+e.help)}">${agReady(e.key)?'✔':'✕'} ${esc(e.name)}</span>`).join(' ')}`
  :'<span class="ag-pc" title="통합 연결 프로그램을 실행하면 이 PC에서 처리돼요">○ 내 PC 꺼짐 — 맡긴 일은 PC가 켜지면 처리돼요</span>';
const agBadge=a=>{const k=a.engine||'claude';return `<span class="ag-eng sel ${agReady(k)?'on':'off'}" title="${esc(agReady(k)?'이 PC에서 처리돼요':'이 PC에서 아직 못 써요: '+agEng(k).help)}">${esc(agEng(k).name)}</span>`;};
const agEngineField=v=>({name:'engine',label:'AI',type:'select',value:v||'claude',options:(AG.engines||[]).map(e=>[e.key,e.name+(agReady(e.key)?' — 이 PC에서 사용 가능':' — 준비 필요 ('+e.help+')')])});
function agRender(){
  const L=AG.lead,teams=AG.teams,tk=AG.tasks.filter(x=>AGFILTER==='all'||x.status===AGFILTER);
  const when=s=>{const d=new Date(s*1000);return `${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;};
  const origin={web:'화면',chat:'대화',lead:'대표가 나눔'};
  $('#agMain').innerHTML=`<h2>내 에이전트</h2>
  <p class="sub">대표 에이전트가 대화창에서 응대하고, 분야별 팀원에게 일을 나눠 맡겨요. 맡긴 일은 에이전트마다 고른 AI(Claude·Codex·Gemini)가 내 PC에서 차례로 처리하고 결과를 여기에 남겨요. ${agPc()}</p>
  <div class="card ag-lead"><div class="ag-av">대표</div><div style="flex:1;min-width:0">
    <div class="row" style="justify-content:space-between"><div><b style="font-size:16px">${esc(L.name)}</b> <span class="badge purple">대표 에이전트</span> ${agBadge(L)}</div>
      <div class="row"><button class="btn sm" onclick="agLeadEdit()">이름·지침 고치기</button><button class="btn sm pri" onclick="agTalk()">대화하기</button><button class="btn sm" onclick="agAsk(${L.id})">일 맡기기</button></div></div>
    <div class="muted" style="font-size:13px;margin-top:6px">${L.instructions?esc(L.instructions):'오른쪽 아래 대화창과 Claude 연결 대화에서 응대해요. 여러 단계가 필요한 일은 팀원에게 나눠 맡기고 결과를 모아 알려 줘요.'}</div>
  </div></div>
  <div class="ag-sec"><h3>분야별 팀 <span class="muted" style="font-weight:400;font-size:13px">${teams.length}팀 · 팀원 ${teams.reduce((n,t)=>n+t.agents.length,0)}명</span></h3>
    <div class="row"><select class="sm" id="agPreset"><option value="">예시로 팀 만들기…</option>${AG.presets.map(p=>`<option value="${esc(p.key)}">${esc(p.name)} — ${esc(p.field)} (팀원 ${p.members}명)</option>`).join('')}</select>
    <select class="sm" id="agPresetEngine" title="예시 팀원들이 쓸 AI">${(AG.engines||[]).map(e=>`<option value="${e.key}">${esc(e.name)}${agReady(e.key)?"":" (준비 필요)"}</option>`).join('')}</select><button class="btn sm" onclick="agPresetAdd()">만들기</button><button class="btn sm pri" onclick="agTeamEdit()">+ 새 팀</button></div></div>
  ${teams.length?`<div class="ag-teams">${teams.map(t=>`<div class="card ag-team"><div class="hd"><div><h3>${esc(t.name)}</h3></div><div class="row">${t.field?`<span class="badge purple">${esc(t.field)}</span>`:''}
      <button class="btn sm" onclick="agTeamEdit(${t.id})">고치기</button><button class="btn sm warn" onclick="agTeamDel(${t.id})">팀 지우기</button></div></div>
    ${t.description?`<div class="muted" style="font-size:13px;margin-bottom:6px">${esc(t.description)}</div>`:''}
    ${t.agents.map(a=>`<div class="ag-mem"><div class="ag-av sm">${esc(a.name.slice(0,1))}</div><div class="t"><b>${esc(a.name)}</b> <span class="badge ${a.can_write?'orange':'gray'}">${a.can_write?'기록까지':'읽기만'}</span> ${agBadge(a)}${a.open_tasks?` <span class="ag-st running">맡은 일 ${a.open_tasks}</span>`:''}
      <div>${esc(a.role||'역할 없음')}</div></div><div class="row" style="flex-wrap:nowrap"><button class="btn sm pri" onclick="agAsk(${a.id})">일 맡기기</button><button class="btn sm" onclick="agMemEdit(${t.id},${a.id})">고치기</button><button class="btn sm warn" onclick="agMemDel(${a.id})">빼기</button></div></div>`).join('')||'<div class="muted" style="font-size:13px;padding:8px 0">아직 팀원이 없어요.</div>'}
    <div style="margin-top:8px"><button class="btn sm" onclick="agMemEdit(${t.id})">+ 팀원 추가</button></div></div>`).join('')}</div>`
    :'<div class="ag-empty">아직 팀이 없어요. 위에서 <b>예시로 팀 만들기</b>를 고르거나 <b>+ 새 팀</b>으로 분야별 팀을 꾸려 보세요.</div>'}
  <div class="ag-sec"><h3>맡긴 일</h3><div class="ag-tabs">${[['all','전체'],['waiting','대기'],['running','작업 중'],['done','완료'],['error','실패']].map(([k,v])=>`<button class="${AGFILTER===k?'on':''}" onclick="AGFILTER='${k}';agRender()">${v} ${k==='all'?AG.tasks.length:AG.tasks.filter(x=>x.status===k).length}</button>`).join('')}</div></div>
  ${tk.length?`<div class="card" style="padding:0;overflow:auto"><table><thead><tr><th>번호</th><th>에이전트</th><th>맡긴 일</th><th>프로젝트</th><th>상태</th><th>맡긴 곳</th><th>시각</th><th></th></tr></thead><tbody>
    ${tk.map(x=>`<tr><td>#${x.id}</td><td>${esc(x.agent)}</td><td>${esc(x.title)}</td><td>${esc(x.project||'')}</td><td><span class="ag-st ${x.status}">${esc(x.status_label)}</span></td><td>${origin[x.origin]||''}</td><td>${when(x.updated)}</td>
      <td style="white-space:nowrap">${x.result?`<button class="btn sm" onclick="agResult(${x.id})">결과 보기</button>`:''}${x.status==='waiting'?` <button class="btn sm warn" onclick="agCancel(${x.id})">취소</button>`:''}</td></tr>`).join('')}</tbody></table></div>`
    :'<div class="ag-empty">맡긴 일이 없어요. 팀원 카드의 <b>일 맡기기</b>를 누르거나, 대화창에서 대표에게 “○○팀에 맡겨 줘”라고 말해 보세요.</div>'}`;
}
// 간단한 입력 창
function agForm(title,fields,submit,okText='저장'){
  const ov=document.createElement('div');ov.className='ag-ov';
  ov.innerHTML=`<form class="ag-box"><h3>${esc(title)}</h3>${fields.map(f=>f.type==='check'?`<label class="ck"><input type="checkbox" name="${f.name}" ${f.value?'checked':''}> ${esc(f.label)}</label>${f.help?`<div class="muted" style="font-size:12px">${esc(f.help)}</div>`:''}`
    :f.type==='select'?`<label>${esc(f.label)}</label><select name="${f.name}">${f.options.map(o=>`<option value="${esc(o[0])}" ${o[0]===f.value?'selected':''}>${esc(o[1])}</option>`).join('')}</select>`
    :`<label>${esc(f.label)}</label>${f.type==='area'?`<textarea name="${f.name}" placeholder="${esc(f.ph||'')}" ${f.req?'required':''}>${esc(f.value||'')}</textarea>`:`<input type="text" name="${f.name}" value="${esc(f.value||'')}" placeholder="${esc(f.ph||'')}" ${f.req?'required':''} maxlength="${f.max||80}">`}${f.help?`<div class="muted" style="font-size:12px;margin-top:4px">${esc(f.help)}</div>`:''}`).join('')}
    <div class="ft"><button type="button" class="btn" data-x>취소</button><button class="btn pri">${esc(okText)}</button></div></form>`;
  const close=()=>ov.remove();ov.querySelector('[data-x]').onclick=close;ov.onclick=e=>{if(e.target===ov)close();};
  ov.querySelector('form').onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target),v={};fields.forEach(f=>v[f.name]=f.type==='check'?fd.get(f.name)==='on':(fd.get(f.name)||'').trim());
    const b=e.target.querySelector('.btn.pri');b.disabled=true;try{await submit(v);close();}catch(err){b.disabled=false;}};
  document.body.appendChild(ov);ov.querySelector('input,textarea,select')?.focus();
}
function agLeadEdit(){
  agForm('대표 에이전트',[{name:'name',label:'이름',value:AG.lead.name,req:true,max:30},
    agEngineField(AG.lead.engine),{name:'instructions',label:'대표 지침',type:'area',value:AG.lead.instructions,ph:'예: 답은 세 줄 요약부터. 일정 관련 일은 일정관리팀에 먼저 맡겨.',help:'대화창과 Claude 연결 대화에서 이 지침대로 응대해요. 대화창은 여기서 고른 AI로 답해요 (Claude가 아니면 대화가 이어지지 않고 질문마다 새로 시작해요).'}],
    async v=>{AG=await ag('/lead','PUT',v);LEADNAME=AG.lead.name;agChatTitle();agRender();toast('대표 에이전트를 고쳤어요.');});
}
function agTeamEdit(id){
  const t=AG.teams.find(x=>x.id===id)||{};
  agForm(id?'팀 고치기':'새 팀',[{name:'name',label:'팀 이름',value:t.name,req:true,max:30,ph:'예: 제안서팀'},{name:'field',label:'분야',value:t.field,max:30,ph:'예: 사업 제안·발표 자료'},
    {name:'description',label:'설명',type:'area',value:t.description,ph:'이 팀이 맡는 일'}],
    async v=>{AG=await ag(id?'/teams/'+id:'/teams',id?'PUT':'POST',v);agRender();toast(id?'팀을 고쳤어요.':'팀을 만들었어요. 팀원을 추가해 보세요.');});
}
async function agPresetAdd(){const k=$('#agPreset').value;if(!k)return toast('예시를 먼저 고르세요.',true);AG=await ag('/teams','POST',{preset:k,engine:$('#agPresetEngine')?.value||'claude'});agRender();toast('예시 팀을 만들었어요. 팀원 역할은 마음대로 고치세요.');}
async function agTeamDel(id){const t=AG.teams.find(x=>x.id===id);if(!confirm(`'${t.name}' 팀과 팀원 ${t.agents.length}명을 지울까요? 대기 중인 일은 취소돼요.`))return;AG=await ag('/teams/'+id,'DELETE');agRender();toast('팀을 지웠어요.');}
function agMemEdit(teamId,id){
  const a=id?AG.teams.flatMap(t=>t.agents).find(x=>x.id===id):{can_write:false};
  agForm(id?'팀원 고치기':'팀원 추가',[{name:'name',label:'이름',value:a.name,req:true,max:30,ph:'예: 일정 점검'},{name:'role',label:'역할',value:a.role,max:200,ph:'예: 기한 초과·이번 주 마감 작업을 위험 순으로 정리'},
    {name:'instructions',label:'지침',type:'area',value:a.instructions,ph:'예: 표로 정리하고 근거 노트를 붙여'},
    agEngineField(a.engine),{name:'can_write',label:'기록까지 남길 수 있음 (작업 메모·문서 초안 등록)',type:'check',value:a.can_write,help:'끄면 조회만 해요. 일정 변경·삭제 같은 실행은 어떤 에이전트도 할 수 없어요.'}],
    async v=>{AG=await ag(id?'/members/'+id:'/members',id?'PUT':'POST',id?v:{...v,team_id:teamId});agRender();toast(id?'팀원을 고쳤어요.':'팀원을 추가했어요.');});
}
async function agMemDel(id){const a=AG.teams.flatMap(t=>t.agents).find(x=>x.id===id);if(!confirm(`'${a.name}'을(를) 팀에서 뺄까요? 대기 중인 일은 취소돼요.`))return;AG=await ag('/members/'+id,'DELETE');agRender();toast('팀원을 뺐어요.');}
async function agAsk(id){
  const a=id===AG.lead.id?AG.lead:AG.teams.flatMap(t=>t.agents).find(x=>x.id===id);
  let projects=[];try{projects=(await (await fetch('/automation/api/projects')).json()).projects.map(p=>p.name);}catch(e){}
  if(!projects.length)return toast('먼저 업무자동화 프로젝트를 만드세요.',true);
  const cur=$('#proj')?.value;
  agForm(`${a.name}에게 일 맡기기`,[{name:'project',label:'프로젝트',type:'select',value:projects.includes(cur)?cur:projects[0],options:projects.map(p=>[p,p])},
    {name:'title',label:'제목 (비우면 첫 줄)',max:80,ph:'예: 이번 주 마감 위험 점검'},
    {name:'request',label:'맡길 일',type:'area',req:true,ph:id===AG.lead.id?'대표가 직접 하거나 팀원에게 나눠 맡겨요. 예: 이번 주 보고서 초안을 쓰고 일정 위험도 같이 정리해 줘':'무엇을, 어떤 형식으로, 어떤 기준으로 할지 적어 주세요.'}],
    async v=>{const t=await ag('/tasks','POST',{...v,agent_id:id});await agLoad();toast(`#${t.id} ${t.agent}에게 맡겼어요. ${AG.pc_ready?'곧 처리해요.':'내 PC가 켜지면 처리해요.'}`);},'맡기기');
}
async function agResult(id){const t=await ag('/tasks/'+id);const ov=document.createElement('div');ov.className='ag-ov';
  ov.innerHTML=`<div class="ag-box" style="width:min(760px,94vw)"><h3>#${t.id} ${esc(t.title)}</h3><div class="muted" style="font-size:12.5px;margin-bottom:10px">${esc(t.agent)} · ${esc(t.project||'')} · ${esc(t.status_label)}</div>
  <details style="margin-bottom:10px"><summary class="muted" style="cursor:pointer;font-size:12.5px">맡긴 내용</summary><div class="ag-res" style="margin-top:6px">${esc(t.request)}</div></details>
  <div class="ag-res msg a" style="white-space:normal">${t.result?(typeof chatMd==='function'?chatMd(t.result):esc(t.result)):'(아직 결과가 없어요)'}</div><div class="ft"><button class="btn pri" data-x>닫기</button></div></div>`;
  ov.onclick=e=>{if(e.target===ov||e.target.dataset.x!==undefined)ov.remove();};document.body.appendChild(ov);}
async function agCancel(id){await ag('/tasks/'+id+'/cancel','POST');await agLoad();toast('취소했어요.');}
function agTalk(){if(typeof openChat==='function'){if(!$('#proj').value)return toast('대화할 프로젝트를 먼저 고르세요 (처음 화면).',true);openChat();}}
// 오른쪽 아래 대화창 = 대표 에이전트
function agChatTitle(){
  if(!LEADNAME)return;
  const f=$('#chatFab');if(f){f.title=LEADNAME+'에게 말하기 (대표 에이전트)';f.setAttribute('aria-label',f.title);}
  const h=document.querySelector('#chatPanelBody .cp-head b');if(h&&h.textContent!==LEADNAME)h.textContent=LEADNAME;
}
new MutationObserver(agChatTitle).observe($('#chatPanelBody')||document.body,{childList:true,subtree:true});
agLoad();
