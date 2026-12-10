<script>
  /* Buttons for the audio files that are actually on the robot, in
     /userdata/ucode/audio. No built-in effects: if a file is not there, it is
     not on the board. The server reads that folder through the robot's own file
     server, so a file put there by any means shows up here. */
  import { onMount } from 'svelte'

  let files = []
  let state = 'loading'
  let last = ''

  async function load() {
    try {
      const r = await (await fetch('/soundboard')).json()
      files = r.files || []
      state = files.length ? 'ready' : 'empty'
    } catch {
      state = 'unreachable'
    }
  }

  function play(name) {
    last = name
    fetch('/soundfile?name=' + encodeURIComponent(name)).catch(() => {})
  }

  onMount(load)
</script>

<div class="sb">
  <div class="ptitle">
    soundboard
    <button on:click={load} title="read the robot's audio folder again">refresh</button>
  </div>
  <div class="sbgrid">
    {#each files as f (f)}
      <button class="chip" on:click={() => play(f)} title={f}>{f.replace(/\.[^.]+$/, '')}</button>
    {/each}
    {#if !files.length}
      <span class="k">
        {#if state === 'loading'}reading the robot
        {:else if state === 'unreachable'}file server not answering on port 7000
        {:else}no files in /userdata/ucode/audio{/if}
      </span>
    {/if}
  </div>
  {#if last}<span class="k">sent: {last}</span>{/if}
</div>
