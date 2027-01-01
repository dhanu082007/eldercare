async function refreshCare(id){
  const box=document.getElementById('alert-list'); if(!box)return;
  try{
    const r=await fetch(`/api/alerts/${id}`); const data=await r.json();
    const alerts=data.alerts||[];
    document.getElementById('alert-summary').textContent=alerts.length?`${alerts.length} item(s) are more than 30 minutes overdue.`:'No overdue confirmations at this time.';
    box.innerHTML=alerts.map(a=>`<div class="alert-row"><b>${escapeHtml(a.name)}</b><span>${escapeHtml(a.message)}</span></div>`).join('');
    // Keep inventory counts and low-stock warnings current while the family dashboard is open.
    const statusResponse=await fetch(`/api/patient/${id}/status`);
    if(statusResponse.ok){
      const statusData=await statusResponse.json();
      (statusData.items||[]).filter(item=>item.type==='medicine').forEach(item=>{
        const count=document.querySelector(`[data-stock-count="${item.id}"]`);
        const card=document.querySelector(`[data-medicine-stock-card="${item.id}"]`);
        if(!count||!card)return;
        const stock=Math.max(0,Number(item.stock_remaining)||0);
        count.textContent=String(stock);
        card.classList.toggle('stock-low',stock<=4);
        let warning=card.querySelector('.stock-warning');
        if(stock<=4){
          if(!warning){warning=document.createElement('span');warning.className='stock-warning';warning.dataset.stockWarning=String(item.id);count.insertAdjacentElement('afterend',warning);}
          warning.textContent=stock===0?'⚠ Out of stock — please restock':'⚠ Low stock — please restock';
        }else if(warning){warning.remove();}
      });
    }
    if(alerts.length && 'Notification' in window && Notification.permission==='granted'){
      // Avoid repeatedly prompting; notification is a visual reminder on this signed-in dashboard.
      if(!window._alertShown){new Notification('ElderCare reminder',{body:alerts[0].message});window._alertShown=true;}
    }
  }catch(e){document.getElementById('alert-summary').textContent='Unable to refresh status. Check your connection.';}
}
async function loadWeekly(id){
  try{const r=await fetch(`/api/patient/${id}/weekly`);const d=await r.json();
    document.getElementById('weekly-percent').textContent=d.percentage+'%';
    document.getElementById('weekly-bar').style.width=d.percentage+'%';
    document.getElementById('weekly-caption').textContent=`${d.confirmed} confirmations recorded in the last 7 days.`;
  }catch(e){}
}
async function confirmTask(btn){
  btn.disabled=true;
  try{
    const r=await fetch('/confirm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
      patient_id:Number(btn.dataset.patient),item_type:btn.dataset.type,item_id:Number(btn.dataset.id)})});
    const d=await r.json(); if(!r.ok)throw new Error(d.error||'Could not save confirmation');
    btn.textContent=d.status;btn.classList.add('done');
    if(typeof checkPatientReminders==='function') checkPatientReminders();
  }catch(e){alert(e.message);btn.disabled=false;}
}
async function showEmergency(id){
  const box=document.getElementById('emergency-contacts');
  try{
    const r=await fetch(`/api/emergency/${id}`,{method:'POST'});const d=await r.json();
    box.innerHTML=(d.contacts||[]).filter(c=>c.phone).map(c=>`<p><b>${escapeHtml(c.name)}</b>: <a class="call-link" href="tel:${encodeURIComponent(c.phone)}">Call ${escapeHtml(c.phone)}</a></p>`).join('') || '<p>No emergency phone numbers have been added. Ask family to update the profile.</p>';
  }catch(e){box.textContent='Unable to load emergency contacts.';}
}
function escapeHtml(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
if('Notification' in window && Notification.permission==='default'){
  // Permission is requested only after user interaction, not automatically.
  document.addEventListener('click',function ask(){Notification.requestPermission();document.removeEventListener('click',ask);},{once:true});
}

// Patient-side scheduled alarms. The patient page must remain open; browsers may
// require one tap before sound can play, so the first interaction unlocks audio.
let patientReminderTimer=null;
let patientAlarmAudio=null;
const activePatientAlarms=new Set();
const notifiedPatientTasks=new Set();

function unlockPatientAlarmAudio(){
  try{
    const AudioCtx=window.AudioContext||window.webkitAudioContext;
    if(AudioCtx){
      if(!patientAlarmAudio) patientAlarmAudio=new AudioCtx();
      if(patientAlarmAudio.state==='suspended') patientAlarmAudio.resume();
      if(activePatientAlarms.size) beepPatientAlarm();
    }
  }catch(e){}
}
function beepPatientAlarm(){
  if(!patientAlarmAudio || patientAlarmAudio.state!=='running') return;
  try{
    const oscillator=patientAlarmAudio.createOscillator();
    const gain=patientAlarmAudio.createGain();
    oscillator.type='sine'; oscillator.frequency.value=880;
    gain.gain.setValueAtTime(0.0001,patientAlarmAudio.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.18,patientAlarmAudio.currentTime+0.03);
    gain.gain.exponentialRampToValueAtTime(0.0001,patientAlarmAudio.currentTime+0.45);
    oscillator.connect(gain); gain.connect(patientAlarmAudio.destination);
    oscillator.start(); oscillator.stop(patientAlarmAudio.currentTime+0.46);
  }catch(e){}
}
function syncPatientAlarmSound(){
  if(activePatientAlarms.size){
    unlockPatientAlarmAudio();
    if(patientAlarmAudio && patientAlarmAudio.state==='running') beepPatientAlarm();
  }
}
async function checkPatientReminders(id){
  try{
    const r=await fetch(`/api/patient/${id}/status`); const d=await r.json();
    if(!r.ok) return;
    const now=new Date();
    const currentMinutes=now.getHours()*60+now.getMinutes();
    const activeNow=new Set();
    (d.items||[]).forEach(item=>{
      const [hours,minutes]=String(item.time||'').split(':').map(Number);
      if(!Number.isFinite(hours)||!Number.isFinite(minutes)) return;
      const dueMinutes=hours*60+minutes;
      const key=`${item.type}-${item.id}-${now.getFullYear()}-${now.getMonth()}-${now.getDate()}`;
      const completed=item.status==='Taken'||item.status==='Completed';
      if(!completed && currentMinutes>=dueMinutes){
        activeNow.add(key);
        if(!notifiedPatientTasks.has(key)){
          notifiedPatientTasks.add(key);
          const label=item.type==='medicine'?'Medicine reminder':'Meal reminder';
          const msg=`It is time for ${item.name}, scheduled at ${item.time}. Please confirm when completed.`;
          const banner=document.getElementById('patient-reminder-banner');
          if(banner){banner.hidden=false;banner.textContent=msg;}
          if('Notification' in window && Notification.permission==='granted'){
            try{new Notification(label,{body:msg,tag:key,requireInteraction:true});}catch(e){}
          }
        }
      }
    });
    activePatientAlarms.clear();
    activeNow.forEach(key=>activePatientAlarms.add(key));
    if(activePatientAlarms.size) syncPatientAlarmSound();
  }catch(e){}
}
function startPatientReminders(id){
  document.addEventListener('pointerdown',unlockPatientAlarmAudio,{passive:true});
  document.addEventListener('keydown',unlockPatientAlarmAudio);
  if(patientReminderTimer) clearInterval(patientReminderTimer);
  checkPatientReminders(id);
  patientReminderTimer=setInterval(()=>checkPatientReminders(id),15000);
  // Repeat a short audible alert while any scheduled item remains unconfirmed.
  setInterval(()=>{if(activePatientAlarms.size) syncPatientAlarmSound();},2200);
}
