<script>
  import { data, lastSample } from '../store.js'
  const SERIES = {
    attitude: { lo: -40, hi: 40, pick: (k) => ['pitch','roll','yaw'].includes(k) },
    motors:   { lo: -140, hi: 140, pick: (k) => k[0] === 'm' },
    servos:   { lo: -180, hi: 180, pick: (k) => k[0] === 's' }
  }
  const NAME = { s21:'forewheel L', s51:'forewheel R', s61:'base', s62:'bicep',
                 s63:'forearm', s64:'wrist/vice', m21:'motor 21', m31:'motor 31',
                 m41:'motor 41', m51:'motor 51', d11:'distance' }
  const COL = ['#4ea1ff','#ff9f40','#43d17a','#e35d6a','#b07cff','#22d3ee']
  let canvases = {}

  function keysOf(d) {
    const set = new Set()
    if (!d) return []
    d.samples.slice(-60).forEach((s) => Object.keys(s).forEach((k) => {
      if (k !== 't' && k !== 'cmd') set.add(k)
    }))
    return [...set]
  }

  $: if ($data) draw($data)

  function draw(d) {
    for (const [id, cfg] of Object.entries(SERIES)) {
      const c = canvases[id]; if (!c) continue
      const ks = keysOf(d).filter(cfg.pick)
      if (!ks.length) continue
      const H = 110, W = c.clientWidth
      c.style.height = H + 'px'
      c.width = W * devicePixelRatio; c.height = H * devicePixelRatio
      const x = c.getContext('2d'); x.scale(devicePixelRatio, devicePixelRatio)
      x.clearRect(0, 0, W, H)
      const s = d.samples, n = s.length
      const t0 = s[0].t, span = Math.max(0.01, s[n-1].t - t0)
      x.strokeStyle = '#262626'
      for (let i = 0; i <= 4; i++) {
        const y = 6 + (H - 16) * i / 4
        x.beginPath(); x.moveTo(0, y); x.lineTo(W, y); x.stroke()
      }
      const Y = v => 6 + (H - 16) * (1 - (v - cfg.lo) / (cfg.hi - cfg.lo))
      ks.forEach((k, i) => {
        x.strokeStyle = COL[i % COL.length]; x.lineWidth = 1.6; x.beginPath()
        let first = true
        s.forEach(p => { const v = p[k]; if (v == null) return
          const px = (p.t - t0) / span * W, py = Y(v)
          if (first) { x.moveTo(px, py); first = false } else x.lineTo(px, py) })
        x.stroke()
      })
    }
  }
</script>

{#each Object.keys(SERIES) as id}
  <div class="ptitle">{id}</div>
  <canvas bind:this={canvases[id]}></canvas>
  {#if $data}
    {@const l = lastSample($data)}
    {@const ks = keysOf($data).filter(SERIES[id].pick)}
    <div class="k" style="margin-bottom:6px">
      {#each ks as k, i}
        <span style="color:{COL[i % COL.length]}">&#9679;</span> {NAME[k] || k} {l?.[k] ?? '--'}{' '}
      {/each}
    </div>
  {/if}
{/each}
