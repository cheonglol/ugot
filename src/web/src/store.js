import { writable } from 'svelte/store'

export const data = writable(null)
export const cfg = writable(null)
export const heard = writable('mic muted')
export const keyState = writable({})

export async function api(path) {
  try { return await (await fetch(path, { cache: 'no-store' })).json() } catch { return null }
}

export const post = api

export async function loadConfig() {
  const j = await api('/config')
  if (j) cfg.set(j)
  return j
}

let started = false
export function startPolling(ms = 500) {
  if (started) return
  started = true
  const tick = async () => {
    const j = await api('/data')
    if (j) data.set(j)
    setTimeout(tick, ms)
  }
  tick()
}

export function lastSample(d) {
  if (!d || !d.samples?.length) return null
  for (let i = d.samples.length - 1; i >= 0 && i > d.samples.length - 80; i--) {
    if (d.samples[i].pitch != null) return d.samples[i]
  }
  return d.samples.at(-1)
}

export function lastWith(d, keys) {
  if (!d?.samples) return null
  for (let i = d.samples.length - 1; i >= 0 && i > d.samples.length - 80; i--) {
    const s = d.samples[i]
    if (keys.every((k) => s[k] != null)) return s
  }
  return null
}

export const JOINT_NAME = {
  21: 'forewheel L', 51: 'forewheel R', 61: 'base', 62: 'bicep', 63: 'forearm', 64: 'wrist/vice'
}
