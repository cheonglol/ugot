const PORT=location.port||8765;
let held={}, l=0, r=0, polls=0, data=null;
const ALLKEYS=[['ArrowUp','&#9650;'],['ArrowDown','&#9660;'],['ArrowLeft','&#9664;'],['ArrowRight','&#9654;'],
  ['w','w'],['s','s'],['a','a'],['d','d'],['q','q'],['e','e'],['[','['],[']',']'],
  [' ','space'],['Alt','alt'],['Shift','shift'],['Control','ctrl'],['n','n']];
const pressedKeys=new Set();
function renderKeys(){
  const bar=document.getElementById('keybar');
  if(!bar) return;
  bar.innerHTML=ALLKEYS.map(([code,label])=>
    `<span class="chip key${pressedKeys.has(code)?' on':''}">${label}</span>`).join('');
  document.querySelectorAll('.keys button').forEach(b=>{
    const k=b.dataset.k;
    b.classList.toggle('on', !!held[k]);
  });
}
const jogHeld={};                 /* joint id -> interval while a key is held */
const JOGKEY={a:[61,20], d:[61,-20], q:[62,22], e:[62,-22]};   // a/d spin the base
function startJog(j,s){
  stopJog(j, true);
  jogHeld[j]=setInterval(()=>fetch(`/jog_fast?j=${j}&s=${s}`).catch(()=>{}),120);
  fetch(`/jog_fast?j=${j}&s=${s}`).catch(()=>{});
}
function stopJog(j,silent){
  if(jogHeld[j]){ clearInterval(jogHeld[j]); delete jogHeld[j]; }
  if(!silent) fetch(`/jog_fast?j=${j}&s=0`).catch(()=>{});
}

