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
DEADMAN = 1.2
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
                try:
                    for m in DRIVE_MOTORS["l"]:
                        bot.turn_motor_speed(m, int(vl * DRIVE_INVERT["l"]))
                    for m in DRIVE_MOTORS["r"]:
                        bot.turn_motor_speed(m, int(vr * DRIVE_INVERT["r"]))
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
                try:
                    bot.turn_servo_speed(int(j), sent)
                    if sent == 0 and d["sent"] != 0:
                        # limp, not locked: a locked servo hums against gravity
                        bot.stop_servo(int(j), lock=False)
                except Exception:
                    pass
                d["ts"] = d["ts"]
                with lock:
                    if j in jog:
                        jog[j].update(v=v, sent=sent, since=d.get("since", 0.0), target=d["target"])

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
 body{font:13px/1.5 system-ui,sans-serif;background:#111;color:#ddd;margin:0;padding:10px;
      height:100vh;overflow:hidden;box-sizing:border-box}
 h1{font-size:14px;font-weight:600;margin:0 0 8px}
 .top{display:grid;grid-template-columns:minmax(320px,440px) 210px minmax(300px,1fr);
      gap:12px;align-items:start;height:calc(100vh - 34px);overflow:hidden}
 .cam{grid-column:1;grid-row:1}
 .pad{grid-column:2;grid-row:1;max-height:calc(100vh - 50px);overflow-y:auto}
 .cam{max-height:calc(100vh - 50px);overflow-y:auto}
 #panels{max-height:calc(100vh - 50px)}
 #stat{grid-column:1 / span 2;grid-row:2}
 #panels{grid-column:3;grid-row:1 / span 2;max-height:80vh;overflow-y:auto}
 @media (max-width:1100px){
   .top{grid-template-columns:1fr}
   .cam,.pad,#stat,#panels{grid-column:1;grid-row:auto}
   #panels{max-height:none}
 }
 .cam{flex:0 0 auto}
 .cam img{width:100%;max-height:34vh;object-fit:contain;border-radius:6px;background:#000;display:block}
 .pad{flex:0 0 200px}
 .keys{display:grid;grid-template-columns:repeat(3,56px);grid-template-rows:repeat(2,56px);gap:6px}
 .keys button{background:#1e1e1e;border:1px solid #333;color:#ddd;border-radius:8px;font-size:18px;cursor:pointer}
 .keys button.on{background:#2a3a4d;border-color:#4ea1ff;color:#fff}
 .keys .sp{visibility:hidden}
 .row{display:flex;gap:14px;flex-wrap:wrap;margin-top:8px;color:#9aa0a6;font-size:12px}
 .row b{color:#ddd}
 .panel{margin-top:12px}
 #panels{max-height:44vh;overflow-y:auto;padding-right:4px}
 #panels::-webkit-scrollbar{width:8px}
 #panels::-webkit-scrollbar-thumb{background:#333;border-radius:4px}
 .ptitle{font-size:12px;color:#888}
 canvas{width:100%;display:block;background:#181818;border-radius:6px}
 .legend{display:flex;gap:16px;overflow-x:auto;white-space:nowrap;font-size:12px;color:#9aa0a6;margin-top:4px;padding-bottom:4px}
 .sw{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px;vertical-align:middle}
 kbd{background:#222;border:1px solid #3a3a3a;border-radius:4px;padding:1px 5px;font-size:11px}
</style></head><body>
<h1>UGOT_0638 <span style="color:#777">drive</span> <span id="build" style="color:#555;font-size:11px">build __BUILD__</span></h1>
<div class="top">
  <div class="cam"><img id="cam" src="/stream" alt="camera">
    <div class="row" id="camstat" style="font-size:12px;color:#888">camera: connecting...</div>
    <div class="row" style="margin-top:6px">
      <input id="saytext" class="chip" style="flex:1;min-width:110px;text-align:left" placeholder="type something for it to say">
      <select id="voice" class="chip"><option value="0">female</option><option value="1">male</option></select>
      <button class="chip" id="saybtn">say</button>
    </div>
    <div class="row">
      <button class="chip" id="listenbtn">listen</button>
      <button class="chip" id="battbtn">battery</button>
      <label style="color:#888;font-size:12px;align-self:center"><input type="checkbox" id="miclive"> mic live</label>
      <label style="color:#888;font-size:12px;align-self:center">vol <input id="vol" type="range" min="0" max="100" value="60" style="width:66px;vertical-align:middle"></label>
      <span id="heard" style="font-size:12px;color:#9aa0a6;align-self:center">mic muted</span>
    </div>
  </div>
  <div class="pad">
    <div class="keys">
      <span class="sp"></span><button data-k="up">&#9650;</button><span class="sp"></span>
      <button data-k="left">&#9664;</button><button data-k="down">&#9660;</button><button data-k="right">&#9654;</button>
    </div>
    <div class="row" style="margin-top:10px">
      <label>speed <input id="spd" type="range" min="10" max="90" value="45" style="width:100%"></label>
    </div>
    <div class="row">
      <label><input type="checkbox" id="flipud"> invert up/down</label>
      <label><input type="checkbox" id="swap"> swap L/R</label>
    </div>
    <div class="row">
      <button class="chip" id="armUp" title="raise whole arm">arm &uarr;</button>
      <button class="chip" id="armDn" title="lower whole arm">arm &darr;</button>
      <button class="chip" id="pickupBtn" title="drive the arm to the pickup pose" style="border-color:#4ea1ff;color:#cfe6ff">pickup</button>
    </div>
    <div class="row">
      <button class="chip" id="t21">21</button>
      <button class="chip" id="t31">31</button>
      <button class="chip" id="t41">41</button>
      <button class="chip" id="t51">51</button>
      <span style="color:#666;align-self:center">spin 1 s</span>
    </div>
    <div class="row"><span><kbd>arrows</kbd> or WASD. Release to stop.</span></div>
    <div id="acts"></div>
  </div>
<div class="row" id="stat">waiting...</div>
<div id="panels"></div>
</div>
<script>
const PANELS=[
 {id:'att', title:'attitude', lo:-30, hi:30, pick:k=>['pitch','roll','yaw'].includes(k)},
 {id:'mot', title:'motor speed', lo:-140, hi:140, pick:k=>k[0]==='m'},
 {id:'srv', title:'servo angles', lo:-180, hi:180, pick:k=>k[0]==='s'}
];
const COLORS=["#4ea1ff","#ff9f40","#43d17a","#e35d6a","#b07cff","#22d3ee"];
let data=null, held={}, l=0, r=0;
document.addEventListener('DOMContentLoaded',()=>{
  const u=document.getElementById('flipud'), s=document.getElementById('swap');
  u.checked = localStorage.getItem('ugot.flipud')==='1';
  s.checked = localStorage.getItem('ugot.swap')==='1';
  u.onchange = s.onchange = apply;
});
function last(){ return data && data.samples.length ? data.samples[data.samples.length-1] : null; }
function keys(){ const x=last(); return x? Object.keys(x).filter(k=>k!=='t'&&k!=='cmd') : []; }
function send(){
  fetch(`/drive?l=${Math.round(l)}&r=${Math.round(r)}`).catch(()=>{});
}
// the server stops the motors after 0.6 s without a command, so hold keys send a heartbeat
setInterval(()=>{ if(Object.values(held).some(Boolean)) send(); }, 200);
function apply(){
  const base=+document.getElementById('spd').value;
  const swap=document.getElementById('swap');
  localStorage.setItem('ugot.swap', swap.checked?'1':'0');
  // The two motors are mounted mirrored: the same command spins the chassis.
  // Measured: L+R+ gave -15.6 deg yaw, L+R- gave -2.1. So straight travel needs
  // opposite signs, and a spin needs matching signs.
  let up=held.up, down=held.down;
  const ud=document.getElementById('flipud').checked;
  localStorage.setItem('ugot.flipud', ud?'1':'0');
  if(ud){ const t=up; up=down; down=t; }
  // Measured: the two motor groups are axles, not sides.
  // Opposite signs translate, matching signs spin in place.
  //   L+R+ -> translate   L+R- -> translate (clean)   L-R- -> spin
  let L=0,R=0;
  if(up){L+=base;R-=base}
  if(down){L-=base;R+=base}
  if(held.left){L-=base;R-=base}
  if(held.right){L+=base;R+=base}
  if(swap.checked){ const t=L; L=R; R=t; }
  l=Math.max(-140,Math.min(140,L));
  r=Math.max(-140,Math.min(140,R));
  document.querySelectorAll('.keys button').forEach(b=>{
    const k=b.dataset.k; b.classList.toggle('on',!!held[k]);
  });
  send();
}
function setKey(k,v){ if(held[k]===v) return; held[k]=v; apply(); }
document.addEventListener('keydown',e=>{
  const m={ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right'}[e.key];
  if(m){ e.preventDefault(); setKey(m,true); }
});
document.addEventListener('keyup',e=>{
  const m={ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right'}[e.key];
  if(m){ e.preventDefault(); setKey(m,false); }
});
document.querySelectorAll('.keys button').forEach(b=>{
  b.addEventListener('pointerdown',()=>setKey(b.dataset.k,true));
  b.addEventListener('pointerup',()=>setKey(b.dataset.k,false));
  b.addEventListener('pointerleave',()=>setKey(b.dataset.k,false));
});
window.addEventListener('blur',()=>{held={};apply();});
function pulse(m){
  const base=+document.getElementById('spd').value;
  fetch(`/spin?m=${m}&s=${base}&ms=1000`).catch(()=>{});
}
const ARM_ALL=[61,62,63,64];
function armAll(dir,on){
  const spd=+document.getElementById('spd').value;
  ARM_ALL.forEach(id=>setJog(id,on,dir*Math.min(22,spd)));
}
/* one click, one bounded move - no key holding, no runaway */
const ACTIONS=[
  ['neutral','/neutral'], ['pickup','/flex?to=pickup'], ['extended','/flex?to=extended'],
  ['hold','/hold'], ['quiet','/quiet']
];
const NUDGE={61:'neck',62:'bicep',63:'forearm',64:'wrist',21:'tilt L',51:'tilt R'};
function buildActs(){
  const h=document.getElementById('acts');
  if(!h) return;
  h.innerHTML='<div class="ptitle" style="margin-top:10px">actions</div>'+
    '<div class="row">'+ACTIONS.map(([n,u])=>`<button class="chip act" data-url="${u}">${n}</button>`).join('')+'</div>'+
    '<div class="ptitle" style="margin-top:8px">nudge 5&deg;</div>'+
    Object.entries(NUDGE).map(([id,name])=>
      `<div class="row" style="margin-top:2px"><span style="min-width:58px;color:#bbb">${name}</span>
        <button class="chip nud" data-j="${id}" data-d="-5">-</button>
        <button class="chip nud" data-j="${id}" data-d="5">+</button></div>`).join('');
  h.querySelectorAll('.act').forEach(b=>b.onclick=()=>{
    fetch(b.dataset.url).catch(()=>{});
    document.getElementById('heard').textContent=b.textContent;
  });
  h.querySelectorAll('.nud').forEach(b=>b.onclick=()=>{
    fetch(`/nudge?j=${b.dataset.j}&d=${b.dataset.d}`).catch(()=>{});
    document.getElementById('heard').textContent='nudge s'+b.dataset.j+' '+b.dataset.d+'\u00b0';
  });
}
buildActs();
document.getElementById('pickupBtn').onclick=()=>{
  fetch('/flex?to=pickup').catch(()=>{});
  document.getElementById('heard').textContent='arm -> pickup';
};
['armUp','armDn'].forEach((id,i)=>{
  const el=document.getElementById(id);
  el.addEventListener('pointerdown',()=>armAll(i===0?1:-1,true));
  el.addEventListener('pointerup',()=>armAll(1,false));
  el.addEventListener('pointerleave',()=>armAll(1,false));
});
document.getElementById('t21').onclick=()=>pulse(21);
document.getElementById('t31').onclick=()=>pulse(31);
document.getElementById('t41').onclick=()=>pulse(41);
document.getElementById('t51').onclick=()=>pulse(51);
function drawPanel(p){
  const ks=keys().filter(p.pick); const box=document.getElementById('box-'+p.id);
  if(!ks.length){ if(box) box.remove(); return; }
  let el=box;
  if(!el){
    el=document.createElement('div'); el.className='panel'; el.id='box-'+p.id;
    el.innerHTML='<div class="ptitle">'+p.title+'</div><canvas id="cv-'+p.id+'"></canvas><div class="legend" id="lg-'+p.id+'"></div>';
    document.getElementById('panels').appendChild(el);
  }
  const c=document.getElementById('cv-'+p.id);
  const h=130; c.style.height=h+'px'; c.width=c.clientWidth*devicePixelRatio; c.height=h*devicePixelRatio;
  const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
  const W=c.clientWidth,H=h,d=data.samples,n=d.length;
  const t0=d[0].t,t1=d[n-1].t,span=Math.max(1e-3,t1-t0);
  x.clearRect(0,0,W,H);
  x.strokeStyle='#262626';
  for(let i=0;i<=4;i++){const y=6+(H-16)*i/4;x.beginPath();x.moveTo(0,y);x.lineTo(W,y);x.stroke();}
  const Y=v=>6+(H-16)*(1-(v-p.lo)/(p.hi-p.lo));
  ks.forEach((k,idx)=>{
    x.strokeStyle=COLORS[idx%COLORS.length];x.lineWidth=1.6;
    if(k==='yaw')x.setLineDash([3,3]);
    x.beginPath();let f=true;
    d.forEach(s=>{const v=s[k];if(v==null)return;const px=(s.t-t0)/span*W,py=Y(v);
      if(f){x.moveTo(px,py);f=false}else x.lineTo(px,py);});
    x.stroke();x.setLineDash([]);
  });
  const lt=last();
  document.getElementById('lg-'+p.id).innerHTML=ks.map((k,idx)=>
    `<span><span class="sw" style="background:${COLORS[idx%COLORS.length]}"></span>${k} <b>${lt[k]??'—'}</b></span>`).join('');
}
let camLast=null, camTicks=0, camDead=false, snapTimer=null;
function startSnapshot(){
  if(snapTimer) return;
  camDead=true;
  snapTimer=setInterval(()=>{
    document.getElementById('cam').src='/snap.jpg?t='+Date.now();
  },180);
}
document.getElementById('cam').addEventListener('error',()=>{ startSnapshot(); });
function camHealth(j){
  const el=document.getElementById('camstat');
  if(camDead){ el.textContent='camera: snapshot mode (MJPEG failed)'; return; }
  if(j.cam_t===undefined){ el.textContent='camera: no frames from robot'; return; }
  if(camLast===null || j.cam_t!==camLast){ camTicks++; camLast=j.cam_t; el.textContent='camera: live ('+Math.max(1,camTicks)+' updates)'; }
}
document.getElementById('saybtn').onclick=()=>{
  const el=document.getElementById('saytext'), text=el.value.trim();
  if(!text) return;
  fetch(`/say?text=${encodeURIComponent(text)}&voice=${document.getElementById('voice').value}`).catch(()=>{});
  el.value='';
  el.blur();   // otherwise the input keeps focus and every key is swallowed
};
document.getElementById('saytext').addEventListener('keydown',e=>{
  if(e.key==='Enter'){ e.preventDefault(); e.stopPropagation(); document.getElementById('saybtn').click(); }
});
document.getElementById('listenbtn').onclick=()=>{
  fetch('/listen').catch(()=>{});
  document.getElementById('heard').textContent='listening...';
};
document.getElementById('battbtn').onclick=()=>{
  fetch('/battery').then(r=>r.json()).then(j=>{
    document.getElementById('heard').textContent='battery: '+j.level+'%'+(j.charging?' charging':'');
  }).catch(()=>{});
};
document.getElementById('miclive').onchange=e=>{
  fetch('/listen?mode='+(e.target.checked?'on':'off')).catch(()=>{});
  document.getElementById('heard').textContent = e.target.checked ? 'mic live (driving pauses while it listens)' : 'mic muted';
  localStorage.setItem('ugot.miclive', e.target.checked?'1':'0');
};
document.getElementById('miclive').checked = localStorage.getItem('ugot.miclive')==='1';
document.querySelector('.cam').addEventListener('pointerdown',()=>document.activeElement.blur());
document.querySelector('.pad').addEventListener('pointerdown',()=>document.activeElement.blur());
document.getElementById('vol').onchange=e=>{
  fetch(`/volume?v=${e.target.value}`).catch(()=>{});
};
const statEl=()=>document.getElementById('stat');
function load(){
  fetch('/data', {cache:'no-store'})
    .then(r=>{ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
    .then(j=>{
      try {
        camHealth(j);
        data=j;
        const lt=last();
        if(!lt){ statEl().innerHTML='<span style="color:var(--warning)">server up, no samples yet - is the robot on Wi-Fi?</span>'; return; }
        PANELS.forEach(drawPanel);
        statEl().innerHTML =
          `pitch <b>${lt.pitch}</b> roll <b>${lt.roll}</b> yaw <b>${lt.yaw}</b> `+
          `cmd <b>${l}/${r}</b> `+
          (lt.batt!=null?`battery <b>${lt.batt}%${lt.chg?' ⚡':''}</b> `:'')+
          (lt.d11!==undefined?`distance <b>${lt.d11} cm</b>`:'');
      } catch(e){ statEl().innerHTML='<span style="color:var(--destructive)">page error: '+e.message+'</span>'; }
    })
    .catch(e=>{
      statEl().innerHTML='<span style="color:var(--destructive)">server unreachable on /data: '+e.message+' - start it with ./serve.sh -d</span>';
    });
}
/* ---- bindings: a key can drive several servos at once ---- */
const DEF=[
  {flex:'pickup',   key:'w', dir: 1, speed:20},
  {flex:'extended', key:'s', dir:-1, speed:20},
  {tilt:[21,51], key:'[', dir: 1, speed:8},
  {tilt:[21,51], key:']', dir:-1, speed:8},
  {ids:[62],    key:'a', dir: 1, speed:10},
  {ids:[62],    key:'d', dir:-1, speed:10},
  {ids:[61],    key:'q', dir: 1, speed:10},
  {ids:[61],    key:'e', dir:-1, speed:10},
  {clamp:'close', key:' ', dir: 1, speed:20},
  {clamp:'open',  key:'Control', dir:-1, speed:20},
  {ids:[],      key:'n', dir: 1, speed:30, home:true}
];
let bind=JSON.parse(localStorage.getItem('ugot.bindB')||'null')||DEF.slice();
// add any new default whose key is not already bound, so saved layouts gain it
DEF.forEach(d=>{ if(!bind.some(b=>b.key===d.key)) bind.push(d); });
let listening=null, jogHeld={};
function saveBind(){ localStorage.setItem('ugot.bindB',JSON.stringify(bind)); }
function keyName(k){ return k===' '?'space':(k==='Control'?'ctrl':k); }
document.querySelector('.pad').insertAdjacentHTML('beforeend','<div id="bind"></div>');
function buildBind(){
  const host=document.getElementById('bind');
  const map=[['\u2191 \u2193 \u2190 \u2192','drive (forward / back / turn)']];
  bind.forEach(b=>{
    const what = b.home ? 'neutral pose'
               : b.flex ? ('arm flex to ' + b.flex)
               : b.tilt ? 'camera tilt  (s21+s51)'
               : b.clamp ? ('vice '+b.clamp)
               : b.motors ? ('motors '+b.motors.join('+'))
               : ('servo '+b.ids.join('+'));
    map.push([keyName(b.key||'-'), what]);
  });
  host.innerHTML='<div class="ptitle" style="margin-top:12px">keymap</div>'
    + map.map(([k,v])=>`<div class="row" style="margin-top:2px"><span style="min-width:70px;color:#ddd">${k}</span><span style="color:#777">${v}</span></div>`).join('')
    + '<div class="ptitle" style="margin-top:12px">bindings <span style="color:#555">(click a key to rebind)</span></div>';
  bind.forEach((b,i)=>{
    const label = b.home ? 'home'
                 : b.tilt ? 'tilt ↑↓'
                 : b.clamp ? ('clamp '+b.clamp)
                 : b.motors ? ('m'+b.motors.join('+'))
                 : ('s'+b.ids.join('+'));
    const row=document.createElement('div');
    row.className='row'; row.style.marginTop='4px'; row.style.alignItems='center';
    row.innerHTML=`<span style="min-width:46px">${label}</span>
      <button class="chip kb" data-i="${i}" style="min-width:58px">${listening===i?'press a key':keyName(b.key)}</button>
      <button class="chip dir" data-i="${i}" style="min-width:26px">${b.dir>0?'+':'−'}</button>
      <input class="spd2" data-i="${i}" type="range" min="10" max="60" value="${b.speed}" style="width:52px">
      <button class="chip del" data-i="${i}" style="min-width:24px">×</button>`;
    host.appendChild(row);
  });
  const add=document.createElement('div');
  add.className='row'; add.style.marginTop='6px';
  add.innerHTML='<span style="color:#666">ids</span><input id="newid" class="chip" style="width:74px;text-align:center" placeholder="62+63"><button class="chip" id="addbtn">+</button>';
  host.appendChild(add);
  host.querySelectorAll('.kb').forEach(el=>el.onclick=()=>{listening=+el.dataset.i;buildBind();});
  host.querySelectorAll('.dir').forEach(el=>el.onclick=()=>{bind[+el.dataset.i].dir*=-1;saveBind();buildBind();});
  host.querySelectorAll('.spd2').forEach(el=>el.oninput=()=>{bind[+el.dataset.i].speed=+el.value;saveBind();});
  host.querySelectorAll('.del').forEach(el=>el.onclick=()=>{bind.splice(+el.dataset.i,1);saveBind();buildBind();});
  document.getElementById('addbtn').onclick=()=>{
    const v=document.getElementById('newid').value.split('+').map(Number).filter(n=>n);
    if(v.length){ bind.push({ids:v,key:'',dir:1,speed:30}); saveBind(); buildBind(); }
  };
}
const pressed=new Set();
function sendJog(id,speed){
  jogHeld[id]=speed;
  fetch(`/jog?j=${id}&s=${speed}`).catch(()=>{});
}
/* One command per joint: several held keys are summed, never sent in turn.
   Pressing q and e together therefore stands still instead of alternating. */
function recompute(){
  const net={};
  bind.forEach(b=>{
    if(!b.key || !pressed.has(b.key)) return;
    if(b.home||b.clamp||b.flex||b.tilt||b.motors) return;
    (b.ids||[]).forEach(id=>{ net[id]=(net[id]||0)+b.dir*b.speed; });
  });
  Object.keys(net).forEach(id=>sendJog(id, net[id]));
  Object.keys(jogHeld).forEach(id=>{ if(!(id in net)) sendJog(id,0); });
}
const motorHeld={};
const TILT=[21,51];
let tiltTimer=null;
function tiltRun(speed){
  if(tiltTimer){ clearInterval(tiltTimer); tiltTimer=null; }
  const send=()=>{ TILT.forEach((j,i)=>fetch(`/jog?j=${j}&s=${i?-speed:speed}`).catch(()=>{})); };
  if(!speed){ TILT.forEach(j=>fetch(`/jog?j=${j}&s=0`).catch(()=>{})); return; }
  let n=0; send();
  tiltTimer=setInterval(()=>{ send(); if(++n>=2){ clearInterval(tiltTimer); tiltTimer=null;
    TILT.forEach(j=>fetch(`/jog?j=${j}&s=0`).catch(()=>{})); } },150);
}
function setMotorLogin(m,speed){
  motorHeld[m]=speed;
  fetch(`/spin?m=${m}&s=${speed}&ms=${speed?600:1}`).catch(()=>{});
}
document.addEventListener('keydown',e=>{
  const tag=(e.target.tagName||'').toUpperCase();
  if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA') return;
  if(listening!==null){ e.preventDefault(); bind[listening].key=e.key; listening=null; saveBind(); buildBind(); return; }
  const once=[];
  bind.forEach(b=>{
    if(b.key && b.key===e.key){
      e.preventDefault();
      if(b.home||b.clamp||b.flex||b.tilt||b.motors) once.push(b);
      else pressed.add(e.key);
    }
  });
  once.forEach(b=>{
    if(b.home) fetch('/neutral').catch(()=>{});
    if(b.clamp) fetch(`/clamp?state=${b.clamp}`).catch(()=>{});
    if(b.flex) fetch(`/flex?to=${b.flex}`).catch(()=>{});
    if(b.tilt) tiltRun(b.dir*b.speed);
    if(b.motors) b.motors.forEach(m=>setMotorLogin(m,b.dir*b.speed));
  });
  if(!once.length) recompute(); else recompute();
});
document.addEventListener('keyup',e=>{
  const tag=(e.target.tagName||'').toUpperCase();
  if(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA') return;
  pressed.delete(e.key);
  recompute();
});
window.addEventListener('blur',()=>{ pressed.clear(); recompute(); });
setInterval(()=>{
  Object.keys(jogHeld).forEach(id=>{
    if(jogHeld[id]) fetch(`/jog?j=${id}&s=${jogHeld[id]}`).catch(()=>{});
  });
  Object.keys(motorHeld).forEach(m=>{
    if(motorHeld[m]) fetch(`/spin?m=${m}&s=${motorHeld[m]}&ms=600`).catch(()=>{});
  });
},150);
buildBind();
function loadAudio(){
  fetch('/audio',{cache:'no-store'}).then(r=>r.json()).then(j=>{
    if(j.heard && j.heard.text) document.getElementById('heard').textContent='heard: '+j.heard.text;
  }).catch(()=>{});
}
setInterval(load,500); setInterval(loadAudio,1500); load(); loadAudio();
</script></body></html>"""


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
