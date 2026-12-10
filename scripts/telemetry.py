"""Live webapp: camera feed, arrow-key driving, and the device graphs.

One poller thread owns the gRPC connection. It samples every device, grabs a
camera frame, and applies the latest drive command, so HTTP handlers never touch
the SDK.

    .venv/bin/python scripts/telemetry.py 192.168.100.46 8765

    http://localhost:8765/          camera + arrow keys + panels
    /stream                          MJPEG
    /drive?l=40&r=40                 left and right motor speeds, -140..140
    /stop                            both motors to zero
    /data /mark?name=...

A deadman lives in the poller: if no drive command arrives for 0.6 s the motors
stop. Releasing a key is enough, and a closed tab cannot leave the robot running.

Reason this drives motors directly: model_common_move() produces nothing on this
build - measured zero motor speed and zero yaw for forward, turn and back.
"""

import contextlib
import io
import json
import os
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ugot import ugot

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import config as C

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
BUILD_ID = time.strftime("%H%M%S")
RATE = 10.0
REFRESH = 15.0
DEADMAN = 0.6
JOG_DEADMAN = 0.30   # arm stops quickly; drive keeps the longer one
DRIVE_MOTORS = {"l": list(C.DRIVE_L), "r": list(C.DRIVE_R)}
# Both motors are wired mirrored on this build: forward commands drove the robot
# backwards and turning was reversed. Values here are the server-side polarity,
# so a client sending +speed means "that side forward".
DRIVE_INVERT = {"l": -1, "r": -1}

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "runs")
os.makedirs(OUT, exist_ok=True)
LOGPATH = os.path.join(OUT, "telemetry-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))

lock = threading.Lock()
buf = deque(maxlen=4800)
marks = []
devices = {}
jpeg = {"bytes": None, "t": 0.0}
DRIVE_ACCEL = 100000.0  # no ramp: the wheel speed is whatever you asked for, now
drive = {"l": 0, "r": 0, "t": 0.0, "applied": (0, 0), "v": (0.0, 0.0)}
jog = {}            # joint id -> dict(target, ts, v, sent)
goal = {}           # joint id -> [target angle, timestamp] for /neutral
spin = {"m": None, "s": 0, "until": 0.0}   # one-motor test pulse
clamp = {"cmd": None, "status": None}      # "close" or "open", applied by the poller
tts = {"text": None, "voice": 0}            # typed speech, spoken by the poller
ttsq = {"items": [], "busy": False, "started": 0.0, "dur": 0.0, "next_id": 1}
listen = {"req": 0, "done": 0, "text": None, "t": 0.0, "on": False}   # ASR only, muted by default
_volume = {"v": None}
cam_state = {"s": None}
stop_event = threading.Event()
sdk = {"bot": None}          # shared handle so HTTP can push a command immediately
fastlast = {}                 # (joint, speed) -> monotonic time, to drop duplicate pushes
cmdq = deque(maxlen=64)       # commands for the dedicated writer thread
held = {}                     # joint -> (speed, since): a latch, not a heartbeat
helddrive = {"l": 0, "r": 0, "since": 0.0}
HOLD_MAX = 30.0               # a latch never outlives half a minute without release
prof = {}                     # block -> milliseconds, printed every 40 ticks
batt = {"v": None, "chg": False, "t": 0.0}   # polled every 2 s
lift = {"cmd": None}                        # requested motor angle delta for the shell
flex = {"targets": None, "tid": 0, "t0": 0.0, "last": {}}   # smooth arm interpolation between poses
hold_req = {"on": False}                     # lock the joints so they stop sagging
nudge = {}                                   # joint id -> target angle for fine trim
watch = {}                                   # joint/motor id -> (commanded_at, angle_at_command)
manual = {}          # joint -> time until which we keep our hands off it
last_cmd = {}        # joint -> when we last sent it a speed
stops = {}           # joint -> list of (angle, direction) where it has stalled before
tiltroll = {"to": None, "t0": 0.0}   # tilt commanded in degrees of ROLL, not arm angle
deadzone = {}                         # lever angle where real tilt starts
grab = {"targets": None, "t0": 0.0, "T": 2.0, "joints": tuple(C.LIFT_JOINTS)}   # arm only: no wrist, no tilt   # synchronised move
CALIB_FILE = os.path.join(HERE, "poses", "calib.json")
try:
    with open(CALIB_FILE) as _cf:
        _blob = json.load(_cf)
        offsets = {str(k): float(v) for k, v in _blob.get("offsets", {}).items()}
except Exception:
    _blob = {}
    offsets = {}
for _j in ("61", "62", "63", "64"):
    offsets.setdefault(_j, 0.0)
liftp = {"p": 0.0, "ts": 0.0}                # progress used by /arm
pose_cache = {"mtime": 0.0, "data": None}


def load_flex_poses():
    """Cached: the file is tiny but opening it every tick is not free."""
    path = os.path.join(HERE, "poses", "flex.json")
    try:
        m = os.path.getmtime(path)
        if pose_cache["data"] is None or m != pose_cache["mtime"]:
            with open(path) as fh:
                pose_cache["data"] = json.load(fh)
            pose_cache["mtime"] = m
        return pose_cache["data"]
    except Exception:
        return None
roll_guard = {"last": 0.0, "max": None}      # previous roll, and the captured ceiling
try:
    with open(os.path.join(HERE, "poses", "tilt.json")) as _tf:
        roll_guard["max"] = float(json.load(_tf)["roll"])
except Exception:
    roll_guard["max"] = None
announced = set()   # battery thresholds already spoken this charge cycle
charge_cycle = {"state": None}

BATT_LINES = {
    30:  "Battery at thirty percent.",
    80:  "Battery at eighty percent.",
    100: "Battery full. You can unplug me.",
}
LOW_LINE = "Battery low, thirty percent. Charge me soon."

# Arm motion shaping. A servo that is idle ramps up instead of snapping to full
# speed; a joint already moving fast ignores a sudden reversal that arrives
# inside GRACE, because that is usually a late packet rather than a real command.
JOG_ACCEL = 900.0   # default; overridden at runtime by /tune
TUNE = {"jog_accel": 900.0, "flex_gain": 3.0, "flex_cap": 60.0, "cam_every": 6}   # live knobs
JOG_KICK = C.JOG_KICK
JOG_MAX = 60
JOG_FAST = 20       # above this the joint counts as already moving
GRACE = 0.12        # seconds, measured from the last real change
t0 = time.time()


def now():
    return round(time.time() - t0, 3)


def drive_group(side):
    """Only motors that are actually on the bus; a missing one must not block the rest."""
    want = DRIVE_MOTORS[side]
    present = set(devices.get("motor", ()))
    return [m for m in want if m in present] or []


def discover(bot):
    found = {"servo": set(), "motor": set(), "distance": set()}
    try:
        for d in bot.get_peripheral_devices_list() or []:
            t = (d.get("type") or "").lower()
            try:
                i = int(d.get("deviceId"))
            except (TypeError, ValueError):
                continue
            if t == "servo":
                found["servo"].add(i)
            elif t == "motor":
                found["motor"].add(i)
            elif t in ("infrared", "tof", "distance"):
                found["distance"].add(i)
    except Exception:
        pass
    return found


def _poller_session():
    # the robot may be rebooting: wait for it instead of dying
    while True:
        try:
            bot = ugot.UGOT()
            bot.initialize(ADDR)
            time.sleep(0.3)
            break
        except Exception as e:
            print("waiting for robot:", str(e).splitlines()[0])
            time.sleep(3.0)
    sdk["bot"] = bot                      # the fast path needs a live handle
    global devices
    devices = discover(bot)
    last_refresh = time.time()
    try:
        bot.open_camera()
    except Exception:
        pass

    state = {"t": 0.0}
    tick = 0
    last_ok = time.time()
    with open(LOGPATH, "w") as f:
        while not stop_event.is_set():
            tick += 1
            slot = (tick // 3) % 4
            reading = (tick % 3) == 0
            _t0 = time.perf_counter()
            now_l = time.time()
            with lock:
                latch = [(j, v) for j, (v, ts) in held.items() if now_l - ts < HOLD_MAX]
                expired = [j for j, (v, ts) in held.items() if now_l - ts >= HOLD_MAX]
                for j in expired:
                    held.pop(j, None)
                hd = dict(helddrive)
            try:
                for j, v in latch:
                    bot.turn_servo_speed(int(j), int(v))
                if hd["l"] or hd["r"]:
                    if now_l - hd["since"] < HOLD_MAX:
                        for m in drive_group("l"):
                            bot.turn_motor_speed(m, int(hd["l"] * DRIVE_INVERT["l"]))
                        for m in drive_group("r"):
                            bot.turn_motor_speed(m, int(hd["r"] * DRIVE_INVERT["r"]))
                    else:
                        with lock:
                            helddrive["l"] = helddrive["r"] = 0
            except Exception:
                pass
            with lock:
                batch = list(cmdq); cmdq.clear()
            for it in batch:
                try:
                    if it[0] == "servo":
                        bot.turn_servo_speed(int(it[1]), int(it[2]))
                    elif it[0] == "motor":
                        for m in it[1]:
                            bot.turn_motor_speed(int(m), int(it[2]))
                except Exception:
                    pass
            if time.time() - last_refresh > REFRESH:
                devices = discover(bot)
                last_refresh = time.time()

            if tick % max(1, int(TUNE.get('cam_every', 20))) == 0:
                _c0 = time.perf_counter()
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        frame = bot.read_camera_data()
                    prof['cam'] = (time.perf_counter()-_c0)*1000
                    if frame:
                        if cam_state["s"] != "ok":
                            cam_state["s"] = "ok"
                            print("camera: frames")
                        with lock:
                            jpeg["bytes"] = frame
                            jpeg["t"] = time.time()
                except Exception:
                    pass

            # vice state, every 2 s
            if time.time() - clamp.get("t", 0) > 2.0:
                clamp["t"] = time.time()
                try:
                    st = bot.mechanical_get_clamp_status()
                    if isinstance(st, list) and st:
                        st = st[0]
                    clamp["status"] = st
                except Exception:
                    pass

            # battery, every 2 s; the reading barely changes and the call is not free
            if time.time() - batt["t"] > 2.0:
                try:
                    ps = bot.get_power_status()
                    batt["v"] = int(ps[0])
                    batt["chg"] = bool(ps[1]) or (len(ps) > 2 and ps[2] == 2)
                except Exception:
                    pass
                batt["t"] = time.time()
                v = batt["v"]
                if v is not None:
                    chg_state = "chg" if batt["chg"] else "dis"
                    if charge_cycle["state"] != chg_state:
                        charge_cycle["state"] = chg_state
                        announced.clear()
                    say = None
                    if chg_state == "chg":
                        for thr in (30, 80, 100):
                            if v >= thr and thr not in announced:
                                announced.add(thr)
                                say = BATT_LINES[thr]
                    else:
                        if v <= 30 and "low" not in announced:
                            announced.add("low")
                            say = LOW_LINE
                    if say:
                        with lock:
                            tts["text"] = say
                            tts["voice"] = 0
                        print("battery announce:", v, "%", say)

            rec = dict(state)
            rec["t"] = now()
            rec["batt"] = batt["v"]
            rec["chg"] = batt["chg"]
            # gyro and servo angles every other tick; the rest less often. The
            # command path below runs on every tick, so control rate is no longer
            # tied to how long a full sensor sweep takes.
            if reading and slot == 0 and tick % 4 == 0:
                try:
                    g = bot.read_gyro_data()
                    last_ok = time.time()
                    rec["pitch"] = round(float(g[0]), 2)
                    rec["roll"] = round(float(g[1]), 2)
                    rec["yaw"] = round(float(g[2]), 2)
                except Exception:
                    pass
            sids = sorted(devices["servo"]) if (tick % 5 == 0) else []
            _s0 = time.perf_counter()   # half rate: control stays fast
            if sids:
                try:
                    ang = bot.read_servo_angle(sids)
                    for s in sids:
                        if str(s) in ang:
                            off = offsets.get(str(s), 0.0)
                            val = (ang[str(s)] - off) if off else ang[str(s)]
                            rec["s%d" % s] = val
                            prev = state.get("s%d" % s)
                            if (prev is not None and abs(val - prev) > 1.2
                                    and time.time() - last_cmd.get(int(s), 0) > 0.5):
                                # nobody commanded that: a hand is on the arm
                                manual[int(s)] = time.time() + 1.2

                    if not any("s%d" % s in rec for s in sids):
                        rec["serr"] = "empty response %r" % (ang,)
                except Exception as e:
                    rec["serr"] = str(e)[:120]
            if sids:
                prof['servo'] = (time.perf_counter()-_s0)*1000
            _m0 = time.perf_counter()
            for mid in ([m for m in (21, 31) if m in devices.get('motor', ())] if (tick % 5 == 0) else ()):
                try:
                    ma = bot.read_motor_angle(mid)
                    if str(mid) in ma:
                        rec["a%d" % mid] = ma[str(mid)]
                except Exception:
                    pass
            mids = sorted(devices["motor"]) if (tick % 5 == 0) else []
            if mids:
                try:
                    spd = bot.read_motor_speed(mids)
                    for m in mids:
                        if str(m) in spd:
                            rec["m%d" % m] = spd[str(m)]
                except Exception:
                    pass
            prof['mot'] = (time.perf_counter()-_m0)*1000
            _d0 = time.perf_counter()
            for d in (sorted(devices["distance"]) if (tick % 20 == 0) else []):
                try:
                    rec["d%d" % d] = bot.read_distance_data(d)
                except Exception:
                    pass

            # drive with deadman
            with lock:
                l, r, ts = drive["l"], drive["r"], drive["t"]
            age = time.time() - ts
            want = (l, r) if age <= DEADMAN else (0, 0)
            if True:   # always re-send: the applied-cache could stick and the robot kept the old command
                # Raw motor speeds: the only drive path that actually moves this
                # robot today. The wheelleg_* form calls are accepted and ignored
                # until a model is selected on the robot's own screen.
                L, R = want
                now_d = time.time()
                ddt = min(0.5, max(0.005, now_d - drive.get("tt", now_d)))
                drive["tt"] = now_d
                vl, vr = drive["v"]
                vl += max(-DRIVE_ACCEL * ddt, min(DRIVE_ACCEL * ddt, L - vl))
                vr += max(-DRIVE_ACCEL * ddt, min(DRIVE_ACCEL * ddt, R - vr))
                if abs(L) < 0.5 and abs(vl) < 1.0: vl = 0.0
                if abs(R) < 0.5 and abs(vr) < 1.0: vr = 0.0
                drive["v"] = (vl, vr)
                send_l = int(vl * DRIVE_INVERT["l"])
                send_r = int(vr * DRIVE_INVERT["r"])
                prev = drive.get("sent", (None, None))
                try:
                    if abs(send_l - (prev[0] or 0)) >= 1 or (send_l == 0) != (prev[0] == 0):
                        for m in DRIVE_MOTORS["l"]:
                            bot.turn_motor_speed(m, send_l)
                    if abs(send_r - (prev[1] or 0)) >= 1 or (send_r == 0) != (prev[1] == 0):
                        for m in DRIVE_MOTORS["r"]:
                            bot.turn_motor_speed(m, send_r)
                    drive["sent"] = (send_l, send_r)
                except Exception:
                    pass
                drive["applied"] = want
                rec["cmd"] = [int(vl), int(vr)]

            # joint jogs: ramp up, honour the deadman, and re-send every tick.
            # Re-sending matters: a single speed command makes the servo time out
            # and stop, so a held key moved the arm once and then nothing.
            with lock:
                jitems = [(j, dict(d)) for j, d in jog.items()]
            jdt = 1.0 / RATE
            with lock:
                flexing = set(flex["targets"].keys()) if flex.get("targets") else set()
            for j, d in jitems:
                if int(j) in flexing:
                    continue   # the flex controller owns this joint right now
                if d["target"] and not d.get("since"):
                    d["since"] = time.time()
                elif not d["target"]:
                    d["since"] = 0.0
                if d.get("since") and time.time() - d["since"] > 8.0:
                    d["target"] = 0          # a held key cannot run forever
                target = d["target"] if (time.time() - d["ts"]) <= JOG_DEADMAN else 0
                v = d["v"]
                if v < target:
                    v = min(target, v + JOG_ACCEL * jdt)
                elif v > target:
                    v = max(target, v - JOG_ACCEL * jdt)
                sent = int(round(v))
                if sent and abs(sent) < JOG_KICK:
                    sent = JOG_KICK if sent > 0 else -JOG_KICK
                roll_now = rec.get("roll")
                if int(j) in C.TILT_JOINTS and roll_now is not None:
                    ceiling = roll_guard["max"]
                    growing = abs(roll_now) >= abs(roll_guard["last"])
                    if ceiling is not None and abs(roll_now) >= abs(ceiling) + 1.0 and growing:
                        sent = 0          # never past the pose where all four wheels touch
                    elif abs(roll_now) >= 30.0 and growing:
                        sent = 0          # hard stop if the capture is missing
                ang = rec.get("s%d" % j)
                if manual.get(int(j), 0) > time.time():
                    sent = 0                      # being moved by hand: hands off
                if int(j) == C.J_WRIST and sent:
                    # half speed on the wrist: full speed on alternate ticks only,
                    # because the servo ignores anything under ~10 anyway
                    if tick % 2:
                        sent = 0
                if ang is not None:
                    for (stop_ang, stop_dir) in stops.get(int(j), ()):
                        if stop_dir * sent > 0 and abs(ang - stop_ang) < 3.0:
                            sent = 0          # it stalled here before: do not try again
                    if ang >= C.SERVO_MAX and sent > 0:
                        sent = 0
                    elif ang <= C.SERVO_MIN and sent < 0:
                        sent = 0
                if sent and d["sent"] != sent:
                    if j not in watch and rec.get("s%d" % j) is not None:
                        # slow commands get a longer grace: a speed-10 jog moves
                        # well under a degree in a second
                        win = C.STALL_WINDOW_SLOW if abs(sent) < 20 else C.STALL_WINDOW_FAST
                        watch[j] = (time.time(), rec["s%d" % j], win)
                fresh = time.time() - d.get("sent_at", 0) > 0.3
                try:
                    if sent != d["sent"] or fresh:
                        bot.turn_servo_speed(int(j), sent)
                        d["sent_at"] = time.time()
                        if sent == 0 and d["sent"] != 0:
                            bot.stop_servo(int(j), lock=False)
                except Exception:
                    pass
                d["ts"] = d["ts"]
                with lock:
                    if j in jog:
                        jog[j].update(v=v, sent=sent, since=d.get("since", 0.0), target=d["target"])

            # stall guard: if a joint is commanded but does not move, it is
            # pushing against a stop. Stop it at once - that is what heats the
            # servo and eventually freezes the whole chain.
            for j in list(watch.keys()):
                started, ang0 = watch[j][0], watch[j][1]
                cur = rec.get("s%d" % j)
                if cur is None:
                    continue
                if abs(cur - ang0) >= C.STALL_MIN_DEG:
                    watch[j] = (time.time(), cur)   # moving: reset the clock
                elif time.time() - started > watch[j][2]:
                    try:
                        bot.turn_servo_speed(int(j), 0)
                        bot.stop_servo(int(j), lock=False)
                    except Exception:
                        pass
                    with lock:
                        if j in jog:
                            jog[j]["target"] = 0
                            jog[j]["v"] = 0.0
                    watch.pop(j, None)
                    rec.setdefault("stalled", []).append(j)
                    stops.setdefault(int(j), []).append((cur, 1 if d.get("target", 0) > 0 else -1))
                    print("stall guard: joint", j, "stopped at", cur)

            # fine trim: move one joint by a degree or two and stop there
            with lock:
                nitem = list(nudge.items())
            for j, tgt in nitem:
                cur = rec.get("s%d" % j)
                if cur is None:
                    continue
                err = tgt - cur
                if abs(err) <= 0.8:
                    try:
                        bot.turn_servo_speed(int(j), 0)
                        bot.stop_servo(int(j), lock=False)
                    except Exception:
                        pass
                    with lock:
                        nudge.pop(j, None)
                    continue
                sp = int(max(-10, min(10, err * 6)))
                if abs(sp) < 8:
                    sp = 8 if sp > 0 else -8
                try:
                    bot.turn_servo_speed(int(j), sp)
                except Exception:
                    pass

            # hold: lock every joint in place. Stops the sag, hums instead.
            with lock:
                want_hold = hold_req["on"]
                hold_req["on"] = False
            if want_hold:
                for j in (21, 51, 61, 62, 63, 64):
                    try:
                        bot.stop_servo(int(j), lock=True)
                    except Exception:
                        pass

            # volume, applied once when it changes
            with lock:
                vol = _volume["v"]
                if vol is not None:
                    _volume["v"] = None
            if vol is not None:
                try:
                    bot.set_volume(int(vol))
                except Exception:
                    pass

            # tilt on roll feedback: the arms have a deadzone, so push until the
            # gyro actually moves. 21 negative / 51 positive raises roll.
            with lock:
                tr = dict(tiltroll)
            if tr["to"] is not None:
                roll_now = rec.get("roll")
                if roll_now is None:
                    pass
                else:
                    err = tr["to"] - roll_now
                    if tr.get("sign") is None:
                        with lock:
                            tiltroll["sign"] = 1 if err > 0 else -1
                    elif (err > 0) != (tr["sign"] > 0):
                        with lock:
                            tiltroll["to"] = None      # crossed the target: stop, do not reverse
                    lim = roll_guard.get("max")
                    if abs(err) <= 0.7 or (lim is not None and roll_now >= lim and err > 0):
                        for j in C.TILT_JOINTS:
                            try:
                                bot.turn_servo_speed(int(j), 0)
                            except Exception:
                                pass
                        with lock:
                            tiltroll["to"] = None
                    else:
                        if time.time() - tr["t0"] > 6.0:
                            with lock:
                                tiltroll["to"] = None
                            print("tilt: gave up, no roll change in 6 s")
                        # deadzone: from flat, the first degrees of arm travel tilt
                        # nothing. Jump to the recorded deadzone end instead of
                        # regulating through slack.
                        sp = int(max(-38, min(38, err * 4)))
                        if abs(sp) < 12:
                            sp = 12 if sp > 0 else -12
                        dz_l = deadzone.get("21")
                        dz_r = deadzone.get("51")
                        a_l = rec.get("s21")
                        a_r = rec.get("s51")
                        if dz_l is not None and a_l is not None and err > 0:
                            if a_l > dz_l - 2:
                                sp = 40            # still in slack: drive it out
                        if dz_r is not None and a_r is not None and err > 0:
                            if a_r < dz_r + 2:
                                sp = 40
                        try:
                            bot.turn_servo_speed(int(C.J_TILT_L), -sp)
                            bot.turn_servo_speed(int(C.J_TILT_R), sp)
                        except Exception:
                            pass

            # time-synchronised move: every joint travels its own distance in the
            # same wall-clock time, so they arrive together like a grabber.
            with lock:
                g = dict(grab)
            if g["targets"]:
                left = g["T"] - (time.time() - g["t0"])
                done = True
                for j in g["joints"]:
                    tgt = g["targets"].get(int(j))
                    cur = rec.get("s%d" % j)
                    if tgt is None or cur is None:
                        continue
                    err = tgt - cur
                    if abs(err) <= 2.0:
                        try:
                            bot.turn_servo_speed(int(j), 0)
                        except Exception:
                            pass
                        continue
                    done = False
                    if left <= 0.15:
                        sp = 40 if err > 0 else -40
                    else:
                        sp = err / left * 0.9          # arrive exactly when time is up
                    sp = int(max(-50, min(50, sp)))
                    if abs(sp) < 12:
                        sp = 12 if sp > 0 else -12
                    try:
                        bot.turn_servo_speed(int(j), sp)
                    except Exception:
                        pass
                if done:
                    with lock:
                        grab["targets"] = None
                    print("grab: arrived")

            # coordinated lift: W and S move a single progress value, and every
            # joint follows its interpolated target. That is how a tractor arm
            # works - the bicep cannot rise alone, the forearm must give.
            if time.time() - liftp["ts"] < 1.0:
                try:
                    poses = load_flex_poses()
                    if not poses:
                        raise RuntimeError("no poses")
                    a, b = poses["pickup"], poses["extended"]
                    pr = max(0.0, min(1.0, liftp["p"]))
                    tgt = {}
                    for k in a:
                        if k in b and int(k) in (62, 63, 64):   # not the base
                            tgt[int(k)] = float(a[k]) + (float(b[k]) - float(a[k])) * pr
                    with lock:
                        flex["targets"] = tgt
                        flex["t0"] = time.time()   # never time out while lifting
                except Exception:
                    pass

            # smooth arm flex: every tick, nudge each joint toward its target with
            # a speed proportional to the remaining error, capped low so it eases
            # in instead of slamming. Ends when every joint is within 3 degrees.
            with lock:
                fl = dict(flex)
                if fl["targets"] and not fl.get("t0"):
                    flex["t0"] = time.time()
                    fl["t0"] = flex["t0"]
            if fl["targets"] and time.time() - (fl.get("t0") or 0) > 15.0:
                with lock:
                    flex["targets"] = None
                    flex["t0"] = 0.0
                    flex["last"] = {}
                print("flex: gave up after 15 s")
                fl["targets"] = None
            if fl["targets"]:
                done = True
                seen = 0
                for j, tgt in fl["targets"].items():
                    cur = rec.get("s%d" % j)
                    if cur is None:
                        done = False      # no reading yet: not finished, just unknown
                        continue
                    seen += 1
                    err = tgt - cur
                    if abs(err) <= 3.0:
                        try:
                            bot.turn_servo_speed(int(j), 0)
                            bot.stop_servo(int(j), lock=False)
                        except Exception:
                            pass
                        continue
                    done = False
                    sp = int(max(-TUNE['flex_cap'], min(TUNE['flex_cap'], err * TUNE['flex_gain'])))
                    if abs(sp) < 14:
                        sp = 14 if sp > 0 else -14
                    try:
                        bot.turn_servo_speed(int(j), sp)
                    except Exception:
                        pass
                if done and seen == len(fl["targets"]):
                    with lock:
                        flex["targets"] = None
                        flex["t0"] = 0.0
                        flex["last"] = {}

            # shell lift by motor ANGLE, both motors driven to the same target
            with lock:
                d = lift["cmd"]
                if d is not None:
                    lift["cmd"] = None
            if d is not None:
                try:
                    ref = bot.read_motor_angle(31)
                    cur = float(ref["31"]) if "31" in ref else 0.0
                    target = max(-180, min(180, cur + d))
                    bot.turn_motor_angle(31, int(round(target)), 900, wait=False)
                    bot.turn_motor_angle(21, int(round(target)), 900, wait=False)
                    rec["lift_to"] = round(target, 1)
                except Exception as e:
                    rec["lift_err"] = str(e)[:50]

            # queued voice messages: speak one line at a time, mark each done so the
            # page can show progress. Duration is estimated from length.
            with lock:
                q = ttsq
                if not q["busy"] and q["items"]:
                    nxt = next((i for i in q["items"] if i["state"] == "pending"), None)
                    if nxt:
                        nxt["state"] = "speaking"
                        q["busy"] = True
                        q["started"] = time.time()
                        q["dur"] = max(1.0, 0.062 * len(nxt["text"]) + 0.8)
                        line = nxt["text"]
                else:
                    line = None
                if q["busy"] and line is None and time.time() - q["started"] > q["dur"]:
                    for i in q["items"]:
                        if i["state"] == "speaking":
                            i["state"] = "done"
                    q["busy"] = False
            if line:
                try:
                    bot.play_audio_tts(line, voice_type=0, wait=False)
                except Exception as e:
                    with lock:
                        for i in ttsq["items"]:
                            if i["state"] == "speaking":
                                i["state"] = "error: " + str(e)[:40]
                        ttsq["busy"] = False

            # page can show progress. Duration is estimated from length.
            with lock:
                q = ttsq
                if not q["busy"] and q["items"]:
                    nxt = next((i for i in q["items"] if i["state"] == "pending"), None)
                    if nxt:
                        nxt["state"] = "speaking"
                        q["busy"] = True
                        q["started"] = time.time()
                        q["dur"] = max(1.0, 0.062 * len(nxt["text"]) + 0.8)
                        line = nxt["text"]
                else:
                    line = None
                if q["busy"] and line is None and time.time() - q["started"] > q["dur"]:
                    for i in q["items"]:
                        if i["state"] == "speaking":
                            i["state"] = "done"
                    q["busy"] = False
            if line:
                try:
                    bot.play_audio_tts(line, voice_type=0, wait=False)
                except Exception as e:
                    with lock:
                        for i in ttsq["items"]:
                            if i["state"] == "speaking":
                                i["state"] = "error: " + str(e)[:40]
                        ttsq["busy"] = False

            # typed speech
            with lock:
                say, voice = tts["text"], tts["voice"]
                if say:
                    tts["text"] = None
            if say:
                try:
                    bot.play_audio_tts(say, voice_type=int(voice), wait=False)
                except Exception as e:
                    with lock:
                        listen["text"] = "tts failed: " + str(e)[:60]

            # press-to-talk: the only way to know what the robot hears.
            # Muted by default: nothing listens unless this counter moves.
            with lock:
                ask = (listen["req"] != listen["done"]) or listen["on"]
                if ask:
                    listen["done"] = listen["req"]
            if ask:
                try:
                    heard = bot.start_audio_asr()
                    with lock:
                        listen["text"] = heard
                        listen["t"] = now()
                except Exception as e:
                    with lock:
                        listen["text"] = "asr failed: " + str(e)[:60]

            # clamp: real open/close on the Clamp device, not a servo angle
            with lock:
                c = clamp["cmd"]
            if c:
                try:
                    if c == "close":
                        bot.mechanical_clamp_close()
                    else:
                        bot.mechanical_clamp_release()
                    time.sleep(0.2)
                    with lock:
                        clamp["status"] = bot.mechanical_get_clamp_status()
                        clamp["cmd"] = None
                except Exception as e:
                    with lock:
                        clamp["cmd"] = None
                        clamp["status"] = "error: " + str(e)[:60]

            # one-motor test pulse: spin m at s until "until", then stop
            with lock:
                sp = dict(spin)
            if sp["m"] is not None:
                if time.time() < sp["until"]:
                    try:
                        bot.turn_motor_speed(int(sp["m"]), int(sp["s"]))
                    except Exception:
                        pass
                else:
                    try:
                        bot.turn_motor_speed(int(sp["m"]), 0)
                        bot.stop_motor(int(sp["m"]), lock=False)
                    except Exception:
                        pass
                    with lock:
                        spin["m"] = None

            # position goal: one joint at a time, small pulses, settle between.
            # Driving several at once made the chain chase itself (61 overshot by
            # 170 degrees), because each joint changes its neighbour's load.
            with lock:
                pending = goal.get("queue")
            if pending:
                j = pending[0]
                tgt = goal["targets"][j]
                cur = rec.get("s%d" % j)
                if cur is None:
                    with lock:
                        pending.pop(0)
                else:
                    err = tgt - cur
                    if abs(err) <= 3.0 or goal.get("settle", 0) > 40:
                        with lock:
                            pending.pop(0)
                            goal["settle"] = 0
                        try:
                            bot.turn_servo_speed(int(j), 0)
                            bot.stop_servo(int(j), lock=False)
                        except Exception:
                            pass
                    else:
                        with lock:
                            goal["settle"] = goal.get("settle", 0) + 1
                        speed = int(max(-28, min(28, err * 1.2)))
                        if abs(speed) < 14:
                            speed = 14 if speed > 0 else -14
                        try:
                            bot.turn_servo_speed(int(j), speed)
                            time.sleep(0.09)
                            bot.turn_servo_speed(int(j), 0)
                            bot.stop_servo(int(j), lock=False)
                        except Exception:
                            pass
                        time.sleep(0.12)

            if rec.get("roll") is not None:
                roll_guard["last"] = rec["roll"]
            with lock:
                buf.append(rec)
            if tick % 20 == 0:            # batch the log: a flush per tick costs ~ms
                f.write(json.dumps(rec) + "\n")
                f.flush()
            prof['reads'] = (time.perf_counter()-_t0)*1000
            prof['tick'] = (time.perf_counter()-_t0)*1000
            if tick % 40 == 0:
                print("prof:", {k: round(v,1) for k,v in prof.items()})
            state = rec
            # A dead channel returns empty replies instead of raising, so nothing
            # would ever reconnect. If the robot has said nothing for five
            # seconds, bail out: the supervisor builds a fresh client.
            if time.time() - last_ok > 6.0:
                raise RuntimeError("no data from the robot for 5 s - reconnecting")
            time.sleep(0.005)


def camera_loop():
    # own connection and thread: frames at 10 fps whatever the control loop does
    while not stop_event.is_set():
        try:
            cb = ugot.UGOT()
            cb.initialize(ADDR)
            cb.open_camera()
            while not stop_event.is_set():
                with contextlib.redirect_stdout(io.StringIO()):
                    frame = cb.read_camera_data()
                if frame:
                    if cam_state["s"] != "ok":
                        cam_state["s"] = "ok"
                        print("camera: frames")
                    with lock:
                        jpeg["bytes"] = frame
                        jpeg["t"] = time.time()
                    time.sleep(0.1)
                else:
                    time.sleep(0.05)
        except Exception as e:
            if cam_state["s"] != "err":
                cam_state["s"] = "err"
                print("camera thread:", str(e).splitlines()[0])
            stop_event.wait(2.0)


def command_writer():
    """Own connection: commands never wait behind a sensor read."""
    while not stop_event.is_set():
        try:
            cb = ugot.UGOT()
            cb.initialize(ADDR)
            break
        except Exception:
            stop_event.wait(2.0)
    else:
        return
    while not stop_event.is_set():
        item = None
        with lock:
            if cmdq:
                item = cmdq.popleft()
        if item is None:
            time.sleep(0.01)
            continue
        kind = item[0]
        try:
            if kind == "servo":
                cb.turn_servo_speed(int(item[1]), int(item[2]))
            elif kind == "motor":
                for m in item[1]:
                    cb.turn_motor_speed(int(m), int(item[2]))
        except Exception:
            pass


def poller():
    """Runs the session; if it dies, start it again rather than leaving a dead server."""
    while not stop_event.is_set():
        try:
            _poller_session()
        except Exception as e:
            print("poller crashed, restarting:", str(e).splitlines()[0])
            time.sleep(2.0)


PAGE_FILE = os.path.join(HERE, "src", "page.html")


def page_html():
    # read from disk on every request: editing HTML needs no restart
    with open(PAGE_FILE, encoding="utf-8") as fh:
        return fh.read().replace("__BUILD__", BUILD_ID)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/assets/"):
            name = os.path.basename(u.path)
            try:
                with open(os.path.join(HERE, "src", "web", "dist", "assets", name), "rb") as fh:
                    data = fh.read()
                ctype = "application/javascript" if name.endswith(".js") else "text/css"
                self.send_response(200)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                self._send(404, b'{"error":"no asset"}')
            return
        if u.path in ("/app.js", "/app.css"):
            name = u.path.lstrip("/")
            try:
                with open(os.path.join(HERE, "src", name), "rb") as fh:
                    data = fh.read()
                ctype = "application/javascript" if name.endswith(".js") else "text/css"
                self.send_response(200)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                self._send(404, b'{"error":"no asset"}')
            return
        if u.path == "/":
            dist = os.path.join(HERE, "src", "web", "dist", "index.html")
            if os.path.exists(dist):
                with open(dist, encoding="utf-8") as fh:
                    body = fh.read().replace("__BUILD__", BUILD_ID).encode()
            else:
                body = page_html().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    with lock:
                        data = jpeg["bytes"]
                    if data:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
                        self.wfile.flush()
                    time.sleep(0.1)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif u.path == "/say":
            text = (q.get("text") or [""])[0].strip()
            voice = (q.get("voice") or ["0"])[0]
            if not text:
                self._send(400, b'{"error":"empty"}')
                return
            with lock:
                tts["text"] = text[:400]
                tts["voice"] = 1 if voice == "1" else 0
            self._send(200, json.dumps({"queued": text[:80], "voice": tts["voice"]}).encode())
        elif u.path == "/lift":
            try:
                d = max(-30, min(30, int(float(q.get("d", ["5"])[0]))))
            except ValueError:
                self._send(400, b'{"error":"bad lift"}')
                return
            with lock:
                lift["cmd"] = d
            self._send(200, json.dumps({"d": d}).encode())
        elif u.path == "/flex":
            pose_name = (q.get("to") or ["pickup"])[0]
            try:
                with open(os.path.join(HERE, "poses", "flex.json")) as fh:
                    poses = json.load(fh)
                targets = {int(k): float(v) for k, v in poses[pose_name].items()}
            except Exception as e:
                self._send(400, json.dumps({"error": "no pose: %s" % e}).encode())
                return
            with lock:
                flex["targets"] = targets
            self._send(200, json.dumps({"to": pose_name, "targets": targets}).encode())
        elif u.path == "/hold":
            with lock:
                jog.clear()          # otherwise the jog loop re-releases the joints
                goal.clear()
                flex["targets"] = None
                drive["l"] = drive["r"] = 0
                drive["t"] = time.time()
                hold_req["on"] = True
            self._send(200, b'{"ok":true}')
        elif u.path == "/quiet":
            with lock:
                for j in list(jog.keys()):
                    jog[j]["target"] = 0
                jog.clear()
                goal.clear()
                flex["targets"] = None      # a live flex goal kept driving the arm
                hold_req["on"] = False
                drive["l"] = drive["r"] = 0
                drive["t"] = time.time()
            self._send(200, b'{"ok":true}')
        elif u.path == "/sayq":
            text = (q.get("text") or [""])[0].strip()
            if not text:
                self._send(400, b'{"error":"empty"}')
                return
            with lock:
                item = {"id": ttsq["next_id"], "text": text[:400], "state": "pending"}
                ttsq["next_id"] += 1
                ttsq["items"].append(item)
            self._send(200, json.dumps(item).encode())
        elif u.path == "/sayq/clear":
            with lock:
                ttsq["items"] = [i for i in ttsq["items"] if i["state"] == "speaking"]
            self._send(200, b'{"ok":true}')
        elif u.path == "/arm":
            try:
                d = max(-0.3, min(0.3, float(q.get("d", ["0.08"])[0])))
            except ValueError:
                self._send(400, b'{"error":"bad arm step"}')
                return
            with lock:
                liftp["p"] = max(0.0, min(1.0, liftp["p"] + d))
                liftp["ts"] = time.time()
                pos = liftp["p"]
            self._send(200, json.dumps({"progress": round(pos, 3)}).encode())
        elif u.path == "/zero":
            j = (q.get("j") or ["61"])[0]
            raw = None
            with lock:
                for row in reversed(buf):
                    if row.get("s%s" % j) is not None:
                        raw = row["s%s" % j]
                        break
            if raw is None:
                self._send(503, b'{"error":"no angle yet"}')
                return
            with lock:
                offsets[j] = offsets.get(j, 0.0) + float(raw)
                off = offsets[j]
                try:
                    with open(CALIB_FILE, "w") as fh:
                        json.dump({"offsets": offsets}, fh, indent=2)
                except Exception as e:
                    print("calib save failed:", e)
            self._send(200, json.dumps({"joint": j, "offset": round(off, 1), "now_reads": 0,
                                        "saved": True}).encode())
        elif u.path == "/deadzone":
            if (q.get("set") or ["0"])[0] == "1":
                vals = {}
                with lock:
                    for row in reversed(buf):
                        if row.get("s21") is not None:
                            vals = {"21": row.get("s21"), "51": row.get("s51")}
                            break
                if not vals:
                    self._send(503, b'{"error":"no angles yet"}')
                    return
                try:
                    with open(CALIB_FILE) as fh:
                        blob = json.load(fh)
                except Exception:
                    blob = {}
                blob["deadzone"] = vals
                try:
                    with open(CALIB_FILE, "w") as fh:
                        json.dump(blob, fh, indent=2)
                except Exception:
                    pass
                with lock:
                    deadzone.clear()
                    deadzone.update(vals)
                self._send(200, json.dumps({"deadzone": vals}).encode())
            else:
                with lock:
                    self._send(200, json.dumps({"deadzone": dict(deadzone)}).encode())
        elif u.path == "/threshold":
            if (q.get("set") or ["0"])[0] == "1":
                s = {}
                with lock:
                    for row in reversed(buf):
                        if row.get("roll") is not None:
                            s = row
                            break
                roll = s.get("roll")
                if roll is None:
                    self._send(503, b'{"error":"no attitude yet"}')
                    return
                rec_t = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "kind": "tilt threshold", "roll": roll, "pitch": s.get("pitch"),
                         "levers": {"21": s.get("s21"), "51": s.get("s51")}}
                try:
                    with open(os.path.join(HERE, "poses", "tilt.json"), "w") as fh:
                        json.dump(rec_t, fh, indent=2)
                except Exception:
                    pass
                with lock:
                    roll_guard["max"] = float(roll)
                self._send(200, json.dumps({"threshold": roll, "saved": True}).encode())
            else:
                with lock:
                    self._send(200, json.dumps({"threshold": roll_guard["max"]}).encode())
        elif u.path == "/config":
            with lock:
                payload = {
                    "joints": {"base": C.J_BASE, "bicep": C.J_BICEP, "forearm": C.J_FOREARM,
                               "wrist": C.J_WRIST, "tilt_l": C.J_TILT_L, "tilt_r": C.J_TILT_R},
                    "lift": list(C.LIFT_JOINTS),
                    "tilt": [C.J_TILT_L, C.J_TILT_R],
                    "servo_min": C.SERVO_MIN, "servo_max": C.SERVO_MAX,
                    "tilt_travel": getattr(C, "TILT_TRAVEL", 52),
                    "offsets": dict(offsets),
                    "deadzone": dict(deadzone),
                    "threshold": roll_guard.get("max"),
                }
            try:
                payload["poses"] = sorted(f[:-5] for f in os.listdir(os.path.join(HERE, "poses")) if f.endswith(".json"))
            except Exception:
                payload["poses"] = []
            self._send(200, json.dumps(payload).encode())
        elif u.path == "/calib":
            with lock:
                self._send(200, json.dumps({"offsets": dict(offsets)}).encode())
        elif u.path == "/grab":
            name = (q.get("to") or ["pickup"])[0]
            try:
                T = max(0.4, min(10.0, float(q.get("secs", ["2.0"])[0])))
            except ValueError:
                T = 2.0
            poses = load_flex_poses() or {}
            if name not in poses:
                self._send(400, b'{"error":"no such pose"}')
                return
            # the arm lift owns the bicep and forearm. The wrist (vice) and the
            # front-wheel arms are separate systems and are left alone.
            tgt = {int(k): float(v) for k, v in poses[name].items()
                   if int(k) in C.LIFT_JOINTS}
            with lock:
                flex["targets"] = None
                jog.clear()
                grab["targets"] = tgt
                grab["t0"] = time.time()
                grab["T"] = T
            self._send(200, json.dumps({"to": name, "secs": T, "targets": tgt}).encode())
        elif u.path == "/armjog":
            stop = (q.get("stop") or ["0"])[0] == "1"
            try:
                s = float(q.get("s", ["28"])[0])
            except ValueError:
                s = 28.0
            sign = 1.0 if (q.get("dir") or ["extend"])[0] == "extend" else -1.0
            # bicep and forearm only: the wrist is the vice and must not move
            speeds = {C.J_BICEP: -sign * s, C.J_FOREARM: sign * s * 0.6}
            now_t = time.time()
            with lock:
                flex["targets"] = None     # take the joint away from the flex controller
                for j, v in speeds.items():
                    d = jog.setdefault(j, {"target": 0, "ts": 0.0, "v": 0.0, "sent": 0, "chg": 0.0})
                    d["target"] = 0 if stop else int(v)
                    d["ts"] = now_t
                    d["chg"] = now_t
                    if stop:
                        d["v"] = 0.0
            self._send(200, json.dumps({"dir": "stop" if stop else ("extend" if sign > 0 else "fold"),
                                        "speeds": {str(k): int(v) for k, v in speeds.items()}}).encode())
        elif u.path == "/tune":
            changed = {}
            with lock:
                for k in ("jog_accel", "flex_gain", "flex_cap", "cam_every"):
                    if k in q:
                        try:
                            TUNE[k] = float(q[k][0])
                            changed[k] = TUNE[k]
                        except ValueError:
                            pass
                state = dict(TUNE)
            self._send(200, json.dumps({"changed": changed, "tune": state}).encode())
        elif u.path == "/capture":
            name = (q.get("name") or ["pose"])[0].replace("/", "_")[:24]
            s = {}
            with lock:
                if buf:
                    s = dict(buf[-1])
            arm = {k[1:]: s[k] for k in s if k.startswith("s") and s[k] is not None}
            if not arm:
                self._send(503, b'{"error":"no angles yet"}')
                return
            path = os.path.join(HERE, "poses", name + ".json")
            try:
                with open(path) as fh:
                    old = json.load(fh)
            except Exception:
                old = {}
            old.setdefault("poses", {})
            old["poses"][name] = arm
            old["captured"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            with open(path, "w") as fh:
                json.dump(old, fh, indent=2)
            self._send(200, json.dumps({"saved": path, "angles": arm}).encode())
        elif u.path == "/pose":
            vals = {}
            for k in ("b", "f", "w"):
                if k in q:
                    try:
                        vals[int(k.replace("b", str(C.J_BICEP)).replace("f", str(C.J_FOREARM)).replace("w", str(C.J_WRIST)))] = float(q[k][0])
                    except ValueError:
                        pass
            if not vals:
                self._send(400, b'{"error":"bad pose"}')
                return
            with lock:
                tgt = {j: max(C.SERVO_MIN, min(C.SERVO_MAX, a)) for j, a in vals.items()}
                grab["targets"] = tgt
                grab["joints"] = tuple(tgt.keys())
                grab["t0"] = time.time()
                travel = 0.0
                for j, a in tgt.items():
                    cur = None
                    for row in reversed(buf):
                        if row.get("s%d" % j) is not None:
                            cur = row["s%d" % j]
                            break
                    if cur is not None:
                        travel = max(travel, abs(a - cur))
                grab["T"] = max(0.35, min(3.0, travel / 70.0))
                flex["targets"] = None
            self._send(200, json.dumps({"targets": {str(k): v for k, v in tgt.items()},
                                        "secs": round(grab["T"], 2)}).encode())
        elif u.path == "/tilt":
            to = (q.get("to") or ["up"])[0]
            try:
                with open(os.path.join(HERE, "poses", "tilt.json")) as fh:
                    saved = json.load(fh).get("levers", {})
            except Exception:
                saved = {}
            up_t = {C.J_TILT_L: float(saved.get(str(C.J_TILT_L), -58)),
                    C.J_TILT_R: float(saved.get(str(C.J_TILT_R), 60))}
            if (q.get("set") or ["0"])[0] == "1":
                vals = {}
                with lock:
                    for row in reversed(buf):
                        if row.get("s21") is not None:
                            vals = {"21": row.get("s21"), "51": row.get("s51")}
                            break
                if vals:
                    try:
                        with open(os.path.join(HERE, "poses", "tilt.json"), "w") as fh:
                            json.dump({"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                       "kind": "tilt up", "levers": vals}, fh, indent=2)
                    except Exception:
                        pass
                    self._send(200, json.dumps({"saved": vals}).encode())
                else:
                    self._send(503, b'{"error":"no angles"}')
                return
            tgt = up_t if to == "up" else {C.J_TILT_L: 0.0, C.J_TILT_R: 0.0}
            with lock:
                grab["targets"] = tgt
                grab["joints"] = tuple(tgt.keys())
                grab["t0"] = time.time()
                grab["T"] = 1.2
                tiltroll["to"] = None
                flex["targets"] = None
            self._send(200, json.dumps({"to": to, "targets": {str(k): v for k, v in tgt.items()}}).encode())
        elif u.path == "/tiltroll":
            with lock:
                roll_now = None
                for row in reversed(buf):
                    if row.get("roll") is not None:
                        roll_now = row["roll"]
                        break
            if roll_now is None:
                self._send(503, b'{"error":"no attitude yet"}')
                return
            if "to" in q:
                try:
                    target = float(q["to"][0])
                except ValueError:
                    self._send(400, b'{"error":"bad to"}')
                    return
            else:
                d = float(q.get("d", ["5"])[0])
                base_t = tiltroll["to"] if tiltroll["to"] is not None else roll_now
                target = base_t + d
            lim = roll_guard.get("max")
            if lim is not None:
                target = min(target, float(lim))
            with lock:
                tiltroll["to"] = target
                tiltroll["t0"] = time.time()
            self._send(200, json.dumps({"roll_now": roll_now, "target": target}).encode())
        elif u.path == "/go":
            try:
                j = int(float(q.get("j", ["62"])[0]))
                a = float(q.get("a", ["0"])[0])
            except ValueError:
                self._send(400, b'{"error":"bad go"}')
                return
            a = max(C.SERVO_MIN, min(C.SERVO_MAX, a))
            with lock:
                nudge[j] = a
            self._send(200, json.dumps({"j": j, "to": a}).encode())
        elif u.path == "/nudge":
            try:
                j = int(float(q.get("j", ["63"])[0]))
                d = max(-20.0, min(20.0, float(q.get("d", ["1"])[0])))
            except ValueError:
                self._send(400, b'{"error":"bad nudge"}')
                return
            cur = None
            with lock:
                s = buf[-1] if buf else {}
                cur = s.get("s%d" % j)
            if cur is None:
                self._send(503, b'{"error":"no angle"}')
                return
            target = round(cur + d, 1)
            with lock:
                nudge[j] = target
            self._send(200, json.dumps({"j": j, "from": cur, "to": target}).encode())
        elif u.path == "/audio":
            with lock:
                payload = {"heard": {"text": listen["text"], "t": listen["t"]},
                           "queue": list(ttsq["items"])}
            self._send(200, json.dumps(payload).encode())
        elif u.path == "/battery":
            v = batt["v"]
            if v is None:
                self._send(503, b'{"error":"no reading"}')
                return
            line = "Battery at %d percent." % v
            if batt["chg"]:
                line += " Charging."
            with lock:
                tts["text"] = line
                tts["voice"] = 0
            self._send(200, json.dumps({"level": v, "charging": batt["chg"], "said": line}).encode())
        elif u.path == "/listen":
            mode = (q.get("mode") or ["once"])[0]
            with lock:
                if mode == "on":
                    listen["on"] = True
                elif mode == "off":
                    listen["on"] = False
                else:
                    listen["req"] += 1
                st = listen["on"]
            self._send(200, json.dumps({"live": st}).encode())
        elif u.path == "/volume":
            try:
                v = max(0, min(100, int(float(q.get("v", ["60"])[0]))))
                _volume["v"] = v
            except ValueError:
                self._send(400, b'{"error":"bad volume"}')
                return
            self._send(200, json.dumps({"v": v}).encode())
        elif u.path == "/snap.jpg":
            with lock:
                data = jpeg["bytes"]
            if not data:
                self._send(503, b'{"error":"no frame"}')
            else:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        elif u.path == "/drive":
            with lock:
                drive["l"] = max(-140, min(140, int(float(q.get("l", ["0"])[0]))))
                drive["r"] = max(-140, min(140, int(float(q.get("r", ["0"])[0]))))
                drive["t"] = time.time()
            self._send(200, json.dumps({"l": drive["l"], "r": drive["r"]}).encode())
        elif u.path == "/latch":
            j = int(float(q.get("j", ["0"])[0]))
            s = max(-60, min(60, int(float(q.get("s", ["0"])[0]))))
            with lock:
                if s == 0:
                    held.pop(j, None)
                else:
                    held[j] = (s, time.time())
                jog.pop(j, None)          # latches bypass the jog ramp entirely
            self._send(200, json.dumps({"j": j, "s": s}).encode())
        elif u.path == "/latchdrive":
            L = max(-100, min(100, int(float(q.get("l", ["0"])[0]))))
            R = max(-100, min(100, int(float(q.get("r", ["0"])[0]))))
            with lock:
                helddrive["l"], helddrive["r"] = L, R
                helddrive["since"] = time.time()
                drive["l"], drive["r"] = L, R
            self._send(200, json.dumps({"l": L, "r": R}).encode())
        elif u.path == "/jog_fast":
            try:
                j = int(float(q.get("j", ["0"])[0]))
                s = max(-60, min(60, int(float(q.get("s", ["0"])[0]))))
            except ValueError:
                self._send(400, b'{"error":"bad"}')
                return
            key = (j, s)
            now_m = time.monotonic()
            if now_m - fastlast.get(key, 0) < 0.08:
                self._send(200, json.dumps({"j": j, "s": s, "throttled": True}).encode())
                return
            fastlast[key] = now_m
            # tell the poller the same thing, or it will zero the joint next tick
            now_t = time.time()
            with lock:
                d = jog.setdefault(j, {"target": 0, "ts": 0.0, "v": 0.0, "sent": 0, "chg": 0.0})
                d["target"] = s
                d["ts"] = now_t
                d["chg"] = now_t
                d["v"] = float(s)
                d["sent"] = s
                if s == 0:
                    d["since"] = 0.0
            with lock:
                cmdq.append(("servo", j, s))
            self._send(200, json.dumps({"j": j, "s": s, "queued": True}).encode())
        elif u.path == "/drive_fast":
            try:
                L = max(-100, min(100, int(float(q.get("l", ["0"])[0]))))
                R = max(-100, min(100, int(float(q.get("r", ["0"])[0]))))
            except ValueError:
                self._send(400, b'{"error":"bad"}')
                return
            key = ("drive", L, R)
            now_m = time.monotonic()
            if now_m - fastlast.get(key, 0) < 0.08:
                self._send(200, json.dumps({"l": L, "r": R, "throttled": True}).encode())
                return
            fastlast[key] = now_m
            with lock:
                cmdq.append(("motor", drive_group("l") + drive_group("r"), 0))
            with lock:
                cmdq.append(("motor", drive_group("l"), int(L * DRIVE_INVERT["l"])))
                cmdq.append(("motor", drive_group("r"), int(R * DRIVE_INVERT["r"])))
            with lock:
                drive["l"], drive["r"] = L, R
                drive["t"] = time.time()
            self._send(200, json.dumps({"l": L, "r": R, "immediate": ok}).encode())
        elif u.path == "/jog":
            try:
                j = int(float(q.get("j", ["0"])[0]))
                s = max(-60, min(60, int(float(q.get("s", ["0"])[0]))))
            except ValueError:
                self._send(400, b'{"error":"bad jog"}')
                return
            ignore = False
            with lock:
                cur = jog.setdefault(j, {"target": 0, "ts": 0.0, "v": 0.0, "sent": 0, "chg": 0.0})
                v = cur["v"]
                nowt = time.time()
                if s == cur["target"]:
                    # heartbeat: keep the deadman fed, do not treat it as a change
                    cur["ts"] = nowt
                else:
                    sudden = (abs(v) > JOG_FAST and s * v < 0
                              and (nowt - cur.get("chg", 0.0)) < GRACE)
                    if sudden:
                        ignore = True
                    else:
                        cur["target"] = s
                        cur["ts"] = nowt
                        cur["chg"] = nowt
            self._send(200, json.dumps({"j": j, "s": s, "ignored": ignore}).encode())
        elif u.path == "/clamp":
            state = (q.get("state") or ["status"])[0]
            with lock:
                if state in ("close", "open"):
                    clamp["cmd"] = state
                st = clamp["status"]
            self._send(200, json.dumps({"queued": state, "status": st}).encode())
        elif u.path == "/spin":
            try:
                m = int(float(q.get("m", ["0"])[0]))
                s = max(-140, min(140, int(float(q.get("s", ["45"])[0]))))
                ms = max(200, min(5000, int(float(q.get("ms", ["1500"])[0]))))
            except ValueError:
                self._send(400, b'{"error":"bad spin"}')
                return
            with lock:
                spin["m"] = m
                spin["s"] = s
                spin["until"] = time.time() + ms / 1000.0
            self._send(200, json.dumps({"m": m, "s": s, "ms": ms}).encode())
        elif u.path == "/neutral":
            path = os.path.join(HERE, "poses", "neutral.json")
            if not os.path.exists(path):
                self._send(404, b'{"error":"no neutral pose"}')
                return
            try:
                with open(path) as f:
                    pose = json.load(f)
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}).encode())
                return
            arm = {int(k): float(v) for k, v in (pose.get("arm") or {}).items()}
            # outside in: base first, then outward, so each joint settles unloaded
            order = sorted(arm.keys())
            with lock:
                goal.clear()
                goal["targets"] = arm
                goal["queue"] = order
                goal["settle"] = 0
            self._send(200, json.dumps({"goal": arm}).encode())
        elif u.path == "/stop":
            with lock:
                drive["l"] = drive["r"] = 0
                drive["t"] = time.time()
            self._send(200, b'{"ok":true}')
        elif u.path == "/data":
            with lock:
                # only the recent window, and only the fields the page draws
                keep = ("t", "pitch", "roll", "yaw", "batt", "chg", "d11", "cmd")
                recent = [{k: v for k, v in r.items() if k in keep or k[0] in "sm"}
                          for r in list(buf)[-300:]]
                payload = {"samples": recent,
                           "devices": {k: sorted(v) for k, v in devices.items()},
                           "cam_t": round(jpeg["t"], 2), "tune": dict(TUNE),
                           "vice": clamp.get("status")}
            self._send(200, json.dumps(payload).encode())
        elif u.path == "/mark":
            name = (q.get("name") or ["mark"])[0]
            with lock:
                marks.append({"t": now(), "name": name})
            self._send(200, b'{"ok":true}')
        else:
            self._send(404, b'{"error":"no route"}')


def _release_everything():
    try:
        bot = ugot.UGOT(); bot.initialize(ADDR); time.sleep(0.2)
        for m in (21, 31, 41, 51):
            try: bot.turn_motor_speed(m, 0); bot.stop_motor(m, lock=False)
            except Exception: pass
        for j in (21, 51, 61, 62, 63, 64):
            try: bot.turn_servo_speed(j, 0); bot.stop_servo(j, lock=False)
            except Exception: pass
        print("hardware released")
    except Exception as e:
        print("release skipped:", str(e).splitlines()[0])


if __name__ == "__main__":
    import signal
    threading.Thread(target=poller, daemon=True).start()
    print("log:", LOGPATH)
    print("serving on http://localhost:%d/" % PORT)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.daemon_threads = True

    def _bye(signum, frame):
        print("signal %d: shutting down" % signum)
        stop_event.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _bye)
    signal.signal(signal.SIGINT, _bye)
    try:
        srv.serve_forever()
    finally:
        _release_everything()
        print("stopped")
