"""The poller: one gRPC client, one tick, every controller in order.

Only this thread touches the robot's SDK. The tick is flat on purpose - read,
then let each controller state its intent, then flush the bus once - so the order
is visible top to bottom. No controller writes to the hardware itself.

The supervisor in poller() rebuilds the session when the robot stops answering,
so a dropped Wi-Fi link recovers without a restart.
"""

import contextlib
import os
import io
import json
import time

from ugot import ugot

from .state import *      # shared dicts: mutated in place, never rebound
from .state import _volume, HERE, LOGPATH, ADDR, RATE, REFRESH, DEADMAN, JOG_DEADMAN
from .state import DRIVE_INVERT, DRIVE_ACCEL, JOG_ACCEL, JOG_KICK, JOG_FAST, GRACE, HOLD_MAX
from .state import TUNE, C, act, sen, lock, stop_event, buf, marks, devices, jpeg
from .state import drive, jog, goal, spin, clamp, tts, ttsq, listen, held, prof
from .state import batt, lift, flex, hold_req, nudge, watch, manual, last_cmd
from .state import stops, tiltroll, deadzone, dzcal, level, grab, offsets, liftp, pose_cache
from .state import roll_guard, announced, charge_cycle, load_flex_poses, discover, drive_group
from .state import now, BATT_LINES, LOW_LINE, log, sfx, SOUNDS, NOTES
from .state import robot_audio, ROBOT_AUDIO_DIR, _apb, tstep, hold_at, reads, sdk
from .state import last_sensor_read, kick_at, cam_read_at, TUNE
ARM_JOINTS = (62, 63)
TILT_JOINTS = (21, 51)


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
    sdk["bot"] = bot
    # ONE client, ever. Two SDK clients on this controller starve each other:
    # reads come back empty and motion stutters. Every read and every write in
    # this program goes through this handle. If it goes deaf, the session is
    # rebuilt from scratch rather than opening a second connection.
    reads["bot"] = bot
    sen.servo_fails = 0
    log("connected to %s" % ADDR)
    global devices
    found = discover(bot)
    if any(found.values()):
        devices.clear(); devices.update(found)
    else:
        devices_error["n"] += 1
    last_refresh = time.time()
    # A servo that has never been commanded is limp and free-sails: measured, the
    # forearm swings 75 deg when only the bicep is driven. One stop command each
    # at session start makes every joint hold, so only a real command moves it.
    for j in sorted(devices.get("servo", ())):
        act.servo(int(j), 0)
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
            rb = reads["bot"] or bot
            now_l = time.time()
            with lock:
                latch = [(j, v) for j, (v, ts) in held.items() if now_l - ts < HOLD_MAX]
                expired = [j for j, (v, ts) in held.items() if now_l - ts >= HOLD_MAX]
                for j in expired:
                    held.pop(j, None)
            # Hold every joint that is not being driven. A servo left with no
            # command free-sails: measured, the forearm swung 75 deg when only
            # the bicep was driven, because the read that followed cancelled its
            # last stop. Announcing 0 every tick keeps idle joints held, and a
            # controller that wants motion calls after this and wins.
            # A write costs ~19 ms on this controller. Holding six joints every
            # tick meant 75 writes a second and the loop fell to 0.9 Hz, so each
            # joint is re-held twice a second instead: enough to stop it free
            # sailing, not enough to drown the loop.
            now_h = time.time()
            with lock:
                _driving = time.time() - drive["t"] <= DEADMAN and (drive["l"] or drive["r"])
            with lock:
                _pulsing = time.time() < tstep["until"]
            busy_joints = set(held.keys())
            if _driving or _pulsing:
                busy_joints = set(devices.get("servo", ()))   # motion owns the wire
            for j in sorted(devices.get("servo", ())):
                if int(j) in busy_joints:
                    continue
                if now_h - hold_at.get(int(j), 0.0) > 0.5:
                    hold_at[int(j)] = now_h
                    if int(j) in TILT_JOINTS:
                        # the fore-wheel arms carry the chassis: speed 0 lets it
                        # sag straight back down, so they are LOCKED instead
                        act.lock_servos([int(j)])
                    else:
                        act.servo(int(j), 0)

            # A held joint states its speed every tick. The bus expires the
            # intent when the ticks stop, so a lost release cannot run away.
            for j, v in latch:
                act.servo(j, v)
            for j in expired:
                act.stop_servo(j)
            if time.time() - last_refresh > REFRESH:
                found = discover(bot)
                if any(found.values()):
                    devices.clear(); devices.update(found)
                else:
                    devices_error["n"] += 1     # keep the last known list
                last_refresh = time.time()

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
                            tts["voice"] = 1
                        print("battery announce:", v, "%", say)

            rec = dict(state)
            rec["t"] = now()
            rec["batt"] = batt["v"]          # the page reads samples, not the dict
            rec["chg"] = batt["chg"]
            t = time.time()
            # gyro every 4th tick, and ANY successful read refreshes the
            # watchdog: it used to be the gyro alone, and the gyro gate was four
            # conditions wide (every 12th tick), so a slow loop tripped the 6 s
            # watchdog and restarted the session in a loop
            # A closed-loop move needs angles now; otherwise once a second is
            # enough to draw the page, and it leaves the loop free to command.
            with lock:
                dl_, dr_, dt_ = drive["l"], drive["r"], drive["t"]
            moving = (time.time() - dt_ <= DEADMAN and (dl_ or dr_)) or bool(held)
            # While anything is being driven, no reads at all. A read takes the
            # one connection for 50-500 ms, and a servo that hears nothing for
            # 150 ms stops: that is the stutter in the wheels and the forearm
            # that would not move. Telemetry resumes the moment motion stops.
            if moving:
                busy_for_reads = False
                skip_reads = True
            else:
                skip_reads = False
            busy = (bool(goal.get("queue")) or bool(flex.get("targets"))
                    or tiltroll.get("to") is not None or bool(grab.get("targets"))
                    or bool(nudge) or bool(held)
                    or any(d.get("target") for d in jog.values()))
            # A read blocks the write path on the single client, so while the
            # machine is actually moving the servos are read once a second: the
            # wheels get a smooth stream instead of a stall per read cycle.
            if not skip_reads:
                busy_for_reads = busy

            # the tilt controller needs fresh roll: the gyro is read every tick
            # while a tilt target is set (one cheap call), else every 4th
            if (tick % 4 == 0 or tstep["target"] is not None) and not skip_reads:
                if sen.read_gyro(rb, rec, t):
                    last_ok = t

            # A servo-angle read cancels the speed command it is interleaved
            # with (measured: reads every 40 ms moved the joint 0 deg, every
            # 200 ms moved it 67). So read at 5 Hz while moving, 2.5 Hz idle.
            if skip_reads:
                sids = []
            elif busy_for_reads:
                sids = sorted(devices["servo"])
            else:
                # idle: once a second, not every ten ticks. A read holds the one
                # connection for 50-500 ms and a keypress waits behind it, so the
                # cheaper the idle read, the snappier the input.
                sids = sorted(devices["servo"]) if time.time() - last_sensor_read["t"] > 1.0 else []
            _s0 = time.perf_counter()
            if sids:
                before = {s: rec.get("s%d" % s) for s in sids}
                if sen.read_servos(rb, sids, rec, offsets, t):
                    last_ok = t
                    last_sensor_read["t"] = t      # only when a read really happened
                if sen.last_error:
                    rec["serr"] = sen.last_error
                else:
                    rec.pop("serr", None)
                for s in sids:
                    if before[s] is not None and rec.get("s%d" % s) is not None:
                        if (abs(rec["s%d" % s] - before[s]) > 1.2
                                and t - act.servo_sent_at(int(s)) > 0.5):
                            manual[int(s)] = t + 1.2     # a hand moved it
                prof['servo'] = (time.perf_counter()-_s0)*1000

            _m0 = time.perf_counter()
            if tick % 5 == 0:
                if sen.read_motors(rb, sorted(devices["motor"]), rec, t):
                    last_ok = t
            if tick % 20 == 0:
                # one motor angle at a time: two reads cost more than a tick
                present = [m for m in (21, 31) if m in devices.get("motor", ())]
                sen.read_motor_angles(rb, present, rec, t)
            prof['mot'] = (time.perf_counter()-_m0)*1000
            if tick % 20 == 0:
                sen.read_distance(rb, sorted(devices["distance"]), rec, t)

            # whatever was not read this tick keeps its last value, with its age
            known, ages = sen.snapshot(t)
            for k, v in known.items():
                rec.setdefault(k, v)
            rec["age"] = ages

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
                # Announce every tick. The bus dedupes on the wire, and an
                # intent it stops receiving expires and stops the wheels: that
                # is the deadman, in one place instead of three.
                for m in drive_group("l"):
                    act.motor(m, send_l)
                for m in drive_group("r"):
                    act.motor(m, send_r)
                drive["sent"] = (send_l, send_r)
                drive["applied"] = want
                rec["wheel"] = [int(vl), int(vr)]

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
                accel = TUNE.get("jog_accel", JOG_ACCEL)
                if v < target:
                    v = min(target, v + accel * jdt)
                elif v > target:
                    v = max(target, v - accel * jdt)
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
                    for entry in stops.get(int(j), ()):
                        stop_ang, stop_dir = entry[0], entry[1]
                        born = entry[2] if len(entry) > 2 else 0.0
                        if born and time.time() - born > 90.0:
                            continue              # old stall: the load has changed
                        if stop_dir * sent > 0 and abs(ang - stop_ang) < 3.0:
                            sent = 0          # it stalled here just now: do not retry
                    if ang >= C.SERVO_MAX and sent > 0:
                        sent = 0
                    elif ang <= C.SERVO_MIN and sent < 0:
                        sent = 0
                if sent and d["sent"] != sent:
                    if j not in watch and rec.get("s%d" % j) is not None:
                        # slow commands get a longer grace: a speed-10 jog moves
                        # well under a degree in a second
                        win = C.STALL_WINDOW_SLOW if abs(sent) < 20 else C.STALL_WINDOW_FAST
                        # [armed_at, angle_then, window, commanded_speed]
                        watch[j] = [time.time(), rec["s%d" % j], win, sent]
                act.servo(int(j), sent)
                d["sent_at"] = time.time()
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
                if cur is None or not sen.fresh("s%d" % j):
                    continue
                if abs(cur - ang0) >= C.STALL_MIN_DEG:
                    watch[j][0] = time.time()   # moving: reset the clock
                    watch[j][1] = cur
                elif time.time() - started > watch[j][2]:
                    try:
                        act.servo(int(j), 0)
                        act.stop_servo(int(j))
                    except Exception:
                        pass
                    with lock:
                        if j in jog:
                            jog[j]["target"] = 0
                            jog[j]["v"] = 0.0
                    entry = watch.pop(j, None)
                    was = entry[3] if entry and len(entry) > 3 else 0
                    rec.setdefault("stalled", []).append(j)
                    stops.setdefault(int(j), []).append((cur, 1 if was > 0 else -1, time.time()))
                    log("stall guard: joint %d stopped at %.0f" % (j, cur))

            # fine trim: move one joint by a degree or two and stop there
            with lock:
                nitem = list(nudge.items())
            for j, item in nitem:
                tgt = item["to"] if isinstance(item, dict) else item
                until = item.get("until", 0) if isinstance(item, dict) else 0
                cur = rec.get("s%d" % j)
                if cur is None:
                    continue
                if until and time.time() > until:
                    with lock:
                        nudge.pop(j, None)
                    continue
                err = tgt - cur
                if j not in watch:
                    watch[j] = [time.time(), cur, C.STALL_WINDOW_SLOW, 0]
                if abs(err) <= 0.8:
                    try:
                        act.servo(int(j), 0)
                        act.stop_servo(int(j))
                    except Exception:
                        pass
                    with lock:
                        nudge.pop(j, None)
                    continue
                sp = int(max(-10, min(10, err * 6)))
                if abs(sp) < 8:
                    sp = 8 if sp > 0 else -8
                watch[j][3] = sp
                act.servo(int(j), sp)

            # hold: lock every joint in place. Stops the sag, hums instead.
            with lock:
                want_hold = hold_req["on"]
                hold_req["on"] = False
            if want_hold:
                act.lock_servos((21, 51, 61, 62, 63, 64))

            # a sound effect asked for by the page or a tool
            with lock:
                sx = dict(sfx)
                if sx["kind"]:
                    sfx["kind"] = None
            if sx["kind"] == "sound" and sx["name"]:
                try:
                    bot.play_sound(sx["name"])
                    log("sound: %s" % sx["name"])
                except Exception as e:
                    log("sound failed: %s" % str(e)[:60])
            elif sx["kind"] == "file" and sx["name"]:
                # The file is on the robot in /userdata/ucode/audio and registered
                # with insertAudioFile, so this is the plain name, not a URL.
                try:
                    bot.AUDIO.client.insertAudioFile(
                        _apb.AudioFileRequest(audio_name=sx["name"], audio_type=0))
                    bot.play_sound_upload(sx["name"], wait=False)
                    log("play %s on the robot" % sx["name"])
                except Exception as e:
                    log("play failed: %s" % str(e)[:60])
            elif sx["kind"] == "tone" and sx["note"]:
                try:
                    bot.play_tone(sx["note"], int(sx["beat"]))
                    log("tone: %s beat %s" % (sx["note"], sx["beat"]))
                except Exception as e:
                    log("tone failed: %s" % str(e)[:60])

            # Tilt hold: a smoothed PD controller, not a pulse train.
            #   roll_s  low-passed roll, so gyro noise does not reach the output
            #   err     target - roll_s, with a deadband
            #   u       kp*err + kd*d(err)/dt, capped
            #   slew    the output may change at most 120 units/s, which is what
            #           stops the overshoot-and-reverse the pulses had
            # Output > 0 raises the front (21 down, 51 up).
            with lock:
                ts = dict(tstep)
            with lock:
                _th_moving = ((time.time() - drive["t"] <= DEADMAN and (drive["l"] or drive["r"]))
                              or bool(held) or bool(nudge)
                              or any(d.get("target") for d in jog.values()))
            # The closed-loop tilt hold is OFF. Measured twice: it hunts (roll
            # 0.5 -> 7.1 -> 1.0 around a 1.5 deg target) because the body rocks
            # and the gyro has no damping to see it. [ and ] are one pulse per
            # press again, below, through the tstep pulse path.
            if False and ts["target"] is not None and not _th_moving:
                # The pair must move as a mirror: raising lowers 21 and raises 51,
                # so s21 + s51 stays put. If one arm runs and the other does not,
                # the sum walks away - that is the single-arm swing that threw the
                # wheels in the air, and the bot refuses to do it.
                a21, a51 = rec.get("s21"), rec.get("s51")
                if a21 is not None and a51 is not None:
                    sym = a21 + a51
                    if ts.get("sym0") is None:
                        with lock:
                            tstep["sym0"] = sym
                    elif abs(sym - ts["sym0"]) > 12.0:
                        log("tilt: arms not moving together (sum %+.0f from %+.0f) - stopped"
                            % (sym, ts["sym0"]))
                        with lock:
                            tstep.update(target=None, sp={}, out=0.0, sym0=None)
                        ts["target"] = None
                roll_now = rec.get("roll")
                if roll_now is not None and sen.fresh("roll") and ts["target"] is not None:
                    now_t = time.time()
                    dt = max(0.02, min(0.5, now_t - (ts["t"] or now_t)))
                    rs = roll_now if ts["roll_s"] is None else ts["roll_s"] + 0.12 * (roll_now - ts["roll_s"])
                    err = ts["target"] - rs
                    de = (err - ts["last_err"]) / dt if ts["t"] else 0.0
                    # tuned down hard: 3.0/5.0 with alpha 0.35 hunted +-5 deg around
                    # a 5 deg target because the plant (servo + body) lags the
                    # reading. Slow loop: more smoothing, small gains, slow slew.
                    u = 1.0 * err + 1.5 * de
                    u = max(-30.0, min(30.0, u))
                    du = max(-12.0 * dt, min(12.0 * dt, u - ts["out"]))
                    out = ts["out"] + du
                    if abs(err) < 2.0:
                        out = 0.0
                    # guards: never raise a tilted body; never push an arm past travel
                    arm21 = rec.get("s21")
                    if out > 0 and (rs > 18.0 or (arm21 is not None and arm21 <= -55.0)):
                        out = 0.0
                    if out < 0 and arm21 is not None and arm21 >= 55.0:
                        out = 0.0
                    with lock:
                        tstep.update(roll_s=rs, last_err=err, t=now_t, out=out)
                    if abs(out) >= 6.0:
                        if not ts.get("unlocked"):
                            act.unlock(TILT_JOINTS)
                            with lock:
                                tstep["unlocked"] = True
                        act.servo(21, int(round(-out)))
                        act.servo(51, int(round(out)))

            # one tilt pulse, if a key asked for it (the hold loop is off)
            with lock:
                tp = dict(tstep)
            if tp["sp"]:
                if time.time() < tp["until"]:
                    if not tp.get("unlocked"):
                        act.unlock(TILT_JOINTS)
                        with lock:
                            tstep["unlocked"] = True
                    for j, s in tp["sp"].items():
                        act.servo(int(j), int(s))
                else:
                    # the intent outlives the pulse by its 0.3 s TTL; cancel it or
                    # a 100 ms press drives for 300 ms (measured: 47 deg in a pulse)
                    for j in tp["sp"]:
                        act.servo(int(j), 0)
                    with lock:
                        tstep.update(sp={}, unlocked=False)

            # what the robot actually holds in its audio folder, every 10 s
            if _apb is not None and time.time() - robot_audio["t"] > 10.0:
                try:
                    lst = bot.AUDIO.client.getAudioFileList(
                        _apb.AudioFileListRequest(audio_type=0))
                    with lock:
                        robot_audio["files"] = [{"file": f.file, "len": f.len} for f in lst.files]
                        robot_audio["t"] = time.time()
                except Exception as e:
                    log("audio list failed: %s" % str(e).splitlines()[0][:70])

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
                                act.servo(int(j), 0)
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
                        sp = int(max(-14, min(14, err * 3)))
                        if abs(sp) < 8:
                            sp = 8 if sp > 0 else -8
                        dz_l = deadzone.get("21")
                        dz_r = deadzone.get("51")
                        a_l = rec.get("s21")
                        a_r = rec.get("s51")
                        if dz_l is not None and a_l is not None and err > 0:
                            if a_l > dz_l - 2:
                                sp = 14            # still in slack: drive it out
                        if dz_r is not None and a_r is not None and err > 0:
                            if a_r < dz_r + 2:
                                sp = 14
                        try:
                            act.servo(int(C.J_TILT_L), -sp)
                            act.servo(int(C.J_TILT_R), sp)
                        except Exception:
                            pass

            # Deadzone self-calibration. From flat, drive the arms slowly toward
            # "up" until the gyro actually moves: that lever angle is where real
            # tilt begins. Until now the deadzone was whatever someone happened to
            # capture, so the tilt controller never had a true value to skip.
            with lock:
                z = dict(dzcal)
            if z.get("on"):
                seed = rec.get("roll")
                t_now = time.time()
                if z["phase"] == "flat":
                    moving = False
                    for j in C.TILT_JOINTS:
                        a = rec.get("s%d" % j)
                        if a is None:
                            continue
                        if abs(a) > 3:
                            act.servo(int(j), 18 if a < 0 else -18)
                            moving = True
                    if not moving or t_now - z["t0"] > 5.0:
                        with lock:
                            dzcal["phase"] = "push"
                            dzcal["roll0"] = seed
                            dzcal["t0"] = t_now
                elif z["phase"] == "push":
                    roll0 = z.get("roll0")
                    if seed is None or roll0 is None:
                        pass
                    elif abs(seed - roll0) >= 1.5:
                        levers = {}
                        for j in C.TILT_JOINTS:
                            a = rec.get("s%d" % j)
                            if a is not None:
                                levers[str(j)] = round(a, 1)
                        with lock:
                            deadzone.clear(); deadzone.update(levers)
                            dzcal["on"] = False
                            dzcal["phase"] = None
                        try:
                            path = os.path.join(HERE, "poses", "calib.json")
                            with open(path) as fh:
                                blob = json.load(fh)
                            blob["deadzone"] = levers
                            with open(path, "w") as fh:
                                json.dump(blob, fh, indent=2)
                        except Exception as e:
                            print("deadzone save failed:", e)
                        log("deadzone: %s" % levers)
                    elif t_now - z["t0"] > 10.0:
                        with lock:
                            dzcal["on"] = False
                            dzcal["phase"] = None
                        print("deadzone: gave up, roll never moved")
                    else:
                        act.servo(int(C.J_TILT_L), -14)
                        act.servo(int(C.J_TILT_R), 14)

            # Suspension: hold pitch near a set point with short pulses of the
            # fore-wheel arms. Every correction is bounded - one pulse at a time,
            # a measured direction, a hard limit on attempts - because an earlier
            # version drove the arms far enough to lift the chassis off the floor.
            with lock:
                lv = dict(level)
            others = (tiltroll["to"] is not None or flex.get("targets")
                      or grab.get("targets") or bool(nudge))
            if lv["on"] and not others:
                pitch = rec.get("pitch")
                roll = rec.get("roll")
                now_lv = time.time()
                if pitch is None or not sen.fresh("pitch"):
                    pass
                elif (abs(pitch - lv["set"]) > 20.0 or (roll is not None and abs(roll) > 25.0)):
                    with lock:          # thrown over: stop trying, this is not level
                        level["on"] = False
                    log("level: off, pitch %.1f roll %.1f" % (pitch, roll or 0))
                elif now_lv < lv["pulse_until"]:
                    sp = 8 * (1 if lv["p0"] else 1)
                    d = lv["sign"] if lv["sign"] else 1
                    act.servo(int(C.J_TILT_L), d * sp)
                    act.servo(int(C.J_TILT_R), -d * sp)
                elif now_lv - lv["t"] >= 0.7:
                    err = lv["set"] - pitch
                    if abs(err) <= 1.5:
                        act.servo(int(C.J_TILT_L), 0)
                        act.servo(int(C.J_TILT_R), 0)
                        with lock:
                            level.update(sign=None, phase="idle", pulses=0, last_err=err)
                    elif lv["pulses"] >= lv["limit"]:
                        act.servo(int(C.J_TILT_L), 0)
                        act.servo(int(C.J_TILT_R), 0)
                        with lock:
                            level.update(on=False, pulses=0)
                        log("level: gave up after %d pulses, pitch %.1f" % (lv["limit"], pitch))
                    elif lv["sign"] is None:
                        with lock:
                            level.update(sign=1, phase="probe", p0=pitch,
                                         t=now_lv, pulse_until=now_lv + 0.15)
                        act.servo(int(C.J_TILT_L), 8)
                        act.servo(int(C.J_TILT_R), -8)
                    else:
                        d = lv["sign"] * (1 if err > 0 else -1)
                        with lock:
                            level.update(t=now_lv, pulse_until=now_lv + 0.15,
                                         pulses=lv["pulses"] + 1, last_err=err)
                        act.servo(int(C.J_TILT_L), d * 8)
                        act.servo(int(C.J_TILT_R), -d * 8)

            # time-synchronised move: every joint travels its own distance in the
            # same wall-clock time, so they arrive together like a grabber.
            with lock:
                g = dict(grab)
            if g["targets"]:
                elapsed = time.time() - g["t0"]
                left = g["T"] - elapsed
                if elapsed > g["T"] + 1.5:
                    # The plan expired and the joints are still short: they cannot
                    # get there. Without this the late branch below commanded +-40
                    # for ever, which is the arm that would not stop.
                    for j in g["joints"]:
                        act.servo(int(j), 0)
                    with lock:
                        grab["targets"] = None
                    log("grab: gave up, %.1f s over" % (elapsed - g["T"]))
                    g["targets"] = None
                done = True
                for j in (g["joints"] if g["targets"] else ()):
                    tgt = g["targets"].get(int(j))
                    cur = rec.get("s%d" % j)
                    if tgt is None:
                        continue
                    if cur is None:
                        done = False      # no reading yet: not arrived
                        continue
                    err = tgt - cur
                    band = 4.0 if int(j) in C.TILT_JOINTS else 2.0
                    if abs(err) <= band:
                        try:
                            act.servo(int(j), 0)
                        except Exception:
                            pass
                        continue
                    done = False
                    cap = g.get("cap", 50)
                    if left <= 0.15:
                        sp = cap if err > 0 else -cap   # late: hold the cap, never slam
                    else:
                        sp = err / left * 0.9           # arrive exactly when time is up
                    sp = int(max(-cap, min(cap, sp)))
                    if abs(sp) < 10:
                        sp = 10 if sp > 0 else -10
                    try:
                        act.servo(int(j), sp)
                    except Exception:
                        pass
                if done and g["targets"] is not None:
                    with lock:
                        grab["targets"] = None
                    log("grab: arrived")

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
                        if k in b and int(k) in C.LIFT_JOINTS:   # bicep + forearm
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
                    if abs(err) <= 5.0:
                        try:
                            act.servo(int(j), 0)
                            act.stop_servo(int(j))
                        except Exception:
                            pass
                        continue
                    done = False
                    # same rule as the goal loop: low fixed speed, deadband
                    sp = 12 if abs(err) > 18 else 9
                    act.servo(int(j), sp if err > 0 else -sp)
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
                        line_voice = int(nxt.get("voice", 0))
                else:
                    line = None
                    line_voice = 0
                if q["busy"] and line is None and time.time() - q["started"] > q["dur"]:
                    for i in q["items"]:
                        if i["state"] == "speaking":
                            i["state"] = "done"
                    q["busy"] = False
            if line:
                try:
                    bot.play_audio_tts(line, voice_type=line_voice, wait=False)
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
                        act.motor(int(sp["m"]), int(sp["s"]))
                    except Exception:
                        pass
                else:
                    try:
                        act.motor(int(sp["m"]), 0)
                        act.stop_motor(int(sp["m"]))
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
                with lock:
                    tgt = (goal.get("targets") or {}).get(j)
                if tgt is None:
                    with lock:
                        pending.pop(0)
                    continue
                cur = rec.get("s%d" % j)
                if cur is None:
                    with lock:
                        pending.pop(0)
                else:
                    err = tgt - cur
                    # Speed proportional to the error swings past the target and
                    # back, because angles only arrive five times a second. A low
                    # fixed speed with a deadband converges without hunting.
                    if abs(err) <= 5.0 or goal.get("settle", 0) > 200:
                        with lock:
                            pending.pop(0)
                            goal["settle"] = 0
                        act.servo(int(j), 0)
                        act.stop_servo(int(j))
                    else:
                        with lock:
                            goal["settle"] = goal.get("settle", 0) + 1
                        speed = 12 if abs(err) > 18 else 9
                        act.servo(j, speed if err > 0 else -speed)

            # Camera on the same client: 4 Hz when the machine is still, 1 Hz
            # while it moves, because a frame read blocks the write path.
            want_cam = 0.25 if not moving else 1.0
            if time.time() - cam_read_at["t"] > want_cam:
                frame = sen.read_camera(rb, t)
                cam_read_at["t"] = time.time()
                if frame:
                    with lock:
                        jpeg["bytes"] = frame
                        jpeg["t"] = time.time()
                        jpeg["n"] = jpeg.get("n", 0) + 1
                    if cam_state["s"] != "ok":
                        cam_state["s"] = "ok"

            rec["cmd"] = act.snapshot()      # the writer thread sends these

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
            if time.time() - last_ok > 10.0:
                raise RuntimeError("no data from the robot for 5 s - reconnecting")
            if sen.servo_fails >= 5:
                raise RuntimeError("servo bus empty 40 times - reconnecting")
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
                        jpeg["n"] = jpeg.get("n", 0) + 1
                    time.sleep(0.05)
                else:
                    time.sleep(0.05)
        except Exception as e:
            if cam_state["s"] != "err":
                cam_state["s"] = "err"
                print("camera thread:", str(e).splitlines()[0])
            stop_event.wait(2.0)


