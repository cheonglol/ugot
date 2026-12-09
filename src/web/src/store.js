import { writable, get } from 'svelte/store'

export const data = writable(null)
export const cfg = writable(null)

export async function post(path) {
  try { return await (await fetch(path)).json() } catch { return null }
}

export async function loadConfig() {
  const j = await post('/config')
  if (j) cfg.set(j)
  return j
}

let polling = false
export function startPolling(ms = 300) {
  if (polling) return
  polling = true
  const tick = async () => {
    try {
      const r = await fetch('/data', { cache: 'no-store' })
      if (r.ok) data.set(await r.json())
    } catch {}
    setTimeout(tick, ms)
  }
  tick()
}

export function lastSample(d) {
  if (!d || !d.samples.length) return null
  for (let i = d.samples.length - 1; i >= 0 && i > d.samples.length - 80; i--) {
    if (d.samples[i].pitch != null) return d.samples[i]
  }
  return d.samples.at(-1)
}

export function lastWith(d, keys) {
  if (!d) return null
  for (let i = d.samples.length - 1; i >= 0 && i > d.samples.length - 80; i--) {
    const s = d.samples[i]
    if (keys.every((k) => s[k] != null)) return s
  }
  return null
}
