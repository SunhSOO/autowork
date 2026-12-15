// 메신저 화면(automation/messenger.js, 3.3.0): 메시지는 글자로만 넣고 https 링크와 같은 사이트 링크만 살린다.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function load(){
  const src=readFileSync(new URL('../automation/messenger.js',import.meta.url),'utf8');
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const ctx={esc,NAV_BADGE:{},NAV_SVG:{},V:{},TABNAME:{},FREE_TABS:new Set(),NAV_TAB_FEATURE:{},
    document:{createElement:()=>({}),head:{appendChild(){}},addEventListener(){}},setInterval(){},$:()=>null};
  vm.createContext(ctx);vm.runInContext(src+';this.msText=msText;this.MS=MS;this.msUnread=msUnread;',ctx);
  return ctx;
}
test('화면 목록에 메신저를 더한다(원래 함수는 바꾸지 않음)',()=>{
  const c=load();
  assert.equal(c.TABNAME.messenger,'메신저');assert.ok(c.FREE_TABS.has('messenger'));
  assert.equal(c.NAV_BADGE.messenger,'cntMsg');assert.equal(c.NAV_TAB_FEATURE.messenger,'messenger');assert.equal(typeof c.V.messenger,'function');
});
test('메시지 속 HTML 은 실행되지 않고 줄바꿈만 살린다',()=>{
  const {msText}=load();
  assert.equal(msText('<img src=x onerror=alert(1)>\n둘째 줄'),'&lt;img src=x onerror=alert(1)&gt;<br>둘째 줄');
});
test('https 와 같은 사이트 /automation/ 링크만 링크가 된다',()=>{
  const {msText}=load();
  assert.equal(msText('자료 https://ilbomi.com/a?x=1&y=2 보세요'),'자료 <a href="https://ilbomi.com/a?x=1&amp;y=2" target="_blank" rel="noopener">https://ilbomi.com/a?x=1&amp;y=2</a> 보세요');
  assert.equal(msText('javascript:alert(1) http://x.com'),'javascript:alert(1) http://x.com');
  assert.ok(msText('/automation/?s=messenger&id=3').startsWith('<a href="/automation/?s=messenger&amp;id=3"'));
  // 따옴표로 속성을 깨려는 링크도 글자로 남는다
  const h=msText('https://x.com/"onmouseover="alert(1)');
  assert.ok(!h.includes('"onmouseover'),h);
});
test('내 메시지의 안 읽은 사람 수: 나를 빼고 last_read 가 그 메시지보다 앞인 사람',()=>{
  const c=load();
  c.MS.me={id:1};c.MS.room={reads:{'1':10,'2':4,'3':12}};
  assert.equal(c.msUnread({id:10,mine:true,kind:'text'}),1);
  assert.equal(c.msUnread({id:13,mine:true,kind:'text'}),2);
  assert.equal(c.msUnread({id:13,mine:false,kind:'text'}),0);
});