def writer():
    """Fly the actuators at 50 Hz, independent of the sensor loop.

    The poller's tick can take most of a second when a servo read is slow, and a
    keypress must not wait for that. Intents are shared state, so this thread
    only has to keep the ones with a clock (a latched joint, a drive request)
    alive and then let the bus send what is current.
    """
    while not stop_event.is_set():
        try:
            now_w = time.time()
            with lock:
                wants = [(j, v) for j, (v, ts) in held.items() if now_w - ts < HOLD_MAX]
                dl, dr, dt = drive["l"], drive["r"], drive["t"]
            driving = now_w - dt <= DEADMAN and (dl or dr)
            if not driving:
                # Continuous, no duty cycle: measured, a servo that needs ~45 to
                # overcome its own weight cannot restart from a 130 ms burst, so
                # pulsing it produced no movement at all. Slow is not available
                # here; the joint either gets enough to move or it sits still.
                for j, v in wants:
                    if now_w < kick_at.get(int(j), 0.0):
                        act.servo(int(j), 100 if v > 0 else -100)   # break free
                    else:
                        act.servo(int(j), int(v))
            if now_w - dt <= DEADMAN and (dl or dr):
                for m in drive_group("l"):
                    act.motor(m, int(dl * DRIVE_INVERT["l"]))
                for m in drive_group("r"):
                    act.motor(m, int(dr * DRIVE_INVERT["r"]))
            bot = sdk["bot"]
            if bot is not None:
                hz = max(5.0, min(100.0, float(TUNE.get("cycle_hz", 50.0))))
                act.resend_s = 1.0 / hz
                act.flush(bot)
        except Exception:
            pass
        # wake often enough to honour the lowest cycle setting
        time.sleep(min(0.01, 0.25 / max(5.0, float(TUNE.get("cycle_hz", 50.0)))))


def poller():
    """Runs the session; if it dies, start it again rather than leaving a dead server."""
    while not stop_event.is_set():
        try:
            _poller_session()
        except Exception as e:
            print("poller crashed, restarting:", str(e).splitlines()[0])
            time.sleep(2.0)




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


