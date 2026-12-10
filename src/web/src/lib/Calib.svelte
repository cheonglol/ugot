<script>
  import { data, cfg, lastWith, post } from '../store.js'
  let armC, hudC
  let flip=false, mirror=false, rot=false, elbow=false, wristSign=false
  let offb=-15, offf=-138, offw=-93, offbase=16, zoom=1
  let geom = null

  const num = (v, d) => (isNaN(v) ? d : +v)

  $: if ($data && armC) drawArm($data)
  $: if ($data && hudC) drawHud($data)

  function drawArm(d) {
    const base = $cfg?.joints?.base ?? 61, bi = $cfg?.joints?.bicep ?? 62
    const s = lastWith(d, ['s'+base, 's'+bi]); if (!s) return
    const bicep = s['s'+bi], fore = s['s'+($cfg?.joints?.forearm ?? 63)], wrist = s['s'+($cfg?.joints?.wrist ?? 64)]
    if (bicep == null || fore == null) return
    const W = armC.clientWidth, H = 150
    armC.width = W*devicePixelRatio; armC.height = H*devicePixelRatio
    const x = armC.getContext('2d'); x.scale(devicePixelRatio, devicePixelRatio)
    x.clearRect(0,0,W,H)
    const rad = d => d*Math.PI/180
    const f = flip ? -1 : 1, m = mirror ? -1 : 1
    const A1 = rad(num(bicep,0)+num(offb,0)+(rot?180:0))*f
    const A2 = A1 + (elbow?-1:1)*rad(num(fore,0)+num(offf,0)-90)*f
    const A3 = A2 + (elbow?-1:1)*(wristSign?-1:1)*rad(num(wrist,0)+num(offw,0))*f
    const L1=100, L2=84, L3=44
    const x1=Math.sin(A1)*L1*m, y1=-Math.cos(A1)*L1
    const x2=x1+Math.sin(A2)*L2*m, y2=y1-Math.cos(A2)*L2
    const x3=x2+Math.sin(A3)*L3*m, y3=y2-Math.cos(A3)*L3
    const bo = num(offbase,0)*m
    const pts=[[0,0],[bo,y1],[bo+x2,y2],[bo+x3,y3]]
    const xs=pts.map(p=>p[0]), ys=pts.map(p=>p[1])
    const reach=Math.max(...ys.map(Math.abs), ...xs.map(Math.abs), 1)
    const k = num(zoom,1)*Math.min(1,(H-30)/reach,(W/2-20)/Math.max(1,Math.max(...xs.map(Math.abs))))
    const ox=W/2, oy=H-14
    const P=pts.map(([px,py])=>[ox+px*k, oy+py*k])
    geom={P, ox, oy, k, A1, A2, offb:num(offb,0), offf:num(offf,0), offw:num(offw,0), f, m}
    x.strokeStyle='#2a2a2a'; x.beginPath(); x.moveTo(0,oy); x.lineTo(W,oy); x.stroke()
    const SEG=[['#4ea1ff','bicep',bicep],['#ff9f40','forearm',fore],['#e35d6a','wrist',wrist]]
    x.lineWidth=2.8; x.font='10px system-ui'; x.textAlign='center'
    SEG.forEach(([c,n],i)=>{ x.strokeStyle=c; x.beginPath(); x.moveTo(P[i][0],P[i][1]); x.lineTo(P[i+1][0],P[i+1][1]); x.stroke()
      x.fillStyle=c; x.fillText(n,(P[i][0]+P[i+1][0])/2,(P[i][1]+P[i+1][1])/2-4) })
    x.textAlign='left'
    SEG.forEach(([c,n,v],i)=>{ x.fillStyle=c; x.fillRect(4,12+i*13-7,8,8); x.fillStyle='#bbb'; x.fillText(n+'  '+v,16,12+i*13) })
  }

  function drawHud(d) {
    const W=88,H=88; hudC.width=W; hudC.height=H
    const x=hudC.getContext('2d'); x.clearRect(0,0,W,H)
    const s=lastWith(d,['s'+($cfg?.joints?.base ?? 61)]); if(!s) return
    const base=s['s'+($cfg?.joints?.base ?? 61)]; if(base==null) return
    const rad=base*Math.PI/180
    x.strokeStyle='#262626'; x.beginPath(); x.arc(44,44,36,0,7); x.stroke()
    x.strokeStyle='#4ea1ff'; x.lineWidth=3; x.beginPath(); x.moveTo(44,44)
    x.lineTo(44+Math.sin(rad)*32, 44-Math.cos(rad)*32); x.stroke()
  }

  function ik(e) {
    if (!geom) return
    const g=geom
    const mx=e.offsetX, my=e.offsetY
    const L1=100,L2=84
    const x=(mx-g.ox)/g.k*g.m, Y=-(my-g.oy)/g.k
    const r=Math.max(1,Math.min(L1+L2-2,Math.hypot(x,Y)))
    const phi=Math.atan2(x,Y)
    const cosE=(r*r-L1*L1-L2*L2)/(2*L1*L2)
    const E=Math.acos(Math.max(-1,Math.min(1,cosE)))
    const A1=(phi-Math.atan2(L2*Math.sin(E),L1+L2*Math.cos(E)))*180/Math.PI
    const bicep=Math.round(A1-g.offb), fore=Math.round(E*180/Math.PI+90-g.offf)
    fetch(`/pose?b=${bicep}&f=${fore}`).catch(()=>{})
  }

  function calibrateStraight() {
    const s = lastWith($data, ['s62','s63','s64']); if (!s) return
    offb = -s.s62; offf = 90 - s.s63; offw = -s.s64
  }
