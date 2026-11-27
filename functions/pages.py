"""The four pages, served by the API Lambda. Plain HTML + JS, no build step.
Look: espresso and crema, Domine for headings, IBM Plex Sans for text,
JetBrains Mono for the AI's code (same as the slides)."""

import base64
import html

from common import CONFIG
from menu import VENUE

AT = f" · {html.escape(VENUE)}" if VENUE else ""   # " · <venue>" when menu.json names one

# Larissa Devs logo (1 KB), inlined so the pages stay one file with no extra request.
_LOGO_FILE = CONFIG / "larissa-devs.png"
LOGO_URI = ("data:image/png;base64," + base64.b64encode(_LOGO_FILE.read_bytes()).decode()
            if _LOGO_FILE.exists() else "")


def logo(size):
    if not LOGO_URI:
        return ""
    return (f'<img src="{LOGO_URI}" alt="Larissa Devs" width="{size}" height="{size}" '
            f'style="display:block;border-radius:12px;background:#fff;margin-bottom:12px">')


HEAD = """<!doctype html><html lang="el"><head><meta charset="utf-8">
<link rel="icon" href=\"""" + LOGO_URI + """">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Domine:wght@500;700&family=IBM+Plex+Sans:wght@400;600&family=JetBrains+Mono:wght@400&display=swap">
<style>
:root{--esp:#22170F;--crema:#F3EBDF;--card:#FBF7F1;--line:#E2D5C3;--ink:#22170F;--soft:#5C4A3D;
--accent:#A85A12;--hot:#D9822B;--ok:#2F6B45;--bad:#9B2C1F}
*{box-sizing:border-box}
body{margin:0;background:var(--crema);color:var(--ink);font:17px/1.5 'IBM Plex Sans',Arial,sans-serif;
padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
h1,h2{font-family:Domine,Georgia,serif;line-height:1.15;margin:0}
.wrap{max-width:560px;margin:0 auto;padding:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-top:16px}
button{font:600 17px 'IBM Plex Sans',Arial,sans-serif;border:0;border-radius:10px;padding:13px 18px;
cursor:pointer;background:var(--esp);color:var(--crema)}
button.alt{background:transparent;color:var(--ink);border:1px solid var(--line)}
button:disabled{opacity:.45;cursor:default}
button:focus-visible,textarea:focus-visible,input:focus-visible{outline:3px solid var(--hot);outline-offset:2px}
textarea,input{width:100%;font:17px 'IBM Plex Sans',Arial,sans-serif;padding:12px;border:1px solid var(--line);
border-radius:10px;background:#fff;color:var(--ink)}
.chip{display:inline-block;font-size:14px;padding:3px 10px;border-radius:99px;background:var(--line)}
.chip.open{background:#DCEBDD;color:var(--ok)}
.muted{color:var(--soft)}
.err{color:var(--bad)}
pre{font:13px/1.55 'JetBrains Mono','Courier New',monospace;background:var(--esp);color:var(--crema);
padding:14px;border-radius:10px;overflow-x:auto;white-space:pre}
.row{display:flex;gap:10px;flex-wrap:wrap}
@media (prefers-reduced-motion:no-preference){.pulse{animation:p 1.4s ease-in-out infinite}
@keyframes p{50%{opacity:.45}}}
</style>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const euro=n=>n==null?'':n.toFixed(2).replace('.',',')+' €';
async function call(path,opts={},hdrs={}){
  const r=await fetch(path,{...opts,headers:{'Content-Type':'application/json',...hdrs}});
  const j=await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
  return j;
}
const STATUS={IDLE:'Δεν ξεκίνησε ακόμα',STARTING:'Ξεκινάει',CLOSED:'Οι παραγγελίες ανοίγουν σε λίγο',
OPEN:'Οι παραγγελίες είναι ανοιχτές',LAST_CALL:'Τελευταία παραγγελία',BREAK:'Διάλειμμα',FINISHED:'Τέλος βραδιάς'};
</script>"""

HOME = HEAD + """<title>AI Barista</title></head><body><div class="wrap">
""" + logo(72) + """<h1>AI Barista</h1><p class="muted">""" + AT.lstrip(" ·") + """</p><p class="muted">Σκάναρε το QR που είναι στο τραπέζι σου για να παραγγείλεις.</p>
</div></body></html>"""

