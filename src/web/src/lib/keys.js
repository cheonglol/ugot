/* every key, in one place: hold to jog, tap for actions */
export function attachKeys(getJoints) {
  const timers = {}
  const HOLD = {
    a: ['base', -1], d: ['base', 1],
    q: ['bicep', 1], e: ['bicep', -1],
    w: ['forearm', 1], s: ['forearm', -1],
    Shift: ['wrist', 1], Control: ['wrist', -1]
  }
  const isField = (t) => ['INPUT', 'SELECT', 'TEXTAREA'].includes((t?.tagName || '').toUpperCase())

  function start(name, joint, sign) {
    const j = getJoints()?.[joint]
    if (!j) return
    stop(name)
    const s = 20 * sign
    fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {})
    timers[name] = setInterval(() => fetch(`/jog_fast?j=${j}&s=${s}`).catch(() => {}), 120)
  }
  function stop(name) {
    if (!timers[name]) return
    clearInterval(timers[name]); delete timers[name]
    const joint = HOLD[name]?.[0]
    const j = getJoints()?.[joint]
    if (j) fetch(`/jog_fast?j=${j}&s=0`).catch(() => {})
  }

  function down(e) {
    if (isField(e.target)) return
    if (HOLD[e.key]) { e.preventDefault(); start(e.key, HOLD[e.key][0], HOLD[e.key][1]); return }
    const lower = e.key.toLowerCase()
    if (HOLD[lower]) { e.preventDefault(); start(lower, HOLD[lower][0], HOLD[lower][1]); return }
    const k = e.key.toLowerCase()
    if (k === '[') { fetch('/tilt?to=up').catch(() => {}) }
    else if (k === ']') { fetch('/tilt?to=flat').catch(() => {}) }
    else if (k === ' ') { e.preventDefault(); fetch('/clamp?state=close').catch(() => {}) }
    else if (k === 'alt') { e.preventDefault(); fetch('/clamp?state=open').catch(() => {}) }
    else if (k === 'n') { fetch('/neutral').catch(() => {}) }
  }
  function up(e) {
    if (HOLD[e.key]) stop(e.key)
  }
  window.addEventListener('keydown', down)
  window.addEventListener('keyup', up)
  return () => {
    window.removeEventListener('keydown', down)
    window.removeEventListener('keyup', up)
    Object.keys(timers).forEach(stop)
  }
}
