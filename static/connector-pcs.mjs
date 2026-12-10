// 연결 프로그램 자동 업데이트 화면 조각 (서버: server/connector_update.py, 설계: docs/v3-design.md 3장).
//  - updatePanel: 직원 관리 위쪽의 「연결 프로그램 자동 업데이트」(보내는 범위, PC별 상태) — 관리자
//  - myUpdate: 내 정보의 「자동 업데이트」(내 PC마다 켜고 끄기) — 본인
// 다른 화면의 함수를 덮어쓰지 않는 독립 모듈이다. 넘겨받는 것: api(path,method,body) · toast(msg) · ask(message,{ok}).
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const STAGE={off:['멈춤','새 버전을 어느 PC에도 보내지 않아요.'],
  mine:['내 PC만','관리자 계정의 PC에만 먼저 보내요. 하루 써 보고 문제가 없으면 「모두」로 넘기세요.'],
  all:['모두','켜져 있는 직원 PC가 한가할 때 저절로 새 버전으로 바뀌어요.']};
export const STATE={current:['최신','green'],updating:['곧 저절로 바뀜',''],waiting:['차례를 기다림','gray'],off:['본인이 끔','orange'],manual:['다시 설치해야 함','orange']};
const when=v=>v?String(v).slice(5,16).replace('T',' '):'';

function adminHtml(d){
  const count=k=>d.pcs.filter(p=>p.state===k).length;
  const sum=[['최신','current'],['곧 바뀜','updating'],['기다림','waiting'],['끔','off'],['다시 설치','manual']].filter(([,k])=>count(k)).map(([t,k])=>`${t} ${count(k)}`).join(' · ');
  return `<div class="panel pc-update"><div class="panel-head"><h2>연결 프로그램 자동 업데이트</h2><span class="muted small">최신 ${esc(d.latest)}</span></div>
${d.ready?'':`<div class="notice orange">지금은 새 버전을 저절로 보낼 수 없어요. ${esc(d.problem)} 그동안은 예전 버전인 직원에게 「업데이트 안내 보내기」로 다시 설치를 알려 주세요.</div>`}
<div class="pc-stage" role="group" aria-label="새 버전을 보내는 범위">${Object.entries(STAGE).map(([k,[name]])=>`<button type="button" class="btn small${d.stage===k?' primary':''}" aria-pressed="${d.stage===k}" data-cu-stage="${k}">${name}</button>`).join('')}
<span class="muted small">${esc(STAGE[d.stage][1])}</span></div>
<p class="small pc-sum">${d.pcs.length?`PC ${d.pcs.length}대 · ${sum}`:'연결 프로그램을 설치한 PC가 아직 없어요.'}</p>
${d.pcs.length?`<details><summary>PC별로 보기</summary><div class="table-wrap"><table><thead><tr><th>직원</th><th>버전</th><th>지금</th><th>상태</th><th>마지막 업데이트</th></tr></thead><tbody>${d.pcs.map(p=>`<tr><td>${esc(p.name)}</td><td>${esc(p.version||'알 수 없음')}</td><td>${p.online?'<span class="badge green">켜짐</span>':`<span class="badge gray">꺼짐</span> <span class="muted small">${esc(when(p.last_seen))}</span>`}</td><td><span class="badge ${STATE[p.state][1]}">${STATE[p.state][0]}</span></td><td class="small">${p.last?`${esc(p.last.version)} ${p.last.ok?'성공':'실패'} · ${esc(p.last.at)}${p.last.ok||!p.last.reason?'':`<div class="danger-text">${esc(p.last.reason)}</div>`}`:'<span class="muted">없음</span>'}</td></tr>`).join('')}</tbody></table></div></details>`:''}</div>`;
}

export async function updatePanel(el,{api,toast,ask}){
  if(!el)return;
  const draw=d=>{el.innerHTML=adminHtml(d);el._pcs=d.pcs.length};
  el.onclick=async e=>{
    const b=e.target.closest('[data-cu-stage]');if(!b||b.getAttribute('aria-pressed')==='true')return;
    const stage=b.dataset.cuStage;
    if(stage==='all'&&!await ask(`모든 직원 PC(${el._pcs}대)에 새 버전을 보낼까요? 켜져 있는 PC부터 한가할 때 저절로 바뀌어요.`,{ok:'모두에게 보내기'}))return;
    try{draw(await api('/admin/connector-update','PUT',{stage}));toast(`보내는 범위를 바꿨어요: ${STAGE[stage][0]}`)}catch(err){toast(err.message)}
  };
  draw(await api('/admin/connector-update'));
}

function mineHtml(d){
  if(!d.pcs.length)return '';
  return `<div class="connection-card pc-mine"><h3>자동 업데이트</h3><p class="muted small">새 버전이 나오면 이 PC의 연결 프로그램이 저절로 바뀌어요. 다시 설치하지 않아도 되고, Claude는 다음에 열 때 새 버전으로 붙어요.</p>
${d.pcs.map(p=>`<label class="pc-auto"><input type="checkbox" data-cu-pc="${p.id}"${p.auto_update?' checked':''}> <span>내 PC 연결 · ${esc(p.version||'버전 모름')} <span class="badge ${STATE[p.state][1]}">${STATE[p.state][0]}</span> <span class="muted small">${p.online?'지금 켜짐':'마지막 사용 '+esc(when(p.last_seen))}</span></span></label>`).join('')}
<p class="muted small">체크를 끄면 그 PC는 저절로 바뀌지 않아요. 새 버전이 나오면 이 화면에서 다시 받아 설치해야 해요.</p></div>`;
}

export async function myUpdate(el,{api,toast}){
  if(!el)return;
  el.onchange=async e=>{
    const box=e.target.closest('[data-cu-pc]');if(!box)return;
    try{el.innerHTML=mineHtml(await api('/connector/update/mine','PUT',{id:+box.dataset.cuPc,enabled:box.checked}));toast(box.checked?'이 PC는 새 버전으로 저절로 바뀌어요.':'이 PC의 자동 업데이트를 껐어요.')}
    catch(err){box.checked=!box.checked;toast(err.message)}
  };
  el.innerHTML=mineHtml(await api('/connector/update/mine'));
}