PHONE = HEAD + """<title>AI Barista</title></head><body><main class="wrap">
<p class="muted" id="status">Φόρτωση…</p>
""" + logo(56) + """<h1 id="table">AI Barista</h1>
<p class="muted">AI Barista""" + AT + """</p>
<p class="muted">Πες στον AI barista τι σου κάνει κέφι. Θα γράψει κώδικα που διαλέγει από το μενού. Το αίτημά σου και ο κώδικας εμφανίζονται στη μεγάλη οθόνη.</p>

<section class="card" id="askBox">
<label for="wish"><b>Τι θα πάρεις;</b></label>
<textarea id="wish" rows="3" maxlength="300" placeholder="π.χ. κάτι δροσερό, όχι γλυκό, χωρίς λακτόζη"></textarea>
<div class="row" style="margin-top:12px"><button id="askBtn">Ρώτα τον barista</button></div>
<p class="err" id="askErr" role="alert"></p>
</section>

<section class="card" id="menuBox" hidden>
<b>Διάλεξε από το μενού</b><div class="row" id="menu" style="margin-top:10px"></div>
</section>

<section class="card" id="orderBox" hidden aria-live="polite"></section>
</main>
<script>
const token=location.pathname.split('/t/')[1]||'';
const H={'X-Table-Token':token};
const KEY='order-'+token.slice(0,8);
let orderId=localStorage.getItem(KEY), pollT=null, info=null, lastHtml='';

async function load(){
  try{
    info=await call('/api/table',{},H);
    document.getElementById('table').textContent='Τραπέζι '+info.table.name; document.title='Τραπέζι '+info.table.name+'';
    const s=info.service;
    document.getElementById('status').innerHTML='<span class="chip '+(['OPEN','LAST_CALL'].includes(s.status)?'open':'')+'">'+esc(STATUS[s.status]||s.status)+'</span>';
    const open=['OPEN','LAST_CALL'].includes(s.status);
    document.getElementById('askBtn').disabled=!open||s.novm;
    document.getElementById('menuBox').hidden=!(open&&s.novm);
    renderMenu();
  }catch(e){document.getElementById('status').textContent=e.message}
}
function renderMenu(){
  document.getElementById('menu').innerHTML=info.menu.filter(m=>m.available)
    .map(m=>'<button class="alt" data-id="'+esc(m.id)+'">'+esc(m.name)+'</button>').join('');
  document.querySelectorAll('#menu button').forEach(b=>b.onclick=()=>place({item_id:b.dataset.id}));
}
let sending=false;
async function place(body){
  if(sending) return;   // a double tap must not send the same order twice
  sending=true;
  const err=document.getElementById('askErr'); err.textContent='';
  const btns=[...document.querySelectorAll('#askBtn,#menu button')];
  btns.forEach(b=>b.disabled=true);
  try{
    const r=await call('/api/orders',{method:'POST',body:JSON.stringify(body)},H);
    orderId=r.order_id; localStorage.setItem(KEY,orderId); poll();
  }catch(e){err.textContent=e.message}
  finally{sending=false; btns.forEach(b=>b.disabled=false); load()}
}
document.getElementById('askBtn').onclick=()=>{
  const w=document.getElementById('wish').value.trim();
  if(!w){document.getElementById('askErr').textContent='Γράψε πρώτα τι θέλεις.';return}
  place({wish:w});
};
async function confirmOrder(yes){
  try{await call('/api/orders/'+orderId+'/confirm',{method:'POST',body:JSON.stringify({confirmed:yes})},H)}
  catch(e){alert(e.message)} poll();
}
function steps(o){
  const map={THINKING:'Ο barista σκέφτεται: το AI γράφει κώδικα…',
    RUNNING:'Ο κώδικας τρέχει στο MicroVM του τραπεζιού σου…',
    CONFIRMED:'Επιβεβαιώθηκε. Πάει στη μπάρα…',AT_BAR:'Στη μπάρα. Ο barista το ετοιμάζει.'};
  return map[o.status];
}
function render(o){
  const box=document.getElementById('orderBox'); box.hidden=false;
  const code=o.code?'<details style="margin-top:12px"><summary>Δες τον κώδικα που έγραψε το AI</summary><pre>'+esc(o.code)+'</pre></details>':'';
  let html='';
  if(steps(o)) html='<p class="pulse"><b>'+esc(steps(o))+'</b></p>';
  if(o.status==='PROPOSED'){
    html='<h2>'+esc(o.summary)+'</h2><p class="muted">'+esc(o.message||'')+'</p><p><b>'+euro(o.total)+'</b></p>'
      +'<div class="row"><button id="yes">Παράγγειλε</button><button class="alt" id="no">Άκυρο</button></div>';
  }
  if(o.status==='READY') html='<h2>Έτοιμο. Πέρνα από τη μπάρα.</h2><p>'+esc(o.summary)+', '+euro(o.total)+'</p>';
  if(['REJECTED','CANCELLED','FAILED','FAILED_AI'].includes(o.status)){
    html='<p class="err"><b>'+esc(o.reason||'Η παραγγελία δεν προχώρησε.')+'</b></p>';
    if(o.status==='FAILED_AI'&&info){document.getElementById('menuBox').hidden=false}
  }
  if(o.boot_ms!=null) html+='<p class="muted">MicroVM: '+(o.vm_reused?'ξαναχρησιμοποιήθηκε':'νέο')+', έτοιμο σε '+o.boot_ms+' ms</p>';
  if(o.status==='PROPOSED'&&o.proposed_at&&Date.now()-o.proposed_at>60000){confirmOrder(false);return}
  // The poll redraws every 1.5 s: skip it when nothing changed, and keep "see the code" open.
  if(html+code===lastHtml) return;
  const wasOpen=!!(box.querySelector('details')||{}).open;
  lastHtml=html+code; box.innerHTML=html+code;
  if(wasOpen&&box.querySelector('details')) box.querySelector('details').open=true;
  if(o.status==='PROPOSED'){
    document.getElementById('yes').onclick=()=>confirmOrder(true);
    document.getElementById('no').onclick=()=>confirmOrder(false);
  }
}
async function poll(){
  clearTimeout(pollT); if(!orderId) return;
  try{
    const o=await call('/api/orders/'+orderId,{},H); render(o);
    if(!['READY','REJECTED','CANCELLED','FAILED','FAILED_AI'].includes(o.status)) pollT=setTimeout(poll,1500);
  }catch(e){localStorage.removeItem(KEY)}
}
load(); setInterval(load,8000); poll();
</script></body></html>"""

