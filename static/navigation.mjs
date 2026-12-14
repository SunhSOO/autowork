// Only navigation identifiers go into browser history, never report contents or keys.
export function routeFor(s) {
 if(s.view==='project')return `#/project/${s.project.id}/${s.tab}?${new URLSearchParams({week:s.week})}`;
 if(s.view==='summary')return `#/summary/${s.summary.id}`;
 if(s.view==='reporting')return '#/reporting?'+new URLSearchParams({week:s.week,team:s.reportTeam||'',person:s.reportPerson||''});
 return '#/'+(['account','users','forms'].includes(s.view)?s.view:'projects');
}
export function parseRoute(hash) {
 const [path,query='']=hash.replace(/^#/, '').split('?');const q=new URLSearchParams(query);
 const value=q.get('week')||'',date=new Date(value+'T00:00:00Z');
 const week=/^\d{4}-\d{2}-\d{2}$/.test(value)&&!isNaN(date)&&date.toISOString().slice(0,10)===value&&date.getUTCDay()===1?value:'';
 let match=path.match(/^\/project\/([1-9]\d*)\/(report|guidelines|review)$/);
 if(match)return {view:'project',id:Number(match[1]),tab:match[2],week};
 match=path.match(/^\/summary\/([1-9]\d*)$/);
 if(match)return {view:'summary',id:Number(match[1])};
 if(path==='/reporting')return {view:'reporting',week,team:['SI팀','AI개발팀'].includes(q.get('team'))?q.get('team'):'',person:/^[1-9]\d*$/.test(q.get('person')||'')?q.get('person'):''};
 const code=q.get('code')||'';
 if(path==='/forms'&&/^[0-9A-Za-z][0-9A-Za-z-]{0,11}$/.test(code))return {view:'forms',code};
 return {view:['/account','/users','/forms'].includes(path)?path.slice(1):'projects'};
}
export function createNavigation({win,render,canLeave,onError=()=>{},onBusy=()=>{}}) {
 const valid=s=>s?.gailabNavigation===1&&Number.isInteger(s.index)&&s.index>=0;
 let index=valid(win.history.state)?win.history.state.index:0;
 let current=win.location.hash,initialized=false,restoring=false,rendered=null,returning=false;
 let queue=Promise.resolve();
 const state=()=>({gailabNavigation:1,index});
 function sync(url) {
  if(restoring){rendered=url;return;}
  if(!initialized){initialized=true;current=url;win.history.replaceState(state(),'',url);return;}
  if(url===current)return;
  current=url;index++;win.history.pushState(state(),'',url);
 }
 win.addEventListener('popstate',event=>{
  const target=event.state, url=win.location.hash;
  if(!valid(target))return;
  if(returning&&target.index===index){returning=false;onBusy(false);return;}
  queue=queue.then(async()=>{
   if(win.history.state?.index!==target.index||win.location.hash!==url)return;
   if(!canLeave()){
    returning=true;onBusy(true);win.history.go(index-target.index);return;
   }
   restoring=true;rendered=null;onBusy(true);
   try {
    await render(url);
    if(win.history.state?.index===target.index&&win.location.hash===url){
     index=target.index;current=rendered||url;win.history.replaceState(state(),'',current);
    }
   } catch(error) {
    onError(error);
    if(win.history.state?.index===target.index){returning=true;win.history.go(index-target.index);}
   } finally {restoring=false;if(!returning)onBusy(false);}
  });
 });
 return {sync,get busy(){return restoring||returning;}};
}
