<script>
  /* Audio files kept in this repo under sounds/.
   *
   * They cannot be played yet. Every route onto the robot is closed: the file
   * server on 7000 wants a login (three attempts, no session), SSH wants one
   * too, and the gRPC insertAudioFile refuses a file that is not already on the
   * robot ("file is not exist!"). Passing a URL to play_sound_upload produced
   * one download and no sound.
   *
   * So the button is shown disabled with the reason, rather than pretending. It
   * works the moment the robot has the file in /userdata/ucode/audio, and the
   * page will pick it up on refresh with no code change.
   */
  import { onMount } from 'svelte'

  let files = []
  let state = 'loading'

  async function load() {
    try {
      const r = await (await fetch('/soundboard')).json()
      files = r.files || []
      state = files.length ? 'ready' : 'empty'
    } catch {
      state = 'unreachable'
    }
  }

  onMount(load)
</script>

<div class="sb">
  <div class="ptitle">
    soundboard
    <button on:click={load} title="read sounds/ again">refresh</button>
  </div>
  <div class="sbgrid">
    {#each files as f (f)}
      <button class="chip" disabled
        title="the robot cannot play this yet: upload {f} to /userdata/ucode/audio on its file server (port 7000)">
        {f.replace(/\.[^.]+$/, '')}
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
  {#if files.length}
    <div class="k">
      not playable yet: the robot has to own the file first. Its file server
      (192.168.100.46:7000) needs a login, and the SDK has no upload.
    </div>
  {/if}
</div>
