// ---- 에이전트 오피스: 대표 에이전트 하나 + 분야별로 직접 꾸리는 팀 (server/agents.py) ----
// 왼쪽 메뉴 「에이전트 오피스」: 팀 구성과 맡긴 일 현황판. 일은 대화로 시킨다 — 대표 에이전트가 팀원에게 넘기고(team_delegate) 끝나면 대화로 보고한다.
// 대표 에이전트는 오른쪽 아래 대화창과 Claude 연결 대화에서도 응대하고 팀원에게 일을 나눠 맡긴다. 맡긴 일은 내 PC의 연결 프로그램이 차례로 처리한다.
let AG=null,AGFILTER='all',AGTIMER=null,AGTICK=0,LEADNAME='',AGPROJ=[];
// quiet: 주기 확인처럼 사용자가 누르지 않은 요청은 실패해도 알림을 띄우지 않는다.
async function ag(path,method='GET',body,quiet){
  let r;
  try{r=await fetch('/api/agents'+path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});}
  catch(e){if(!quiet)toast('서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.',true);throw e;}
  let j={};try{j=await r.json();}catch(e){}
  if(!r.ok){if(!quiet)toast(typeof j.detail==='string'?j.detail:'처리하지 못했어요',true);throw new Error(j.detail);}
  return j;
}
(()=>{
  const wrap=document.createElement('div');wrap.id='agWrap';wrap.hidden=true;wrap.innerHTML='<main id="agMain"></main>';
  document.querySelector('#wkWrap')?.after(wrap);
  const st=document.createElement('style');
  st.textContent=`#agWrap[hidden]{display:none}#agWrap{flex:1}
  .ag-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:14px}.ag-head h2{margin:0}.ag-head .sub{margin:6px 0 0}
  .ag-pcline{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12.5px}
  .ag-av{width:40px;height:40px;border-radius:50%;background:var(--ac-bg);color:var(--ac);display:grid;place-items:center;font-weight:700;font-size:14px;flex:none}
  .ag-av.sm{width:30px;height:30px;font-size:12px}
  .ag-quick{border-top:3px solid var(--ac)}.ag-quick .top{display:flex;gap:12px;align-items:center;margin-bottom:10px}.ag-quick .top .who{flex:1;min-width:0}
  .ag-quick textarea{width:100%;box-sizing:border-box;min-height:74px;border:1px solid var(--ln2);border-radius:8px;padding:10px 12px;font:inherit;font-size:14px;resize:vertical}
  .ag-quick textarea:focus{outline:2px solid var(--ac-bg);border-color:var(--ac)}.ag-tochat p{margin:0;font-size:13.5px;line-height:1.6;background:var(--row);border-radius:8px;padding:10px 12px}
  .ag-quick .ft{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:10px}.ag-quick .ft label{font-size:12.5px;color:var(--mu);display:flex;gap:6px;align-items:center}
  .ag-quick .ft select{max-width:260px}.ag-quick .ft .sp{flex:1}
  .ag-chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}.ag-chips button{border:1px solid var(--ln2);background:#fff;border-radius:14px;padding:3px 11px;font-size:12px;color:#5f5a70;cursor:pointer}
  .ag-chips button:hover{border-color:var(--ac);color:var(--ac)}
  .ag-teams{display:grid;grid-template-columns:repeat(auto-fill,minmax(400px,1fr));gap:12px}
  .ag-team h3{margin:0;font-size:15.5px}.ag-team .hd{display:flex;justify-content:space-between;align-items:center;gap:8px}
  .ag-team .desc{font-size:12.5px;color:var(--mu);margin:4px 0 6px}
  .ag-mem{display:flex;gap:10px;align-items:center;padding:9px 6px;border-top:1px solid var(--ln);border-radius:6px}.ag-mem:hover{background:var(--row)}
  .ag-mem .t{flex:1;min-width:0}.ag-mem .t b{font-size:13.5px}.ag-mem .t div{font-size:12px;color:var(--mu);margin-top:1px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .ag-mem .acts{display:flex;gap:6px;flex:none}
  .ag-sec{display:flex;justify-content:space-between;align-items:center;margin:26px 0 10px;gap:10px;flex-wrap:wrap}.ag-sec h3{margin:0;font-size:16px}
  .ag-tabs{display:inline-flex;border:1px solid var(--ln2);border-radius:6px;overflow:hidden}.ag-tabs button{border:0;background:#fff;padding:5px 12px;font-size:12.5px;cursor:pointer}.ag-tabs button.on{background:var(--ac);color:#fff}
  .ag-st{font-size:11.5px;font-weight:600;border-radius:4px;padding:2px 8px;white-space:nowrap}
  .ag-st.waiting{background:#f0f2f5;color:#5f6773}.ag-st.running{background:var(--ac-bg);color:var(--ac)}.ag-st.done{background:var(--ok-bg);color:var(--ok)}.ag-st.error{background:var(--wa-bg);color:var(--wa)}.ag-st.canceled{background:#f0f2f5;color:#9aa0a8}
  .ag-st.running::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--ac);margin-right:5px;animation:agp 1s infinite alternate}@keyframes agp{to{opacity:.25}}
  .ag-pc{font-size:12.5px;border-radius:12px;padding:3px 10px;background:#f0f2f5;color:#5f6773}.ag-pc.on{background:var(--ok-bg);color:var(--ok)}
  .ag-ov{position:fixed;inset:0;background:rgba(28,24,40,.35);z-index:80;display:flex;align-items:center;justify-content:center}
  .ag-box{background:#fff;border-radius:10px;width:min(560px,94vw);max-height:88vh;overflow:auto;padding:22px 24px;box-shadow:0 20px 50px rgba(0,0,0,.2)}
  .ag-box h3{margin:0 0 14px;font-size:17px}.ag-box label{display:block;font-size:12.5px;font-weight:600;color:#4b4859;margin:12px 0 5px}
  .ag-box input[type=text],.ag-box textarea,.ag-box select{width:100%;box-sizing:border-box;border:1px solid var(--ln2);border-radius:6px;padding:8px 10px;font:inherit;font-size:13.5px}
  .ag-box textarea{min-height:90px;resize:vertical}.ag-box .ft{display:flex;justify-content:flex-end;gap:8px;margin-top:18px}.ag-box .ft .del{margin-right:auto}
  .ag-box .ck{display:flex;gap:8px;align-items:center;font-weight:500}.ag-res{white-space:pre-wrap;line-height:1.7;font-size:13.5px;background:var(--row);border-radius:6px;padding:12px 14px}
  .ag-eng{font-size:11.5px;border-radius:10px;padding:2px 8px;background:#f0f2f5;color:#87909a;white-space:nowrap}.ag-eng.on{background:var(--ok-bg);color:var(--ok)}
  .ag-eng.sel{background:#efecf6;color:var(--ac);font-weight:600}.ag-eng.sel.off{background:#fff4e5;color:#a86b12}
  .ag-presets{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}
  .ag-preset{border:1px solid var(--ln2);border-radius:8px;padding:12px 14px;background:#fff;text-align:left;cursor:pointer;font:inherit}.ag-preset:hover{border-color:var(--ac);background:#faf9fd}
  .ag-preset b{font-size:14px}.ag-preset div{font-size:12px;color:var(--mu);margin-top:4px}
  .ag-empty{padding:22px;text-align:center;color:var(--mu);border:1px dashed var(--ln2);border-radius:8px}
  #agMain table tr.click{cursor:pointer}#agMain table tr.click:hover td{background:var(--row)}#agMain table tr.click:focus-visible td{outline:2px solid var(--ac);outline-offset:-2px}
  #agMain table tr.sub td{background:#fcfbfe}#agMain table tr.sub td:nth-child(3){padding-left:26px}
  .ag-why{font-size:12px;color:#7a4b00;background:#fff4e5;border-radius:6px;padding:8px 10px;margin-bottom:10px;line-height:1.6}
  .ag-steps{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:4px 0 12px;counter-reset:st}.ag-steps div{background:var(--row);border-radius:8px;padding:10px 12px;font-size:13px;line-height:1.55}
  .ag-steps div::before{counter-increment:st;content:counter(st);display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;background:var(--ac);color:#fff;font-size:11.5px;font-weight:700;margin-right:6px}
  .ag-warn{font-size:12px;color:#a86b12;background:#fff4e5;border-radius:12px;padding:3px 10px}
  @media(max-width:640px){.ag-teams{grid-template-columns:1fr}.ag-steps{grid-template-columns:1fr}#agMain table th:nth-child(4),#agMain table td:nth-child(4),#agMain table th:nth-child(6),#agMain table td:nth-child(6){display:none}}
  @media(prefers-reduced-motion:reduce){.ag-st.running::before{animation:none}}`;
  document.head.appendChild(st);
})();
const companyGo=go;
go=function(t,wk){
  const mine=t==='agents';
  $('#agWrap').hidden=!mine;
  if(!mine){clearInterval(AGTIMER);return companyGo(t,wk);}
  $('#landing').classList.remove('show');TAB='agents';
  $('#main').hidden=true;$('#wkWrap').hidden=true;$('#nav').classList.remove('open');
  setTop();agLoad(true);clearInterval(AGTIMER);AGTICK=0;
  if(typeof navAfterGo==='function')navAfterGo();   // 메뉴 강조·주소
  // 처리 중인 일이 있으면 5초, 없어도 30초마다 확인한다(대화창에서 맡긴 일도 보이게). 화면을 가린 동안은 쉰다.
  AGTIMER=setInterval(()=>{if(TAB!=='agents'||document.hidden)return;AGTICK++;if(agOpen()||AGTICK%6===0)agLoad();},5000);
};
const agOpen=()=>!!AG?.tasks?.some(x=>x.status==='waiting'||x.status==='running');
setInterval(()=>{if(TAB!=='agents'&&!document.hidden&&typeof CHATOPEN!=='undefined'&&CHATOPEN&&agOpen())agLoad();},8000);
// 위쪽 제목(「AI 도우미 › 맡긴 일」 등)과 메뉴 자리는 automation/navigation.js의 기능 목록이 정한다(3.0.0).
// fresh: 화면 전체를 다시 그린다. 주기 확인은 「맡긴 일」 표만 바꿔 입력 중인 칸·커서를 건드리지 않는다.
async function agLoad(fresh){
  const before=new Map((AG?.tasks||[]).map(x=>[x.id,x.status]));
  try{AG=await ag('',undefined,undefined,!fresh);}
  catch(e){if(TAB==='agents'&&(fresh||!$('#agTasks')))$('#agMain').innerHTML='<div class="ag-empty">에이전트 오피스를 불러오지 못했어요. <button class="btn sm" onclick="agLoad(true)">다시 시도</button></div>';return;}
  if(fresh||!AGPROJ.length){try{AGPROJ=(await (await fetch('/automation/api/projects')).json()).projects.map(p=>p.name);}catch(e){}}
  LEADNAME=AG.lead.name;agChatTitle();
  const open=AG.tasks.filter(x=>x.status==='waiting'||x.status==='running').length,nb=$('#agNavBadge');
  if(nb){nb.hidden=!open;nb.textContent=open;nb.title=`맡긴 일 ${open}건 처리 중`;}
  // 처리 중이던 일이 끝나면 알린다.
  if(before.size){const ended=AG.tasks.filter(x=>['waiting','running'].includes(before.get(x.id))&&['done','error'].includes(x.status));
    if(ended.length)toast(ended.length===1?`#${ended[0].id} ${ended[0].title} — ${ended[0].status==='done'?'끝났어요':'처리하지 못했어요'}`:`맡긴 일 ${ended.length}건이 끝났어요`,ended.some(x=>x.status==='error'));}
  if(typeof cxDrawTaskN==='function'){cxDrawTaskN();if(typeof CXTAB!=='undefined'&&CXTAB==='tasks'&&typeof cxDrawList==='function')cxDrawList();}
  if(TAB!=='agents')return;
  if(fresh||!$('#agTasks'))agRender();else agRenderTasks();
}
// 이 PC에서 쓸 수 있는 AI (연결 프로그램이 알려 준 것). 준비 안 된 AI의 일은 그 AI가 준비된 PC가 켜질 때까지 기다린다.
const agEng=k=>(AG?.engines||[]).find(e=>e.key===k)||{key:k,name:k,help:''};
// 회사 AI(local)는 PC가 아니라 회사 서버가 처리한다(server/agent_routing.py).
const agReady=k=>k==='local'?!!AG?.local_ready:!!AG?.pc_engines?.[k];
// 이 PC에서 지금 쓸 수 있는 AI(Claude·Codex·Gemini 차례). 팀원의 AI가 없으면 PC가 이 AI로 대신 처리한다.
const agPcAi=()=>['claude','codex','gemini'].find(k=>AG?.pc_engines?.[k]);
// 오피스의 창(.ag-ov): 대화상자로 알리고, Esc로 닫고, 닫으면 누른 단추로 포커스를 돌려준다.
new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(n=>{if(!(n instanceof HTMLElement)||!n.classList.contains('ag-ov'))return;
  const back=document.activeElement;const box=n.querySelector('.ag-box');box?.setAttribute('role','dialog');box?.setAttribute('aria-modal','true');
  const h=box?.querySelector('h3');if(h){h.id=h.id||'agdlg'+Date.now();box.setAttribute('aria-labelledby',h.id);}
  const key=e=>{if(e.key==='Escape'&&document.body.contains(n)){e.stopPropagation();n.remove();}};document.addEventListener('keydown',key,true);
  new MutationObserver((_,o)=>{if(!document.body.contains(n)){o.disconnect();document.removeEventListener('keydown',key,true);back?.focus?.();}}).observe(document.body,{childList:true});
  if(!n.contains(document.activeElement))setTimeout(()=>(n.querySelector('input,textarea,select,button.pri,button'))?.focus(),0);}))).observe(document.body,{childList:true});
