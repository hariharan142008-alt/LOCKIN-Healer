const vm=require('vm'),fs=require('fs'),assert=require('assert');
let clock=1000000,db={},rules=[],sessionRules=[],tabs=[{id:1,url:'https://www.youtube.com/watch?v=1',active:true},{id:2,url:'https://www.netflix.com/watch/123',active:false}],updated=[],native;
class Clock extends Date{constructor(...a){super(...(a.length?a:[clock]))}static now(){return clock}}
function event(){return {handler:null,addListener(fn){this.handler=fn}}}
const e={before:event(),activated:event(),updated:event(),removed:event(),focus:event(),idle:event(),installed:event(),startup:event(),alarm:event(),message:event()};
const chrome={runtime:{onInstalled:e.installed,onStartup:e.startup,onMessage:e.message,getURL:x=>'chrome-extension://id/'+x,connectNative(){native={onMessage:event(),onDisconnect:event(),postMessage(){}};return native;}},
  alarms:{onAlarm:e.alarm,create:async()=>{}}, webNavigation:{onBeforeNavigate:e.before},
  tabs:{onActivated:e.activated,onUpdated:e.updated,onRemoved:e.removed,query:async q=>q.active?tabs.filter(t=>t.active):tabs,update:async(id,o)=>{updated.push({id,...o});const tab=tabs.find(t=>t.id===id);if(tab)tab.url=o.url;}},
  windows:{onFocusChanged:e.focus,getLastFocused:async()=>({id:1,focused:true})},idle:{setDetectionInterval(){},onStateChanged:e.idle,queryState:async()=>'active'},
  storage:{local:{get:async()=>({...db}),set:async o=>Object.assign(db,o)}},
  declarativeNetRequest:{getDynamicRules:async()=>rules,updateDynamicRules:async o=>{rules=rules.filter(r=>!(o.removeRuleIds||[]).includes(r.id));rules.push(...(o.addRules||[]));},getSessionRules:async()=>sessionRules,updateSessionRules:async o=>{sessionRules=sessionRules.filter(r=>!(o.removeRuleIds||[]).includes(r.id));sessionRules.push(...(o.addRules||[]));}}};
const ctx=vm.createContext({chrome,URL,Date:Clock,console,setTimeout:()=>0,clearTimeout(){}});
vm.runInContext(fs.readFileSync('extension/background.js','utf8'),ctx);
(async()=>{
 await vm.runInContext('queue',ctx);
 assert(rules.find(r=>r.id===101),'friction rule installed');
 await vm.runInContext(`applyPolicy({studyEnd:${clock+25*60000},domains:['twitch.tv'],friction:true,lateHour:22})`,ctx);
 assert(rules.find(r=>r.id===100),'persistent study rule installed');assert(!rules.find(r=>r.id===101),'study supersedes friction');
 assert(updated.some(x=>x.id===1&&x.url.includes('limit=study')),'active entertainment redirected');
 assert(updated.some(x=>x.id===2&&x.url.includes('limit=study')),'background entertainment redirected');
 assert((await vm.runInContext('continueFromPause(1)',ctx)).ok===false,'study cannot use friction continue');
 const saved=JSON.stringify(db);assert(!saved.includes('youtube.com/watch?v=1'),'URLs not persisted');
 clock+=26*60000;await vm.runInContext('update()',ctx);assert(!rules.find(r=>r.id===100));assert(rules.find(r=>r.id===101),'friction restored after expiration');
 e.before.handler({frameId:0,tabId:1,url:'https://www.youtube.com/watch?v=2'});
 let result=await vm.runInContext('continueFromPause(1)',ctx);assert(!result.ok,'pause enforced by worker');
 clock+=11000;result=await vm.runInContext('continueFromPause(1)',ctx);assert(result.ok,'continue after pause');
 assert(sessionRules.some(r=>r.condition.tabIds[0]===1),'one-tab allow rule created');
 e.updated.handler(1,{url:'https://bank.example/'});await vm.runInContext('queue',ctx);assert(!sessionRules.length,'allow revoked after leaving site');
 tabs[0].url='https://instagram.com/reels/'; tabs[1].url='https://netflix.com/watch/123'; updated=[];
 await vm.runInContext(`applyPolicy({studyEnd:0,commitmentEnd:${clock+21*86400000},domains:['twitch.tv'],friction:true})`,ctx);
 assert(rules.find(r=>r.id===102 && r.condition.requestDomains.includes('instagram.com')),'commitment rule installed');
 assert(!rules.find(r=>r.id===102).condition.requestDomains.includes('netflix.com'),'Netflix keeps separate limit');
 assert(updated.some(x=>x.id===1&&x.url.includes('limit=commitment')),'open social tab redirected');
 assert(!updated.some(x=>x.id===2),'Netflix not redirected by commitment');
 clock+=21*86400000+1; await vm.runInContext('update()',ctx); assert(!rules.find(r=>r.id===102),'commitment rule expires');
 console.log('PASS: study active/background redirects, persistent rule, expiry, pause, continue and no saved URLs');
})().catch(e=>{console.error(e);process.exitCode=1});
