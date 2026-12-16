"""Shared state: constants, addresses and every mutable dict the program uses.

This module holds data and helpers, no controllers. It exists so the session and
the HTTP layer can share one set of objects without importing each other.

Original module docstring follows.

Camera feed, driving, arm control and the device graphs, over HTTP.

    .venv/bin/python scripts/telemetry.py 192.168.100.46 8765

Two threads, one connection rule:

  poller        owns the gRPC client. Reads sensors, runs every controller, and
                hands the result to the actuator bus once per tick.
  HTTP          never touches the SDK. A handler only writes an intent into a
                shared dict, which the poller reads on its next tick.

controllers -> intents -> control.Actuators.flush() -> robot

That is the whole control model. A controller states the speed it wants for a
joint or motor; the bus writes one command per device per tick, re-sends it while
it is wanted, and stops the device when the intent expires. No controller can
fight another over the wire, and a crashed controller stops its own device.

Endpoints: / /data /drive /latch /latchdrive /jog /go /nudge /pose /grab /flex
/tilt /tiltroll /clamp /hold /quiet /neutral /stick /spin /capture /calib /zero
/threshold /deadzone /say /sayq /listen /volume /battery /config /stream /snap.jpg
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

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "src"))
import config as C
from .actuators import Actuators
from .sensors import Sensors

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
BUILD_ID = time.strftime("%H%M%S")
RATE = 10.0
REFRESH = 15.0
DEADMAN = 1.0        # longer than the slowest observed tick, or a read stalls the wheels
JOG_DEADMAN = 0.30   # arm stops quickly; drive keeps the longer one
DRIVE_MOTORS = {"l": list(C.DRIVE_L), "r": list(C.DRIVE_R)}
# Both motors are wired mirrored on this build: forward commands drove the robot
# backwards and turning was reversed. Values here are the server-side polarity,
# so a client sending +speed means "that side forward".
DRIVE_INVERT = {"l": -1, "r": -1}
# What a motor REPORTS is mirrored too, and asymmetrically: a forward drive reads
# negative on the left pair and positive on the right. Reported speeds are
# multiplied by this so all four read the same way and can be compared.
MOTOR_READ_SIGN = {21: -1, 31: -1, 41: -1, 51: -1}

# scripts/ugotd/state.py -> repo root, where poses/ and runs/ live
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(HERE, "runs")
os.makedirs(OUT, exist_ok=True)
LOGPATH = os.path.join(OUT, "telemetry-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))

lock = threading.Lock()
act = Actuators()       # the only writer to the robot's actuators
sen = Sensors()         # every reading, and how old it is
buf = deque(maxlen=4800)
marks = []
devices = {}
devices_error = {"n": 0}      # failed discovery calls: an empty bus is not a fact
hits = {}                     # route -> request count, to see who is driving what
SOUNDS = {
    "animal": "bear bird chicken cow dog elephant giraffe horse lion monkey pig "
              "rhinoceros sealions tiger walrus".split(),
    "command": "complete cover move received support transfiguration yes".split(),
    "emotion": ["happy", "yawn", "snoring", "surprise", "acting cute", "angry", "fail",
                "lose", "doubt", "nonsense", "cheerful", "come and play", "flexin",
                "london bridge", "yankee doodle"],
    "machine": ["ambulance", "busy tone", "car horn", "car horn1", "doorbell", "engine",
                "laser", "meebot", "police car 1", "police car 2", "ringtones", "robot",
                "telephone call", "touch tone", "wave"],
}
NOTES = ["C5", "D5", "E5", "F5", "G5", "A5", "B5", "C6"]

# a sound asked for by the page or by a tool, played by the poller
sfx = {"kind": None, "name": None, "note": None, "beat": 0}

# what the robot has in its own audio folder, refreshed by the poller
ROBOT_AUDIO_DIR = "/userdata/ucode/audio"
robot_audio = {"files": [], "t": 0.0}
hold_at = {}                  # joint -> when it last had a hold written
kick_at = {}                  # joint -> until when a startup kick is sent
last_sensor_read = {"t": 0.0}  # when the servos were last read
cam_read_at = {"t": 0.0}       # when the camera frame was last taken

# a tilt step: pulse the fore-wheel arms, pause, measure, repeat. A continuous
# command overshoots because the arm coasts after it stops (measured: a 6 degree
# target landed 18 degrees past it).
# One keypress, one short pulse of the fore-wheel arms. No target, no loop: the
# measured plant is nonlinear (nothing happens through the slack, then it tips
# hard) and the arm coasts after the command, so chasing a roll or angle target
# overshot every time. A fixed pulse is predictable and cannot run away.
# Tilt hold: a roll set point the machine keeps on its own. [ and ] move the set
# point; the loop pulses the fore-wheel arms whenever the gyro drifts off it, so
# sag is corrected without another press. Remembered across restarts.
TILT_TARGET_FILE = os.path.join(HERE, "poses", "tilt_target.json")
try:
    with open(TILT_TARGET_FILE) as _tf2:
        _tt = float(json.load(_tf2)["roll"])
except Exception:
    _tt = None
# Tilt hold as a controller, not a pulse train: a smoothed roll, a PD term, a
# slew limit on the output and a deadband. Smoothing stops gyro noise from
# jittering the output; the slew limit stops the overshoot the pulses had.
tstep = {"target": _tt, "roll_s": None, "last_err": 0.0, "t": 0.0, "out": 0.0,
         "unlocked": False, "sp": {}, "until": 0.0, "check_at": 0.0,
         "sym0": None}   # s21 + s51 when the hold started: a mirrored pair keeps it constant
try:
    from ugot.grpc_pb import audio_pb2 as _apb
except Exception:
    _apb = None

logs = deque(maxlen=300)      # newest last: what the page shows under the battery
_logseq = {"n": 0}


def log(msg):
    """One line of history. Replaces silence: a failure that only printed to a
    file nobody reads is a failure nobody knows about."""
    _logseq["n"] += 1
    logs.append({"n": _logseq["n"], "t": round(time.time() - t0, 1), "msg": str(msg)[:200]})
jpeg = {"bytes": None, "t": 0.0, "n": 0}
DRIVE_ACCEL = 100000.0  # no ramp: the wheel speed is whatever you asked for, now
drive = {"l": 0, "r": 0, "t": 0.0, "applied": (0, 0), "v": (0.0, 0.0)}
jog = {}            # joint id -> dict(target, ts, v, sent)
goal = {}           # joint id -> [target angle, timestamp] for /neutral
spin = {"m": None, "s": 0, "until": 0.0}   # one-motor test pulse
clamp = {"cmd": None, "status": None}      # "close" or "open", applied by the poller
tts = {"text": None, "voice": 1}            # voice 0 is silent on this build
ttsq = {"items": [], "busy": False, "started": 0.0, "dur": 0.0, "next_id": 1}
listen = {"req": 0, "done": 0, "text": None, "t": 0.0, "on": False}   # ASR only, muted by default
_volume = {"v": None}
cam_state = {"s": None}
stop_event = threading.Event()
sdk = {"bot": None}          # the write client
reads = {"bot": None}        # a second client used only for reads: the SDK
                             # returns empty replies for servo reads on the
                             # client that is busy writing (measured)
fastlast = {}                 # (joint, speed) -> monotonic time, to drop duplicate pushes
held = {}                     # joint -> (speed, since): a latch, not a heartbeat
HOLD_MAX = 15.0               # a latch dies 15 s after the page stops refreshing it.
                              # 3 s was too short: when a poll reply was slow the page
                              # could not refresh in time and a held key just stopped.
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
dzcal = {"on": False, "phase": None, "t0": 0.0, "roll0": None}   # self-calibration run
# Suspension. Off until asked, because an unbounded leveller can lift the
# chassis off the ground. Each correction is a short pulse, the direction is
# measured, and it gives up after a few tries.
level = {"on": False, "set": 0.0, "sign": None, "phase": "idle", "t": 0.0,
         "p0": None, "pulse_until": 0.0, "pulses": 0, "last_err": None,
         "limit": 8}
grab = {"targets": None, "t0": 0.0, "T": 2.0, "joints": tuple(C.LIFT_JOINTS)}   # arm only: no wrist, no tilt   # synchronised move
CALIB_FILE = os.path.join(HERE, "poses", "calib.json")
try:
    with open(CALIB_FILE) as _cf:
        _blob = json.load(_cf)
        offsets = {str(k): float(v) for k, v in _blob.get("offsets", {}).items()}
        deadzone = {str(k): float(v) for k, v in (_blob.get("deadzone") or {}).items()}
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
# Live knobs. speed_scale is the sensitivity modifier: it multiplies the base
# speed of every joint, so the page, the keys and the tools share one number.
BASE_SPEED = {"base": 25, "bicep": 45, "forearm": 45, "wrist": 20, "tilt": 60}

# One strength per key pair, set by a slider on the page. No global multiplier:
# five sliders are clearer than one that moves everything at once.
TUNE = {"jog_accel": 900.0, "flex_gain": 3.0, "flex_cap": 60.0, "cam_every": 6,
        "speed_base": 25.0, "speed_bicep": 45.0, "speed_forearm": 45.0,
        "speed_wrist": 20.0, "speed_tilt": 60.0,
        "cycle_hz": 50.0}   # how often a held speed is re-sent to the robot
JOG_KICK = C.JOG_KICK
JOG_MAX = 60
JOG_FAST = 20       # above this the joint counts as already moving
GRACE = 0.12        # seconds, measured from the last real change
t0 = time.time()


JOINT_LIMITS = {int(j): tuple(spec["range"]) for j, spec in C.SERVO_INFO.items()
                if spec.get("range")}
act.configure(JOINT_LIMITS, lambda j: sen.get("s%d" % j))


def now():
    return round(time.time() - t0, 3)


def clear_motion():
    """Stop everything a controller could still be driving.

    /quiet used to clear four of the nine controllers, so a grab, a trim, a tilt
    or a spin kept running while the operator believed the arm was stopped.
    """
    with lock:
        held.clear()
        jog.clear()
        goal.clear()
        nudge.clear()
        flex["targets"] = None
        flex["t0"] = 0.0
        grab["targets"] = None
        tiltroll["to"] = None
        spin["m"] = None
        lift["cmd"] = None
        stops.clear()          # a stall at 4% battery is not a fact at 90%
        drive["l"] = drive["r"] = 0
        drive["t"] = time.time()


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


