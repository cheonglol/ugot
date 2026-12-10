<script>
  import { cfg } from '../store.js'

  /* One row per thing the keyboard can do, and the keys shown are the keys that
     work: q/e the bicep alone, w/s the whole arm (bicep and forearm together at
     a fixed ratio), a/d the neck, shift/ctrl the wrist, [ ] the fore-wheel tilt.
     The forearm has its own keys (r/f) as well as moving with w/s in a lift. */
  const ROWS = [
    { label: 'tilt',     tilt: true, keys: [['[', 1], [']', -1]] },   // 4 deg of roll each
    { label: 'neck',     role: 'base',    keys: [['a', -1], ['d', 1]] },
    { label: 'bicep',    role: 'bicep',   keys: [['q', 1], ['e', -1]] },
    { label: 'forearm',  role: 'forearm', keys: [['w', 1], ['s', -1]] },
    { label: 'arm lift', lift: true,      keys: [['z', 1], ['x', -1]] },
    { label: 'wrist',    role: 'wrist',   keys: [['shift', 1], ['ctrl', -1]] }
  ]

  let timers = {}
  let liftTimer = null

  function start(j, s) {
    if (!j) return
    clearInterval(timers[j])
    fetch(`/latch?j=${j}&s=${s}`).catch(() => {})
    timers[j] = setInterval(() => {
      if (!document.hasFocus()) { stop(j); return }
      fetch(`/latch?j=${j}&s=${s}`).catch(() => {})
    }, 120)
  }
  function stop(j) {
    if (!j) return
    clearInterval(timers[j])
    delete timers[j]
    fetch(`/latch?j=${j}&s=0`).catch(() => {})
  }

  function startLift(sign) {
    const dir = sign > 0 ? 'extend' : 'fold'
    clearInterval(liftTimer)
    fetch(`/armjog?dir=${dir}`).catch(() => {})
    liftTimer = setInterval(() => {
      if (!document.hasFocus()) { stopLift(); return }
      fetch(`/armjog?dir=${dir}`).catch(() => {})
    }, 200)
  }
  function stopLift() {
    clearInterval(liftTimer)
    liftTimer = null
    fetch('/armjog?stop=1').catch(() => {})
  }

  const nudge = (j, d) => { if (j) fetch(`/nudge?j=${j}&d=${d}`).catch(() => {}) }
</script>

{#each ROWS as r}
  {@const j = $cfg?.joints?.[r.role]}
  <div class="row">
    <span class="k" style="min-width:62px">{r.label}</span>
    {#each r.keys as [label, sign]}
      {#if r.tilt}
        <button class="chip" on:click={() => fetch(`/tiltstep?d=${6 * sign}`).catch(() => {})}>{label}</button>
      {:else if r.lift}
        <button class="chip"
          on:pointerdown={() => startLift(sign)}
          on:pointerup={stopLift}
          on:pointerleave={stopLift}>{label}</button>
      {:else}
        <button class="chip"
          on:pointerdown={() => start(j, 20 * sign)}
          on:pointerup={() => stop(j)}
          on:pointerleave={() => stop(j)}>{label}</button>
      {/if}
    {/each}
    {#if r.tilt}
      <button on:click={() => fetch('/level?trim=5')}>+5</button>
      <button on:click={() => fetch('/level?set=0')}>level</button>
    {:else if r.lift}
      <button on:click={() => startLift(1)}>extend</button>
      <button on:click={() => startLift(-1)}>fold</button>
    {:else}
      <button on:click={() => nudge(j, -5)}>-</button>
      <button on:click={() => nudge(j, 5)}>+</button>
    {/if}
  </div>
{/each}