const agMembers=()=>AG.teams.flatMap(t=>t.agents.map(a=>({...a,team:t.name})));
const agFind=id=>id===AG.lead.id?AG.lead:agMembers().find(x=>x.id===id);
// 팀이 실제로 쓰는 AI(대표·팀원) 중 이 PC에서 못 쓰는 것
const agMissing=()=>{const used={};[AG.lead,...AG.teams.flatMap(t=>t.agents)].forEach(a=>{const k=a.engine||'claude';if(!agReady(k))used[k]=(used[k]||0)+1;});return Object.entries(used);};
const agPc=()=>AG?.pc_ready
  ?`<span class="ag-pc on">● 내 PC 연결됨</span>${agMissing().map(([k,n])=>`<span class="ag-warn" title="${esc(agEng(k).help||'')}">⚠ ${n}명이 쓰는 ${esc(agEng(k).name)}를 ${k==='local'?'지금 쓸 수 없어요':agPcAi()?`이 PC에서 못 써서 ${esc(agEng(agPcAi()).name)}가 대신 처리해요`:'이 PC에서 아직 못 써요'}</span>`).join('')}`
  :'<span class="ag-pc" title="연결 프로그램을 실행하면 이 PC에서 처리돼요">○ 내 PC 꺼짐 — 맡긴 일은 PC가 켜지면 처리돼요</span> <a href="#" onclick="go(\'weekly\',\'nav-account\');return false">연결하기</a>';