QR = HEAD + """<title>QR · AI Barista</title>
<style>body{background:#fff;color:#111;text-align:center}.row{display:flex;justify-content:space-around;padding:2vh 2vw}
.t h2{font-size:6vh;margin:1vh 0 2vh}.qr{display:inline-block;position:relative;line-height:0}
.mid{position:absolute;left:50%;top:50%;width:14%;margin:-7% 0 0 -7%;background:#fff;padding:4px;border-radius:8px}
iframe{width:100%;height:100vh;border:0;display:block}h1{font-size:5vh;margin:3vh 0 0}</style></head><body>
<h1 id="h"></h1><div class="row" id="row"></div><p class="err" id="err" role="alert"></p>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
<script>
/* Live QR view, always the current links: /qr#key=<admin>  (all tables)  &t=t01 (one QR)  &go=t01 (the page the QR opens) */
const P=new URLSearchParams(location.hash.slice(1));
let key=P.get('key')||'';try{if(key)sessionStorage.setItem('adminKey',key);else key=sessionStorage.getItem('adminKey')||''}catch(e){}
const ONLY=P.get('t'), GO=P.get('go'), LOGO=%LOGO%, shown={};
const row=document.getElementById('row'), err=document.getElementById('err');
if(!GO)document.getElementById('h').textContent='Σκάναρε το τραπέζι σου και παράγγειλε από τον AI barista';
async function tick(){
  try{
    const r=await fetch('/api/admin/links',{headers:{'X-Admin-Key':key},cache:'no-store'});
    const d=await r.json(); if(!r.ok)throw new Error(d.error||r.status);
    err.textContent='';
    const list=d.tables.filter(t=>!(ONLY||GO)||t.id===(ONLY||GO));
    if(GO){const t=list[0];if(t&&t.url&&shown[t.id]!==t.url){shown[t.id]=t.url;
      row.innerHTML='<iframe src="'+t.url+'"></iframe>'}return}
    const size=Math.min(innerHeight*0.55,innerWidth/Math.max(list.length,1)*0.8)*(ONLY?1.6:0.9);
    list.forEach(t=>{
      let el=document.getElementById('t-'+t.id);
      if(!el){el=document.createElement('div');el.className='t';el.id='t-'+t.id;
        el.innerHTML='<h2></h2><div class="qr"></div>';row.appendChild(el)}
      el.querySelector('h2').textContent=t.name;
      if(shown[t.id]===t.url)return; shown[t.id]=t.url;
      const q=el.querySelector('.qr'); q.innerHTML='';
      if(!t.url){q.textContent='Δεν υπάρχει QR ακόμα';return}
      new QRCode(q,{text:t.url,width:size,height:size,correctLevel:QRCode.CorrectLevel.H});
      if(LOGO){const i=document.createElement('img');i.className='mid';i.src=LOGO;q.appendChild(i)}
    });
  }catch(e){err.textContent=e.message}
}
tick(); setInterval(tick,3000);
</script></body></html>""".replace("%LOGO%", repr(LOGO_URI))

