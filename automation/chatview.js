// 대화창 답 보기(3.2.0): 「ChatGPT·Claude처럼 대화가 정리돼 보이게」.
// - cxRender: AI 답(마크다운)을 문단·소제목·목록·표·인용·코드로 그린다. 줄마다 <div>를 쓰던 chatMd(index.html, 사용 설명서도 씀)와 달리
//   이어진 줄은 한 문단(<p>)으로 묶어 문단 사이가 벌어지고, 「> ⚠」는 주의 상자, 짧은 표 칸은 줄을 바꾸지 않는다.
//   모든 글은 esc()를 거친 뒤에만 태그를 입혀 AI 답에 HTML이 섞여도 실행되지 않는다.
// - cxCardsHtml: 「새로 온 일」 정리(업무 지시·메일·끝난 일)를 긴 글 대신 카드로.
// - 대화 글자·간격·색(.cv*)을 여기서 정한다(chat.js에서 옮겨 옴).
function cxInline(x){
  return esc(x)
    .replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
    .replace(/\[([^\]\n]+)\]\(((?:https?:\/\/|\/(?!\/))[^\s)]+)\)/g,(m,t,u)=>`<a href="${u}"${u[0]==='/'?'':' target="_blank" rel="noopener"'}>${t}</a>`)   // 밖 주소는 새 창, 같은 사이트(받기 링크)는 그대로
    .replace(/`([^`\n]+)`/g,'<code>$1</code>')
    .replace(/\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]/g,(m,n)=>{const raw=n.replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#39;/g,"'");
      return `<span class="pill src" data-n="${n}" title="${n}" onclick="viewNote('auto',this.dataset.n)">${esc(typeof cxNoteName==='function'?cxNoteName(raw):raw)}</span>`;});
}
function cxRender(t){
  const lines=String(t||'').replace(/\r/g,'').split('\n'),out=[];
  let para=[],stack=[],tbl=null,quote=null,code=null,blank=false;
  const endPara=()=>{if(para.length){out.push(`<p>${para.map(cxInline).join('<br>')}</p>`);para=[];}};
  const endList=()=>{while(stack.length)out.push(`</li></${stack.pop().tag}>`);};
  const cell=c=>{const h=cxInline(c);return c.length&&c.length<=12&&!/\s{2}/.test(c)?`<td class="nw">${h}</td>`:`<td>${h}</td>`;};   // 날짜·이름처럼 짧은 칸은 줄을 바꾸지 않는다
  const endTable=()=>{if(tbl){out.push(`<div class="tw"><table><thead><tr>${tbl[0].map(c=>`<th>${cxInline(c)}</th>`).join('')}</tr></thead><tbody>${tbl.slice(1).map(r=>`<tr>${r.map(cell).join('')}</tr>`).join('')}</tbody></table></div>`);tbl=null;}};
  const endQuote=()=>{if(quote){const body=quote.join('\n').trim();
    out.push(/^⚠/.test(body)?`<div class="cx-warn">${cxRender(body.replace(/^⚠\s*/,''))}</div>`:`<blockquote>${cxRender(body)}</blockquote>`);quote=null;}};
  const endAll=()=>{endPara();endList();endTable();endQuote();};
  const item=(indent,tag,num,html)=>{   // 더 들여쓰면 안쪽 목록, 덜 들여쓰면 바깥으로. 번호 목록은 시작 번호를 지킨다(중간에 글이 끼어도 1로 돌아가지 않게)
    const open=()=>{out.push(`<${tag}${tag==='ol'&&num>1?` start="${num}"`:''}><li>${html}`);stack.push({tag,indent});};
    let top=stack[stack.length-1];
    if(!top||indent>top.indent)return open();
    while(stack.length>1&&indent<stack[stack.length-1].indent)out.push(`</li></${stack.pop().tag}>`);
    top=stack[stack.length-1];
    if(top.tag!==tag){out.push(`</li></${stack.pop().tag}>`);return open();}
    out.push(`</li><li>${html}`);
  };
  for(const raw of lines){
    if(code!==null){if(/^\s*```/.test(raw)){out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`);code=null;}else code.push(raw);continue;}
    if(/^\s*```/.test(raw)){endAll();code=[];continue;}
    const l=raw.trim();
    if(/^>/.test(l)){endPara();endList();endTable();(quote=quote||[]).push(l.replace(/^>\s?/,''));blank=false;continue;}
    if(quote)endQuote();
    if(/^\|.*\|$/.test(l)){endPara();endList();if(/^\|[\s:|-]+\|$/.test(l))continue;(tbl=tbl||[]).push(l.slice(1,-1).split('|').map(c=>c.trim()));blank=false;continue;}
    if(tbl)endTable();
    const m=raw.match(/^(\s*)([-*•]|(\d+)[.)])\s+(.*)/);
    if(m&&!/^(-{3,}|\*{3,})$/.test(l)){endPara();item(m[1].replace(/\t/g,'    ').length,m[3]?'ol':'ul',m[3]?Number(m[3]):0,cxInline(m[4]));blank=false;continue;}
    if(!l){endPara();blank=true;continue;}
    if(stack.length&&/^\s{2,}/.test(raw)&&!blank){out.push('<br>'+cxInline(l));continue;}   // 목록 칸의 이어진 줄
    endList();
    if(/^(-{3,}|\*{3,}|_{3,})$/.test(l)){endPara();out.push('<hr>');blank=false;continue;}
    const h=l.match(/^(#{1,6})\s+(.*?)\s*#*$/);
    if(h){endPara();out.push(h[1].length<=3?`<h3>${cxInline(h[2])}</h3>`:`<h4>${cxInline(h[2])}</h4>`);blank=false;continue;}
    para.push(l);blank=false;
  }
  if(code!==null)out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`);   // 닫는 줄 없이 끝나도(글이 아직 오는 중) 보여 준다
  endAll();return out.join('');
}
// ---- 「새로 온 일」 카드 ----
// 카드: {tag, tone:'warn'|'done'|'fail'|'', title, meta, body, list:[], note, md(끝난 일 결과), task}
function cxCardsHtml(cards){
  return `<div class="cxc-list">${cards.map(c=>`<div class="cxc ${c.tone||''}"><div class="cxc-h">${c.tag?`<span class="cxc-tag">${esc(c.tag)}</span>`:''}<b>${esc(c.title)}</b></div>
    ${c.meta?`<div class="cxc-m">${esc(c.meta)}</div>`:''}${c.body?`<div class="cxc-b">${esc(c.body)}</div>`:''}
    ${(c.list||[]).length?`<ul class="cxc-ul">${c.list.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}
    ${c.md?`<div class="cxc-md cv-md">${cxRender(c.md)}</div>`:''}${c.note?`<div class="cxc-n">${esc(c.note)}</div>`:''}
    ${c.task&&typeof agResult==='function'?`<div class="cxc-a"><button type="button" class="cv-btn" onclick="agResult(${Number(c.task)})">전체 결과 보기</button></div>`:''}</div>`).join('')}</div>`;
}
// 대표 에이전트의 알림 정리: 새로 온 일을 대화 안에 한 번 정리한다(화면에만, 서버 대화 기록에는 저장하지 않음).
// 업무 지시 → 메일 → 끝난 일 → 그 밖의 알림 순. 처리 단추는 대화창 위 「최근 알림」에 있다.
function cxDigest(){
  let last=0;try{last=+localStorage.getItem('gailab-digest-at')||0;}catch(e){}
  const fresh=CXNOTES.filter(x=>x.at>last);if(!fresh.length)return;
  try{localStorage.setItem('gailab-digest-at',String(Math.max(...fresh.map(x=>x.at))));}catch(e){}
  const order=[...fresh].sort((a,b)=>(b.label==='업무 지시')-(a.label==='업무 지시')||(!!b.detail)-(!!a.detail)||b.at-a.at);
  const orders=order.filter(x=>x.kind==='order'),mails=order.filter(x=>x.detail&&x.kind!=='order'),done=order.filter(x=>!x.detail&&x.kind==='task'),rest=order.filter(x=>!x.detail&&x.kind!=='task');
  const cards=[],act=[];
  orders.forEach(x=>{const d=x.detail;
    if(d.to_me&&x.label==='업무 지시'){cards.push({tag:'업무 지시',tone:'warn',title:d.title,meta:`${d.from}님 · ${d.project}${d.due?` · 기한 ${d.due}`:''}`,body:d.request});act.push('업무 지시');}
    else if(d.to_me)cards.push({tag:'지시 취소',title:d.title,meta:`${d.from}님이 거뒀어요`});
    else cards.push({tag:'지시 답',tone:d.status==='done'?'done':'',title:d.title,meta:`${d.to}님 · ${d.status_label}`,body:d.reply||'',
      md:d.task&&d.task.result?String(d.task.result).split('\n').slice(0,8).join('\n'):''});
  });
  mails.forEach(x=>{const d=x.detail,others=(d.claims||[]).filter(c=>!c.mine);
    const todos=(d.todos||[]).map((t,n)=>{const c=(d.claims||[]).find(c=>c.todo===n);return t+(c?(c.mine?' (내가 맡음)':` (${c.name}님이 맡음)`):'');});
    const note=d.status==='unassigned'?(d.suggest?`「${d.suggest}」 같지만 내가 참여하지 않는 프로젝트라 넣지 않았어요. 위 「최근 알림」에서 넣기나 미분류를 골라 주세요.`:'어느 프로젝트인지 몰라요. 위 「최근 알림」에서 프로젝트를 골라 주세요.')
      :others.length?`이미 맡은 사람: ${[...new Set(others.map(c=>c.name))].join(', ')} — 남은 일만 보면 돼요.`:(d.teams||[]).length?`맡길 팀: ${d.teams.join(', ')} — 「맡겨 둬」라고 하면 이 팀에만 맡길게요.`:'';
    cards.push({tag:x.label==='업무 지시'?'업무 지시':'메일',tone:x.label==='업무 지시'?'warn':'',title:x.title.split(' — ')[0].replace(/\s+/g,' '),
      meta:`${d.from} → ${d.project}${d.instruction&&d.assignee?` · 담당 ${d.assignee}`:''}${(d.with||[]).length?` · 함께 받음 ${d.with.length}명`:''}`,body:d.summary||'',list:todos,note});
    if(d.status==='unassigned')act.push('메일 넣을 곳');
  });
  done.forEach(x=>cards.push({tag:x.label==='맡긴 일 끝남'?'끝났어요':'못 끝냈어요',tone:x.label==='맡긴 일 끝남'?'done':'fail',title:x.title,
    meta:[x.agent,x.project].filter(Boolean).join(' · '),md:x.result?String(x.result).trim().split('\n').slice(0,10).join('\n'):'',task:x.task_id}));
  if(rest.length)cards.push({tag:'알림',title:`그 밖의 알림 ${rest.length}건`,list:rest.map(x=>`${x.label} · ${x.title}${x.project?` (${x.project})`:''}`)});
  const head=`새로 온 일이 ${fresh.length}건 있어요.`+(act.length?` ${[...new Set(act)].join('·')}은 위 「최근 알림」에서 처리하거나 저에게 말로 시켜 주세요.`:'');
  // 복사용 글(카드 내용을 줄글로)
  const text=[head,...cards.map(c=>[`- ${c.tag?`[${c.tag}] `:''}${c.title}${c.meta?` (${c.meta})`:''}`,...(c.body?[`  ${c.body}`]:[]),...(c.list||[]).map(x=>`  - ${x}`)].join('\n'))].join('\n');
  CHAT.msgs.push({role:'a',local:true,tools:[],text,intro:head,cards});
  if(typeof drawChat==='function')drawChat();
}
(()=>{const st=document.createElement('style');st.textContent=`
  @keyframes cxp{to{opacity:.2}}
  .cv{max-width:760px;margin:0 auto;padding:26px 24px 10px}
  .cv-u{display:flex;justify-content:flex-end;margin:0 0 26px}
  .cv-u .bub{background:#f2f2f5;color:#1d1d22;border-radius:20px;padding:10px 16px;max-width:80%;font-size:15px;line-height:1.65;white-space:pre-wrap;word-break:break-word}
  .cv-a{margin:0 0 34px}
  .cv-av{width:22px;height:22px;border-radius:50%;background:var(--ac);color:#fff;display:inline-grid;place-items:center;font-size:11px;font-weight:700;flex:none}
  .cv-body{flex:1;min-width:0}
  .cv-meta{display:flex;align-items:center;gap:8px;font-size:13px;color:#6b6b76;margin:0 0 8px}.cv-meta b{color:#2d2d34;font-weight:600}
  .cv-tools{font-size:13px;color:#7a7a85;margin:0 0 10px}
  .cv-tools summary{cursor:pointer;list-style:none;display:inline-flex;align-items:center;gap:6px;padding:2px 0}
  .cv-tools summary::-webkit-details-marker{display:none}.cv-tools summary::after{content:'›';font-size:14px;transition:transform .15s}.cv-tools[open] summary::after{transform:rotate(90deg)}
  .cv-tools summary:hover{color:#2d2d34}
  .cv-tools ul{margin:6px 0 0;padding-left:18px;color:#8a8a94;line-height:1.7}
  .cv-now{display:inline-flex;align-items:center;gap:8px;font-size:13px;color:#6b6b76;padding:3px 0}
  .cv-dots{display:inline-flex;gap:4px}.cv-dots i:nth-child(2){animation-delay:.2s}.cv-dots i:nth-child(3){animation-delay:.4s}
  .cv-md{font-size:15px;line-height:1.8;color:#1f1f24;word-break:keep-all;overflow-wrap:anywhere}
  .cv-md>:first-child{margin-top:0}.cv-md>:last-child{margin-bottom:0}
  .cv-md p{margin:0 0 .85em}
  .cv-md h3{font-size:16.5px;font-weight:700;line-height:1.5;margin:1.5em 0 .5em;color:#111116}
  .cv-md h4{font-size:15px;font-weight:700;margin:1.2em 0 .4em;color:#111116}
  .cv-md ul,.cv-md ol{margin:0 0 .85em;padding-left:1.45em}.cv-md li{margin:.3em 0;padding-left:.15em}.cv-md li::marker{color:#9a9aa5}
  .cv-md li>ul,.cv-md li>ol{margin:.3em 0 0}
  .cv-md strong{font-weight:700;color:#111116}
  .cv-md code{background:#f2f2f5;border-radius:5px;padding:.1em .38em;font-size:.88em;font-family:ui-monospace,Consolas,'D2Coding',monospace}
  .cv-md pre{background:#f7f7f9;border:1px solid #e7e7ec;border-radius:10px;padding:12px 14px;margin:0 0 .85em;overflow-x:auto;font-size:13px;line-height:1.55;white-space:pre}
  .cv-md pre code{background:none;padding:0;font-size:inherit}
  .cv-md blockquote{margin:0 0 .85em;padding:1px 0 1px 14px;border-left:3px solid #e2e2e8;color:#4a4a54}
  .cv-md .cx-warn{background:#fff8eb;border:1px solid #f5dfb1;color:#6a4708;border-radius:10px;padding:10px 14px 10px 38px;margin:0 0 .85em;position:relative;font-size:14.5px;line-height:1.7}
  .cv-md .cx-warn::before{content:'!';position:absolute;left:13px;top:12px;width:16px;height:16px;border-radius:50%;background:#e39b2d;color:#fff;font-size:11px;font-weight:800;display:grid;place-items:center}
  .cv-md .cx-warn p{margin:0 0 .4em}
  .cv-md hr{border:0;border-top:1px solid #e7e7ec;margin:1.4em 0}
  .cv-md .tw{overflow-x:auto;overflow-y:hidden;margin:0 0 .85em;border:1px solid #e7e7ec;border-radius:10px}
  .cv-md table{border-collapse:collapse;width:100%;font-size:14px;line-height:1.6;margin:0}
  .cv-md th{background:#f8f8fa;font-weight:600;text-align:left;color:#3d3d46;font-size:13px;white-space:nowrap}
  .cv-md td,.cv-md th{padding:8px 12px;border-bottom:1px solid #efeff3;vertical-align:top;word-break:keep-all;overflow-wrap:normal;min-width:48px}
  .cv-md td.nw{white-space:nowrap}.cv-md tbody tr:last-child td{border-bottom:0}
  .cv-md a{color:var(--ac);text-decoration:underline;text-underline-offset:2px}
  .cv-md .pill.src{cursor:pointer;font-size:12px;padding:1px 8px;margin:0 2px;vertical-align:1px;white-space:nowrap;background:#f2f2f5;color:#55555f;border-radius:999px;border:0}
  .cv-md .pill.src:hover{background:#e8e6f2;color:var(--ac)}
  .cv-go{display:inline-flex;align-items:center;gap:4px;border:1px solid #dcd8ea;background:#faf9fd;color:var(--ac);border-radius:999px;padding:1px 10px;font:inherit;font-size:13.5px;font-weight:600;cursor:pointer;vertical-align:1px;text-decoration:none}
  .cv-go:hover{background:var(--ac);color:#fff;border-color:var(--ac)}
  .cv-err{margin-top:8px;color:var(--wa);font-size:13.5px;background:#fdf3f2;border-radius:8px;padding:8px 12px}
  .cv-acts{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:8px;opacity:.0;transition:opacity .15s}
  .cv-a:hover .cv-acts,.cv-a:focus-within .cv-acts,.cv-a.last .cv-acts{opacity:1}
  @media (hover:none){.cv-acts{opacity:1}}
  .cv-btn{border:0;background:none;color:#7a7a85;font:inherit;font-size:12.5px;cursor:pointer;padding:4px 8px;border-radius:7px}
  .cv-btn:hover{background:#f2f2f5;color:#2d2d34}
  .cv-acts .sep{width:1px;height:14px;background:#e2e2e8;margin:0 4px}
  .cv-body .acard{margin:10px 0}
  .cv-empty{max-width:720px;margin:0 auto;padding:32px 24px 16px;text-align:center}
  .cv-empty .big{width:44px;height:44px;border-radius:50%;background:var(--ac);color:#fff;display:grid;place-items:center;font-weight:700;margin:0 auto 14px;font-size:16px}
  .cv-empty h2{font-size:22px;margin:0 0 6px;color:#16141f;font-weight:700}
  .cv-empty p{margin:0 0 22px;color:#6b6578;font-size:13.5px}
  .cv-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;text-align:left}
  .cv-card{border:1px solid #e6e3ed;border-radius:12px;padding:12px 14px;background:#fff}
  .cv-card b{display:block;font-size:12px;color:#8a8597;margin-bottom:6px;font-weight:600}
  .cv-card button{display:block;width:100%;text-align:left;border:0;background:none;font:inherit;font-size:13px;color:#2b2838;padding:4px 6px;margin:0 -6px;border-radius:6px;cursor:pointer}
  .cv-card button:hover{background:#f3f1f7;color:var(--ac)}
  .cxc-list{display:flex;flex-direction:column;gap:10px;margin-top:12px}
  .cxc{border:1px solid #e7e7ec;border-radius:12px;padding:12px 14px;background:#fff}
  .cxc.warn{border-color:#f5dfb1;background:#fffcf5}.cxc.done{border-color:#cfe8da}.cxc.fail{border-color:#f3cfcb}
  .cxc-h{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}.cxc-h b{font-size:14.5px;color:#16161b;font-weight:600}
  .cxc-tag{font-size:11.5px;font-weight:700;border-radius:999px;padding:1px 8px;background:#f0eff4;color:#55555f;flex:none}
  .cxc.warn .cxc-tag{background:#fdebc8;color:#7a4b00}.cxc.done .cxc-tag{background:#e3f4ea;color:#1f6b45}.cxc.fail .cxc-tag{background:#fde4e1;color:#a5281b}
  .cxc-m{font-size:12.5px;color:#7a7a85;margin-top:3px}
  .cxc-b{font-size:14px;line-height:1.7;color:#2d2d34;margin-top:6px;white-space:pre-line}
  .cxc-ul{margin:6px 0 0;padding-left:1.3em;font-size:14px;line-height:1.7}
  .cxc-n{font-size:12.5px;color:#6a4708;margin-top:6px}
  .cxc-md{font-size:14px;line-height:1.7;margin-top:8px;max-height:260px;overflow:hidden;position:relative}
  .cxc-a{margin-top:4px}
  .cxc-md h3,.cxc-md h4{font-size:14px;margin:.8em 0 .3em}.cxc-md p,.cxc-md ul,.cxc-md ol{margin-bottom:.5em}
  @media(max-width:640px){.cv{padding:16px 14px 6px}.cv-md{font-size:14.5px}.cv-u .bub{max-width:88%}}
`;document.head.appendChild(st);})();
