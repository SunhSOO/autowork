// 일봄 화면(/automation/) 아래쪽의 작은 바닥글: © ㈜지아이랩 · 이용약관 · 개인정보 처리방침 · 버전.
// 처음 화면(#landing)은 다시 그려질 때마다 붙이고, 프로젝트 화면은 본문 아래에 한 번 붙인다. 대화 전용 창(?chat=solo)에는 붙이지 않는다.
(()=>{
  if(new URLSearchParams(location.search).get('chat')==='solo')return;
  let ver='';
  const html=()=>`© ㈜지아이랩 · <a href="/terms" target="_blank" rel="noopener">이용약관</a> · <a href="/privacy" target="_blank" rel="noopener">개인정보 처리방침</a><span class="sfver">${ver?' · 버전 '+ver:''}</span>`;
  const make=()=>{const f=document.createElement('footer');f.className='sitefoot';f.innerHTML=html();return f;};
  const st=document.createElement('style');
  st.textContent='.sitefoot{text-align:center;font-size:11.5px;color:#9c99a6;padding:18px 16px 26px}.mainwrap>.sitefoot{margin-top:auto}.sitefoot a{color:inherit;text-decoration:none}.sitefoot a:hover{text-decoration:underline}@media print{.sitefoot{display:none}}';
  document.head.appendChild(st);
  const landing=()=>{const body=document.querySelector('#landing .lbody');if(body&&!body.querySelector(':scope>.sitefoot'))body.appendChild(make());};
  const main=document.querySelector('.mainwrap');if(main&&!main.querySelector(':scope>.sitefoot'))main.appendChild(make());
  const box=document.getElementById('landing');
  if(box){new MutationObserver(landing).observe(box,{childList:true});landing();}
  fetch('/api/version').then(r=>r.ok?r.json():null).then(d=>{
    if(!d||!/^[\d.]+$/.test(d.version||''))return;ver=d.version;
    document.querySelectorAll('.sitefoot .sfver').forEach(s=>s.textContent=' · 버전 '+ver);
  }).catch(()=>{});
})();
