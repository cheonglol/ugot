<script>
  import { onMount } from 'svelte'
  import { data, cfg, lastSample, loadConfig, startPolling, post } from './store.js'
  import Charts from './lib/Charts.svelte'
  import Pad from './lib/Pad.svelte'
  import Nudges from './lib/Nudges.svelte'
  import Calib from './lib/Calib.svelte'
  import Soundboard from './lib/Soundboard.svelte'
  import SpeedMeter from './lib/SpeedMeter.svelte'
  import { attachKeys } from './lib/keys.js'

  let say = '', heard = 'mic muted'
  let logs = []
  let logSince = 0
  let vol = 85
  function setVol() { post('/volume?v=' + vol) }

  // Sensitivity: one multiplier over every joint's base speed, held on the
  // server so the keyboard, the buttons and the tools all feel the same.
  $: scale = Math.round(($cfg?.speed_scale ?? 1) * 100)
  let scaleDraft = null
  function setScale(v) {
    scaleDraft = v
    post('/tune?speed_scale=' + (v / 100)).then(loadConfig)
  }
  const BUILD = '__BUILD__'

  // The camera is an MJPEG stream: one long response. If it breaks, the <img>
  // fires error and would stay on a still frame for ever. Reconnect instead.
  let camTick = 0
  let camSrc = '/stream'
  function camRetry() {
    setTimeout(() => { camSrc = '/stream?t=' + Date.now() }, 800)
  }
  $: camAge = $data?.now?.cam_age
  $: if (camAge != null && camAge > 3 && camTick++ % 10 === 0) camRetry()

  async function pullLog() {
    try {
      const r = await (await fetch(`/log?since=${logSince}`)).json()
      if (r?.lines?.length) {
        logSince = r.lines[r.lines.length - 1].n
        logs = [...logs, ...r.lines].slice(-120)
      }
    } catch { /* the next poll will catch up */ }
  }

  onMount(() => {
    // fewer polls means fewer requests queued ahead of a keypress
    loadConfig(); startPolling(500)
    const detach = attachKeys(() => $cfg?.joints, () => $cfg?.speeds)
    const logTimer = setInterval(pullLog, 1500)
    pullLog()
    return () => { detach(); clearInterval(logTimer) }
  })

  $: s = $data ? lastSample($data) : null

  function doSay() {
    if (!say.trim()) return
    post('/say?text=' + encodeURIComponent(say))
    say = ''
  }
  // Enter sends, Shift+Enter starts a new line
  function sayKey(e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doSay() }
  }
</script>

<h1>UGOT_0638 <span class="k">svelte</span> <span class="k">build {BUILD}</span></h1>

<div class="grid">
  <div class="col">
    <img class="cam" src={camSrc} alt="camera" on:error={camRetry}>
    <div class="row"><span class="k">
      {#if s}pitch {s.pitch} roll {s.roll} batt {s.batt}%{:else}no data{/if}
    </span></div>
    <div class="row">
      <textarea class="say" rows="3" placeholder="type what it should say&#10;enter sends, shift+enter makes a new line"
        bind:value={say} on:keydown={sayKey}></textarea>
      <button on:click={doSay}>say</button>
    </div>
    <div class="row">
      <span class="k">vol</span>
      <input type="range" min="0" max="100" bind:value={vol} on:change={setVol}
        on:input={() => { if (vol % 5 === 0) setVol() }} style="flex:0 1 120px">
      <span class="k">{vol}</span>
      <button on:click={() => post('/battery').then(r => heard = 'battery ' + r?.level + '%')}>battery</button>
      <button on:click={() => post('/listen')}>listen</button>
      <span class="k">{heard}</span>
    </div>
    <div class="row">
      <span class="k">sensitivity</span>
      <input type="range" min="30" max="200" step="5"
        value={scaleDraft ?? scale}
        on:input={e => { scaleDraft = +e.currentTarget.value }}
        on:change={e => setScale(+e.currentTarget.value)}
        style="flex:0 1 150px">
      <span class="k">{scaleDraft ?? scale}%</span>
      <button on:click={() => { scaleDraft = null; setScale(100) }} title="back to 100%">reset</button>
    </div>
    <div class="logbox">
      <div class="ptitle">log</div>
      {#each logs as l (l.n)}
        <div class="logline"><span class="k">{l.t}s</span> {l.msg}</div>
      {:else}
        <div class="logline k">nothing yet</div>
      {/each}
    </div>
    <div class="ptitle">strength per key</div>
    <SpeedMeter />
    <Soundboard />
  </div>

  <div class="col">
    <Pad />
    <div class="ptitle">nudge 5&deg;</div>
    <Nudges />
  </div>

  <div class="col">
    <Charts />
    <div class="ptitle">calibration</div>
    <Calib />
  </div>
</div>
