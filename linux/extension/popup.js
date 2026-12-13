function fmt(ms) { const s = Math.floor(Math.max(0,ms)/1000); return `${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`; }
function dayKey() { const d=new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; }
async function render() {
  await chrome.runtime.sendMessage({type:'refresh'}).catch(()=>{});
  const s = await chrome.storage.local.get(['day','used','socialUsed','netflixUsed','active','started']);
  let social = s.day === dayKey() ? (s.socialUsed ?? s.used ?? 0) : 0;
  let netflix = s.day === dayKey() ? (s.netflixUsed ?? 0) : 0;
  if (s.day === dayKey() && s.active && s.started) {
    const extra = Math.min(1000,Math.max(0,Date.now()-s.started));
    if (s.active === 'Netflix') netflix += extra; else social += extra;
  }
  document.getElementById('used').textContent=fmt(social)+' used';
  document.getElementById('remaining').textContent=fmt(300000-social)+' left today';
  document.getElementById('netflix').textContent=fmt(netflix)+' used · '+fmt(2700000-netflix)+' left';
  const session=await chrome.runtime.sendMessage({type:'status'}).catch(()=>({}));
  const remainingStudy=Math.max(0,Math.ceil(((session.studyEnd||0)-Date.now())/1000));
  const study=document.getElementById('study-status'); study.hidden=!remainingStudy;
  study.textContent=remainingStudy?'Study · '+Math.floor(remainingStudy/60)+':'+String(remainingStudy%60).padStart(2,'0')+' remaining':'';
  document.getElementById('active').textContent=s.active ? 'Tracking: '+s.active : 'No tracked page active';
  document.getElementById('social-progress').style.width = Math.min(100, social / 300000 * 100) + '%';
  document.getElementById('netflix-progress').style.width = Math.min(100, netflix / 2700000 * 100) + '%';
}
render(); setInterval(render,2000);
