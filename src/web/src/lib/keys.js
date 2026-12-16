/* Every key in one place: hold to jog a joint, tap for an action.
 *
 * A hold is a latch on the server: this file refreshes it while the key is down
 * and clears it on release. The refresh must stop for every way a key can be
 * lost - keyup, window blur, tab hidden, page unload - or the arm keeps moving
 * with nobody pressing anything. That failure looked exactly like "it keeps
 * firing something".
 */
export function attachKeys(getJoints, getSpeeds) {
  const timers = {}
  /* Speed per joint, not one number for all. The arm joints are loaded and sit
     on servos that ignore anything under ~10; 20 was too polite to be twitchy. */
  /* Base speeds; the server multiplies them by the sensitivity modifier and
     hands the result back in /config, so the page and the keys agree. */
  const FALLBACK = { base: 25, bicep: 45, forearm: 45, wrist: 20 }
  const HOLD = {
    a: ['base', -1], d: ['base', 1],
    q: ['bicep', 1], e: ['bicep', -1],
    w: ['forearm', 1], s: ['forearm', -1],
    shift: ['wrist', 1], control: ['wrist', -1]
  }
  /* Three separate things, on purpose:
       q / e   bicep alone
       w / s   forearm alone
       z / x   both together, the gripper arm moving as one
     q/e and w/s kept feeling identical because both drove the bicep. Only z/x
     does that now. */
  const LIFT = { z: 'extend', x: 'fold' }
  const isField = (t) => ['INPUT', 'SELECT', 'TEXTAREA'].includes((t?.tagName || '').toUpperCase())
  const key = (e) => (e.key || '').toLowerCase()

  function send(j, s) {
    fetch(`/latch?j=${j}&s=${s}`).catch(() => {})
  }

  function start(name) {
    if (LIFT[name]) {
      if (timers[name]) return
      fetch(`/armjog?dir=${LIFT[name]}`).catch(() => {})
      timers[name] = setInterval(() => fetch(`/armjog?dir=${LIFT[name]}`).catch(() => {}), 200)
      return
    }
    const spec = HOLD[name]
    if (!spec) return
    const j = getJoints()?.[spec[0]]
    if (!j) return
    if (timers[name]) return            // key repeat must not restart the latch
    const speeds = (getSpeeds && getSpeeds()) || FALLBACK
    const s = (speeds[spec[0]] || FALLBACK[spec[0]] || 25) * spec[1]
    send(j, s)
    timers[name] = setInterval(() => {
      if (!document.hasFocus()) { stopAll(); return }
      send(j, s)
    }, 200)
  }

  function stop(name) {
    const timer = timers[name]
    if (!timer) return
    clearInterval(timer)
    delete timers[name]
    if (LIFT[name]) { fetch('/armjog?stop=1').catch(() => {}); return }
    const spec = HOLD[name]
    const j = spec && getJoints()?.[spec[0]]
    if (j) send(j, 0)
  }

  /* Every way the keyboard can stop telling us the truth. */
  function stopAll() {
    Object.keys(timers).forEach(stop)
  }

  function down(e) {
    if (isField(e.target)) return
    const k = key(e)
    if (HOLD[k] || LIFT[k]) {
      e.preventDefault()
      start(k)
      return
    }
    if (e.ctrlKey || e.metaKey) return      // a shortcut, not a robot command
    if (k === 'alt') { e.preventDefault(); fetch('/clamp?state=open').catch(() => {}); return }
    // [ and ] step the front up or down by three degrees of roll. The tilt
    // controller drives the fore-wheel arms slowly to get there and stops.
    else if (k === '[') fetch('/tiltstep?d=6').catch(() => {})
    else if (k === ']') fetch('/tiltstep?d=-6').catch(() => {})
    else if (k === ' ' || k === '+' || k === '=') { e.preventDefault(); fetch('/clamp?state=close').catch(() => {}) }
    else if (k === '-' || k === '_') { e.preventDefault(); fetch('/clamp?state=open').catch(() => {}) }
    else if (k === 'n') fetch('/neutral').catch(() => {})
  }

  function up(e) {
    const k = key(e)
    if (HOLD[k] || LIFT[k]) {
      e.preventDefault()
      stop(k)
    }
  }

  function onHide() {
    if (document.hidden) stopAll()
  }

  window.addEventListener('keydown', down)
  window.addEventListener('keyup', up)
  window.addEventListener('blur', stopAll)
  document.addEventListener('visibilitychange', onHide)
  window.addEventListener('pagehide', stopAll)

  return () => {
    window.removeEventListener('keydown', down)
    window.removeEventListener('keyup', up)
    window.removeEventListener('blur', stopAll)
    document.removeEventListener('visibilitychange', onHide)
    window.removeEventListener('pagehide', stopAll)
    stopAll()
  }
}
