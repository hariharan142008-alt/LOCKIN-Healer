const kind=new URLSearchParams(location.search).get('limit');
const $=id=>document.getElementById(id);
const notes=['Notice where your attention rests. You can gently bring it back.','One small choice can make room for the rest of your day.','Pause, breathe, and choose the next thing with care.'];
$('quote').textContent=notes[new Date().getDate()%notes.length];
$('back').addEventListener('click',()=>history.length>1?history.back():window.close());
async function status(){return chrome.runtime.sendMessage({type:'status'}).catch(()=>({}));}
async function init(){
  const state=await status();
  if(kind==='commitment'){
    $('heading').textContent='Your 21-day commitment'; $('limit-message').textContent='This social site is paused during your commitment.';
    $('footnote').textContent='An emergency stop is available in the H² notebook.'; $('breathe').hidden=false;
    $('study-time').textContent=state.commitmentEnd ? 'Ends '+new Date(state.commitmentEnd).toLocaleString() : 'Commitment ended. You can return to the site.';
  } else if(kind==='study'){
    $('heading').textContent='Your study time ✎';$('limit-message').textContent='This site is paused during your study session.';
    $('back').textContent='Return to work';$('breathe').hidden=false;$('urge').hidden=false;$('footnote').textContent='A gentle pause · Study ends automatically.';
    const tick=async()=>{const s=await status(); const secs=Math.max(0,Math.ceil(((s.studyEnd||0)-Date.now())/1000)); $('study-time').textContent=secs?`${Math.floor(secs/60)}:${String(secs%60).padStart(2,'0')} remaining`:'Study session ended. You can return to the site.';};
    await tick();setInterval(tick,1000);
  } else if(kind==='friction'){
    $('heading').textContent='Take a moment ✎';$('limit-message').textContent='Did you choose this, or is this habit?';$('hint').textContent='A brief pause can help you choose your next step.';
    $('continue').hidden=false;$('start-study').hidden=false;$('footnote').textContent='This pause is optional and can be turned off in Settings.';
    const deadline=state.pauseUntil || Date.now()+5000;
    const tick=()=>{const secs=Math.max(0,Math.ceil((deadline-Date.now())/1000));$('continue').disabled=secs>0;$('continue').textContent=secs?`Continue in ${secs}s`:'Continue';};tick();setInterval(tick,250);
  } else $('limit-message').textContent=kind==='netflix'?'You’ve reached your 45-minute Netflix limit for today.':'You’ve reached your five-minute social media limit for today.';
}
$('continue').addEventListener('click',async()=>{const result=await chrome.runtime.sendMessage({type:'continue'}).catch(()=>({ok:false}));if(!result?.ok)$('feedback').textContent=result?.error||'Unable to continue. Open the site again.';});
$('start-study').addEventListener('click',async()=>{const result=await chrome.runtime.sendMessage({type:'study_start'}).catch(()=>({ok:false}));$('feedback').textContent=result?.ok?'Study started for 25 minutes.':result?.error||'Open the LOCKIN companion to start Study.';});
$('breathe').addEventListener('click',async()=>{const result=await chrome.runtime.sendMessage({type:'breathe60'}).catch(()=>({ok:false}));$('feedback').textContent=result?.ok?'The companion will open a short breathing pause.':result?.error||'Open the LOCKIN companion first.';});
$('urge').addEventListener('click',async()=>{const result=await chrome.runtime.sendMessage({type:'urge',category:'entertainment'}).catch(()=>({ok:false}));$('feedback').textContent=result?.ok?'Noted. Take the next moment at your own pace.':result?.error||'Could not save the note.';if(result?.ok)$('urge').disabled=true;});
$('offline').addEventListener('click', async () => {
  const result = await chrome.runtime.sendMessage({type: 'open_support'}).catch(() => ({ok: false}));
  $('feedback').textContent = result?.ok
    ? 'Requested Healer. If it does not open, click Healer under the desktop brain.'
    : 'Open H² LOCKIN on your desktop and choose Healer.';
});
init();
