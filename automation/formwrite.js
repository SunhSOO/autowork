// ==== 내 양식으로 쓰기 (3.1.0) ====
// 「초안 만들기」는 주간보고·월간보고·회의록 세 가지뿐이라, 직원이 가진 양식(한글 hwpx)에 맞춰 쓰는 길을 따로 둔다.
// 양식 파일을 끌어 놓고 넣을 내용을 적으면, 파일을 프로젝트의 01_수신원본에 올린 뒤(대화창 첨부와 같은 길)
// 대화창 AI(내 PC의 Claude 또는 회사 AI)에게 「이 양식에 맞춰 써 줘」를 보낸다. AI는 work_form_outline → work_form_write 로
// 양식 문단 모양(들여쓰기·글꼴)을 그대로 따라 02_작업본에 한글 파일을 만들고 받기 링크를 준다(server/form_tools.py).
// 쓰는 일을 AI에게 맡기는 것은 내용을 양식의 어느 칸에 넣을지 판단해야 하기 때문이다(사용자 결정, 2026-12-15).
const FW={form:null,formPath:'',refs:[],busy:false};
const FW_INLINE=3000;   // 이보다 긴 내용은 글 파일로 올려 대화 말풍선이 길어지지 않게 한다
function fwOk(f){return /\.hwpx$/i.test(f?.name||'');}
function fwWhy(f){return /\.hwp$/i.test(f?.name||'')?'한글(.hwp) 양식은 한글에서 「다른 이름으로 저장 → 파일 형식 HWPX」로 바꿔 올려 주세요.':'양식은 한글 파일(.hwpx)만 쓸 수 있어요.';}
function fwName(n){const s=String(n||'').replace(/\.[^.]+$/,'').replace(/^\d{4}-\d{2}-\d{2}_/,'').replace(/[\s_-]*[(\[]?\s*양식\s*[)\]]?/g,'').replace(/[\\/:*?"<>|]/g,'').trim();return (s||'문서').slice(0,60);}
function fwClientForms(){return (typeof S==='object'&&S?.client_forms||[]).filter(x=>x.usable&&/\.hwpx$/i.test(x.file||x.name||''));}
// 문서 작성 화면 위쪽의 끌어 놓기 칸. 양식을 놓으면 바로 창이 열린다.
function fwCard(){
  if(typeof S!=='object'||!S?.project||S.vault?.readonly)return '';
  return `<div class="card fwdrop" id="fwDrop" ondragover="fwOver(event)" ondragleave="this.classList.remove('on')" ondrop="fwDropCard(event)">
    <div><b>내 양식으로 쓰기</b><p class="sub" style="margin:2px 0 0">가진 한글 양식(.hwpx)을 여기로 끌어 놓고 넣을 내용을 적으면, AI가 양식의 문단 모양 그대로 채워 한글 파일로 만들어요.</p></div>
    <div class="row" style="gap:6px"><label class="btn">양식 파일 고르기<input type="file" hidden accept=".hwpx,.hwp" onchange="fwPickForm(this)"></label><button class="btn pri" type="button" onclick="fwOpen()">내 양식으로 쓰기</button></div></div>`;
}
function fwOver(e){if([...(e.dataTransfer?.types||[])].includes('Files')){e.preventDefault();e.currentTarget.classList.add('on');}}
function fwDropCard(e){e.preventDefault();e.currentTarget.classList.remove('on');const f=e.dataTransfer?.files?.[0];if(f)fwOpen(f);}
function fwPickForm(input){const f=input.files?.[0];input.value='';if(f)fwOpen(f);}
// 창 열기. f 가 있으면 그 파일을 양식으로 넣어 둔다.
function fwOpen(f){
  if(typeof S!=='object'||!S?.project){if(typeof navOpen==='function')navOpen('form-write');return;}
  if(typeof closeDraft==='function')closeDraft();
  FW.form=null;FW.formPath='';FW.refs=[];FW.busy=false;
  let d=$('#fwDlg');if(!d){d=document.createElement('dialog');d.id='fwDlg';d.className='navdlg fwdlg';d.setAttribute('aria-labelledby','fwT');document.body.appendChild(d);}
  const cf=fwClientForms();
  d.innerHTML=`<h3 id="fwT">내 양식으로 쓰기 <small class="muted" style="font-weight:400">· ${esc(S.project)}</small></h3>
    <p class="sub" style="margin:0 0 12px">양식과 넣을 내용을 주면 대화창의 AI가 양식 구조를 읽고 칸마다 알맞게 써요. 들여쓰기·글꼴은 양식 그대로예요.</p>
    <label class="fwl">1. 양식 파일 <span class="muted">(한글 .hwpx)</span></label>
    <div class="fwzone" id="fwForm" tabindex="0" role="button" aria-label="양식 파일 고르기 또는 끌어 놓기"></div>
    ${cf.length?`<div class="fwalt"><label class="muted" for="fwCf">또는 이 프로젝트의 발주처 양식</label><select id="fwCf" onchange="fwUseClient(this.value)"><option value="">고르지 않음</option>${cf.map(x=>`<option value="${esc(x.file)}">${esc(x.name)}</option>`).join('')}</select></div>`:''}
    <label class="fwl" for="fwText">2. 넣을 내용</label>
    <textarea id="fwText" rows="6" placeholder="양식에 넣을 내용을 적어 주세요. 메모·개조식 그대로 적어도 돼요.&#10;예) 사업명: … / 기간: 2027.1.~12. / 주요 내용: ① … ② …"></textarea>
    <label class="tk fwchk"><input type="checkbox" id="fwRec" checked> 내용에 없는 칸은 이 프로젝트의 기록·확정된 결정·일정에서 찾아 채우기</label>
    <label class="fwl">3. 참고 자료 <span class="muted">(선택 · 여러 개)</span></label>
    <div class="fwzone sm" id="fwRefs" tabindex="0" role="button" aria-label="참고 자료 고르기 또는 끌어 놓기"></div>
    <label class="fwl" for="fwOut">4. 만들 파일 이름</label>
    <input id="fwOut" maxlength="80" placeholder="예: 착수보고서_${esc(S.project).slice(0,20)}">
    <p class="fwerr" id="fwErr" role="alert"></p>
    <div class="acts"><span class="sp"></span><button type="button" class="btn" onclick="$('#fwDlg').close()">취소</button><button type="button" class="btn pri" id="fwGo" onclick="fwGo()">작성하기</button></div>`;
  const zone=(el,multi,take)=>{
    const pick=()=>{const i=document.createElement('input');i.type='file';i.multiple=multi;if(!multi)i.accept='.hwpx,.hwp';i.onchange=()=>take([...i.files]);i.click();};
    el.onclick=e=>{if(!e.target.closest('button'))pick();};el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pick();}};
    el.ondragover=e=>{if([...(e.dataTransfer?.types||[])].includes('Files')){e.preventDefault();el.classList.add('on');}};
    el.ondragleave=()=>el.classList.remove('on');
    el.ondrop=e=>{e.preventDefault();el.classList.remove('on');take([...(e.dataTransfer?.files||[])]);};
  };
  zone($('#fwForm'),false,fs=>fwSetForm(fs[0]));
  zone($('#fwRefs'),true,fs=>{for(const x of fs){if(CXF_BAD.test(x.name)||!x.size)continue;if(FW.refs.length<8)FW.refs.push(x);}fwDraw();});
  fwSetForm(f);d.showModal();(f?$('#fwText'):$('#fwForm')).focus();
}
function fwSetForm(f){
  if(f&&!fwOk(f)){fwErr(fwWhy(f));f=null;}else fwErr('');
  if(f){FW.form=f;FW.formPath='';const cf=$('#fwCf');if(cf)cf.value='';const o=$('#fwOut');if(o&&!o.dataset.typed)o.value=fwName(f.name);}
  fwDraw();
}
function fwUseClient(path){
  FW.formPath=path||'';if(path){FW.form=null;const o=$('#fwOut');if(o&&!o.dataset.typed)o.value=fwName(path.split('/').pop());}
  fwErr('');fwDraw();
}
function fwDraw(){
  const fz=$('#fwForm'),rz=$('#fwRefs');if(!fz)return;
  const name=FW.form?.name||(FW.formPath?FW.formPath.split('/').pop():'');
  fz.innerHTML=name?`<span class="fwfile"><b>${esc(name)}</b>${FW.form?` <small>${cxSize(FW.form.size)}</small>`:' <small>발주처 양식</small>'}<button type="button" onclick="FW.form=null;FW.formPath='';const c=$('#fwCf');if(c)c.value='';fwDraw()" aria-label="양식 빼기">✕</button></span>`
    :'<span class="muted">양식 파일을 여기로 끌어 놓거나 눌러서 고르세요</span>';
  rz.innerHTML=FW.refs.length?FW.refs.map((x,i)=>`<span class="fwfile">${esc(x.name)} <small>${cxSize(x.size)}</small><button type="button" onclick="FW.refs.splice(${i},1);fwDraw()" aria-label="참고 자료 빼기">✕</button></span>`).join('')
    :'<span class="muted">회의록·메모·이전 보고서처럼 내용의 근거가 될 파일 (Word·PDF·한글·엑셀·사진)</span>';
  const o=$('#fwOut');if(o&&!o.oninput)o.oninput=()=>{o.dataset.typed='1';};
}
function fwErr(t){const e=$('#fwErr');if(e)e.textContent=t||'';}
// AI에게 보낼 요청. 양식·참고 자료는 프로젝트 폴더 경로로 넘기고, 순서와 지킬 것을 적는다.
function fwMessage({form,refs,text,textFile,name,useRecords}){
  const L=[`내가 올린 양식에 맞춰 문서를 써 줘.`,`- 양식: ${form} (이 파일을 바탕 양식으로 써)`,`- 만들 파일 이름: ${name}`];
  if(refs.length)L.push(`- 참고 자료: ${refs.join(', ')} (work_read_file로 읽어)`);
  L.push(useRecords?'- 내용에 없는 칸은 이 프로젝트의 일봄 기록·확정된 결정·WBS에서 찾아 채워도 돼.':'- 내가 준 내용과 참고 자료만 써. 일봄 기록에서 더 찾아 넣지 마.');
  if(textFile)L.push(`- 넣을 내용: ${textFile} 파일에 적어 뒀어 (work_read_file로 읽어)`);
  else if(text)L.push('- 넣을 내용:','"""',text,'"""');
  L.push('','순서: work_form_outline(file=양식)으로 양식 구조를 보고, 넣을 내용을 양식 항목에 맞게 나눠 work_form_write(file=양식, name=만들 파일 이름)로 써 줘. '
    +'양식의 작성 안내·예시 문구는 남기지 말고, 근거가 없는 칸은 지어내지 말고 비워 둔 채 어떤 칸인지 알려 줘. 다 쓰면 받기 링크를 알려 줘.');
  return L.join('\n');
}
async function fwGo(){
  if(FW.busy)return;
  const proj=S?.project,text=($('#fwText')?.value||'').trim(),name=($('#fwOut')?.value||'').replace(/[\\/:*?"<>|]/g,'').trim().slice(0,80)||fwName(FW.form?.name||FW.formPath.split('/').pop()),useRecords=!!$('#fwRec')?.checked;
  if(!FW.form&&!FW.formPath)return fwErr('양식 파일을 넣어 주세요.');
  if(!text&&!FW.refs.length&&!useRecords)return fwErr('넣을 내용을 적거나 참고 자료를 넣어 주세요.');
  if(typeof chatReady==='function'&&!chatReady()){fwErr('대화창 AI가 아직 준비되지 않았어요. 대화창을 열어 연결 안내를 확인해 주세요.');if(typeof openChat==='function')openChat();return;}
  FW.busy=true;const btn=$('#fwGo');if(btn){btn.disabled=true;btn.textContent='올리는 중…';}
  try{
    const files=[...(FW.form?[FW.form]:[]),...FW.refs];
    const long=text.length>FW_INLINE;
    if(long)files.push(new File([text],`${name}_넣을내용.txt`,{type:'text/plain'}));
    const saved=files.length?await cxUploadAll(proj,files,'chat'):[];
    const paths=saved.map(x=>x.file);
    const form=FW.form?paths[0]:FW.formPath,refs=paths.slice(FW.form?1:0,(FW.form?1:0)+FW.refs.length),textFile=long?paths[paths.length-1]:'';
    let msg=fwMessage({form,refs,text,textFile,name,useRecords});
    if(paths.length)msg+=`\n\n[첨부] 프로젝트 「${proj}」에 올린 파일: ${paths.join(', ')}`;
    $('#fwDlg').close();
    if(typeof newChat==='function')newChat();CHAT.proj=proj;openChat();if(typeof cxMode==='function')cxMode('chat');
    toast('대화창에서 양식에 맞춰 쓰고 있어요. 다 쓰면 받기 링크가 나와요.');
    await sendChat(msg);
  }catch(e){fwErr(String(e?.message||e)||'올리지 못했어요. 다시 해 주세요.');}
  finally{FW.busy=false;if(btn){btn.disabled=false;btn.textContent='작성하기';}}
}
(()=>{const st=document.createElement('style');st.textContent=`
  .fwdrop{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border:1.5px dashed var(--ln);background:#faf9fd}
  .fwdrop>div:first-child{flex:1 1 320px}.fwdrop .row{border:0;padding:0;margin:0}
  .fwdrop.on,.fwzone.on{border-color:var(--ac);background:#f3efff}
  .fwdlg{width:min(600px,94vw);max-height:94vh;overflow:auto}.fwdlg .acts{position:sticky;bottom:-20px;background:#fff;padding:10px 0 4px}.fwdlg .fwl{display:block;font-weight:700;font-size:13.5px;margin:12px 0 5px}
  .fwzone{border:1.5px dashed var(--ln);border-radius:10px;padding:14px;min-height:22px;cursor:pointer;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
  .fwzone.sm{padding:10px}.fwzone:focus-visible{outline:2px solid var(--ac);outline-offset:2px}
  .fwfile{display:inline-flex;gap:6px;align-items:center;background:#f1f0f4;border-radius:8px;padding:4px 8px;font-size:13px;max-width:100%}
  .fwfile b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.fwfile button{border:0;background:none;cursor:pointer;color:var(--mu);padding:0 2px}
  .fwalt{display:flex;gap:8px;align-items:center;margin-top:6px;font-size:13px;flex-wrap:wrap}.fwalt select{max-width:100%}
  .fwdlg textarea,.fwdlg input#fwOut{width:100%;box-sizing:border-box}.fwdlg label.fwchk{display:flex;justify-content:flex-start;gap:8px;align-items:center;margin-top:6px;font-size:13px;width:auto}.fwdlg label.fwchk input{width:auto;flex:none;margin:0}
  .fwerr{color:#b3261e;font-size:13px;min-height:1em;margin:8px 0 0}`;document.head.appendChild(st);})();