// 팀원 AI 표시는 대표와 다르거나 이 PC에서 못 쓸 때만(대부분 같은 AI라 매번 붙이면 군더더기)
const agBadge=(a,lead)=>{const k=a.engine||'claude',L=AG.lead||{};if(!lead&&k===(L.engine||'claude')&&(a.model||'')===(L.model||'')&&(a.effort||'')===(L.effort||'')&&agReady(k))return '';return `<span class="ag-eng sel ${agReady(k)?'on':'off'}" title="${esc(agReady(k)?'이 PC에서 처리돼요':'이 PC에서 아직 못 써요: '+agEng(k).help)}">${esc(agAiText(a))}</span>`;};
// AI·모델·노력: 모델은 내 PC 연결 프로그램이 알려 준 내 계정(로그인한 본인 아이디)의 목록(server/agents.py ai_choices)
const agAi=()=>AG.ai||(AG.engines||[]).map(e=>({...e,models:[{key:'',name:'기본'}],efforts:[]}));
const agModelName=(a)=>{const e=agAi().find(x=>x.key===(a.engine||'claude'));const m=e?.models.find(x=>x.key===(a.model||''));return (m?.name||a.model||'기본').split(' — ')[0];};
const agEffortName=(a)=>{const e=agAi().find(x=>x.key===(a.engine||'claude'));return a.effort?(e?.efforts.find(x=>x.key===a.effort)?.name||a.effort):'';};
const agAiText=a=>`${agEng(a.engine||'claude').name} · ${agModelName(a)}${a.effort?' · 노력 '+agEffortName(a):''}`;
const agEngineField=a=>{a=typeof a==='object'&&a?a:{engine:a||'claude'};
  return [{name:'ai',label:'AI · 모델',type:'select',value:`${a.engine||'claude'}|${a.model||''}`,
    options:agAi().flatMap(e=>e.models.map(m=>[`${e.key}|${m.key}`,`${e.name} · ${m.name}${agReady(e.key)?'':e.key==='local'?' (회사 AI 서버에 닿지 않음)':' (이 PC에서 준비 필요)'}`])),
    help:'모델 목록은 내 PC에 로그인한 내 계정으로 쓸 수 있는 것이에요. 고른 AI가 켜진 내 PC 어디에도 없으면 PC에 있는 다른 AI가 대신 처리해요.'+(agAi().some(e=>e.key==='local')?' 회사 AI는 PC 없이 회사 서버에서 처리해요(Claude보다 느리고 여러 단계 일은 틀릴 수 있어요).':'')+((AG.ai||[]).filter(e=>!agReady(e.key)&&e.help).map(e=>` ${e.name}: ${e.help}`).join(' ·'))},
   {name:'effort',label:'추론 깊이(노력)',type:'select',value:a.effort||'',
    options:[['','기본'],['low','낮음'],['medium','보통'],['high','높음'],['xhigh','매우 높음'],['max','최대']],help:'높을수록 꼼꼼하지만 느리고 사용량을 더 써요. Gemini는 고르지 않아요.'}];};
