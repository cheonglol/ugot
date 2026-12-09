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

import json
import os
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
BUILD_ID = time.strftime("%H%M%S")
RATE = 10.0
REFRESH = 15.0
DEADMAN = 0.6
JOG_DEADMAN = 0.30   # arm stops quickly; drive keeps the longer one
DRIVE_MOTORS = {"l": [21, 31], "r": [41, 51]}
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
DRIVE_ACCEL = 90.0    # units per second: held keys climb from a crawl to full speed
drive = {"l": 0, "r": 0, "t": 0.0, "applied": (0, 0), "v": (0.0, 0.0)}
jog = {}            # joint id -> dict(target, ts, v, sent)
goal = {}           # joint id -> [target angle, timestamp] for /neutral
spin = {"m": None, "s": 0, "until": 0.0}   # one-motor test pulse
clamp = {"cmd": None, "status": None}      # "close" or "open", applied by the poller
tts = {"text": None, "voice": 0}            # typed speech, spoken by the poller
            # typed speech, spoken by the poller
ttsq = {"items": [], "busy": False, "started": 0.0, "dur": 0.0, "next_id": 1}
listen = {"req": 0, "done": 0, "text": None, "t": 0.0, "on": False}   # ASR only, muted by default
_volume = {"v": None}
cam_state = {"s": None}
stop_event = threading.Event()
batt = {"v": None, "chg": False, "t": 0.0}   # polled every 2 s
lift = {"cmd": None}                        # requested motor angle delta for the shell
flex = {"targets": None, "tid": 0, "t0": 0.0, "last": {}}   # smooth arm interpolation between poses
hold_req = {"on": False}                     # lock the joints so they stop sagging
nudge = {}                                   # joint id -> target angle for fine trim
watch = {}                                   # joint/motor id -> (commanded_at, angle_at_command)
liftp = {"p": 0.0, "ts": 0.0}                # 0 = pickup, 1 = extended; W/S walk this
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
JOG_ACCEL = 4000.0  # effectively instant: no ramp
JOG_KICK = 10       # below this the servo barely moves, so never send less
JOG_MAX = 60
JOG_FAST = 20       # above this the joint counts as already moving
GRACE = 0.12        # seconds, measured from the last real change
t0 = time.time()


