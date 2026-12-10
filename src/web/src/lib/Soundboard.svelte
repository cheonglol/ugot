<script>
  /* The robot's audio folder, and the files in it.
   *
   * This is the real thing: what the robot holds, at the path it holds it, and
   * a button per file that makes the robot play it. The list comes from the
   * robot's own audio service (getAudioFileList), refreshed by the server every
   * ten seconds, so it cannot drift from the truth.
   */
  import { onMount } from 'svelte'

  let robotDir = '/userdata/ucode/audio'
  let robotFiles = []
  let localFiles = []
  let state = 'loading'
  let sent = ''

  async function load() {
    try {
      const r = await (await fetch('/soundboard')).json()
      robotDir = r.robot_dir || robotDir
      robotFiles = r.robot_files || []
      localFiles = r.files || []
      state = 'ready'
    } catch {
      state = 'unreachable'
    }
  }

  function play(name) {
    sent = name
    fetch('/soundfile?name=' + encodeURIComponent(name)).catch(() => {})
  }

  function kB(n) { return n ? Math.round(n / 1024) + 'k' : '' }

  onMount(load)
</script>

<div class="sb">
  <div class="ptitle">
    soundboard
    <button on:click={load} title="ask the robot again">refresh</button>
  </div>

  <div class="logbox sbfiles">
    <div class="k">on the robot: {robotDir}</div>
    {#each robotFiles as f (f.file)}
      <div class="logline">
        <button class="chip" on:click={() => play(f.file)}>▶ {f.file}</button>
        <span class="k">{kB(f.len)}</span>
      </div>
    {/each}
    {#if !robotFiles.length}
      <div class="logline k">
        {#if state === 'loading'}asking the robot
        {:else if state === 'unreachable'}server not answering
        {:else}nothing in that folder{/if}
      </div>
    {/if}
  </div>

  {#if localFiles.length}
    <div class="k">in this repo, not on the robot: {localFiles.join(', ')}</div>
  {/if}
  {#if sent}<span class="k">sent: {sent}</span>{/if}
</div>
