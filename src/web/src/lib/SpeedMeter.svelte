<script>
  /* One slider per key pair: the SPEED that pair sends (turn_servo_speed units).
     There is no torque control in the SDK wrapper - this is not strength. The number on the right is the live commanded
     value while the key is held, otherwise the strength the slider is set to. */
  import { cfg, data, loadConfig, post } from '../store.js'

  const ROWS = [
    { keys: 'A  D',        label: 'neck',    role: 'base' },
    { keys: 'Q  E',        label: 'bicep',   role: 'bicep',  ids: [62] },
    { keys: 'W  S',        label: 'forearm', role: 'forearm', ids: [63] },
    { keys: 'Z  X',        label: 'grabber', role: 'bicep',  ids: [62, 63] },
    { keys: 'SHIFT  CTRL', label: 'wrist',   role: 'wrist',  ids: [64] },
    { keys: '[  ]',        label: 'tilt',    role: 'tilt',   ids: [21, 51] },
  ]

  $: cmd = $data?.now?.cmd?.servo || {}
  $: speeds = $cfg?.speeds || {}

  function setSpeed(role, v) {
    post(`/tune?speed_${role}=${v}`).then(loadConfig)
  }
  function live(r) {
    for (const id of (r.ids || [])) {
      const v = cmd[id]
      if (v) return v
    }
    return 0
  }
</script>

<div class="meter">
  {#each ROWS as r (r.label)}
    {@const speed = speeds[r.role] ?? 20}
    {@const v = live(r)}
    <div class="mrow">
      <span class="mkeys">{r.keys}</span>
      <span class="mlabel">{r.label}</span>
      <input type="range" min="10" max="100" step="5" value={speed}
        on:input={(e) => setSpeed(r.role, +e.currentTarget.value)}
        style="flex:1;min-width:80px"
        title="{r.label}: speed {speed}">
      <span class="mval" class:live={v !== 0}>{v !== 0 ? v : speed}</span>
    </div>
  {/each}
</div>
