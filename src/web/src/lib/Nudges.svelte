<script>
  import { cfg } from '../store.js'
  const ROWS = [
    { role:'tilt_l',  label:'tilt L',  keys:[['[',-1]] },
    { role:'tilt_r',  label:'tilt R',  keys:[[']', 1]] },
    { role:'base',    label:'neck',    keys:[['a', 1],['d',-1]] },
    { role:'bicep',   label:'bicep',   keys:[['q', 1],['e',-1]] },
    { role:'forearm', label:'forearm', keys:[] },
    { role:'wrist',   label:'wrist',   keys:[['shift',1],['ctrl',-1]] }
  ]
  let timers = {}
  function jogStart(j, s) {
    clearInterval(timers[j])
    fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {})
    timers[j] = setInterval(() => fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {}), 120)
  }
  function jogStop(j) { clearInterval(timers[j]); fetch(`/jog_fast?j=${j}&s=0`).catch(() => {}) }
  function nudge(j, d) { fetch(`/nudge?j=${j}&d=${d}`).catch(() => {}) }
  const id = (role) => $cfg?.joints?.[role]
</script>

{#each ROWS as r}
  {@const j = id(r.role)}
  <div class="row">
    <span class="k" style="min-width:60px">{r.label}</span>
    {#each r.keys as [label, sign]}
      <button class="chip"
        on:pointerdown={() => jogStart(j, 20 * sign)}
        on:pointerup={() => jogStop(j)}
        on:pointerleave={() => jogStop(j)}>{label}</button>
    {/each}
    <button on:click={() => nudge(j, -5)}>-</button>
    <button on:click={() => nudge(j, 5)}>+</button>
  </div>
{/each}