// 설정 창 값 → 서버 값(engine·model·effort)
const agAiSplit=v=>{if(v.ai==null)return v;const [engine,model]=String(v.ai).split('|');const out={...v,engine,model:model||''};delete out.ai;
  const e=agAi().find(x=>x.key===engine);if(!e?.efforts?.length)out.effort='';return out;};
// 결과가 없는 일: 지금 왜 기다리는지 한 줄로
function agWhy(t){
  if(t.status==='waiting'){const k=t.engine||'claude',name=agEng(k).name,pcAi=agPcAi();
    if(k==='local')return AG.local_ready?'회사 AI가 회사 서버에서 처리해요. 앞의 일이 끝나면 곧 시작해요.':'회사 AI 서버에 닿지 않아 기다리고 있어요. 아래에서 다른 AI로 넘길 수 있어요.';
    if(!AG.pc_ready)return '내 PC가 꺼져 있어 기다리는 중이에요. 연결 프로그램을 켜면 바로 시작해요.'+(AG.local_ready?' 지금 바로 하려면 아래 「회사 AI로 처리」를 누르세요.':'');
    if(!agReady(k)&&pcAi)return `이 PC에 ${name}가 없어서 ${agEng(pcAi).name}가 대신 처리해요. 앞의 일이 끝나면 곧 시작해요.`;
    return '차례를 기다리고 있어요. 앞의 일이 끝나면 곧 시작해요.';}
  if(t.status==='running'){const m=Math.max(0,Math.round((Date.now()/1000-(t.updated||t.created))/60));return `${m}분째 작업 중이에요. 15분이 넘으면 실패로 바뀌어요.`;}
  if(t.status==='error')return '처리하지 못했어요. 「다시 맡기기」로 다시 보낼 수 있어요.';
  if(t.status==='canceled')return '취소한 일이에요.';
  return '';
}
const AG_EXAMPLES=['이번 주 마감·기한 초과 작업을 위험 순으로 정리해 줘','오늘 회의록을 결정·할 일·담당으로 요약해 문서 초안으로 등록해 줘',
  '검토 대기 변경 후보마다 근거와 영향 받는 작업을 정리해 줘','이번 주 내 주간보고 초안을 써 줘','최종보고서 초안이 확정된 결정과 맞는지 검토해 줘'];