BAR = HEAD + """<title>Μπάρα · AI Barista</title>
<style>.wrap{max-width:900px}.order{display:flex;justify-content:space-between;gap:16px;align-items:center}
.order h2{font-size:24px}.menu button{font-weight:400}.menu button.off{background:transparent;color:var(--bad);border:1px solid var(--bad)}</style>
</head><body><main class="wrap">
<h1>Μπάρα</h1>
<div class="card" id="login"><label for="k">Κλειδί barista</label><input id="k" type="password">
<div style="margin-top:10px"><button id="save">Σύνδεση</button></div></div>
<p class="err" id="err" role="alert"></p>
<section id="queue" aria-live="polite"></section>
<section class="card"><b>Μενού απόψε</b> <span class="muted">(πάτα για να κλείσεις ή να ανοίξεις ένα είδος)</span>
<div class="row menu" id="menu" style="margin-top:10px"></div></section>
</main><script>
const fromLink=new URLSearchParams(location.hash.slice(1)).get('key');
if(fromLink){localStorage.setItem('barKey',fromLink);history.replaceState(null,'',location.pathname)}
let key=localStorage.getItem('barKey')||'';
document.getElementById('login').hidden=!!key;
document.getElementById('save').onclick=()=>{key=document.getElementById('k').value;localStorage.setItem('barKey',key);
document.getElementById('login').hidden=true;tick()};
const H=()=>({'X-Bar-Key':key});
async function act(id,ready){
  let reason='';
  if(!ready){reason=prompt('Γιατί δεν γίνεται; (το βλέπει ο πελάτης)','Τελείωσε κάποιο υλικό');if(reason===null)return}
  try{await call('/api/bar/'+id+'/ready',{method:'POST',body:JSON.stringify({ready,reason})},H())}catch(e){alert(e.message)}
  tick();
}
async function toggle(id,available){await call('/api/bar/menu/'+id,{method:'POST',body:JSON.stringify({available})},H());tick()}
async function tick(){
  if(!key) return;
  try{
    const d=await call('/api/bar',{},H()); document.getElementById('err').textContent='';
    document.getElementById('queue').innerHTML=d.orders.length?d.orders.map(o=>
      '<div class="card order"><div><h2>'+esc(o.table_name)+'</h2><p>'+esc(o.summary)+'</p><p class="muted">'
      +new Date(o.at_bar_at).toLocaleTimeString('el-GR',{hour:'2-digit',minute:'2-digit'})+', '+euro(o.total)+'</p></div>'
      +'<div class="row"><button data-r="1" data-id="'+o.order_id+'">Έτοιμο</button><button class="alt" data-r="0" data-id="'+o.order_id+'">Δεν γίνεται</button></div></div>').join('')
      :'<p class="card muted">Καμία παραγγελία στην ουρά.</p>';
    document.querySelectorAll('#queue button').forEach(b=>b.onclick=()=>act(b.dataset.id,b.dataset.r==='1'));
    document.getElementById('menu').innerHTML=d.menu.map(m=>'<button class="alt '+(m.available?'':'off')+'" data-id="'+m.id+'" data-a="'+(m.available?0:1)+'">'+esc(m.name)+(m.available?'':' (κλειστό)')+'</button>').join('');
    document.querySelectorAll('#menu button').forEach(b=>b.onclick=()=>toggle(b.dataset.id,b.dataset.a==='1'));
  }catch(e){document.getElementById('err').textContent=e.message;
    if(e.message.includes('κλειδί')){localStorage.removeItem('barKey');key='';document.getElementById('login').hidden=false}}
}
tick(); setInterval(tick,2000);
</script></body></html>"""