def now():
    return round(time.time() - t0, 3)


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
            if time.time() - last_refresh > REFRESH:
                devices = discover(bot)
                last_refresh = time.time()

            if tick % 3 == 0:
                # Camera. The SDK prints "No camera data received" on every empty
                # read, which floods the log; swallow it, report once on change.
                try:
                    import contextlib, io as _io
                    with contextlib.redirect_stdout(_io.StringIO()):
                        frame = bot.read_camera_data()
                    if frame:
                        if cam_state["s"] != "ok":
                            cam_state["s"] = "ok"
                            print("camera: frames")
                        with lock:
                            jpeg["bytes"] = frame
                            jpeg["t"] = time.time()
                    elif cam_state["s"] != "empty":
                        cam_state["s"] = "empty"
                        print("camera: no frames from the robot")
                except Exception as e:
                    if cam_state["s"] != "err":
                        cam_state["s"] = "err"
                        print("camera error:", str(e)[:60])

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

            tick += 1
            rec = dict(state)
            rec["t"] = now()
            rec["batt"] = batt["v"]
            rec["chg"] = batt["chg"]
            # gyro and servo angles every other tick; the rest less often. The
            # command path below runs on every tick, so control rate is no longer
            # tied to how long a full sensor sweep takes.
            if tick % 2 == 0:
                try:
                    g = bot.read_gyro_data()
                    last_ok = time.time()
                    rec["pitch"] = round(float(g[0]), 2)
                    rec["roll"] = round(float(g[1]), 2)
                    rec["yaw"] = round(float(g[2]), 2)
                except Exception:
                    pass
            sids = sorted(devices["servo"]) if tick % 2 == 0 else []
            if sids:
                try:
                    ang = bot.read_servo_angle(sids)
                    for s in sids:
                        if str(s) in ang:
                            rec["s%d" % s] = ang[str(s)]
                    if not any("s%d" % s in rec for s in sids):
                        rec["serr"] = "empty response %r" % (ang,)
                except Exception as e:
                    rec["serr"] = str(e)[:120]
            for mid in ((21, 31) if tick % 6 == 0 else ()):
                try:
                    ma = bot.read_motor_angle(mid)
                    if str(mid) in ma:
                        rec["a%d" % mid] = ma[str(mid)]
                except Exception:
                    pass
            mids = sorted(devices["motor"]) if tick % 6 == 0 else []
            if mids:
                try:
                    spd = bot.read_motor_speed(mids)
                    for m in mids:
                        if str(m) in spd:
                            rec["m%d" % m] = spd[str(m)]
                except Exception:
                    pass
            for d in (sorted(devices["distance"]) if tick % 6 == 0 else []):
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
                if int(j) in (21, 51) and roll_now is not None:
                    ceiling = roll_guard["max"]
                    growing = abs(roll_now) >= abs(roll_guard["last"])
                    if ceiling is not None and abs(roll_now) >= abs(ceiling) + 1.0 and growing:
                        sent = 0          # never past the pose where all four wheels touch
                    elif abs(roll_now) >= 30.0 and growing:
                        sent = 0          # hard stop if the capture is missing
                ang = rec.get("s%d" % j)
                if ang is not None:
                    if ang >= 172 and sent > 0:
                        sent = 0
                    elif ang <= -172 and sent < 0:
                        sent = 0
                if sent and d["sent"] != sent:
                    if j not in watch and rec.get("s%d" % j) is not None:
                        # slow commands get a longer grace: a speed-10 jog moves
                        # well under a degree in a second
                        win = 2.2 if abs(sent) < 20 else 0.9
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
                if abs(cur - ang0) >= 0.3:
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

            # coordinated lift: W and S move a single progress value, and every
            # joint follows its interpolated target. That is how a tractor arm
            # works - the bicep cannot rise alone, the forearm must give.
            if time.time() - liftp["ts"] < 1.0:
                try:
                    with open(os.path.join(HERE, "poses", "flex.json")) as fh:
                        poses = json.load(fh)
                    a, b = poses["pickup"], poses["extended"]
                    pr = max(0.0, min(1.0, liftp["p"]))
                    tgt = {}
                    for k in a:
                        if k in b:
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
                    sp = int(max(-16, min(16, err * 1.2)))
                    if abs(sp) < 10:
                        sp = 10 if sp > 0 else -10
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
            f.write(json.dumps(rec) + "\n")
            f.flush()
            state = rec
            # A dead channel returns empty replies instead of raising, so nothing
            # would ever reconnect. If the robot has said nothing for five
            # seconds, bail out: the supervisor builds a fresh client.
            if time.time() - last_ok > 5.0:
                raise RuntimeError("no data from the robot for 5 s - reconnecting")
            time.sleep(0.03)


def poller():
    """Runs the session; if it dies, start it again rather than leaving a dead server."""
    while not stop_event.is_set():
        try:
            _poller_session()
        except Exception as e:
            print("poller crashed, restarting:", str(e).splitlines()[0])
            time.sleep(2.0)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>UGOT drive</title>
