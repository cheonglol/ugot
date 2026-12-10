<script>
  import { keyState } from '../store.js'
  let speed = 75
  let held = {}

  function send() {
    const b = speed
    let L = 0, R = 0
    if (held.up) { L += b; R -= b }
    if (held.down) { L -= b; R += b }
    if (held.left) { L -= b; R -= b }
    if (held.right) { L += b; R += b }
    fetch(`/latchdrive?l=${L}&r=${R}`).catch(() => {})
    keyState.set({ ...held, speed })
  }
  function set(k, v) { held[k] = v; send() }
  // The server stops the wheels if it hears nothing for a second, so a hold
  // needs feeding. Feed only while this window really has focus: a key released
  // in another window never sends keyup, and that is how the wheels ran away.
  let heldSince = 0
  setInterval(() => {
    const any = Object.values(held).some(Boolean)
    if (!any) { heldSince = 0; return }
    if (!document.hasFocus()) { releaseAll(); return }
    if (!heldSince) heldSince = Date.now()
    if (Date.now() - heldSince > 60000) { releaseAll(); return }
    send()
  }, 200)

  const MAP = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }
  function down(e) {
    const m = MAP[e.key]
    if (!m) return
    e.preventDefault()
    if (!held[m]) set(m, true)
  }
  function up(e) {
    const m = MAP[e.key]
    if (!m) return
    e.preventDefault()
    set(m, false)
  }

  // losing focus or closing the tab must not leave the wheels running
  function releaseAll() {
    held = {}
    send()
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('visibilitychange', () => { if (document.hidden) releaseAll() })
    window.addEventListener('pagehide', releaseAll)
  }
</script>

<svelte:window on:keydown={down} on:keyup={up} on:blur={releaseAll} />

<div class="keys">
  <span></span>
  <button class:on={held.up} on:pointerdown={() => set('up', true)} on:pointerup={() => set('up', false)} on:pointerleave={() => set('up', false)}>&#9650;</button>
  <span></span>
  <button class:on={held.left} on:pointerdown={() => set('left', true)} on:pointerup={() => set('left', false)} on:pointerleave={() => set('left', false)}>&#9664;</button>
  <button class:on={held.down} on:pointerdown={() => set('down', true)} on:pointerup={() => set('down', false)} on:pointerleave={() => set('down', false)}>&#9660;</button>
  <button class:on={held.right} on:pointerdown={() => set('right', true)} on:pointerup={() => set('right', false)} on:pointerleave={() => set('right', false)}>&#9654;</button>
</div>

<div class="row">
  <span class="k">speed</span>
  <input type="range" min="10" max="100" bind:value={speed} on:input={send} style="flex:1">
  <span class="k">{speed}</span>
</div>
<div class="row">
  <button on:click={() => fetch('/neutral')}>neutral</button>
  <button on:click={() => fetch('/flex?to=pickup')}>pickup</button>
</div>
<div class="row">
  <button on:click={() => fetch('/flex?to=extended')}>extended</button>
  <button on:click={() => fetch('/hold')}>hold</button>
  <button on:click={() => fetch('/quiet')}>quiet</button>
</div>
