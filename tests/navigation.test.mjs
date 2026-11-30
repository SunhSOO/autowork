import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createNavigation, parseRoute, routeFor} from '../static/navigation.mjs';

function browser() {
 const entries=[{url:'#/projects',state:null}];let pos=0,handler;
 const win={location:{hash:entries[0].url},addEventListener:(name,fn)=>{handler=fn;}};
 win.history={get state(){return entries[pos].state;},replaceState(state,_,url){entries[pos]={state,url};win.location.hash=url;},pushState(state,_,url){entries.splice(pos+1);entries.push({state,url});pos++;win.location.hash=url;},go(delta){if(!entries[pos+delta])return;pos+=delta;win.location.hash=entries[pos].url;queueMicrotask(()=>handler({state:entries[pos].state}));}};
 return {win,entries};
}
const settle=()=>new Promise(resolve=>setTimeout(resolve,15));
test('back and forward restore screen without creating duplicate entries',async()=>{
 const {win,entries}=browser();const shown=[];let nav;
 nav=createNavigation({win,render:async route=>{shown.push(route);nav.sync(route);},canLeave:()=>true});
 nav.sync('#/projects');nav.sync('#/project/7/report?week=2026-10-12');nav.sync('#/account');nav.sync('#/account');
 assert.equal(entries.length,3);
 win.history.go(-1);await settle();assert.equal(shown.at(-1),'#/project/7/report?week=2026-10-12');
 win.history.go(-1);await settle();assert.equal(shown.at(-1),'#/projects');
 win.history.go(1);await settle();assert.equal(shown.at(-1),'#/project/7/report?week=2026-10-12');assert.equal(entries.length,3);
});
test('cancelled back preserves unsaved view, URL and future forward navigation',async()=>{
 const {win,entries}=browser();let allowed=false;const shown=[];
 const nav=createNavigation({win,render:async route=>shown.push(route),canLeave:()=>allowed});
 nav.sync('#/projects');nav.sync('#/project/7/report?week=2026-10-12');
 win.history.go(-1);await settle();assert.equal(win.location.hash,'#/project/7/report?week=2026-10-12');assert.equal(shown.length,0);assert.equal(entries.length,2);
 allowed=true;win.history.go(-1);await settle();assert.equal(shown.at(-1),'#/projects');
});
test('reloading keeps the existing history index',async()=>{
 const {win,entries}=browser();let nav=createNavigation({win,render:async()=>{},canLeave:()=>true});
 nav.sync('#/projects');nav.sync('#/account');
 const shown=[];nav=createNavigation({win,render:async r=>shown.push(r),canLeave:()=>true});nav.sync('#/account');
 assert.equal(entries.length,2);win.history.go(-1);await settle();assert.equal(shown.at(-1),'#/projects');
});
test('rapid traversals settle on the browser current entry',async()=>{
 const {win}=browser();const shown=[];let nav;
 nav=createNavigation({win,canLeave:()=>true,render:async r=>{await settle();shown.push(r);nav.sync(r);}});
 nav.sync('#/projects');nav.sync('#/account');nav.sync('#/users');
 win.history.go(-1);await new Promise(r=>setTimeout(r,1));win.history.go(-1);await settle();await settle();await settle();
 assert.equal(win.location.hash,'#/projects');assert.equal(shown.at(-1),'#/projects');
});
test('route restores project, tab, week and report filters',()=>{
 const state={view:'project',project:{id:7},tab:'guidelines',week:'2026-10-12'};
 assert.deepEqual(parseRoute(routeFor(state)),{view:'project',id:7,tab:'guidelines',week:'2026-10-12'});
 assert.deepEqual(parseRoute(routeFor({view:'reporting',week:'2026-10-12',reportTeam:'SI팀',reportPerson:'4'})),{view:'reporting',week:'2026-10-12',team:'SI팀',person:'4'});
 assert.deepEqual(parseRoute('#/project/7/report?week=2026-02-30'),{view:'project',id:7,tab:'report',week:''});
 assert.deepEqual(parseRoute('#/unknown'),{view:'projects'});
});