function agRenderTasks(){const el=$('#agTasks');if(el)el.innerHTML=agTasksHtml();}
function agTasksHtml(){
  const all=AG.tasks, inView=x=>AGFILTER==='all'||x.status===AGFILTER;
  const when=s=>{const d=new Date(s*1000);return `${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;};
  const origin={web:'직접 맡김',chat:'연결 대화에서',lead:'대표가 나눔'};
  const teamOf=id=>(AG.teams.find(t=>t.agents.some(a=>a.id===id))||{}).name;
  const who=x=>x.agent_id===AG.lead.id?'대표 에이전트':(teamOf(x.agent_id)?`${teamOf(x.agent_id)} · ${x.agent}`:x.agent);   // 어느 팀이 맡았는지
  const ids=new Set(all.map(x=>x.id));
  const kids=id=>all.filter(x=>x.parent_id===id);
  // 부모가 목록에 있으면 부모 아래에 붙인다. 필터는 부모·자식 중 하나라도 맞으면 묶음째 보인다.
  const tops=all.filter(x=>!x.parent_id||!ids.has(x.parent_id)).filter(x=>inView(x)||kids(x.id).some(inView));
  const row=(x,sub)=>{const k=sub?[]:kids(x.id),busy=k.filter(y=>y.status==='waiting'||y.status==='running').length,why=agWhy(x);
    return `<tr class="click${sub?' sub':''}" tabindex="0" onclick="agResult(${x.id})" onkeydown="if(event.key==='Enter')agResult(${x.id})" title="${esc(origin[x.origin]||'')} · 눌러서 자세히"><td>#${x.id}</td><td>${esc(who(x))}</td><td>${sub?'└ ':''}${esc(x.title)}</td><td>${esc(x.project||'')}</td>
      <td><span class="ag-st ${x.status}" title="${esc(why)}">${esc(x.status_label)}</span>${busy?` <span class="muted" style="font-size:11.5px">팀원 일 ${busy}건 진행 중</span>`:''}</td><td>${when(x.updated)}</td>
      <td style="white-space:nowrap" onclick="event.stopPropagation()">${x.result?`<button class="btn sm" onclick="agResult(${x.id})">결과 보기</button>`:''}${x.status==='waiting'?` <button class="btn sm warn" onclick="agCancel(${x.id})">취소</button>`:''}${x.status==='running'?` <button class="btn sm warn" onclick="agCancel(${x.id},true)">중지</button>`:''}${x.status==='error'||x.status==='canceled'?` <button class="btn sm" onclick="agRetry(${x.id})">다시 맡기기</button>`:''}</td></tr>`+k.map(y=>row(y,true)).join('');};
  return `<div class="ag-sec"><h3>맡긴 일</h3><div class="ag-tabs" role="group" aria-label="상태로 거르기">${[['all','전체'],['waiting','대기'],['running','작업 중'],['done','완료'],['error','실패']].map(([k,v])=>`<button class="${AGFILTER===k?'on':''}" aria-pressed="${AGFILTER===k}" onclick="AGFILTER='${k}';agRenderTasks()">${v} ${k==='all'?all.length:all.filter(x=>x.status===k).length}</button>`).join('')}</div></div>
  ${tops.length?`<div class="card" style="padding:0;overflow:auto"><table><thead><tr><th>번호</th><th>맡은 에이전트</th><th>맡긴 일</th><th>프로젝트</th><th>상태</th><th>시각</th><th></th></tr></thead><tbody>
    ${tops.map(x=>row(x,false)).join('')}</tbody></table></div>`
    :`<div class="ag-empty">${all.length?'이 상태의 일이 없어요.':'아직 팀이 한 일이 없어요. 대화창에서 「○○ 정리해 줘」처럼 말하면 대표가 필요할 때 팀에 넘겨요.'}</div>`}`;
}
function agRender(){
  const L=AG.lead,teams=AG.teams;
  $('#agMain').innerHTML=`<div class="ag-head"><div><h2>에이전트 오피스</h2>
    <p class="sub">대표에게 맡기면 직접 하거나 팀원에게 나눠 맡기고, 결과는 「맡긴 일」에 남아요.</p></div>
    <div class="ag-pcline">${agPc()}</div></div>
  <div class="card ag-quick"><div class="top"><div class="ag-av">${esc(L.name.slice(0,1))}</div>
    <div class="who"><b style="font-size:15px">대표 에이전트</b>${/의 대표$/.test(L.name)?'':` <span class="muted">· ${esc(L.name)}</span>`} ${agBadge(L,true)}
      <div class="muted" style="font-size:12.5px;margin-top:2px">${L.instructions?esc(L.instructions):'오른쪽 아래 대화창에서도 이 대표가 응대해요.'}</div></div>
    <button class="btn sm" onclick="agLeadEdit()">대표 설정</button></div>
    <div class="ag-steps"><div>「봄」 동그라미나 대화창에서 대표에게 <b>말로</b> 시켜요. 모드를 고를 필요 없어요.</div>
      <div>짧은 일은 대표가 바로 답하고, 오래 걸리는 일은 대표가 알아서 팀원에게 넘겨요. 팀 일은 <b>내 PC</b>가 켜져 있을 때 차례로 처리돼요.</div>
      <div>끝나면 대표가 <b>대화 안에 결과를 보고</b>해요. 전체 결과는 아래 「맡긴 일」에 남아요.</div></div>
    <div class="ft"><span class="muted" style="font-size:12.5px">예) 이번 주 마감·기한 초과 작업을 위험 순으로 정리해 줘</span><span class="sp"></span><button class="btn pri" onclick="agOpenChat()">일 맡기기</button></div></div>
  <div class="ag-sec"><div><h3>분야별 팀 <span class="muted" style="font-weight:400;font-size:13px">${teams.length}팀 · 팀원 ${teams.reduce((n,t)=>n+t.agents.length,0)}명</span></h3>
    ${teams.length?'':'<div class="muted" style="font-size:12.5px;margin-top:4px">팀이 없어도 대표 혼자 일할 수 있어요. 분야별로 나눠 맡기고 싶을 때 추천 팀을 더하세요.</div>'}</div>
    ${teams.length?'<button class="btn sm pri" onclick="agTeamNew()">+ 팀 만들기</button>':''}</div>
  ${teams.length?`<div class="ag-teams">${teams.map(t=>`<div class="card ag-team"><div class="hd"><h3>${esc(t.name)} ${t.field?`<span class="badge purple" style="font-size:11px;vertical-align:2px">${esc(t.field)}</span>`:''}</h3>
      <button class="btn sm" onclick="agTeamEdit(${t.id})">팀 설정</button></div>
    ${t.description?`<div class="desc">${esc(t.description)}</div>`:''}
    ${t.agents.map(a=>`<div class="ag-mem"><div class="ag-av sm">${esc(a.name.slice(0,1))}</div><div class="t"><b>${esc(a.name)}</b> <span class="badge ${a.can_write?'orange':'gray'}" title="${a.can_write?'작업 메모·문서 초안까지 남겨요':'조회만 해요'}">${a.can_write?'메모·초안까지':'보기만'}</span> ${agBadge(a)}${a.open_tasks?` <span class="ag-st running">맡은 일 ${a.open_tasks}</span>`:''}
      <div title="${esc(a.role||'')}">${esc(a.role||'역할 없음')}</div></div><div class="acts"><button class="btn sm pri" onclick="agPick(${a.id})">맡기기</button><button class="btn sm" onclick="agMemEdit(${t.id},${a.id})">설정</button></div></div>`).join('')||'<div class="muted" style="font-size:13px;padding:8px 0">아직 팀원이 없어요.</div>'}
    <div style="margin-top:8px"><button class="btn sm" onclick="agMemEdit(${t.id})">+ 팀원 추가</button></div></div>`).join('')}</div>`
    :`<div class="card"><b>추천 팀으로 시작하기</b> <span class="muted" style="font-size:12.5px">누르면 팀원과 역할이 채워진 팀이 생겨요. 이름·역할은 나중에 마음대로 고쳐요.</span>
      <div class="ag-presets" style="margin-top:12px">${agPresetCards()}</div>
      <div style="margin-top:10px"><button class="btn sm" onclick="agTeamEdit()">빈 팀 직접 만들기</button></div></div>`}
  <div id="agTasks">${agTasksHtml()}</div>`;
}
const agPresetCards=()=>AG.presets.map(p=>{const has=AG.teams.some(t=>t.name===p.name);return `<button class="ag-preset" ${has?'disabled style="opacity:.55;cursor:default"':''} onclick="agPresetAdd('${esc(p.key)}')"><b>${esc(p.name)}</b> <span class="badge purple" style="font-size:11px">${esc(p.field)}</span><div>${esc(p.description)}</div><div>${has?'이미 있어요':`팀원 ${p.members}명`}</div></button>`;}).join('');
// 간단한 입력 창. del: 왼쪽 아래 빨간 단추(지우기·빼기)
function agForm(title,fields,submit,okText='저장',del){
  const ov=document.createElement('div');ov.className='ag-ov';
  ov.innerHTML=`<form class="ag-box"><h3>${esc(title)}</h3>${fields.map(f=>f.type==='check'?`<label class="ck"><input type="checkbox" name="${f.name}" ${f.value?'checked':''}> ${esc(f.label)}</label>${f.help?`<div class="muted" style="font-size:12px">${esc(f.help)}</div>`:''}`
    :f.type==='select'?`<label>${esc(f.label)}</label><select name="${f.name}">${f.options.map(o=>`<option value="${esc(o[0])}" ${o[0]===f.value?'selected':''}>${esc(o[1])}</option>`).join('')}</select>${f.help?`<div class="muted" style="font-size:12px;margin-top:4px">${esc(f.help)}</div>`:''}`
    :`<label>${esc(f.label)}</label>${f.type==='area'?`<textarea name="${f.name}" placeholder="${esc(f.ph||'')}" ${f.req?'required':''}>${esc(f.value||'')}</textarea>`:`<input type="text" name="${f.name}" value="${esc(f.value||'')}" placeholder="${esc(f.ph||'')}" ${f.req?'required':''} maxlength="${f.max||80}">`}${f.help?`<div class="muted" style="font-size:12px;margin-top:4px">${esc(f.help)}</div>`:''}`).join('')}
    <div class="ft">${del?`<button type="button" class="btn warn del" data-del>${esc(del.label)}</button>`:''}<button type="button" class="btn" data-x>취소</button><button class="btn pri">${esc(okText)}</button></div></form>`;
  const close=()=>ov.remove();ov.querySelector('[data-x]').onclick=close;ov.onclick=e=>{if(e.target===ov)close();};
  if(del)ov.querySelector('[data-del]').onclick=async()=>{try{if(await del.run()!==false)close();}catch(e){}};
  ov.querySelector('form').onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target),v={};fields.forEach(f=>v[f.name]=f.type==='check'?fd.get(f.name)==='on':(fd.get(f.name)||'').trim());
    const b=e.target.querySelector('.btn.pri');b.disabled=true;try{await submit(v);close();}catch(err){b.disabled=false;}};
  document.body.appendChild(ov);ov.querySelector('input,textarea,select')?.focus();
}
function agLeadEdit(){
  agForm('대표 에이전트 설정',[{name:'name',label:'이름',value:AG.lead.name,req:true,max:30},
    ...agEngineField(AG.lead),{name:'instructions',label:'대표 지침',type:'area',value:AG.lead.instructions,ph:'예: 답은 세 줄 요약부터. 일정 관련 일은 일정관리팀에 먼저 맡겨.',help:'대화창과 Claude·Codex 연결 대화에서 이 지침대로 응대해요. 대화창은 여기서 고른 AI로 답해요 (Claude가 아니면 대화가 이어지지 않고 질문마다 새로 시작해요).'}],
    async v=>{AG=await ag('/lead','PUT',agAiSplit(v));LEADNAME=AG.lead.name;agChatTitle();agRender();toast('대표 에이전트를 고쳤어요.');});
}
function agTeamNew(){
  const ov=document.createElement('div');ov.className='ag-ov';
  ov.innerHTML=`<div class="ag-box" style="width:min(720px,94vw)"><h3>팀 만들기</h3>
    <label>팀원들이 쓸 AI · 모델</label><select id="agNewEngine">${agAi().flatMap(e=>e.models.map(m=>`<option value="${e.key}|${esc(m.key)}">${esc(e.name)} · ${esc(m.name)}${agReady(e.key)?'':' — 준비 필요'}</option>`)).join('')}</select>
    <label>추론 깊이(노력)</label><select id="agNewEffort">${[['','기본'],['low','낮음'],['medium','보통'],['high','높음'],['xhigh','매우 높음'],['max','최대']].map(o=>`<option value="${o[0]}">${o[1]}</option>`).join('')}</select>
    <label>추천 팀 (누르면 바로 만들어요)</label><div class="ag-presets">${agPresetCards()}</div>
    <div class="ft"><button class="btn" data-blank>빈 팀 직접 만들기</button><button class="btn" data-x>닫기</button></div></div>`;
  ov.onclick=e=>{if(e.target===ov||e.target.dataset.x!==undefined)ov.remove();};
  ov.querySelector('[data-blank]').onclick=()=>{ov.remove();agTeamEdit();};
  document.body.appendChild(ov);
}
function agTeamEdit(id){
  const t=AG.teams.find(x=>x.id===id)||{};
  agForm(id?'팀 설정':'새 팀',[{name:'name',label:'팀 이름',value:t.name,req:true,max:30,ph:'예: 제안서팀'},{name:'field',label:'분야',value:t.field,max:30,ph:'예: 사업 제안·발표 자료'},
    {name:'description',label:'설명',type:'area',value:t.description,ph:'이 팀이 맡는 일'}],
    async v=>{AG=await ag(id?'/teams/'+id:'/teams',id?'PUT':'POST',v);agRender();toast(id?'팀을 고쳤어요.':'팀을 만들었어요. 팀원을 추가해 보세요.');},id?'저장':'만들기',
    id?{label:'팀 지우기',run:()=>agTeamDel(id)}:null);
}
async function agPresetAdd(k){
  const v=agAiSplit({ai:$('#agNewEngine')?.value||'claude|',effort:$('#agNewEffort')?.value||''});document.querySelector('.ag-ov')?.remove();
  AG=await ag('/teams','POST',{preset:k,engine:v.engine,model:v.model,effort:v.effort});agRender();toast('팀을 만들었어요. 팀원 역할은 「설정」에서 마음대로 고치세요.');
}
async function agTeamDel(id){const t=AG.teams.find(x=>x.id===id);if(!await uiConfirm(`'${t.name}' 팀과 팀원 ${t.agents.length}명을 지울까요? 대기 중인 일은 취소돼요.`))return false;AG=await ag('/teams/'+id,'DELETE');agRender();toast('팀을 지웠어요.');}
function agMemEdit(teamId,id){
  const a=id?agMembers().find(x=>x.id===id):{can_write:false};
  agForm(id?'팀원 설정':'팀원 추가',[{name:'name',label:'이름',value:a.name,req:true,max:30,ph:'예: 일정 담당'},{name:'role',label:'역할',value:a.role,max:200,ph:'예: 기한 초과·이번 주 마감 작업을 위험 순으로 정리'},
    {name:'instructions',label:'지침',type:'area',value:a.instructions,ph:'예: 표로 정리하고 근거 노트를 붙여'},
    ...agEngineField(a),{name:'can_write',label:'기록까지 남길 수 있음 (작업 메모·문서 초안 등록)',type:'check',value:a.can_write,help:'끄면 조회만 해요. 일정 변경·삭제·확정 같은 실행은 팀원 에이전트가 할 수 없어요(대표와 대화로 해요).'}],
    async v=>{v=agAiSplit(v);AG=await ag(id?'/members/'+id:'/members',id?'PUT':'POST',id?v:{...v,team_id:teamId});agRender();toast(id?'팀원을 고쳤어요.':'팀원을 추가했어요.');},id?'저장':'추가',
    id?{label:'팀에서 빼기',run:()=>agMemDel(id)}:null);
}
async function agMemDel(id){const a=agMembers().find(x=>x.id===id);if(!await uiConfirm(`'${a.name}'을(를) 팀에서 뺄까요? 대기 중인 일은 취소돼요.`))return false;AG=await ag('/members/'+id,'DELETE');agRender();toast('팀원을 뺐어요.');}
// 팀원 카드의 「맡기기」: 맨 위 입력칸에서 그 팀원을 골라 둔다.
// 대화창을 열고 부탁할 글을 입력칸에 채워 둔다(보내기는 사람이). 팀원을 고른 경우 「○○에게 맡겨 줘」로 — 대표가 그 팀원에게 넘긴다.
function agOpenChat(text='',who='',mode='chat',project=''){
  if(typeof openChat!=='function')return;openChat();if(typeof cxMode==='function')cxMode('chat');
  const a=who&&AG?agFind(Number(who)):null;let t=String(text||'');
  if(a&&a.id!==AG.lead.id)t=`「${a.name}」${a.team?`(${a.team})`:''}에게 맡겨 줘${project?` — 프로젝트 「${project}」`:''}: ${t}`;
  else if(project&&!t.includes(project))t=`[프로젝트 「${project}」] ${t}`;
  const q=$('#chatQ');if(q){q.value=t;if(typeof cxGrow==='function')cxGrow(q);q.focus();}
}
function agPick(id){agOpenChat('',id);}
function agAsk(id){agPick(id);}   // 예전 이름
function agExample(b){agOpenChat(b.textContent);}
async function agRetry(id){const t=await ag('/tasks/'+id);agOpenChat(t.request||'',t.agent_id,'chat',t.project&&AGPROJ.includes(t.project)?t.project:'');}
async function agResult(id){const t=await ag('/tasks/'+id);const ov=document.createElement('div');ov.className='ag-ov';
  ov.innerHTML=`<div class="ag-box" style="width:min(760px,94vw)"><h3>#${t.id} ${esc(t.title)}</h3><div class="muted" style="font-size:12.5px;margin-bottom:10px">${esc(t.agent_id===AG?.lead?.id?'대표 에이전트':t.agent)} · ${esc(t.project||'')} · ${esc(t.status_label)} · ${esc(agRanText(t))}</div>${!t.result&&agWhy(t)?`<div class="ag-why">${esc(agWhy(t))}</div>`:''}
  <details style="margin-bottom:10px"><summary class="muted" style="cursor:pointer;font-size:12.5px">맡긴 내용</summary><div class="ag-res" style="margin-top:6px">${esc(t.request)}</div></details>
  <div class="ag-res cv-md" style="white-space:normal;max-height:60vh;overflow:auto">${t.result?(typeof cxRender==='function'?cxRender(t.result):esc(t.result)):'(아직 결과가 없어요)'}</div>
  ${t.status==='waiting'?agSwitchHtml(t):''}
  <div class="ft">${t.status==='waiting'?`<button class="btn warn" data-cancel>취소</button>`:''}${t.status==='error'||t.status==='canceled'?`<button class="btn" data-retry>다시 맡기기</button>`:''}${t.result?'<button class="btn" data-copy>결과 복사</button><button class="btn" data-chat title="이 결과를 대화창에 붙여 이어서 물어봐요">대화로 이어 가기</button>':''}<button class="btn pri" data-x>닫기</button></div></div>`;
  ov.querySelector('[data-cancel]')?.addEventListener('click',()=>{ov.remove();agCancel(t.id);});
  ov.querySelector('[data-retry]')?.addEventListener('click',()=>{ov.remove();agRetry(t.id);});
  ov.querySelectorAll('[data-ai]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;
    try{await ag('/tasks/'+t.id+'/ai','POST',{engine:b.dataset.ai});ov.remove();await agLoad();toast(`#${t.id}을(를) ${agEng(b.dataset.ai).name}로 처리하게 바꿨어요.`);agResult(t.id);}catch(e){b.disabled=false;}}));
  ov.onclick=e=>{if(e.target===ov||e.target.dataset.x!==undefined)ov.remove();};
  // 회사 서버는 http라 navigator.clipboard가 없다. copyText는 그때 다른 방법으로 복사한다.
  ov.querySelector('[data-copy]')?.addEventListener('click',()=>copyText(t.result,'결과를 복사했어요.'));
  // 결과 전문은 대표가 team_result 도구로 읽는다(붙여 넣으면 길이 제한에 잘린다).
  ov.querySelector('[data-chat]')?.addEventListener('click',()=>{ov.remove();openChat();if(typeof cxMode==='function')cxMode('chat');const q=$('#chatQ');if(q){q.value=`#${t.id} 결과를 이어서 봐 줘. `;q.focus();}});
  document.body.appendChild(ov);}