</script>

<div class="row">
  <label class="k"><input type="checkbox" bind:checked={flip}> flip</label>
  <label class="k"><input type="checkbox" bind:checked={mirror}> mirror</label>
  <label class="k"><input type="checkbox" bind:checked={rot}> rot180</label>
  <label class="k"><input type="checkbox" bind:checked={elbow}> elbow-</label>
  <label class="k"><input type="checkbox" bind:checked={wristSign}> wrist-</label>
</div>
<div class="row">
  <span class="k">b</span><input type="number" bind:value={offb} style="width:56px">
  <span class="k">f</span><input type="number" bind:value={offf} style="width:56px">
  <span class="k">w</span><input type="number" bind:value={offw} style="width:56px">
  <span class="k">base</span><input type="number" bind:value={offbase} style="width:52px">
  <span class="k">zoom</span><input type="range" min="0.3" max="3" step="0.1" bind:value={zoom} style="width:64px">
</div>

<canvas bind:this={armC} style="height:150px;margin-top:6px"
        on:pointerdown={ik} on:pointermove={e => e.buttons && ik(e)}></canvas>

<div class="row" style="align-items:center">
  <canvas id="hud" bind:this={hudC}></canvas>
  <span class="k">swivel</span>
</div>

<div class="row">
  <button on:click={calibrateStraight}>calibrate: arm straight up</button>
</div>
<div class="row">
  <button on:click={() => post('/zero?j=61')}>zero base</button>
  <button on:click={() => post('/zero?j=21').then(() => post('/zero?j=51'))}>zero tilt (flat)</button>
</div>
<div class="row">
  <button on:click={() => post('/tilt?set=1')}>remember tilt up</button>
  <button on:click={() => post('/tilt?to=up')}>tilt up</button>
  <button on:click={() => post('/tilt?to=flat')}>tilt flat</button>
</div>
<div class="row">
  <button on:click={() => post('/threshold?set=1')}>set threshold here</button>
  <button on:click={() => post('/deadzone?set=1')}>deadzone end</button>
</div>
<div class="row">
  <input placeholder="pose name" style="flex:1;min-width:80px">
  <button on:click={() => post('/capture?name=pose')}>capture</button>
</div>