<style>
 body{margin:0;padding:10px;background:#111;color:#ddd;font:13px/1.5 system-ui,sans-serif;
      height:100vh;box-sizing:border-box;overflow:hidden}
 h1{font-size:14px;font-weight:600;margin:0 0 8px}
 .k{color:#777;font-weight:400;font-size:11px}
 .grid{display:grid;grid-template-columns:minmax(320px,430px) 200px minmax(320px,1fr);
       gap:12px;height:calc(100vh - 40px);align-items:start}
 .col{max-height:100%;overflow-y:auto}
 img#cam{width:100%;max-height:34vh;object-fit:contain;background:#000;border-radius:6px;display:block}
 button{background:#1e1e1e;border:1px solid #333;color:#ddd;border-radius:6px;padding:5px 9px;cursor:pointer;font:inherit}
 button:hover{border-color:#4ea1ff}
 .row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:6px}
 .keys{display:grid;grid-template-columns:repeat(3,54px);gap:5px}
 .keys button{height:46px;font-size:16px}
 canvas{width:100%;display:block;background:#181818;border-radius:6px}
 .ptitle{color:#888;font-size:11px;margin-top:10px}
 .stat{font-size:12px;color:#9aa0a6}
 .sw{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
</style></head><body>
<h1>UGOT_0638 <span class="k">build __BUILD__</span> <span class="k" id="hb">js --</span></h1>
<div class="grid">
  <!-- left: camera + speech -->
  <div class="col">
    <img id="cam" src="/stream" alt="camera" onerror="this.dataset.dead=1;this.src='/snap.jpg?'+Date.now()">
    <div class="row"><span class="k" id="camstat">camera: ...</span></div>
    <div class="row"><span class="stat" id="stat">waiting...</span></div>
    <div class="row">
      <input id="say" placeholder="type what it should say" style="flex:1;min-width:100px;background:#1e1e1e;border:1px solid #333;color:#ddd;border-radius:6px;padding:5px">
      <button id="saybtn">say</button>
    </div>
    <div class="row"><span class="k">vol</span><input id="vol" type="range" min="0" max="100" value="60" style="flex:1"></div>
    <div class="row">
      <button id="battbtn">battery</button>
      <button id="listenbtn">listen</button>
      <span class="k" id="heard">mic muted</span>
    </div>
  </div>
  <!-- middle: controls -->
  <div class="col">
    <div class="keys">
      <span></span><button data-k="up">&#9650;</button><span></span>
      <button data-k="left">&#9664;</button><button data-k="down">&#9660;</button><button data-k="right">&#9654;</button>
    </div>
    <div class="row"><span class="k">speed</span><input id="spd" type="range" min="10" max="90" value="45" style="flex:1"></div>
    <div class="row">
      <button id="neutral">neutral</button><button id="pickup">pickup</button>
    </div>
    <div class="row">
      <button id="extended">extended</button><button id="hold">hold</button><button id="quiet">quiet</button>
    </div>
    <div class="ptitle">nudge 5&deg;</div>
    <div id="nudges"></div>
    <div class="ptitle">keys</div>
    <div class="k">arrows drive &middot; w/s arm lift &middot; a/d bicep &middot; q/e neck<br>
      [ ] tilt &middot; space grip &middot; alt release &middot; shift/ctrl aim vice &middot; n neutral</div>
  </div>
  <!-- right: graphs -->
  <div class="col" id="graphs"></div>
</div>
<script>
const PORT=location.port||8765;
let held={}, l=0, r=0, polls=0, data=null;
const jogHeld={};                 /* joint id -> interval while a key is held */
const JOGKEY={a:[62,10], d:[62,-10], q:[61,10], e:[61,-10]};
function startJog(j,s){
  stopJog(j, true);
  jogHeld[j]=setInterval(()=>fetch(`/jog?j=${j}&s=${s}`).catch(()=>{}),150);
  fetch(`/jog?j=${j}&s=${s}`).catch(()=>{});
}
function stopJog(j,silent){
  if(jogHeld[j]){ clearInterval(jogHeld[j]); delete jogHeld[j]; }
  if(!silent) fetch(`/jog?j=${j}&s=0`).catch(()=>{});
}

function send(cmd){ fetch('/'+cmd).catch(()=>{}); }
function sendDrive(){
  const base=+document.getElementById('spd').value;
  let L=0,R=0;
  if(held.up){L+=base;R-=base}
  if(held.down){L-=base;R+=base}
  if(held.left){L-=base;R-=base}
  if(held.right){L+=base;R+=base}
  l=L; r=R;
  fetch(`/drive?l=${L}&r=${R}`).catch(()=>{});
}
const KEYMAP={ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right'};
document.addEventListener('keydown',e=>{
  const tag=(e.target.tagName||'').toUpperCase();
  if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA') return;
  const m=KEYMAP[e.key];
  if(m){ e.preventDefault(); if(!held[m]){ held[m]=true; sendDrive(); } return; }
  const k=e.key.toLowerCase();
  if(k==='n'){ send('neutral'); }
  else if(k===' '){ e.preventDefault(); send('clamp?state=close'); }      // space: grip
  else if(k==='alt'){ e.preventDefault(); send('clamp?state=open'); }     // alt: release
  else if(k==='shift'){ startJog(64, 10); }                               // shift: aim the vice
  else if(k==='control'){ startJog(64, -10); }                            // ctrl: aim the other way
  else if(k==='['){ tilt(1); } else if(k===']'){ tilt(-1); }
  else if(k==='w'){ armStep(0.08); }
  else if(k==='s'){ armStep(-0.08); }
  else if(JOGKEY[k]){ const [j,s]=JOGKEY[k]; startJog(j,s); }
});
let armTimer=null;
function armStep(d){
  if(armTimer) clearInterval(armTimer);
  armTimer=setInterval(()=>fetch('/arm?d='+d).catch(()=>{}),180);
  fetch('/arm?d='+d).catch(()=>{});
  document.getElementById('heard').textContent = d>0 ? 'arm up' : 'arm down';
}
document.addEventListener('keyup',e=>{
  const kk=e.key.toLowerCase();
  if(kk==='w'||kk==='s'){ if(armTimer){ clearInterval(armTimer); armTimer=null; } }
  else {
  const m=KEYMAP[e.key];
  if(m){ held[m]=false; sendDrive(); return; }
  const k=e.key.toLowerCase();
  if(k==='shift'||k==='control'){ stopJog(64); }
  else if(JOGKEY[k]) stopJog(JOGKEY[k][0]);
  }
});
function jog(j,s){ fetch(`/jog?j=${j}&s=${s}`).catch(()=>{});
  setTimeout(()=>fetch(`/jog?j=${j}&s=0`).catch(()=>{}),250); }
function tilt(sign){ fetch(`/jog?j=21&s=${sign*8}`).catch(()=>{});
  fetch(`/jog?j=51&s=${-sign*8}`).catch(()=>{});
  setTimeout(()=>{ fetch('/jog?j=21&s=0').catch(()=>{}); fetch('/jog?j=51&s=0').catch(()=>{}); },250); }
document.querySelectorAll('.keys button').forEach(b=>{
  const k=b.dataset.k;
  b.onpointerdown=()=>{ held[k]=true; sendDrive(); };
  b.onpointerup=b.onpointerleave=()=>{ held[k]=false; sendDrive(); };
});
document.getElementById('saybtn').onclick=()=>{
  const el=document.getElementById('say'), v=el.value.trim();
  if(!v) return;
  fetch('/say?text='+encodeURIComponent(v)).catch(()=>{});
  el.value=''; el.blur();
};
document.getElementById('say').addEventListener('keydown',e=>{
  if(e.key==='Enter'){ e.preventDefault(); document.getElementById('saybtn').click(); }
});
document.getElementById('vol').onchange=e=>{
  fetch('/volume?v='+e.target.value).catch(()=>{});
  document.getElementById('heard').textContent='volume '+e.target.value;
};
document.getElementById('battbtn').onclick=()=>fetch('/battery').then(r=>r.json()).then(j=>{
  document.getElementById('heard').textContent='battery '+j.level+'%'+(j.charging?' charging':'');
}).catch(()=>{});
document.getElementById('listenbtn').onclick=()=>{ fetch('/listen').catch(()=>{});
  document.getElementById('heard').textContent='listening...'; };
['neutral','pickup','extended','hold','quiet'].forEach(id=>{
  document.getElementById(id).onclick=()=>{
    if(id==='neutral') send('neutral');
    else if(id==='hold') send('hold');
    else if(id==='quiet') send('quiet');
    else send('flex?to='+id);
    document.getElementById('heard').textContent=id;
  };
});
const NUDGE={21:'tilt L',51:'tilt R',61:'neck',62:'bicep',63:'forearm',64:'wrist'};
document.getElementById('nudges').innerHTML=Object.entries(NUDGE).map(([id,name])=>
  `<div class="row"><span class="k" style="min-width:56px">${name}</span>
   <button data-j="${id}" data-d="-5">-</button><button data-j="${id}" data-d="5">+</button></div>`).join('');
document.querySelectorAll('#nudges button').forEach(b=>b.onclick=()=>{
  fetch(`/nudge?j=${b.dataset.j}&d=${b.dataset.d}`).catch(()=>{});
  document.getElementById('heard').textContent='nudge '+b.dataset.j+' '+b.dataset.d+' deg';
});
setInterval(()=>{ const h=document.getElementById('hb'); if(h) h.textContent='js '+new Date().toLocaleTimeString(); },500);

const SERIES=[
  {id:'att', title:'attitude', lo:-40, hi:40, pick:k=>['pitch','roll','yaw'].includes(k)},
  {id:'mot', title:'motors',  lo:-140, hi:140, pick:k=>k[0]==='m'},
  {id:'srv', title:'servos',  lo:-180, hi:180, pick:k=>k[0]==='s'}
];
const COL=["#4ea1ff","#ff9f40","#43d17a","#e35d6a","#b07cff","#22d3ee"];
function last(){
  if(!data || !data.samples.length) return null;
  // newest row that actually carries readings
  for(let i=data.samples.length-1; i>=0 && i>data.samples.length-60; i--){
    const s=data.samples[i];
    if(s.pitch!=null) return s;
  }
  return data.samples[data.samples.length-1];
}
function keys(){
  // sensors are read on alternating ticks, so the newest row may be short.
  // Union the recent window instead of trusting one sample.
  if(!data) return [];
  const set=new Set();
  data.samples.slice(-60).forEach(s=>Object.keys(s).forEach(k=>{ if(k!=='t'&&k!=='cmd') set.add(k); }));
  return Array.from(set);
}
function drawPanel(p){
  const ks=keys().filter(p.pick);
  let box=document.getElementById('box-'+p.id);
  if(!ks.length){ if(box) box.remove(); return; }
  if(!box){
    box=document.createElement('div'); box.id='box-'+p.id;
    box.innerHTML=`<div class="ptitle">${p.title}</div><canvas id="cv-${p.id}"></canvas><div class="k" id="lg-${p.id}"></div>`;
    document.getElementById('graphs').appendChild(box);
  }
  const c=document.getElementById('cv-'+p.id), h=120;
  c.style.height=h+'px'; c.width=c.clientWidth*devicePixelRatio; c.height=h*devicePixelRatio;
  const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
  const W=c.clientWidth, d=data.samples, n=d.length;
  const t0=d[0].t, t1=d[n-1].t, span=Math.max(0.01,t1-t0);
  x.clearRect(0,0,W,h);
  x.strokeStyle='#262626';
  for(let i=0;i<=4;i++){ const y=6+(h-16)*i/4; x.beginPath(); x.moveTo(0,y); x.lineTo(W,y); x.stroke(); }
  const Y=v=>6+(h-16)*(1-(v-p.lo)/(p.hi-p.lo));
  ks.forEach((k,i)=>{
    x.strokeStyle=COL[i%COL.length]; x.lineWidth=1.6; x.beginPath(); let f=true;
    d.forEach(s=>{ const v=s[k]; if(v==null) return; const px=(s.t-t0)/span*W, py=Y(v);
      if(f){x.moveTo(px,py);f=false} else x.lineTo(px,py); });
    x.stroke();
  });
  const lt=last();
  document.getElementById('lg-'+p.id).innerHTML=ks.map((k,i)=>
    `<span class="sw" style="background:${COL[i%COL.length]}"></span>${k} <b style="color:#ddd">${lt[k]}</b>`).join(' &nbsp; ');
}
function load(){
  polls++;
  statEl().textContent='poll '+polls+' ...';
  fetch('/data',{cache:'no-store'}).then(r=>{ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
  .then(j=>{
    data=j; const lt=last();
    if(!lt){ statEl().textContent='poly '+polls+': server up, no samples - robot on Wi-Fi?'; return; }
    SERIES.forEach(drawPanel);
    statEl().innerHTML='<span style="color:#555">poll '+polls+' n='+j.samples.length+'</span> '+
      `pitch ${lt.pitch} roll ${lt.roll} yaw ${lt.yaw} `+(lt.batt!=null?`batt ${lt.batt}%`:'');
    document.getElementById('camstat').textContent='camera '+(j.cam_t?'live':'none');
  })
  .catch(e=>{ statEl().textContent='fetch failed: '+e.message+' - is ./serve.sh up?'; });
}
function statEl(){ return document.getElementById('stat'); }
// holding a key must keep the server fed: it stops anything idle after 1.2 s
setInterval(()=>{ if(held.up||held.down||held.left||held.right) sendDrive(); },200);
setInterval(load,300); load();
</script></body></html>
"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/":
            body = PAGE.replace("__BUILD__", BUILD_ID).encode()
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
                           "cam_t": round(jpeg["t"], 2)}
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
