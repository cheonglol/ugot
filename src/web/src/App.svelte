<script>
  import { onMount } from 'svelte'
  import { data, cfg, lastSample, loadConfig, startPolling, post } from './store.js'
  import Charts from './lib/Charts.svelte'
  import Pad from './lib/Pad.svelte'
  import Nudges from './lib/Nudges.svelte'
  import Calib from './lib/Calib.svelte'
  import { attachKeys } from './lib/keys.js'

  let say = '', heard = 'mic muted'
  const BUILD = '__BUILD__'

  onMount(() => {
    loadConfig(); startPolling(300)
    const detach = attachKeys(() => $cfg?.joints)
    return detach
  })

  $: s = $data ? lastSample($data) : null

  function doSay() {
    if (!say.trim()) return
    post('/say?text=' + encodeURIComponent(say))
    say = ''
  }
</script>

<h1>UGOT_0638 <span class="k">svelte</span> <span class="k">build {BUILD}</span></h1>

<div class="grid">
  <div class="col">
    <img class="cam" src="/stream" alt="camera" on:error={e => { e.currentTarget.src = '/snap.jpg?' + Date.now() }}>
    <div class="row"><span class="k">
      {#if s}pitch {s.pitch} roll {s.roll} batt {s.batt}%{:else}no data{/if}
    </span></div>
    <div class="row">
      <input placeholder="type what it should say" bind:value={say} on:keydown={e => e.key === 'Enter' && doSay()} style="flex:1;min-width:110px">
      <button on:click={doSay}>say</button>
    </div>
    <div class="row">
      <button on:click={() => post('/battery').then(r => heard = 'battery ' + r?.level + '%')}>battery</button>
      <button on:click={() => post('/listen')}>listen</button>
      <span class="k">{heard}</span>
    </div>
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
