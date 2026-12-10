<script>
  /* Two different things, side by side, because they were being confused:
   *
   * preview   plays in this browser, from this laptop. Works now, always.
   * robot     sends the file to the robot's speaker. Needs the file on the
   *           robot itself, and every route onto it is closed: the file server
   *           on 7000 wants a login, SSH wants one too, and the SDK's
   *           insertAudioFile refuses a name that is not already there.
   */
  import { onMount } from 'svelte'

  let files = []
  let state = 'loading'
  let playing = ''

  async function load() {
    try {
      const r = await (await fetch('/soundboard')).json()
      files = r.files || []
      state = files.length ? 'ready' : 'empty'
    } catch {
      state = 'unreachable'
    }
  }

  function preview(name) {
    playing = name
    const el = document.getElementById('sb-audio')
    if (el) {
      el.src = '/sounds/' + encodeURIComponent(name)
      el.play().catch(() => {})
    }
  }

  onMount(load)
</script>

<div class="sb">
  <div class="ptitle">
    soundboard
    <button on:click={load} title="read sounds/ again">refresh</button>
  </div>
  <audio id="sb-audio" />
  <div class="sbgrid">
    {#each files as f (f)}
      {@const label = f.replace(/\.[^.]+$/, '')}
      <button class="chip" on:click={() => preview(f)} title="play in this browser">
        ▶ {label}
      </button>
      <button class="chip" disabled
        title="the robot cannot play this yet: put {f} in /userdata/ucode/audio on the robot's file server">
        robot
      </button>
    {/each}
    {#if !files.length}
      <span class="k">
        {#if state === 'loading'}reading
        {:else if state === 'unreachable'}server not answering
        {:else}no audio in sounds/{/if}
      </span>
    {/if}
  </div>
  {#if playing}<span class="k">previewing {playing} on this laptop</span>{/if}
  {#if files.length}
    <div class="k">
      ▶ plays here. The robot needs the file on its own disk first; its file
      server (192.168.100.46:7000) asks for a login the SDK never gets.
    </div>
  {/if}
</div>
