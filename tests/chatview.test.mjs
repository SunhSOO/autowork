// 대화창 답 보기(automation/chatview.js, 3.2.0): 문단·표·주의 상자·근거 칩, HTML 막기, 「새로 온 일」 카드.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function load(extra={}){
  const src=readFileSync(new URL('../automation/chatview.js',import.meta.url),'utf8');
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const ctx={esc,document:{createElement:()=>({}),head:{appendChild(){}}},localStorage:(()=>{const m=new Map();return {getItem:k=>m.has(k)?m.get(k):null,setItem:(k,v)=>m.set(k,String(v))};})(),
    cxNoteName:n=>n.replace(/\.txt$/,''),CHAT:{msgs:[]},drawChat(){},...extra};
  vm.createContext(ctx);vm.runInContext(src+';this.cxRender=cxRender;this.cxCardsHtml=cxCardsHtml;this.cxDigest=cxDigest;',ctx);
  return ctx;
}
test('이어진 줄은 한 문단, 빈 줄이면 다음 문단',()=>{
  const {cxRender}=load();
  assert.equal(cxRender('첫 줄\n둘째 줄\n\n새 문단'),'<p>첫 줄<br>둘째 줄</p><p>새 문단</p>');
});
test('소제목·목록(안쪽 목록, 시작 번호)·표·인용·주의 상자',()=>{
  const {cxRender}=load();
  const h=cxRender('### 결론\n1. 첫째\n   - 안쪽\n2. 둘째\n사이 글\n3. 셋째');
  assert.ok(h.startsWith('<h3>결론</h3><ol><li>첫째<ul><li>안쪽</li></ul></li><li>둘째</li></ol><p>사이 글</p><ol start="3"><li>셋째</li></ol>'),h);
  const t=cxRender('| 작업 | 담당 |\n|---|---|\n| 아주 긴 작업 이름이 들어가는 칸입니다 | 이봄 |');
  assert.equal(t,'<div class="tw"><table><thead><tr><th>작업</th><th>담당</th></tr></thead><tbody><tr><td>아주 긴 작업 이름이 들어가는 칸입니다</td><td class="nw">이봄</td></tr></tbody></table></div>');
  assert.equal(cxRender('> ⚠ 기한이 지났어요'),'<div class="cx-warn"><p>기한이 지났어요</p></div>');
  assert.equal(cxRender('> 인용 한 줄\n> 둘째 줄'),'<blockquote><p>인용 한 줄<br>둘째 줄</p></blockquote>');
  assert.equal(cxRender('---'),'<hr>');
});
test('코드·링크·근거 칩, AI 답에 섞인 HTML 은 실행되지 않는다',()=>{
  const {cxRender}=load();
  assert.equal(cxRender('```\n<b>그대로</b>\n```\n뒤'),'<pre><code>&lt;b&gt;그대로&lt;/b&gt;</code></pre><p>뒤</p>');
  assert.equal(cxRender('```\n오는 중'),'<pre><code>오는 중</code></pre>');
  const l=cxRender('[밖](https://example.com) [받기](/automation/download?p=a&rel=b) [나쁜](javascript:alert(1)) <script>x</script>');
  assert.match(l,/<a href="https:\/\/example.com" target="_blank" rel="noopener">밖<\/a>/);
  assert.match(l,/<a href="\/automation\/download\?p=a&amp;rel=b">받기<\/a>/);
  assert.ok(!l.includes('href="javascript')&&!l.includes('<script>')&&l.includes('&lt;script&gt;'));
  const c=cxRender('근거 [[회의록.txt]] 예요 **굵게** `코드`');
  assert.match(c,/<span class="pill src" data-n="회의록.txt" title="회의록.txt" onclick="viewNote\('auto',this.dataset.n\)">회의록<\/span>/);
  assert.match(c,/<strong>굵게<\/strong>/);assert.match(c,/<code>코드<\/code>/);
});
test('새로 온 일은 짧은 인사 + 카드(업무 지시 → 메일 → 끝난 일)',()=>{
  const ctx=load({CXNOTES:[
    {kind:'task',label:'맡긴 일 끝남',title:'위험 정리',at:3,agent:'일정 담당',project:'정수장',task_id:7,result:'둘 다 괜찮아요.\n### 남은 문제\n- 도면 지연'},
    {kind:'mail',label:'메일',title:'센서 위치 협의 — 발주처',at:2,detail:{from:'발주처',project:'정수장',status:'unassigned',summary:'2곳 미뤄 달래요',todos:['일정표 보내기'],claims:[],with:[],teams:[]}},
    {kind:'order',label:'업무 지시',title:'설계 검토',at:1,detail:{to_me:true,title:'설계 검토',from:'관리자',project:'정수장',due:'12-18',request:'금요일까지 공유'}}]});
  ctx.cxDigest();
  const m=ctx.CHAT.msgs[0];
  assert.match(m.intro,/새로 온 일이 3건 있어요/);
  assert.equal(m.cards.map(c=>c.tag).join(','),'업무 지시,메일,끝났어요');
  assert.equal(m.cards[2].task,7);assert.match(m.cards[1].note,/어느 프로젝트인지 몰라요/);
  const html=ctx.cxCardsHtml(m.cards);
  assert.match(html,/class="cxc warn"/);assert.match(html,/<h3>남은 문제<\/h3>/);
  assert.match(m.text,/\[업무 지시\] 설계 검토/);   // 복사할 때는 줄글
  ctx.cxDigest();assert.equal(ctx.CHAT.msgs.length,1);   // 이미 정리한 알림은 다시 정리하지 않는다
});
