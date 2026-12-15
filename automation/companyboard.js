// 회사 전체 현황판(3.2.0): 대표(와 관리자)가 모든 프로젝트를 한 화면에서 본다. 값은 server/company_board.py.
// - 메뉴 「내 업무 › 회사 전체 현황」(관리자·대표)과 대표의 홈 맨 위(#homeBoard)에 같은 그림을 쓴다.
// - 프로젝트 줄을 누르면 기한 지난 작업·이번 주 마감·검토 대기·이슈·안 낸 사람이 펼쳐지고, 그 프로젝트 화면으로 바로 간다.
// 이 모듈은 원래 함수를 바꿔 쓰지 않는다. 화면 목록(V·TABNAME·FREE_TABS·NAV_TAB_FEATURE)에 항목을 더할 뿐이다.
const CB={data:null,at:0,busy:null,err:'',open:new Set()};
function cbIsCeo(){return AUTH?.user?.role==='ceo';}
function cbCan(){return ['admin','ceo'].includes(AUTH?.user?.role);}
function cbLoad(force){
  if(!cbCan())return Promise.resolve(null);
  if(!force&&CB.data&&Date.now()-CB.at<60000)return Promise.resolve(CB.data);
  if(CB.busy)return CB.busy;
  CB.busy=fetch('/api/company-board').then(async r=>{const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||j.error||'현황을 불러오지 못했어요.');CB.data=j;CB.at=Date.now();CB.err='';return j;})
    .catch(e=>{CB.err=e.message;return null;}).finally(()=>{CB.busy=null;});
  return CB.busy;
}
function cbDay(x){if(!x)return '';const d=new Date(x+'T00:00:00');return `${d.getMonth()+1}/${d.getDate()}(${'일월화수목금토'[d.getDay()]})`;}
function cbBar(n){return n==null?'<span class="muted">—</span>':`<span class="cb-bar" title="작업 진행률 ${n}%"><i style="width:${n}%"></i></span><span class="cb-pct">${n}%</span>`;}
function cbNum(n,cls){return n?`<b class="cb-n ${cls||''}">${n}</b>`:'<span class="cb-zero">0</span>';}
const CB_RISK={high:['주의','지연이나 이슈가 있어요'],mid:['확인','검토 대기·이번 주 마감·안 낸 보고가 있어요'],ok:['순조','기한 지난 일과 이슈가 없어요']};
function cbTiles(t){
  const tile=(label,val,sub,warn)=>`<div class="cb-tile${warn?' warn':''}"><span>${label}</span><b>${val}</b>${sub?`<small>${sub}</small>`:''}</div>`;
  return `<div class="cb-tiles">${tile('진행 중 프로젝트',t.active,t.risky?`주의 ${t.risky}곳`:'주의할 곳 없음',t.risky)}${tile('기한 지난 작업',t.overdue,'',t.overdue)}${tile('이번 주 마감',t.soon,'')}
    ${tile('검토 대기 변경',t.pending,'')}${tile('이번 주 주간보고',`${t.submitted}<small>/${t.targets}</small>`,t.targets>t.submitted?`안 낸 보고 ${t.targets-t.submitted}건`:'모두 냈어요',false)}${tile('보고된 이슈',t.issues,'',t.issues)}</div>`;
}
function cbDetail(p){
  const list=(title,rows,fmt)=>rows.length?`<div class="cb-dl"><b>${title}</b><ul>${rows.map(fmt).join('')}</ul></div>`:'';
  const task=x=>`<li>${esc(x.name)}<span class="muted"> · ${esc(x.owner||'담당 없음')} · ${cbDay(x.due)}</span></li>`;
  const w=p.weekly||{};
  const more=(n,shown)=>n>shown?`<li class="muted">외 ${n-shown}건</li>`:'';
  const parts=[list(`기한 지난 작업 ${p.overdue_n}건`,p.overdue,task)+(p.overdue_n>p.overdue.length?`<div class="muted cb-more">외 ${p.overdue_n-p.overdue.length}건</div>`:''),
    list(`이번 주 마감 ${p.soon_n}건`,p.soon,task),
    list(`검토 대기 변경 ${p.pending_n}건`,p.pending,x=>`<li>${esc(x)}</li>`),
    w.issues?.length?`<div class="cb-dl"><b>이번 주 보고된 이슈</b><ul>${w.issues.map(x=>`<li>${esc(x.text)}<span class="muted"> · ${esc(x.by)}</span></li>`).join('')}${more(w.issues_n,w.issues.length)}</ul></div>`:'',
    w.missing?.length?`<div class="cb-dl"><b>이번 주 보고를 안 낸 사람</b><div>${w.missing.map(esc).join(', ')}</div></div>`:''].filter(Boolean);
  return `<div class="cb-detail">${parts.length?`<div class="cb-dg">${parts.join('')}</div>`:'<div class="muted">기한 지난 일·이번 주 마감·검토 대기·이슈가 없어요.</div>'}
    <div class="cb-acts"><button type="button" class="btn sm pri" data-cb-go="home" data-p="${esc(p.name)}">현황 열기</button><button type="button" class="btn sm" data-cb-go="tasks" data-p="${esc(p.name)}">일정과 업무</button>${p.pending_n?`<button type="button" class="btn sm" data-cb-go="review" data-p="${esc(p.name)}">변경 검토</button>`:''}</div></div>`;
}
function cbRow(p){
  const w=p.weekly,on=CB.open.has(p.name),r=CB_RISK[p.risk];
  const note=p.overdue[0]?`기한 지남: ${p.overdue[0].name}`:w?.issues?.[0]?`이슈: ${w.issues[0].text}`:p.pending[0]?`검토 대기: ${p.pending[0]}`:p.soon[0]?`이번 주: ${p.soon[0].name} ${cbDay(p.soon[0].due)}`:p.next_due?`다음 마감 ${cbDay(p.next_due)}`:'';
  return `<tr class="cb-row${on?' on':''}"><td><button type="button" class="cb-name" data-cb-open="${esc(p.name)}" aria-expanded="${on}"><span class="cb-dot ${p.risk}" title="${r[1]}">${r[0]}</span><b>${esc(p.name)}</b>${p.role?`<small>${esc(p.role)}</small>`:''}</button></td>
    <td class="nw">${cbBar(p.progress)}</td><td class="c">${cbNum(p.overdue_n,'warn')}</td><td class="c">${cbNum(p.soon_n)}</td><td class="c">${cbNum(p.pending_n)}</td>
    <td class="c nw">${w?`<span class="${w.submitted<w.targets?'cb-miss':''}">${w.submitted}/${w.targets}</span>`:'<span class="muted">—</span>'}</td><td class="cb-note">${esc(note)}</td></tr>`
    +(on?`<tr class="cb-sub"><td colspan="7">${cbDetail(p)}</td></tr>`:'');
}
function cbHtml(d,home){
  if(!d)return `<div class="card cb">${CB.err?`<p>${esc(CB.err)}</p><button type="button" class="btn sm" data-cb-reload>다시 불러오기</button>`:'<p class="muted">회사 전체 현황을 불러오는 중이에요…</p>'}</div>`;
  const t=d.totals,ps=home?d.projects.slice(0,8):d.projects;
  const people=(d.people||[]).filter(x=>x.overdue||x.missing||x.soon);
  return `<section class="cb${home?' home':''}" id="cbBox"><div class="cb-head"><div><h2>회사 전체 현황</h2><p class="subhead">${cbDay(d.today)} 기준 · 진행 중 ${t.active}곳${t.paused?` · 중단 ${t.paused}곳`:''}${t.done?` · 완료 ${t.done}곳`:''} · 주간보고는 ${cbDay(d.week)} 시작 주</p></div>
    <div class="cb-hacts"><button type="button" class="btn sm" data-cb-ask>AI에게 요약 듣기</button><button type="button" class="btn sm" data-cb-reload title="다시 불러오기">새로 고침</button></div></div>
    ${cbTiles(t)}
    <div class="card cb-card"><div class="cb-ctitle"><h3>프로젝트별</h3><span class="muted">주의 → 확인 → 순조 순 · 줄을 누르면 자세히</span></div>
    ${ps.length?`<div class="cb-tw"><table class="cb-t"><thead><tr><th>프로젝트</th><th>진행률</th><th class="c">기한 지남</th><th class="c">이번 주 마감</th><th class="c">검토 대기</th><th class="c">주간보고</th><th>눈여겨볼 것</th></tr></thead><tbody>${ps.map(cbRow).join('')}</tbody></table></div>`:'<p class="muted">진행 중인 프로젝트가 없어요.</p>'}
    ${home&&d.projects.length>ps.length?`<div class="cb-all"><button type="button" class="btn sm" data-cb-full>프로젝트 ${d.projects.length}곳 모두 보기</button></div>`:''}</div>
    ${people.length?`<div class="card cb-card"><div class="cb-ctitle"><h3>사람별</h3><span class="muted">기한 지난 작업이 많은 순</span></div><div class="cb-tw"><table class="cb-t cb-pp"><thead><tr><th>이름</th><th class="c">기한 지남</th><th class="c">이번 주 마감</th><th class="c">안 낸 보고</th></tr></thead><tbody>
      ${people.slice(0,home?6:50).map(x=>`<tr><td>${esc(x.name)}</td><td class="c">${cbNum(x.overdue,'warn')}</td><td class="c">${cbNum(x.soon)}</td><td class="c">${cbNum(x.missing)}</td></tr>`).join('')}</tbody></table></div></div>`:''}
    ${!home&&d.others?.length?`<details class="card cb-card cb-others"><summary>중단·완료 프로젝트 ${d.others.length}곳</summary><ul>${d.others.map(p=>`<li><button type="button" class="linkbtn" data-cb-go="home" data-p="${esc(p.name)}">${esc(p.name)}</button> <span class="muted">${esc(p.status_label)}</span></li>`).join('')}</ul></details>`:''}</section>`;
}
// 화면(메뉴 「회사 전체 현황」): 다른 탭처럼 V에 더한다. 프로젝트를 고르지 않아도 열린다.
V.board=function(){
  if(!cbCan())return '<div class="card"><h2>회사 전체 현황</h2><p>대표와 관리자만 볼 수 있어요.</p></div>';
  if(!CB.data||Date.now()-CB.at>60000)cbLoad(true).then(()=>{if(TAB==='board')render();});
  return cbHtml(CB.data,false);
};
TABNAME.board='회사 전체 현황';FREE_TABS.add('board');
if(typeof NAV_TAB_FEATURE==='object')NAV_TAB_FEATURE.board='company-board';
// 대표의 홈: 맨 위에 현황판(프로젝트 8곳·사람 6명까지). 관리자 홈은 그대로(메뉴에서 연다).
function cbHomeDraw(){
  const slot=$('#homeBoard');if(!slot)return;
  if(!cbIsCeo()){slot.innerHTML='';return;}
  slot.innerHTML=cbHtml(CB.data,true);
  cbLoad().then(d=>{const s=$('#homeBoard');if(s&&d&&$('#landing')?.classList.contains('show'))s.innerHTML=cbHtml(d,true);});
}
async function cbGo(where,name){
  if(typeof enterProject!=='function')return;
  if(await enterProject(name,false)===false)return;
  go(where);
}
function cbAsk(){if(typeof navAsk==='function')navAsk('회사 전체 현황을 위험한 프로젝트부터 짧게 정리해 줘. 기한 지난 작업과 이슈는 담당자와 함께 알려 줘.');}
document.addEventListener('click',e=>{
  const box=e.target.closest?.('#cbBox, .cb');if(!box)return;
  const o=e.target.closest('[data-cb-open]');
  if(o){const n=o.dataset.cbOpen;CB.open.has(n)?CB.open.delete(n):CB.open.add(n);const home=!!box.closest('#homeBoard');box.outerHTML=cbHtml(CB.data,home);
    document.querySelector(`#cbBox [data-cb-open="${CSS.escape(n)}"]`)?.focus();return;}
  const g=e.target.closest('[data-cb-go]');if(g)return cbGo(g.dataset.cbGo,g.dataset.p);
  if(e.target.closest('[data-cb-ask]'))return cbAsk();
  if(e.target.closest('[data-cb-full]'))return go('board');
  if(e.target.closest('[data-cb-reload]')){CB.data=null;const home=!!box.closest('#homeBoard');cbLoad(true).then(d=>{if(home)cbHomeDraw();else if(TAB==='board')render();});}
});
(()=>{const st=document.createElement('style');st.textContent=`
  .cb{margin:0 0 22px}.cb-head{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin:0 0 12px}.cb-head h2{margin:0;font-size:20px}.cb-head .subhead{margin:4px 0 0}
  .cb-hacts{display:flex;gap:6px}
  .cb-tiles{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin:0 0 14px}
  .cb-tile{background:#fff;border:1px solid var(--ln);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:2px;min-width:0}
  .cb-tile span{font-size:12.5px;color:var(--mu)}.cb-tile b{font-size:24px;line-height:1.2;color:var(--tx)}.cb-tile b small{font-size:13px;color:var(--mu);font-weight:500}
  .cb-tile small{font-size:12px;color:var(--mu)}.cb-tile.warn b{color:#b3261e}
  .cb-card{padding:14px 16px;margin:0 0 14px}.cb-ctitle{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:0 0 8px}.cb-ctitle h3{margin:0;font-size:15px}.cb-ctitle .muted{font-size:12.5px}
  .cb-tw{overflow-x:auto}.cb-t{width:100%;border-collapse:collapse;font-size:13.5px}
  .cb-t th{font-size:12px;color:var(--mu);font-weight:600;text-align:left;padding:6px 8px;border-bottom:1px solid var(--ln);white-space:nowrap}
  .cb-t td{padding:8px;border-bottom:1px solid #f0eef4;vertical-align:middle}.cb-t .c{text-align:center}.cb-t .nw{white-space:nowrap}
  .cb-row:hover td{background:#faf9fc}.cb-row.on td{background:#f6f4fb;border-bottom-color:transparent}
  .cb-name{display:flex;align-items:center;gap:8px;border:0;background:none;font:inherit;color:var(--tx);cursor:pointer;text-align:left;padding:2px 0;min-height:32px;max-width:340px}
  .cb-name b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cb-name small{color:var(--mu);font-size:11.5px;flex:none}
  .cb-dot{flex:none;font-size:11px;font-weight:700;border-radius:999px;padding:1px 8px}.cb-dot.high{background:#fde8e6;color:#b3261e}.cb-dot.mid{background:#fff4e0;color:#8a5a00}.cb-dot.ok{background:#e8f5ee;color:#1f6b45}
  .cb-bar{display:inline-block;width:64px;height:6px;border-radius:3px;background:#eeecf2;overflow:hidden;vertical-align:middle;margin-right:6px}.cb-bar i{display:block;height:100%;background:var(--ac)}.cb-pct{font-size:12.5px;color:var(--mu)}
  .cb-n{font-weight:700}.cb-n.warn{color:#b3261e}.cb-zero{color:#c3bfcc}.cb-miss{color:#8a5a00;font-weight:600}
  .cb-note{color:#5b566a;font-size:12.5px;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .cb-sub td{background:#f6f4fb;padding:4px 12px 14px}
  .cb-dg{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px 18px}.cb-dl b{font-size:12.5px;display:block;margin:4px 0 4px}.cb-dl ul{margin:0;padding-left:18px;font-size:13px;line-height:1.6}
  .cb-more{font-size:12px;margin-left:18px}.cb-acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
  .cb-all{margin-top:10px}.cb-others summary{cursor:pointer;font-weight:600}.cb-others ul{margin:8px 0 0;padding-left:18px}
  .linkbtn{border:0;background:none;padding:0;font:inherit;color:var(--ac);cursor:pointer;text-decoration:underline}
  .cb.home .cb-head h2{font-size:18px}
  @media(max-width:1100px){.cb-tiles{grid-template-columns:repeat(3,minmax(0,1fr))}}
  @media(max-width:640px){.cb-tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.cb-tile b{font-size:20px}.cb-note{display:none}.cb-t:not(.cb-pp) th:last-child{display:none}.cb-name{max-width:180px}.cb-bar{width:40px}}
`;document.head.appendChild(st);})();
