<script>
  /* One row per key pair: which joint it drives, the strength it will send
     (from the sensitivity modifier), and a live bar for what is on the wire
     right now. The bar is the commanded value from /data, not the measured
     angle, so it moves the moment a key is pressed. */
  import { cfg, data } from '../store.js'

  const ROWS = [
    { keys: 'A  D',        label: 'neck',    roles: ['base'],    ids: [61] },
    { keys: 'Q  E',        label: 'bicep',   roles: ['bicep'],   ids: [62] },
    { keys: 'W  S',        label: 'forearm', roles: ['forearm'], ids: [63] },
    { keys: 'Z  X',        label: 'grabber', roles: ['bicep', 'forearm'], ids: [62, 63] },
    { keys: 'SHIFT  CTRL', label: 'wrist',   roles: ['wrist'],   ids: [64] },
    { keys: '[  ]',        label: 'tilt',    roles: ['tilt'],    ids: [21, 51] },
  ]

  $: cmd = $data?.now?.cmd?.servo || {}
  $: speeds = $cfg?.speeds || {}

  function strength(r) {
    // what the key will send: the modifier already applied in /config
    const vals = r.roles.map((x) => speeds[x]).filter((v) => v != null)
    return vals.length ? Math.max(...vals) : 0
  }
  function live(r) {
    for (const id of r.ids) {
      const v = cmd[id]
      if (v) return v
    }
    return 0
  }
  const width = (v) => Math.min(100, Math.round(Math.abs(v)))
</script>

<div class="meter">
  {#each ROWS as r (r.label)}
    {@const s = strength(r)}
    {@const v = live(r)}
    <div class="mrow">
      <span class="mkeys">{r.keys}</span>
      <span class="mlabel">{r.label}</span>
      <span class="mtrack" title="commanded {v} of strength {s}">
        <span class="mfill" class:on={v !== 0} style="width:{width(v)}%"></span>
        <span class="mcap" style="width:{width(s)}%"></span>
      </span>
      <span class="mval">{v !== 0 ? v : s}</span>
    </div>
  {/each}
</div>