// 처리한 AI: 팀원의 AI 대신 다른 AI가 처리했으면 함께 적는다(server/agent_routing.py)
const agRanText=t=>t.ran_engine&&t.ran_engine!==t.engine?`${t.ran_ai_name||agEng(t.ran_engine).name} (${t.ai_name||agEng(t.engine).name} 대신)`:(t.ai_name||agEng(t.engine||'claude').name);
// 기다리는 일: 지금 쓸 수 있는 다른 AI로 넘기는 단추(그 일만 바꾸고 팀원 설정은 그대로)
function agSwitchHtml(t){
  const now=t.engine||'claude',keys=[...['claude','codex','gemini'].filter(k=>AG?.pc_engines?.[k]),...(AG?.local_ready?['local']:[])].filter(k=>k!==now);
  if(!keys.length)return '';
  return `<div class="ag-switch" style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:10px"><span class="muted" style="font-size:12.5px">다른 AI로 바로 처리:</span>${keys.map(k=>`<button class="btn sm" data-ai="${k}" title="${esc(k==='local'?'PC 없이 회사 서버에서 처리해요':'이 일만 바꿔요. 팀원 설정은 그대로예요')}">${esc(agEng(k).name)}로 처리</button>`).join('')}</div>`;
}
async function agCancel(id,running){
  if(running&&!await uiConfirm(`#${id} 일을 중지할까요?`))return;
  await ag('/tasks/'+id+'/cancel','POST');await agLoad(true);toast(running?'중지했어요.':'취소했어요.');
}
function agTalk(){if(typeof openChat==='function'){if(!$('#proj').value)return toast('대화할 프로젝트를 먼저 고르세요 (처음 화면).',true);openChat();}}
// 오른쪽 아래 대화창 = 대표 에이전트
function agChatTitle(){
  if(!LEADNAME)return;
  // 화면에서는 늘 「대표 에이전트」로 부른다(직접 지은 이름이면 머리글 옆에 작게 — chat.js chatPanelRender)
  const f=$('#chatFab');if(f){f.title='대표 에이전트에게 말하기';f.setAttribute('aria-label',f.title);}
}
new MutationObserver(agChatTitle).observe($('#chatPanelBody')||document.body,{childList:true,subtree:true});
agLoad();
