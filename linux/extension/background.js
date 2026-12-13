const SOCIAL_LIMIT = 300000, NETFLIX_LIMIT = 2700000, HOST = 'com.lockin.focus';
const SOCIAL = {'instagram.com':'Instagram','youtube.com':'YouTube','youtu.be':'YouTube','tiktok.com':'TikTok','reddit.com':'Reddit','facebook.com':'Facebook','x.com':'X','twitter.com':'X','snapchat.com':'Snapchat'};
const DEFAULT_EXTRA = ['primevideo.com','hotstar.com','disneyplus.com','twitch.tv','steampowered.com','epicgames.com','roblox.com'];
const BASE = [...Object.keys(SOCIAL),'netflix.com'];
let policy = {commitmentEnd:0,studyEnd:0,domains:DEFAULT_EXTRA,friction:true,lateHour:22}, queue=Promise.resolve(), timer, port, nextRequest=0;
const pendingUrls = new Map(), pauseUntil = new Map(), waiting = new Map(); // Ephemeral only: never persisted or put on an extension page URL.
const domainOf = url => { try { const u=new URL(url); return ['http:','https:'].includes(u.protocol) ? u.hostname.toLowerCase() : ''; } catch (_) { return ''; } };
const matches = (host,domains) => domains.some(d=>host===d || host.endsWith('.'+d));
const allDomains = () => [...new Set([...BASE,...(policy.domains || DEFAULT_EXTRA)])].filter(x=>/^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(x));
const tracked = url => { const host=domainOf(url); for(const [d,name] of Object.entries(SOCIAL)) if(matches(host,[d])) return name; return matches(host,['netflix.com'])?'Netflix':null; };
const category = name => name==='Netflix'?'netflix':name?'social':null;
const dayKey = () => { const d=new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; };
const commitmentActive=()=>Number(policy.commitmentEnd)>Date.now();
const socialDomains=()=>Object.keys(SOCIAL);
const studyActive=()=>Number(policy.studyEnd)>Date.now();
function enqueue(fn=update) { queue=queue.then(fn,fn).catch(e=>console.error('LOCKIN',e)); return queue; }
function connect() {
  if(port)return;
  try {
    port=chrome.runtime.connectNative(HOST);
    port.onMessage.addListener(message=>{
      if(message?.type==='policy') enqueue(()=>applyPolicy(message.policy));
      if(message?.type==='ack' && waiting.has(message.requestId)){waiting.get(message.requestId)(message);waiting.delete(message.requestId);}
    });
    port.onDisconnect.addListener(()=>{ void chrome.runtime.lastError; port=null; for(const resolve of waiting.values()) resolve({ok:false,error:'Companion connection unavailable.'}); waiting.clear(); });
  } catch(_){port=null;}
}
function nativeRequest(type,extra={}) {
  connect();
  if(!port)return Promise.resolve({ok:false,error:'Companion connection unavailable.'});
  return new Promise(resolve=>{
    const requestId=++nextRequest; waiting.set(requestId,resolve);
    try {port.postMessage({type,requestId,...extra});} catch(_){waiting.delete(requestId);resolve({ok:false,error:'Companion connection unavailable.'});}
    setTimeout(()=>{if(waiting.has(requestId)){waiting.delete(requestId);resolve({ok:false,error:'Companion did not respond.'});}},4000);
  });
}
async function applyPolicy(next){
  if(!next || !Number.isFinite(Number(next.studyEnd)))return;
  policy={...policy,...next};
  await chrome.storage.local.set({lockinPolicy:policy});
  await syncRules();
  if(studyActive()||commitmentActive())await redirectOpenEntertainment();
  await update();
}
async function syncRules(){
  const domains=allDomains();
  const previous=await chrome.declarativeNetRequest.getDynamicRules();
  const addRules=[];
  if(commitmentActive()) addRules.push({id:102,priority:200,action:{type:'redirect',redirect:{url:chrome.runtime.getURL('blocked.html?limit=commitment')}},condition:{requestDomains:socialDomains(),resourceTypes:['main_frame']}});
  if(studyActive()) addRules.push({id:100,priority:100,action:{type:'redirect',redirect:{url:chrome.runtime.getURL('blocked.html?limit=study')}},condition:{requestDomains:domains,resourceTypes:['main_frame']}});
  else if(policy.friction) addRules.push({id:101,priority:1,action:{type:'redirect',redirect:{url:chrome.runtime.getURL('blocked.html?limit=friction')}},condition:{requestDomains:domains,resourceTypes:['main_frame']}});
  await chrome.declarativeNetRequest.updateDynamicRules({removeRuleIds:previous.filter(x=>x.id===100||x.id===101||x.id===102).map(x=>x.id),addRules});
  if(studyActive()||commitmentActive()) {
    pendingUrls.clear(); pauseUntil.clear();
    const permits=await chrome.declarativeNetRequest.getSessionRules();
    if(permits.length)await chrome.declarativeNetRequest.updateSessionRules({removeRuleIds:permits.filter(x=>x.id>=100000).map(x=>x.id)});
  }
}
async function redirectOpenEntertainment(){
  const tabs=await chrome.tabs.query({});
  for(const tab of tabs){
    const host=domainOf(tab.url||'');
    const kind=commitmentActive() && matches(host,socialDomains())?'commitment':studyActive() && matches(host,allDomains())?'study':null;
    if(tab.id!=null && kind) {
      await chrome.tabs.update(tab.id,{url:chrome.runtime.getURL('blocked.html?limit='+kind)}).catch(()=>{});
    }
  }
}
async function update(){
  clearTimeout(timer);
  const now=Date.now(),day=dayKey();
  const data=await chrome.storage.local.get(['day','used','socialUsed','netflixUsed','active','started']);
  let socialUsed=data.day===day?(data.socialUsed??data.used??0):0, netflixUsed=data.day===day?(data.netflixUsed??0):0;
  if(data.day===day && data.active && data.started){const elapsed=Math.max(0,Math.min(now-data.started,35000)); if(category(data.active)==='netflix')netflixUsed+=elapsed;else socialUsed+=elapsed;}
  socialUsed=Math.min(socialUsed,SOCIAL_LIMIT); netflixUsed=Math.min(netflixUsed,NETFLIX_LIMIT);
  let active=null,tab=null;
  try {
    const idle=await chrome.idle.queryState(60), win=await chrome.windows.getLastFocused();
    if(win.focused && idle!=='locked'){
      tab=(await chrome.tabs.query({active:true,windowId:win.id}))[0]; const candidate=tracked(tab?.url||'');
      if(idle==='active'||(idle==='idle'&&candidate==='Netflix'&&tab?.audible))active=candidate;
    }
  } catch(_){}
  const kind=category(active);
  if(kind && (kind==='netflix'?netflixUsed>=NETFLIX_LIMIT:socialUsed>=SOCIAL_LIMIT) && tab?.id!=null){
    active=null;
    await chrome.tabs.update(tab.id,{url:chrome.runtime.getURL('blocked.html?limit='+kind)}).catch(()=>{});
  }
  const state={type:'state',day,used:socialUsed,socialUsed,netflixUsed,active,started:now,updated:now,limit:SOCIAL_LIMIT,netflixLimit:NETFLIX_LIMIT};
  await chrome.storage.local.set(state);connect();try{port?.postMessage(state);}catch(_){port=null;}
  if(policy.commitmentEnd && !commitmentActive()){policy.commitmentEnd=0;await chrome.storage.local.set({lockinPolicy:policy});await syncRules();}
  if(policy.studyEnd && !studyActive()){policy.studyEnd=0;await chrome.storage.local.set({lockinPolicy:policy});await syncRules();}
  if(active||studyActive()) timer=setTimeout(()=>enqueue(),Math.max(250,Math.min(1000,studyActive()?policy.studyEnd-now:Infinity, active?(category(active)==='netflix'?NETFLIX_LIMIT-netflixUsed:SOCIAL_LIMIT-socialUsed):Infinity)));
}
async function continueFromPause(tabId){
  if(studyActive())return {ok:false,error:'Study session is active.'};
  if(Date.now() < (pauseUntil.get(tabId)||0))return {ok:false,error:'Please wait until the pause ends.'};
  const url=pendingUrls.get(tabId), host=domainOf(url||'');
  if(commitmentActive() && matches(host,socialDomains()))return {ok:false,error:'The 21-day commitment is active.'};
  if(!url || !matches(host,allDomains()))return {ok:false,error:'The page address is no longer available. Open the site again to continue.'};
  const data=await chrome.storage.local.get(['day','socialUsed','netflixUsed']);
  const trackedName=tracked(url), kind=category(trackedName);
  if(data.day===dayKey() && ((kind==='social' && (data.socialUsed||0)>=SOCIAL_LIMIT)||(kind==='netflix' && (data.netflixUsed||0)>=NETFLIX_LIMIT)))return {ok:false,error:'Today’s limit has already been reached.'};
  const ruleId=100000+tabId;
  await chrome.declarativeNetRequest.updateSessionRules({removeRuleIds:[ruleId],addRules:[{id:ruleId,priority:10,action:{type:'allow'},condition:{tabIds:[tabId],requestDomains:[host],resourceTypes:['main_frame']}}]});
  await chrome.tabs.update(tabId,{url}); pendingUrls.delete(tabId); return {ok:true};
}
chrome.webNavigation.onBeforeNavigate.addListener(details=>{
  if(details.frameId===0 && !studyActive() && policy.friction && matches(domainOf(details.url),allDomains())){
    pendingUrls.set(details.tabId,details.url);
    const hours=new Date().getHours();
    const delay=Math.min(10,5+(Number(policy.activeMinutes)>=90?2:0)+(hours>=Number(policy.lateHour||22)?3:0));
    pauseUntil.set(details.tabId,Date.now()+delay*1000);
  }
});
chrome.tabs.onActivated.addListener(()=>enqueue());
chrome.tabs.onUpdated.addListener((id,change)=>{
  if(change.url && !matches(domainOf(change.url),allDomains())) {
    if(!change.url.startsWith(chrome.runtime.getURL('blocked.html?limit=friction'))) { pendingUrls.delete(id); pauseUntil.delete(id); }
    chrome.declarativeNetRequest.updateSessionRules({removeRuleIds:[100000+id]}).catch(()=>{});
  }
  if(change.url && ((studyActive() && matches(domainOf(change.url),allDomains()))||(commitmentActive() && matches(domainOf(change.url),socialDomains())))) enqueue(async()=>{
    const kind=commitmentActive() && matches(domainOf(change.url),socialDomains())?'commitment':'study';
    await chrome.tabs.update(id,{url:chrome.runtime.getURL('blocked.html?limit='+kind)}).catch(()=>{});
    await update();
  });
  else if(change.url || change.status==='complete')enqueue();
});
chrome.tabs.onRemoved.addListener(id=>{pendingUrls.delete(id);pauseUntil.delete(id);chrome.declarativeNetRequest.updateSessionRules({removeRuleIds:[100000+id]}).catch(()=>{});enqueue();});
chrome.windows.onFocusChanged.addListener(()=>enqueue());chrome.idle.setDetectionInterval(60);chrome.idle.onStateChanged.addListener(()=>enqueue());
chrome.alarms.onAlarm.addListener(a=>{if(a.name==='checkpoint')enqueue();});
chrome.runtime.onInstalled.addListener(async()=>{await chrome.alarms.create('checkpoint',{periodInMinutes:0.5});enqueue(syncRules);});
chrome.runtime.onStartup.addListener(()=>enqueue(async()=>{await syncRules();await update();}));
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(message?.type==='refresh'){enqueue().then(()=>reply({ok:true}));return true;}
  if(message?.type==='status'){reply({commitmentEnd:policy.commitmentEnd,studyEnd:policy.studyEnd,friction:policy.friction,lateHour:policy.lateHour,pauseUntil:pauseUntil.get(sender.tab?.id)||0,hasDestination:pendingUrls.has(sender.tab?.id)});return;}
  if(message?.type==='continue'){continueFromPause(sender.tab?.id).then(reply).catch(e=>reply({ok:false,error:String(e)}));return true;}
  if(['urge','study_start','breathe60','open_support'].includes(message?.type)){nativeRequest(message.type,{category:message.category}).then(reply);return true;}
});
enqueue(async()=>{const saved=await chrome.storage.local.get('lockinPolicy');if(saved.lockinPolicy)policy={...policy,...saved.lockinPolicy};await chrome.alarms.create('checkpoint',{periodInMinutes:0.5});await syncRules();connect();if(studyActive()||commitmentActive())await redirectOpenEntertainment();await update();});
