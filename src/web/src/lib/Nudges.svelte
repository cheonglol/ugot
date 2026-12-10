<script>
  import { cfg } from '../store.js'
  const ROWS = [
    { label: 'tilt', tilt: true, keys: [['[', 1], [']', -1]] },
    { role: 'base',    label: 'neck',    keys: [['a', 1], ['d', -1]] },
    { role: 'bicep',   label: 'bicep',   keys: [['q', 1], ['e', -1]] },
    { role: 'forearm', label: 'forearm', keys: [['w', 1], ['s', -1]] },
    { role: 'wrist',   label: 'wrist',   keys: [['shift', 1], ['ctrl', -1]] }
  ]
  let timers = {}

  function start(j, s) {
    if (!j) return
    clearInterval(timers[j])
    fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {})
    timers[j] = setInterval(() => fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {}), 120)
  }
  function stop(j) {
    if (!j) return
    clearInterval(timers[j])
    fetch(`/jog_fast?j=${j}&s=0`).catch(() => {})
  }
  const nudge = (j, d) => { if (j) fetch(`/nudge?j=${j}&d=${d}`).catch(() => {}) }
</script>

{#each ROWS as r}
  {@const j = $cfg?.joints?.[r.role]}
  <div class="row">
    <span class="k" style="min-width:62px">{r.label}</span>
    {#each r.keys as [label, sign]}
      {#if r.tilt}
        <button class="chip" on:click={() => fetch(`/tilt?to=${sign > 0 ? 'up' : 'flat'}`).catch(() => {})}>{label}</button>
      {:else}
        <button class="chip"
          on:pointerdown={() => start(j, 20 * sign)}
          on:pointerup={() => stop(j)}
          on:pointerleave={() => stop(j)}>{label}</button>
      {/if}
    {/each}
    {#if !r.tilt}
      <button on:click={() => nudge(j, -5)}>-</button>
      <button on:click={() => nudge(j, 5)}>+</button>
    {:else}
      <button on:click={() => fetch('/tilt?to=up')}>up</button>
      <button on:click={() => fetch('/tilt?to=flat')}>flat</button>
    {/if}
  </div>
{/each}
