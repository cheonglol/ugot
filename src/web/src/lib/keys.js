/* Every key in one place: hold to jog a joint, tap for an action.
 *
 * A hold is a latch on the server: this file refreshes it while the key is down
 * and clears it on release. The refresh must stop for every way a key can be
 * lost - keyup, window blur, tab hidden, page unload - or the arm keeps moving
 * with nobody pressing anything. That failure looked exactly like "it keeps
 * firing something".
 */
export function attachKeys(getJoints) {
  const timers = {}
  const HOLD = {
    a: ['base', -1], d: ['base', 1],
    q: ['bicep', 1], e: ['bicep', -1],
    r: ['forearm', 1], f: ['forearm', -1],
    shift: ['wrist', 1], control: ['wrist', -1]
  }
  /* One key pair, one joint. w/s used to drive the bicep and forearm together
     while q/e drove the bicep alone, so both pairs rotated the same thing and
     the arm felt like one key. The coordinated lift stays on the page buttons;
     the keyboard gives every joint its own pair. */
  const LIFT = {}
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
    const s = 20 * spec[1]
    send(j, s)
    timers[name] = setInterval(() => {
      if (!document.hasFocus()) { stopAll(); return }
      send(j, s)
    }, 120)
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
    // [ and ] trim the resting angle by a degree. The suspension then drifts
    // the arms there slowly; nothing snaps.
    else if (k === '[') fetch('/level?trim=1').catch(() => {})
    else if (k === ']') fetch('/level?trim=-1').catch(() => {})
    else if (k === ' ') { e.preventDefault(); fetch('/clamp?state=close').catch(() => {}) }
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
