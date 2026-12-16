"""The HTTP surface. Handlers never touch the SDK.

A route either reads shared state or writes an intent into it; the poller applies
it on the next tick. The rule that matters: a GET that looks like a read must not
change what the robot is doing.
"""

import json
import os
import re
import urllib.request
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from .state import *      # shared dicts: mutated in place, never rebound
from .state import _volume, HERE, BUILD_ID, C, act, sen, lock, buf, devices, jpeg
from .state import drive, jog, goal, spin, clamp, tts, ttsq, listen, held
from .state import batt, lift, flex, hold_req, nudge, stops, tiltroll, deadzone, dzcal, level
from .state import grab, offsets, liftp, pose_cache, roll_guard, fastlast, TUNE
from .state import load_flex_poses, drive_group, now, CALIB_FILE, DRIVE_INVERT, clear_motion
from .state import devices_error, hits, logs, log, sfx, SOUNDS, NOTES, ADDR, BASE_SPEED
from .state import robot_audio, ROBOT_AUDIO_DIR, tstep, kick_at


PAGE_FILE = os.path.join(HERE, "src", "page.html")


_SB = {"t": 0.0, "files": []}


AUDIO_EXT = (".mp3", ".wav", ".ogg", ".amr", ".m4a", ".aac")


def _lan_ip():
    """This machine's address on the robot's network, so the robot can fetch."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((ADDR, 50051))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


LAN_IP = _lan_ip()


def _audio_files():
    """Audio kept in this repo under sounds/.

    The robot will fetch a URL and play it: play_sound_upload("http://...mp3")
    was measured to make the robot download and play it, which is the only route
    that needs no credentials on the robot's file server.
    """
    out = []
    try:
        for name in sorted(os.listdir(os.path.join(HERE, "sounds"))):
            if name.lower().endswith(AUDIO_EXT):
                out.append(name)
    except Exception:
        pass
    return out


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
        with lock:
            hits[u.path] = hits.get(u.path, 0) + 1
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
            voice = (q.get("voice") or ["1"])[0]   # 1 is the audible voice here
            if not text:
                self._send(400, b'{"error":"empty"}')
                return
            with lock:
                tts["text"] = text[:400]
                tts["voice"] = 0 if voice == "0" else 1     # 0 is silent here
            log("say voice=%d: %s" % (tts["voice"], text[:60]))
            self._send(200, json.dumps({"queued": text[:80], "voice": tts["voice"]}).encode())
        elif u.path == "/lift":
            # removed: this drove motors 21 and 31 straight to an angle, which are
            # the left drive motors, not a lift. The poller's drive loop owns them.
            self._send(410, b'{"error":"/lift removed: drive motors have no angle"}')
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
                flex["t0"] = 0.0
            self._send(200, json.dumps({"to": pose_name, "targets": targets}).encode())
        elif u.path == "/hold":
            clear_motion()
            with lock:
                hold_req["on"] = True
            self._send(200, b'{"ok":true}')
        elif u.path == "/quiet":
            clear_motion()
            with lock:
                hold_req["on"] = False
            self._send(200, b'{"ok":true}')
        elif u.path == "/sayq":
            text = (q.get("text") or [""])[0].strip()
            if not text:
                self._send(400, b'{"error":"empty"}')
                return
            with lock:
                vq = (q.get("voice") or ["1"])[0] == "1"
                item = {"id": ttsq["next_id"], "text": text[:400], "state": "pending",
                        "voice": 1 if vq else 0}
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
                snapshot = dict(offsets)
            try:
                with open(CALIB_FILE, "w") as fh:
                    json.dump({"offsets": snapshot}, fh, indent=2)
            except Exception as e:
                print("calib save failed:", e)
            self._send(200, json.dumps({"joint": j, "offset": round(off, 1), "now_reads": 0,
                                        "saved": True}).encode())
        elif u.path == "/deadzone":
            if (q.get("auto") or ["0"])[0] == "1":
                with lock:
                    dzcal.update(on=True, phase="flat", t0=time.time(), roll0=None)
                self._send(200, b'{"measuring":true,"stop":"arms return to flat, then crawl up until the gyro moves"}')
                return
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
                    "speeds": {r: int(round(TUNE["speed_" + r])) for r in BASE_SPEED},
                    "cycle_hz": TUNE["cycle_hz"],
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
                grab["joints"] = tuple(tgt.keys())   # else the loop uses a stale set
                grab["t0"] = time.time()
                grab["T"] = T
            self._send(200, json.dumps({"to": name, "secs": T, "targets": tgt}).encode())
        elif u.path == "/armjog":
            stop = (q.get("stop") or ["0"])[0] == "1"
            # the lift follows the same strength slider as the single joints
            base = TUNE["speed_bicep"]
            try:
                s = max(10.0, min(60.0, float(q.get("s", [str(base)])[0])))
            except ValueError:
                s = base
            sign = 1.0 if (q.get("dir") or ["extend"])[0] == "extend" else -1.0
            # Measured pairing on this arm: bicep positive raises the arm and the
            # forearm has to give in the opposite direction. The signs used to be
            # the other way round, so "extend" pushed into the folded stops and
            # "fold" threw the arm 130 degrees in a second.
            # bicep and forearm only: the wrist is the vice and must not move
            speeds = {C.J_BICEP: sign * s, C.J_FOREARM: -sign * s * 0.6}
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
                for k in ("jog_accel", "flex_gain", "flex_cap", "cam_every",
                          "speed_base", "speed_bicep", "speed_forearm",
                          "speed_wrist", "speed_tilt", "cycle_hz"):
                    if k in q:
                        try:
                            val = float(q[k][0])
                            if k.startswith("speed_"):
                                val = max(10.0, min(100.0, val))
                            if k == "cycle_hz":
                                val = max(5.0, min(100.0, val))
                            TUNE[k] = val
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
            # /grab and /flex read poses/flex.json as {name: {joint: angle}}, so a
            # capture is only usable if it also lands there
            flexp = os.path.join(HERE, "poses", "flex.json")
            try:
                with open(flexp) as fh:
                    fl = json.load(fh)
            except Exception:
                fl = {}
            fl[name] = arm
            with open(flexp, "w") as fh:
                json.dump(fl, fh, indent=2)
            self._send(200, json.dumps({"saved": path, "usable_by": "grab,flex",
                                       "angles": arm}).encode())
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
                grab["cap"] = 24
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
                    path = os.path.join(HERE, "poses", "tilt.json")
                    try:
                        with open(path) as fh:
                            blob = json.load(fh)
                    except Exception:
                        blob = {}
                    blob["generated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    blob["kind"] = "tilt up"
                    blob["levers"] = vals          # keep the saved roll ceiling
                    try:
                        with open(path, "w") as fh:
                            json.dump(blob, fh, indent=2)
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
                # a tilt move is a small angle on two weak arms: give it time and
                # a low speed cap, or it overshoots and hunts (measured -45 -> +65
                # -> -77 -> +51 in three seconds)
                grab["T"] = 2.5
                grab["cap"] = 16
                tiltroll["to"] = None
                flex["targets"] = None
            self._send(200, json.dumps({"to": to, "targets": {str(k): v for k, v in tgt.items()}}).encode())
        elif u.path.startswith("/sounds/"):
            name = os.path.basename(u.path)
            if not name.lower().endswith(AUDIO_EXT):
                self._send(404, b'{"error":"not audio"}')
                return
            path = os.path.join(HERE, "sounds", name)
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except Exception:
                self._send(404, b'{"error":"no such file"}')
                return
            ctype = "audio/mpeg" if name.lower().endswith(".mp3") else "audio/wav"
            log("robot fetched %s" % name)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif u.path == "/soundboard":
            with lock:
                rb = list(robot_audio["files"])
                rb_t = robot_audio["t"]
            self._send(200, json.dumps({"files": _audio_files(),
                                        "robot_dir": ROBOT_AUDIO_DIR,
                                        "robot_files": rb,
                                        "robot_listed_at": round(rb_t, 1)}).encode())
        elif u.path == "/soundfile":
            name = os.path.basename((q.get("name") or [""])[0].strip())
            if not name.lower().endswith(AUDIO_EXT):
                self._send(400, b'{"error":"audio file name required"}')
                return
            with lock:
                sfx.update(kind="file", name=name)
            self._send(200, json.dumps({"file": name, "on_robot": name in
                                        {f["file"] for f in robot_audio["files"]}}).encode())
        elif u.path == "/sound":
            name = (q.get("name") or [""])[0].strip()
            if not name:
                self._send(400, b'{"error":"name required"}')
                return
            with lock:
                sfx.update(kind="sound", name=name)
            self._send(200, json.dumps({"sound": name}).encode())
        elif u.path == "/tone":
            note = (q.get("note") or ["C5"])[0].upper()
            try:
                beat = max(0, min(4, int(float(q.get("beat", ["3"])[0]))))
            except ValueError:
                beat = 3
            with lock:
                sfx.update(kind="tone", note=note, beat=beat)
            self._send(200, json.dumps({"note": note, "beat": beat}).encode())
        elif u.path == "/log":
            try:
                since = int(float(q.get("since", ["0"])[0]))
            except ValueError:
                since = 0
            with lock:
                rows = [r for r in logs if r["n"] > since]
            self._send(200, json.dumps({"lines": rows}).encode())
        elif u.path == "/level":
            with lock:
                if "on" in q:
                    level["on"] = q["on"][0] == "1"
                    level["sign"] = None
                if "trim" in q:
                    # [ and ] trim the resting angle by a degree; the suspension
                    # then drifts the arms there slowly instead of snapping
                    try:
                        d = max(-3.0, min(3.0, float(q["trim"][0])))
                    except ValueError:
                        d = 0.0
                    level["set"] = max(-10.0, min(10.0, level["set"] + d))
                    level["sign"] = None
                if "set" in q:
                    try:
                        level["set"] = max(-10.0, min(10.0, float(q["set"][0])))
                    except ValueError:
                        pass
                    level["sign"] = None
                state = dict(level)
            self._send(200, json.dumps(state).encode())
        elif u.path == "/tiltstep":
            # One press, one pulse. Raising the front is 21 down and 51 up.
            # Measured: a continuous command or a target loop overshoots badly on
            # this axis; a fixed 120 ms pulse at +-20 moves about four degrees.
            try:
                d = max(-6.0, min(6.0, float(q.get("d", ["3"])[0])))
            except ValueError:
                d = 3.0
            cur = {}
            with lock:
                for row in reversed(buf):
                    if row.get("s21") is not None:
                        cur = {"21": row.get("s21"), "51": row.get("s51")}
                        break
            if not cur:
                self._send(503, b'{"error":"no arm angle yet"}')
                return
            lim = 45.0
            raise_up = d > 0
            blocked = (raise_up and cur["21"] <= -lim) or (not raise_up and cur["21"] >= lim)
            if blocked:
                log("tilt refused: arm 21 at %.0f is past the %d deg limit" % (cur["21"], lim))
                self._send(409, json.dumps({"error": "at the arm limit",
                                            "angle": cur}).encode())
                return
            # These arms can roll the whole chassis on their side: measured, one
            # 120 ms pulse moved them 35 degrees and the body read 76 degrees of
            # roll. So the pulse is shorter, slower, and refused on a body that
            # is already off level.
            with lock:
                roll_now = None
                for row in reversed(buf):
                    if row.get("roll") is not None:
                        roll_now = row["roll"]
                        break
            # The guard stops the arms from rolling the chassis over, so it only
            # applies to raising. Lowering them is the way back, even from a
            # tilted body, or the tilt locks out with arms past their limit.
            if raise_up and roll_now is not None and abs(roll_now) > 20.0:
                log("tilt refused: roll %.0f is past the 20 deg guard" % roll_now)
                self._send(409, json.dumps({"error": "chassis is not level, right it first",
                                            "roll": roll_now}).encode())
                return
            # 20 was too weak to move these arms: measured 1 deg in 250 ms at 20,
            # 0 at 40, 4 at 60. The chassis needs them strong enough to lift it.
            tilt_sp = max(10, min(100, int(round(TUNE["speed_tilt"]))))
            sp = {21: -tilt_sp, 51: tilt_sp} if raise_up else {21: tilt_sp, 51: -tilt_sp}
            with lock:
                now_t = time.time()
                tstep.update(until=now_t + 0.25, sp=sp, unlocked=False,
                             roll0=roll_now, dir=(1 if raise_up else -1),
                             tries=0, check_at=0.0)
                tiltroll["to"] = None
                grab["targets"] = None
                flex["targets"] = None
                nudge.pop(21, None)
                nudge.pop(51, None)
            self._send(200, json.dumps({"pulse": "up" if raise_up else "down",
                                        "from": {k: round(v, 1) for k, v in cur.items()},
                                        "limit": lim}).encode())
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
            if "to" not in q and "d" not in q:
                # a read must never move the robot: no argument means "how is it"
                lim = roll_guard.get("max")
                with lock:
                    cur = tiltroll["to"]
                self._send(200, json.dumps({"roll_now": roll_now, "target": cur,
                                            "ceiling": lim}).encode())
                return
            if "to" in q:
                try:
                    target = float(q["to"][0])
                except ValueError:
                    self._send(400, b'{"error":"bad to"}')
                    return
            else:
                try:
                    d = max(-20.0, min(20.0, float(q["d"][0])))
                except ValueError:
                    self._send(400, b'{"error":"bad d"}')
                    return
                with lock:
                    base_t = tiltroll["to"]
                base_t = base_t if base_t is not None else roll_now
                target = base_t + d
            lim = roll_guard.get("max")
            if lim is not None:
                target = min(target, float(lim))
            with lock:
                tiltroll["to"] = target
                tiltroll["t0"] = time.time()
                tiltroll["sign"] = None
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
                nudge[j] = {"to": a, "until": time.time() + 12.0}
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
                nudge[j] = {"to": target, "until": time.time() + 12.0}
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
            # a read must not speak: /say is the route that talks
            self._send(200, json.dumps({"level": v, "charging": batt["chg"]}).encode())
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
                    was = held.get(j, (0, 0))[0]
                    held[j] = (s, time.time())
                    if not was:
                        # a servo holding the arm's weight takes ~150 ms to break
                        # free. One strong burst at the start makes the press feel
                        # immediate without making the whole move fast.
                        kick_at[j] = time.time() + 0.12
                jog.pop(j, None)          # latches bypass the jog ramp entirely
            self._send(200, json.dumps({"j": j, "s": s}).encode())
        elif u.path == "/latchdrive":
            L = max(-100, min(100, int(float(q.get("l", ["0"])[0]))))
            R = max(-100, min(100, int(float(q.get("r", ["0"])[0]))))
            with lock:
                # hand the request to the ordinary drive loop and refresh its
                # deadman: the page heartbeats while held, so it drives; the
                # heartbeats stop on release and the wheels stop 0.6 s later.
                drive["l"], drive["r"] = L, R
                drive["t"] = time.time()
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
            act.servo(j, s)
            self._send(200, json.dumps({"j": j, "s": s}).encode())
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
                drive["l"], drive["r"] = L, R
                drive["t"] = time.time()
            for m in drive_group("l"):
                act.motor(m, int(L * DRIVE_INVERT["l"]))
            for m in drive_group("r"):
                act.motor(m, int(R * DRIVE_INVERT["r"]))
            self._send(200, json.dumps({"l": L, "r": R}).encode())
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
                held.clear()
                goal.clear()
                goal["targets"] = arm
                goal["queue"] = order
                goal["settle"] = 0
            self._send(200, json.dumps({"goal": arm}).encode())
        elif u.path == "/stop":
            clear_motion()
            self._send(200, b'{"ok":true}')
        elif u.path == "/data":
            with lock:
                # only the recent window, and only the fields the page draws
                keep = ("t", "pitch", "roll", "yaw", "batt", "chg", "d11")
                window = list(buf)[-300:]
                recent = [{k: v for k, v in r.items() if k in keep or k[0] in "sm"}
                          for r in window]
                last = window[-1] if window else {}
                # the commanded values and the age of every reading belong to the
                # newest sample only: repeating them 300 times was 60 KB per poll
                payload = {"samples": recent,
                           "now": {"t": last.get("t"), "cmd": last.get("cmd"),
                                   "age": last.get("age"), "serr": last.get("serr"),
                                   "wheel": last.get("wheel"),
                                   "devices_error": devices_error["n"],
                                   "hits": dict(hits),
                                   "held": {str(k): v[0] for k, v in held.items()},
                                   "drive": [drive["l"], drive["r"]],
                                   "cam_age": round(time.time() - jpeg["t"], 2) if jpeg["t"] else None,
                                   "cam_n": jpeg.get("n", 0),
                                   "write_errors": act.errors,
                                   "last_write_error": act.last_error},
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