function send(cmd){ fetch('/'+cmd).catch(()=>{}); }
function sendDrive(){
  const base=+document.getElementById('spd').value;
  let L=0,R=0;
  if(held.up){L+=base;R-=base}
  if(held.down){L-=base;R+=base}
  if(held.left){L-=base;R-=base}
  if(held.right){L+=base;R+=base}
  l=L; r=R;
  fetch(`/drive_fast?l=${L}&r=${R}`).catch(()=>{});
}
const KEYMAP={ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right'};
document.addEventListener('keydown',e=>{
  const tag=(e.target.tagName||'').toUpperCase();
  if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA') return;
  pressedKeys.add(e.key); renderKeys();
  const m=KEYMAP[e.key];
  if(m){ e.preventDefault(); if(!held[m]){ held[m]=true; sendDrive(); } return; }
  const k=e.key.toLowerCase();
  if(k==='n'){ send('neutral'); }
  else if(k===' '){ e.preventDefault(); send('clamp?state=close'); }      // space: grip
  else if(k==='alt'){ e.preventDefault(); send('clamp?state=open'); }     // alt: release
  else if(k==='shift'){ startJog(64, 10); }                               // shift: aim the vice
  else if(k==='control'){ startJog(64, -10); }                            // ctrl: aim the other way
  else if(k==='['){ tilt(1); } else if(k===']'){ tilt(-1); }
  else if(k==='w'){ send('grab?to=extended&secs=2.0'); }
  else if(k==='s'){ send('grab?to=pickup&secs=2.0'); }
  else if(JOGKEY[k]){ const [j,s]=JOGKEY[k]; startJog(j,s); }
});
let armTimer=null;
/* W/S: the three arm joints jog together, straight away - same path as the arrows */
function armHold(dir){
  if(armTimer) clearInterval(armTimer);
  const url='/armjog?dir='+dir+'&s=30';
  armTimer=setInterval(()=>fetch(url).catch(()=>{}),120);
  fetch(url).catch(()=>{});
  document.getElementById('heard').textContent='arm '+dir;
}
function armStop(){
  if(armTimer){ clearInterval(armTimer); armTimer=null; }
  fetch('/armjog?stop=1').catch(()=>{});
}
document.addEventListener('keyup',e=>{
  const kk=e.key.toLowerCase();
  if(kk==='w'||kk==='s'){ /* the grab runs to completion on its own */ }
  else {
  pressedKeys.delete(e.key); renderKeys();
  const m=KEYMAP[e.key];
  if(m){ held[m]=false; sendDrive(); return; }
  const k=e.key.toLowerCase();
  if(k==='shift'||k==='control'){ stopJog(64); }
  else if(JOGKEY[k]) stopJog(JOGKEY[k][0]);
  }
});
function jog(j,s){ fetch(`/jog?j=${j}&s=${s}`).catch(()=>{});
  setTimeout(()=>fetch(`/jog?j=${j}&s=0`).catch(()=>{}),250); }
function tilt(sign){ fetch(`/jog?j=21&s=${sign*8}`).catch(()=>{});
  fetch(`/jog?j=51&s=${-sign*8}`).catch(()=>{});
  setTimeout(()=>{ fetch('/jog?j=21&s=0').catch(()=>{}); fetch('/jog?j=51&s=0').catch(()=>{}); },250); }
document.querySelectorAll('.keys button').forEach(b=>{
  const k=b.dataset.k;
  b.onpointerdown=()=>{ held[k]=true; sendDrive(); };
  b.onpointerup=b.onpointerleave=()=>{ held[k]=false; sendDrive(); };
});
document.getElementById('saybtn').onclick=()=>{
  const el=document.getElementById('say'), v=el.value.trim();
  if(!v) return;
  fetch('/say?text='+encodeURIComponent(v)).catch(()=>{});
  el.value=''; el.blur();
};
document.getElementById('say').addEventListener('keydown',e=>{
  if(e.key==='Enter'){ e.preventDefault(); document.getElementById('saybtn').click(); }
});
document.getElementById('vol').onchange=e=>{
  fetch('/volume?v='+e.target.value).catch(()=>{});
  document.getElementById('heard').textContent='volume '+e.target.value;
};
document.getElementById('battbtn').onclick=()=>fetch('/battery').then(r=>r.json()).then(j=>{
  document.getElementById('heard').textContent='battery '+j.level+'%'+(j.charging?' charging':'');
}).catch(()=>{});
document.getElementById('listenbtn').onclick=()=>{ fetch('/listen').catch(()=>{});
  document.getElementById('heard').textContent='listening...'; };
['neutral','pickup','extended','hold','quiet'].forEach(id=>{
  document.getElementById(id).onclick=()=>{
    if(id==='neutral') send('neutral');
    else if(id==='hold') send('hold');
    else if(id==='quiet') send('quiet');
    else send('flex?to='+id);
    document.getElementById('heard').textContent=id;
  };
});
const NUDGE={21:'tilt L  [ ]',51:'tilt R  [ ]',61:'neck  a / d',62:'bicep  q / e',63:'forearm  w / s',64:'wrist  shift / ctrl'};
/* one row per part: name, its keys as buttons, then the 5 degree nudge */
const KEYSET={21:[['[',21]],51:[[']',51]],61:[['a',61],['d',61]],62:[['q',62],['e',62]],
              63:[],64:[['shift',64],['ctrl',64]]};
const KEYSPEED={21:-8,51:8,61:20,64:10};
document.getElementById('nudges').innerHTML=Object.entries(NUDGE).map(([id,name])=>{
  const keys=(KEYSET[id]||[]).map(([label,j])=>
    `<button class="kbtn" data-j="${j}" data-label="${label}">${label}</button>`).join('');
  return `<div class="row"><span class="k" style="min-width:86px">${name}</span>${keys}
   <button data-j="${id}" data-d="-5">-</button><button data-j="${id}" data-d="5">+</button></div>`;
}).join('');
document.querySelectorAll('.kbtn').forEach(b=>{
  const j=+b.dataset.j, label=b.dataset.label;
  const dir = j===51 ? -1 : 1;
  const sp = (KEYSPEED[j]||10) * (label==='e'||label==='d'||label==='ctrl' ? -1 : 1) * (dir<0?-1:1);
  const speed = Math.abs(sp);
  const sign = (label==='e'||label==='d'||label==='ctrl') ? -1 : 1;
  b.onpointerdown=()=>{ startJog(j, sign*speed); b.classList.add('on'); };
  b.onpointerup=b.onpointerleave=()=>{ stopJog(j); b.classList.remove('on'); };
});
const NUDSIGN={21:-1,51:1};   // + on the tilt rows means "raise the camera"
document.querySelectorAll('#nudges button').forEach(b=>b.onclick=()=>{
  const j=b.dataset.j, d=+b.dataset.d, s=(NUDSIGN[j]||1)*(d>0?1:-1);
  fetch(`/nudge?j=${j}&d=${Math.abs(d)*s}`).catch(()=>{});
  document.getElementById('heard').textContent='nudge '+b.dataset.j+' '+b.dataset.d+' deg';
});
setInterval(()=>{ const h=document.getElementById('hb'); if(h) h.textContent='js '+new Date().toLocaleTimeString(); },500);

const SERIES=[
  {id:'att', title:'attitude', lo:-40, hi:40, pick:k=>['pitch','roll','yaw'].includes(k)},
  {id:'mot', title:'motors',  lo:-140, hi:140, pick:k=>k[0]==='m'},
  {id:'srv', title:'servos',  lo:-180, hi:180, pick:k=>k[0]==='s'}
];
let CFG=null;
fetch('/config').then(r=>r.json()).then(j=>{ CFG=j;
  if(j.threshold!=null){ const el=document.getElementById('threshtxt'); if(el) el.textContent='threshold '+j.threshold+'\u00b0'; } if(j.offsets) document.getElementById('calibtxt').textContent='offsets '+Object.entries(j.offsets).map(([k,v])=>k+':'+v).join(' '); }).catch(()=>{});
function joint(role){ return CFG ? CFG.joints[role] : null; }
function drawArm(){
  const c=document.getElementById('armv'); if(!c||!data) return;
  const W=c.clientWidth, H=150; c.width=W*devicePixelRatio; c.height=H*devicePixelRatio;
  const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
  x.clearRect(0,0,W,H);
  const baseId=(CFG?CFG.joints.base:61);
  const s=lastWith(['s'+baseId,'s'+(CFG?CFG.joints.bicep:62)]); if(!s) return;
  const g=k=>s['s'+k];
  const num=(id,d)=>{ const e=document.getElementById(id); const v=e?parseFloat(e.value):d; return isNaN(v)?d:v; };
  const bicep=g(joint('bicep')||62), fore=g(joint('forearm')||63), wrist=g(joint('wrist')||64);
  const OB=num('offb',-15), OF=num('offf',-138), OW=num('offw',-93);
  if(bicep!=null){ try{ localStorage.setItem('ugot.offb',OB); localStorage.setItem('ugot.offf',OF); localStorage.setItem('ugot.offw',OW);}catch(e){} }
  if(bicep==null||fore==null) return;

  const flip = (document.getElementById('armflip') && document.getElementById('armflip').checked) ? -1 : 1;
  const mir = (document.getElementById('armmirror') && document.getElementById('armmirror').checked) ? -1 : 1;
  const rot = (document.getElementById('armrot') && document.getElementById('armrot').checked) ? 180 : 0;
  const rad=d=>d*Math.PI/180;
  const L1=100, L2=84, L3=44;
  const A1=rad(bicep+OB+rot)*(flip?-1:1);
  const esign=(document.getElementById('armelbow')&&document.getElementById('armelbow').checked)?-1:1;
  const A2=A1+esign*rad(fore+OF-90)*(flip?-1:1);
  const wsign=(document.getElementById('armwrist')&&document.getElementById('armwrist').checked)?-1:1;
  const A3=A2+esign*wsign*rad(wrist+OW)*(flip?-1:1);
  const x1=Math.sin(A1)*L1*mir, y1=-Math.cos(A1)*L1;
  const x2=x1+Math.sin(A2)*L2*mir, y2=y1-Math.cos(A2)*L2;
  const x3=x2+Math.sin(A3)*L3*mir, y3=y2-Math.cos(A3)*L3;
  const bo=num('offbase',16);          // neck offset from the swivel pivot
  const pts=[[0,0],[bo*mir,y1],[bo*mir+x2,y2],[bo*mir+x3,y3]];

  // base sits at the bottom of the box; the arm rises from it
  const xs=pts.map(p=>p[0]), ys=pts.map(p=>p[1]);
  const maxReach=Math.max(...ys.map(Math.abs), ...xs.map(Math.abs), 1);
  const z=parseFloat((document.getElementById('zooms')||{}).value||1);
  const k=z*Math.min(1, (H-30)/maxReach, (W/2-20)/Math.max(1,Math.max(...xs.map(Math.abs))));
  const ox=W/2, oy=H-14;
  const P=pts.map(([px,py])=>[ox+px*k, oy+py*k]);
  // chassis line
  x.strokeStyle='#2a2a2a'; x.beginPath(); x.moveTo(0,oy); x.lineTo(W,oy); x.stroke();
  window.armGeom={P:P, A1:A1, A2:A2, A3:A3, flip:flip, OB:OB, OF:OF, OW:OW};

  const SEG=[['#4ea1ff','bicep',bicep],['#ff9f40','forearm',fore],['#e35d6a','wrist',wrist]];
  x.lineWidth=2.8;
  SEG.forEach(([, , ], i)=>{
    x.strokeStyle=SEG[i][0]; x.beginPath(); x.moveTo(P[i][0],P[i][1]); x.lineTo(P[i+1][0],P[i+1][1]); x.stroke();
  });
  [1,2,3].forEach(i=>{ x.fillStyle=SEG[i-1][0]; x.beginPath(); x.arc(P[i][0],P[i][1], i===3?5:4,0,7); x.fill(); });
  // segment names drawn on the segments themselves
  x.font='10px system-ui'; x.textAlign='center';
  SEG.forEach(([col,name,val], i)=>{
    const a=P[i], b=P[i+1];
    const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2;
    x.fillStyle=col; x.fillText(name, mx, my-4);
  });
  x.textAlign='left';
  // legend
  x.font='10px system-ui';
  SEG.forEach(([col,name,val], i)=>{
    const y=12+i*13;
    x.fillStyle=col; x.fillRect(4, y-7, 8, 8);
    x.fillStyle='#bbb'; x.fillText(name+'  '+val, 16, y);
  });
}

/* drag the tip: solve the two-link geometry, then one synchronised /pose */
function ikSend(mx,my){
  const g=window.armGeom; if(!g) return;
  const mir=(document.getElementById('armmirror')&&document.getElementById('armmirror').checked)?-1:1;
  const L1=100, L2=84;
  let x=(mx-g.ox)/g.k*mir, Y=-(my-g.oy)/g.k;
  const r=Math.max(1,Math.min(L1+L2-2, Math.hypot(x,Y)));
  const phi=Math.atan2(x,Y);
  const cosE=(r*r-L1*L1-L2*L2)/(2*L1*L2);
  const E=Math.acos(Math.max(-1,Math.min(1,cosE)));
  const A1=(phi-Math.atan2(L2*Math.sin(E), L1+L2*Math.cos(E)))*180/Math.PI;
  const bicep=Math.round(A1 - g.OB);
  const fore=Math.round(E*180/Math.PI + 90 - g.OF);
  fetch(`/pose?b=${bicep}&f=${fore}`).catch(()=>{});
  const el=document.getElementById('heard'); if(el) el.textContent='ik bicep '+bicep+' forearm '+fore;
}
/* drag a joint handle: the handle angle becomes that joint's target */
(function(){
  const c=document.getElementById('armv');
  let drag=null, timer=null;
  const deg=r=>r*180/Math.PI;
  function pick(x,y){
    const g=window.armGeom; if(!g) return null;
    const cands=[[1,'bicep',62],[2,'forearm',63],[3,'wrist',64]];
    let best=null, bd=22;
    cands.forEach(([i,name,j])=>{
      const d=Math.hypot(g.P[i][0]-x, g.P[i][1]-y);
      if(d<bd){ bd=d; best={i,name,j}; }
    });
    return best;
  }
  function send(j,a){
    fetch(`/go?j=${j}&a=${Math.round(a)}`).catch(()=>{});
  }
  let ikTimer=null, ikLast=0;
  c.addEventListener('pointerdown',e=>{
    const h=pick(e.offsetX,e.offsetY);
    c.setPointerCapture(e.pointerId);
    drag=h;
    ikLast=0;
    if(!h){ ikSend(e.offsetX,e.offsetY); }
  });
  c.addEventListener('pointermove',e=>{
    if(!drag){
      const now=performance.now();
      if(now-ikLast>120){ ikLast=now; ikSend(e.offsetX,e.offsetY); }
      return;
    }
    const g=window.armGeom; if(!g) return;
    const anchor = drag.i===1 ? g.P[0] : (drag.i===2 ? g.P[1] : g.P[2]);
    const dx=e.offsetX-anchor[0], dy=e.offsetY-anchor[1];
    if(Math.hypot(dx,dy)<6) return;
    // the drawing may be flipped and/or mirrored: undo both before mapping
    const mir = (document.getElementById('armmirror') && document.getElementById('armmirror').checked) ? -1 : 1;
  const rot = (document.getElementById('armrot') && document.getElementById('armrot').checked) ? 180 : 0;
    const A = deg(Math.atan2(dx*mir, -dy)) * g.flip;
    const A1d = deg(g.A1)*g.flip, A2d = deg(g.A2)*g.flip;
    if(drag.i===1){ send(62, A - g.OB); }
    if(drag.i===2){ send(63, (A - A1d) + 90 - g.OF); }
    if(drag.i===3){ send(64, (A - A2d) - g.OW); }
  });
  ['pointerup','pointercancel','pointerleave'].forEach(ev=>c.addEventListener(ev,()=>{ drag=null; }));
})();
function drawHud(){
  const c=document.getElementById('hud'); if(!c||!data) return;
  const x=c.getContext('2d'); x.clearRect(0,0,88,88);
  const s=lastWith(['s'+(joint('base')||61)]);
  const base = s ? s['s'+(joint('base')||61)] : null;
  if(base==null){
    // still draw the dial so you can see it is alive
    const xx=c.getContext('2d');
    xx.strokeStyle='#262626'; xx.beginPath(); xx.arc(44,44,36,0,7); xx.stroke();
    xx.strokeStyle='#444'; xx.beginPath(); xx.moveTo(44,44); xx.lineTo(44,16); xx.stroke();
    document.getElementById('hudtxt').textContent='swivel --';
    return;
  }
  // first reading becomes 12 o'clock, unless the base has been zeroed
  if(hudRef===null){ hudRef = (CFG && CFG.offsets && CFG.offsets['61']) ? 0 : base; }
  const shown = base - hudRef;
  const rad=shown*Math.PI/180;
  x.strokeStyle='#262626'; x.beginPath(); x.arc(44,44,36,0,7); x.stroke();
  x.strokeStyle='#4ea1ff'; x.lineWidth=2.5; x.beginPath();
  x.moveTo(44,44); x.lineTo(44+Math.sin(rad)*32, 44-Math.cos(rad)*32); x.stroke();
  x.fillStyle='#666'; x.font='10px system-ui'; x.fillText('fwd', 38, 10);
  document.getElementById('hudtxt').textContent='swivel '+(shown>0?'+':'')+shown.toFixed(0)+'\u00b0';
}
/* if the arm is straight up, every segment angle is 0 by definition, so the
   offsets fall out of the current readings with no guessing */
document.getElementById('calStraight').onclick=()=>{
  const s=lastWith(['s'+(joint('bicep')||62),'s'+(joint('forearm')||63),'s'+(joint('wrist')||64)]);
  if(!s){ document.getElementById('heard').textContent='no angles yet'; return; }
  const b=s['s'+(joint('bicep')||62)], f=s['s'+(joint('forearm')||63)], w=s['s'+(joint('wrist')||64)];
  const set=(id,v)=>{ const e=document.getElementById(id); if(e) e.value=v; };
  set('offb', -b);
  set('offf', 90 - f);
  set('offw', -w);
  document.getElementById('heard').textContent='straight-up offsets: b'+(-b)+' f'+(90-f)+' w'+(-w);
  try{ localStorage.setItem('ugot.cal', JSON.stringify({b:-b,f:90-f,w:-w})); }catch(e){}
  if(data) drawArm();
};
document.getElementById('zeroBase').onclick=()=>{
  hudRef = null;
  fetch('/zero?j='+(joint('base')||61)).then(()=>fetch('/config')).then(r=>r.json()).then(j=>CFG=j).catch(()=>{});
  document.getElementById('heard').textContent='base zeroed';
};
document.getElementById('zeroTilt').onclick=()=>{
  const t=CFG?CFG.tilt:[21,51];
  fetch('/zero?j='+t[0]).then(()=>fetch('/zero?j='+t[1])).catch(()=>{});
  document.getElementById('heard').textContent='tilt zeroed at this pose';
};
document.getElementById('setDead').onclick=()=>{
  fetch('/deadzone?set=1').then(r=>r.json()).then(j=>{
    document.getElementById('heard').textContent='deadzone end recorded '+
      Object.entries(j.deadzone||{}).map(([k,v])=>k+':'+v).join(' ');
  }).catch(()=>{});
};
['offb','offf','offw','offbase','zooms'].forEach(id=>{
  const e=document.getElementById(id); if(e) e.oninput=()=>{ if(data){ drawArm(); } };
});
['armflip','armmirror','armrot','armelbow','armwrist'].forEach(id=>{ const e=document.getElementById(id); if(e) e.onchange=()=>{ if(data) drawArm(); }; });
document.getElementById('armflip').onchange=()=>{ if(data){ SERIES.forEach(drawPanel); drawArm(); } };
document.getElementById('setThresh').onclick=()=>{
  fetch('/threshold?set=1').then(r=>r.json()).then(j=>{
    document.getElementById('threshtxt').textContent='threshold '+(j.threshold??'--')+'\u00b0';
    document.getElementById('heard').textContent='tilt threshold set';
  }).catch(()=>{});
};
document.getElementById('capturebtn').onclick=()=>{
  const n=(document.getElementById('posename').value||'pose').replace(/\s+/g,'_');
  fetch('/capture?name='+n).catch(()=>{});
  document.getElementById('heard').textContent='captured '+n;
};
const NAME={s21:'forewheel L', s51:'forewheel R', s61:'base', s62:'bicep', s63:'forearm', s64:'wrist/vice',
            m21:'motor 21', m31:'motor 31', m41:'motor 41', m51:'motor 51', d11:'distance'};
const COL=["#4ea1ff","#ff9f40","#43d17a","#e35d6a","#b07cff","#22d3ee"];
function last(){
  if(!data || !data.samples.length) return null;
  // newest row that actually carries readings
  for(let i=data.samples.length-1; i>=0 && i>data.samples.length-60; i--){
    const s=data.samples[i];
    if(s.pitch!=null) return s;
  }
  return data.samples[data.samples.length-1];
}
function lastWith(keys){
  // newest row that actually carries these fields; reads are staggered
  if(!data) return null;
  for(let i=data.samples.length-1; i>=0 && i>data.samples.length-80; i--){
    const s=data.samples[i];
    if(keys.every(k=>s[k]!=null)) return s;
  }
  return null;
}
function keys(){
  // sensors are read on alternating ticks, so the newest row may be short.
  // Union the recent window instead of trusting one sample.
  if(!data) return [];
  const set=new Set();
  data.samples.slice(-60).forEach(s=>Object.keys(s).forEach(k=>{ if(k!=='t'&&k!=='cmd') set.add(k); }));
  return Array.from(set);
}
function drawPanel(p){
  const ks=keys().filter(p.pick);
  let box=document.getElementById('box-'+p.id);
  if(!ks.length){ if(box) box.remove(); return; }
  if(!box){
    box=document.createElement('div'); box.id='box-'+p.id;
    box.innerHTML=`<div class="ptitle">${p.title}</div><canvas id="cv-${p.id}"></canvas><div class="k" id="lg-${p.id}"></div>`;
    document.getElementById('graphs').appendChild(box);
  }
  const c=document.getElementById('cv-'+p.id), h=120;
  c.style.height=h+'px'; c.width=c.clientWidth*devicePixelRatio; c.height=h*devicePixelRatio;
  const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
  const W=c.clientWidth, d=data.samples, n=d.length;
  const t0=d[0].t, t1=d[n-1].t, span=Math.max(0.01,t1-t0);
  x.clearRect(0,0,W,h);
  x.strokeStyle='#262626';
  for(let i=0;i<=4;i++){ const y=6+(h-16)*i/4; x.beginPath(); x.moveTo(0,y); x.lineTo(W,y); x.stroke(); }
  const Y=v=>6+(h-16)*(1-(v-p.lo)/(p.hi-p.lo));
  ks.forEach((k,i)=>{
    x.strokeStyle=COL[i%COL.length]; x.lineWidth=1.6; x.beginPath(); let f=true;
    d.forEach(s=>{ const v=s[k]; if(v==null) return; const px=(s.t-t0)/span*W, py=Y(v);
      if(f){x.moveTo(px,py);f=false} else x.lineTo(px,py); });
    x.stroke();
  });
  const lt=last();
  document.getElementById('lg-'+p.id).innerHTML=ks.map((k,i)=>
    `<span class="sw" style="background:${COL[i%COL.length]}"></span>${NAME[k]||k} <b style="color:#ddd">${lt[k]}</b>`).join(' &nbsp; ');
}
function load(){
  polls++;
  statEl().textContent='poll '+polls+' ...';
  fetch('/data',{cache:'no-store'}).then(r=>{ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
  .then(j=>{
    data=j; const lt=last();
    if(!lt){ statEl().textContent='poly '+polls+': server up, no samples - robot on Wi-Fi?'; return; }
    SERIES.forEach(drawPanel);
    try{ drawArm(); }catch(e){ console.warn('arm', e); }
    try{ drawHud(); }catch(e){ console.warn('hud', e); }
    const vt=document.getElementById('vicetxt');
    if(vt){ vt.textContent = (j.vice===1 ? 'vice: GRIP' : (j.vice===0 ? 'vice: RELEASE' : 'vice: --')); }
    statEl().innerHTML='<span style="color:#555">poll '+polls+' n='+j.samples.length+'</span> '+
      `pitch ${lt.pitch} roll ${lt.roll} yaw ${lt.yaw} `+(lt.batt!=null?`batt ${lt.batt}%`:'');
    document.getElementById('camstat').textContent='camera '+(j.cam_t?'live':'none');
  })
  .catch(e=>{ statEl().textContent='fetch failed: '+e.message+' - is ./serve.sh up?'; });
}
function statEl(){ return document.getElementById('stat'); }
// holding a key must keep the server fed: it stops anything idle after 1.2 s
setInterval(()=>{ if(held.up||held.down||held.left||held.right) sendDrive(); },200);
renderKeys();
setInterval(load,300); load();