SCREEN = HEAD + """<title>Οθόνη · AI Barista</title>
<style>body{background:var(--esp);color:var(--crema);font-size:20px}
.screen{display:grid;grid-template-columns:minmax(300px,1fr) 2fr;gap:32px;padding:40px;min-height:100vh}
.big{font-family:Domine,Georgia,serif;font-size:64px;color:var(--hot);line-height:1}
.stat{margin-top:28px}.stat .muted,.screen .muted{color:#CDBFAE}
.feed{display:flex;flex-direction:column;gap:16px}
.item{background:#33251A;border-radius:14px;padding:18px}
.item pre{background:#1A110B;max-height:240px;font-size:14px}
.tag{font-size:15px;padding:2px 10px;border-radius:99px;background:#4A3626}
.wish{font-family:Domine,Georgia,serif;font-size:26px;color:#F3EBDF;margin:10px 0}
.tag.READY{background:#2F6B45}.tag.REJECTED,.tag.FAILED,.tag.CANCELLED{background:#7A2418}
@media(max-width:900px){.screen{grid-template-columns:1fr}}</style>
</head><body><div class="screen">
<aside>
""" + logo(96) + """<h1 style="font-size:44px">AI Barista</h1><p class="muted">""" + AT.lstrip(" ·") + """</p>
<p class="muted" id="status">…</p>
<p class="big" id="clock"></p>
<div class="stat"><div class="big" id="running">0</div><div class="muted">MicroVMs τραπεζιών ξύπνια</div></div>
<div class="stat"><div class="big" id="sleeping">0</div><div class="muted">κοιμούνται (suspend)</div></div>
<div class="stat"><div class="big" id="orders">0</div><div class="muted">παραγγελίες, <span id="ready">0</span> έτοιμες, <span id="rejected">0</span> απορρίφθηκαν</div></div>
<p class="muted" style="margin-top:28px">Σκάναρε το QR στο τραπέζι σου για να παραγγείλεις.</p>
</aside>
<main class="feed" id="feed" aria-live="polite"></main>
</div><script>
let svc=null, skew=0;
async function tick(){
  try{
    const d=await call('/api/screen'); svc=d.service; skew=d.now-Date.now();
    document.getElementById('status').textContent=STATUS[svc.status]||svc.status;
    for(const k of ['running','sleeping','orders','ready','rejected']) document.getElementById(k).textContent=d.stats[k==='running'?'vms_running':k==='sleeping'?'vms_sleeping':k];
    document.getElementById('feed').innerHTML=d.feed.map(o=>'<div class="item"><div class="row" style="justify-content:space-between">'
      +'<b>'+esc(o.table_name)+(o.summary?': '+esc(o.summary):'')+'</b><span class="tag '+esc(o.status)+'">'+esc(o.status)+'</span></div>'
      +(o.wish?'<p class="wish">«'+esc(o.wish)+'»</p>':'')
      +(o.reason?'<p class="muted">'+esc(o.reason)+'</p>':'')
      +(o.boot_ms!=null?'<p class="muted">MicroVM '+(o.vm_reused?'ξαναχρησιμοποιήθηκε':'νέο')+', έτοιμο σε '+o.boot_ms+' ms'+(o.vm_ms!=null?', κώδικας '+o.vm_ms+' ms':'')+(o.ai_ms!=null?', AI '+o.ai_ms+' ms':'')+'</p>':'')
      +(o.code?'<pre>'+esc(o.code)+'</pre>':'')+'</div>').join('')||'<p class="muted">Ακόμα καμία παραγγελία.</p>';
  }catch(e){document.getElementById('status').textContent=e.message}
}
setInterval(()=>{const c=document.getElementById('clock');
  if(svc&&svc.ends_at&&['OPEN','LAST_CALL'].includes(svc.status)){const s=Math.max(0,Math.round((svc.ends_at-Date.now()-skew)/1000));
  c.textContent=Math.floor(s/60)+':'+String(s%60).padStart(2,'0')}else c.textContent=''},500);
tick(); setInterval(tick,3000);
</script></body></html>"""

ADMIN = HEAD + """<title>Admin · AI Barista</title><style>.wrap{max-width:900px}td,th{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line)}
.lights{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px}
.light{border-radius:12px;padding:10px 14px;color:#fff;background:#8A7F74}
.light b{display:block;font-size:13px;font-weight:400;opacity:.9}.light span{font-size:20px;font-weight:700}
.on{background:var(--ok)}.off{background:var(--bad)}.mid{background:var(--hot)}
.dot{display:inline-block;padding:2px 10px;border-radius:99px;color:#fff;font-size:14px;font-weight:700}
button.on,button.off{color:#fff;border:0}</style>
</head><body><main class="wrap">
<h1>Admin</h1>
<div class="card" id="keyBox"><label for="k">Κλειδί admin</label><input id="k" type="password">
<p class="muted" style="margin:6px 0 0">Είναι στο link του admin μέσα στο <code>links.txt</code>. Με εκείνο το link μπαίνει μόνο του.</p></div>
<div class="card lights" aria-live="polite">
<div class="light" id="l-orders"><b>Παραγγελίες</b><span>…</span></div>
<div class="light" id="l-ai"><b>AI + VMs</b><span>…</span></div>
<div class="light" id="l-wishes"><b>Αιτήματα στην οθόνη</b><span>…</span></div>
<div class="light" id="l-vms"><b>MicroVMs τραπεζιών</b><span>…</span></div>
</div>
<div class="card row">
<button data-a="start" id="b-start">Άνοιγμα βραδιάς</button>
<button data-a="novm" id="b-novm">AI + VMs</button>
<button data-a="wishes" id="b-wishes">Αιτήματα στην οθόνη</button>
<button class="alt" data-a="kill-vms">Kill VMs</button>
<button class="alt" data-a="reset">Reset (πρόβα)</button>
</div>
<p class="err" id="err" role="alert"></p>
<div class="card"><b>Τραπέζια</b><div style="overflow-x:auto"><table id="tables"></table></div>
<p class="muted">«Νέο QR» ακυρώνει το παλιό token του τραπεζιού και δίνει νέο link.</p><pre id="link" hidden></pre></div>
</main><script>
const kEl=document.getElementById('k');
const adminFromLink=new URLSearchParams(location.hash.slice(1)).get('key');
if(adminFromLink){sessionStorage.setItem('adminKey',adminFromLink);history.replaceState(null,'',location.pathname)}
kEl.value=sessionStorage.getItem('adminKey')||'';
kEl.onchange=()=>{sessionStorage.setItem('adminKey',kEl.value);refresh()};
const H=()=>({'X-Admin-Key':kEl.value});
const confirmText={'kill-vms':'Να τερματιστούν όλα τα MicroVMs;','reset':'Να σβηστούν όλες οι παραγγελίες;','close':'Να κλείσουν οι παραγγελίες τώρα;'};
let svc={};
document.querySelectorAll('[data-a]').forEach(b=>b.onclick=async()=>{
  let a=b.dataset.a;
  if(a==='start'&&['STARTING','OPEN','LAST_CALL'].includes(svc.status)) a='close';
  if(confirmText[a]&&!confirm(confirmText[a])) return;
  // the two switches flip whatever the current state is
  const body=a==='novm'?{on:!svc.novm}:a==='wishes'?{show:!!svc.hide_wishes}:{};
  try{await call('/api/admin/'+a,{method:'POST',body:JSON.stringify(body)},H());document.getElementById('err').textContent=''}
  catch(e){document.getElementById('err').textContent=e.message} refresh();
});
function light(id,cls,text){const el=document.getElementById(id);el.className='light '+cls;el.querySelector('span').textContent=text}
const VM={RUNNING:['on','ξύπνιο'],STARTING:['mid','ξεκινά'],PENDING:['mid','ξεκινά'],SUSPENDING:['mid','κοιμάται'],
  SUSPENDED:['mid','κοιμάται'],RESUMING:['mid','ξυπνά'],TERMINATING:['off','σβήνει'],TERMINATED:['off','σβηστό'],GONE:['off','σβηστό']};
const ORD={OPEN:['on','ΑΝΟΙΧΤΕΣ'],LAST_CALL:['mid','ΤΕΛΕΥΤΑΙΑ ΠΑΡΑΓΓΕΛΙΑ'],STARTING:['mid','ΑΝΟΙΓΟΥΝ…'],
  CLOSED:['off','ΚΛΕΙΣΤΕΣ'],BREAK:['off','ΚΛΕΙΣΤΕΣ'],FINISHED:['off','ΤΕΛΟΣ ΒΡΑΔΙΑΣ'],IDLE:['off','ΚΛΕΙΣΤΕΣ']};
function lights(d){
  svc=d.service||{};
  const o=ORD[svc.status||'IDLE']||['off',svc.status];
  let left='';
  if(svc.ends_at&&['OPEN','LAST_CALL'].includes(svc.status)){const s=Math.max(0,Math.round((svc.ends_at-Date.now())/1000));left=' · '+Math.floor(s/60)+':'+String(s%60).padStart(2,'0')}
  light('l-orders',o[0],o[1]+left);
  light('l-ai',svc.novm?'off':'on',svc.novm?'OFF · μόνο μενού':'ON');
  light('l-wishes',svc.hide_wishes?'off':'on',svc.hide_wishes?'ΚΡΥΦΑ':'ΦΑΙΝΟΝΤΑΙ');
  const st=d.tables.map(t=>t.vm_state);
  const up=st.filter(s=>s==='RUNNING').length, zz=st.filter(s=>['SUSPENDED','SUSPENDING'].includes(s)).length;
  light('l-vms',up?'on':zz?'mid':'off',up+' ξύπνια · '+zz+' κοιμούνται');
  const bs=document.getElementById('b-start'), open=['STARTING','OPEN','LAST_CALL'].includes(svc.status);
  bs.className=open?'off':'on'; bs.textContent=open?'Κλείσιμο βραδιάς':'Άνοιγμα βραδιάς';
  const bn=document.getElementById('b-novm'); bn.className=svc.novm?'off':'on'; bn.textContent='AI + VMs: '+(svc.novm?'OFF':'ON');
  const bw=document.getElementById('b-wishes'); bw.className=svc.hide_wishes?'off':'on'; bw.textContent='Αιτήματα στην οθόνη: '+(svc.hide_wishes?'ΚΡΥΦΑ':'ΦΑΙΝΟΝΤΑΙ');
}
async function rotate(id){
  if(!confirm('Νέο QR για αυτό το τραπέζι; Το παλιό σταματά να δουλεύει.')) return;
  const r=await call('/api/admin/rotate/'+id,{method:'POST'},H());
  const l=document.getElementById('link'); l.hidden=false; l.textContent=r.table+': '+r.url;
}
async function refresh(){
  if(!kEl.value) return;
  try{
    const d=await call('/api/admin/state',{},H());
    lights(d); document.getElementById('keyBox').hidden=true;
    document.getElementById('tables').innerHTML='<tr><th>Τραπέζι</th><th>QR</th><th>MicroVM</th><th>Παραγγελίες</th><th>Λογαριασμός</th><th></th></tr>'
      +d.tables.map(t=>{const v=t.microvm_id?(VM[t.vm_state]||['mid',t.vm_state||'?']):['off','κανένα'];
        return '<tr><td>'+esc(t.name)+'</td><td>'+(t.has_token?'ναι':'όχι')+'</td><td><span class="dot '+v[0]+'">'+esc(v[1])+'</span> <span class="muted" style="font-size:12px">'+esc(t.microvm_id||'')+'</span></td><td>'+(t.orders||0)+'</td><td>'+euro(t.tab_total||0)+'</td><td><button class="alt" data-t="'+t.id+'">Νέο QR</button></td></tr>'}).join('');
    document.querySelectorAll('[data-t]').forEach(b=>b.onclick=()=>rotate(b.dataset.t));
  }catch(e){document.getElementById('err').textContent=e.message; document.getElementById('keyBox').hidden=false}
}
refresh(); setInterval(refresh,5000);
</script></body></html>"""
