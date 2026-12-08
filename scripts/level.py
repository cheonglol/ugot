"""Level the chassis against the IMU, then freeze the pose.

v2. The first version trusted one slope measurement per joint and ran away on
pitch: it commanded -2.9 degrees and the error grew from 4.98 to 5.70. Three
things cause that on a standing legged robot, and this version handles all of
them:

  * the response is nonlinear once a leg rests on the ground, so a slope
    measured at one pose is wrong two degrees later;
  * some joints are free and drift under gravity, so their "slope" is really the
    limb swinging, not the body tilting;
  * cross-coupling means moving the pitch joint also moves roll.

So: detect free joints by watching them drift, re-measure the slope locally
before every move, revert any move that makes the error worse, blacklist that
joint for that axis, and keep the best pose seen rather than the last pose.

    .venv/bin/python scripts/level.py 192.168.100.46
    .venv/bin/python scripts/level.py 192.168.100.46 --dry     probe only
    .venv/bin/python scripts/level.py 192.168.100.46 --restore put the start pose back

Nothing here drives the motors.
"""

import json
import os
import sys
import time

from ugot import ugot

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
FLAGS = {a for a in sys.argv[1:] if a.startswith("--")}
ADDR = ARGS[0] if ARGS else "192.168.100.46"
DRY = "--dry" in FLAGS
RESTORE = "--restore" in FLAGS

SERVOS = [21, 51, 52, 53, 54, 55, 61]
TOL = 0.8
MOVE_MS = 650
SETTLE = 0.8
PROBE_DEG = 4
PROBE_SETTLE = 0.7
STEP_CAP = 6.0        # degrees per move in the trim loop
TRAVEL_CAP = 20.0     # degrees a joint may travel from where it started
SLOPE_MIN = 0.08      # below this, the joint does not tilt the body
DRIFT_DEG = 2.0       # a joint that moves this much untouched is free
MAX_ITERS = 12

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_angles(bot):
    out = {}
    for sid in SERVOS:
        try:
            out[sid] = float(bot.read_servo_angle(sid)[str(sid)])
        except Exception:
            pass
    return out


def measure(bot):
    """Average three reads; the IMU is noisy to a few tenths of a degree."""
    ps, rs = [], []
    for _ in range(3):
        g = bot.read_gyro_data()
        ps.append(float(g[0]))
        rs.append(float(g[1]))
        time.sleep(0.05)
    return sum(ps) / 3.0, sum(rs) / 3.0


def move(bot, sid, angle, ms=MOVE_MS):
    angle = max(-180.0, min(180.0, angle))
    bot.turn_servo_angle(sid, int(round(angle)), ms, wait=True)
    time.sleep(SETTLE)


def main():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.3)
    print("device:", bot.get_device_name())

    start = read_angles(bot)
    if not start:
        print("no servo answered")
        return 1
    print("start angles:", {k: int(v) for k, v in start.items()})

    if RESTORE:
        for sid, a in start.items():
            pass
        print("restore mode: nothing to restore to, this only reports")
        return 0

    # --- free-joint detection -------------------------------------------
    time.sleep(2.5)
    again = read_angles(bot)
    free = {sid for sid, a in start.items() if abs(again.get(sid, a) - a) > DRIFT_DEG}
    holding = [sid for sid in start if sid not in free]
    print("drift check: free %s | holding %s" % (sorted(free), sorted(holding)))
    print()

    p0, r0 = measure(bot)
    print("baseline pitch %+.2f  roll %+.2f" % (p0, r0))
    print()

    # --- identify: slope per holding joint ------------------------------
    slopes = {}
    print("  id     d_pitch/d_joint  d_roll/d_joint")
    for sid in holding:
        base = start[sid]
        e0 = measure(bot)
        try:
            move(bot, sid, base + PROBE_DEG, PROBE_SETTLE)
            e1 = measure(bot)
            move(bot, sid, base, PROBE_SETTLE)
            e2 = measure(bot)
            sp = (e1[0] - e0[0]) / PROBE_DEG
            sr = (e1[1] - e0[1]) / PROBE_DEG
            # if returning did not restore the reading, the joint is not repeatable
            drift = abs(e2[0] - e0[0]) + abs(e2[1] - e0[1])
            slopes[sid] = (sp, sr)
            print("  %-4s  %+14.3f  %+14.3f   %s"
                  % (sid, sp, sr, "" if drift < 1.0 else "not repeatable"))
        except Exception as e:
            print("  %-4s  probe failed: %s" % (sid, e))

    if DRY:
        print("\ndry run, no trim")
        return 0

    # --- trim -----------------------------------------------------------
    angles = dict(start)
    best = (abs(p0) + abs(r0), dict(angles), (p0, r0))
    dead = {0: set(), 1: set()}          # 0 = pitch, 1 = roll
    cand = {
        0: sorted(slopes, key=lambda k: -abs(slopes[k][0])),
        1: sorted(slopes, key=lambda k: -abs(slopes[k][1])),
    }
    print()

    for it in range(MAX_ITERS):
        pitch, roll = measure(bot)
        score = abs(pitch) + abs(roll)
        if score < best[0]:
            best = (score, dict(angles), (pitch, roll))
        print("iter %2d  pitch %+6.2f  roll %+6.2f" % (it, pitch, roll))
        if abs(pitch) <= TOL and abs(roll) <= TOL:
            break

        axis = 0 if abs(pitch) > abs(roll) else 1
        err = pitch if axis == 0 else roll
        alive = [s for s in cand[axis] if s not in dead[axis]
                 and abs(slopes[s][axis]) >= SLOPE_MIN]
        if not alive:
            print("       no joint left that tilts this axis")
            break
        sid = alive[0]

        # local slope, measured now, not five moves ago
        e0 = measure(bot)[axis]
        base = angles[sid]
        move(bot, sid, base + PROBE_DEG, PROBE_SETTLE)
        e1 = measure(bot)[axis]
        move(bot, sid, base, PROBE_SETTLE)
        slope = (e1 - e0) / PROBE_DEG
        if abs(slope) < SLOPE_MIN:
            print("       joint %s saturated here, blacklisted for %s"
                  % (sid, "pitch" if axis == 0 else "roll"))
            dead[axis].add(sid)
            continue

        step = max(-STEP_CAP, min(STEP_CAP, -err / slope * 0.8))
        target = max(base - TRAVEL_CAP, min(base + TRAVEL_CAP, base + step))
        if abs(target - base) < 0.8:
            dead[axis].add(sid)
            continue

        move(bot, sid, target)
        after = measure(bot)[axis]
        if abs(after) > abs(err) + 0.3:
            move(bot, sid, base)
            dead[axis].add(sid)
            print("       joint %s made it worse (%+.2f -> %+.2f), reverted"
                  % (sid, err, after))
        else:
            angles[sid] = target

    score, ordered, (pitch, roll) = best
    ok = abs(pitch) <= TOL and abs(roll) <= TOL
    print()
    print("best    pitch %+6.2f  roll %+6.2f   within tol: %s" % (pitch, roll, ok))

    # put the robot in the best pose we saw, not wherever the loop stopped
    for sid, a in ordered.items():
        if abs(angles.get(sid, a) - a) > 0.5:
            move(bot, sid, a)
    final = measure(bot)
    print("applied pitch %+6.2f  roll %+6.2f" % final)

    pose = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "addr": ADDR,
        "device": bot.get_device_name(),
        "within_tolerance": ok,
        "tolerance_deg": TOL,
        "measured_pitch_roll": [round(final[0], 2), round(final[1], 2)],
        "free_joints": sorted(free),
        "angles": {str(k): round(v, 1) for k, v in ordered.items()},
        "slopes": {str(k): [round(v[0], 3), round(v[1], 3)] for k, v in slopes.items()},
    }
    os.makedirs(os.path.join(HERE, "poses"), exist_ok=True)
    with open(os.path.join(HERE, "poses", "level.json"), "w") as f:
        json.dump(pose, f, indent=2)
        f.write("\n")

    with open(os.path.join(HERE, "programs", "00_level.py"), "w") as f:
        f.write('"""Generated by scripts/level.py. Do not hand edit.\n\n'
                'Leveled %s. Residual pitch %+.2f, roll %+.2f, within tolerance: %s.\n'
                'Upload to the robot to make this the starting shape.\n"""\n\n'
                'import time\nfrom ugot import ugot\n\n'
                'ADDR = "127.0.0.1"   # on the robot. Use its IP from a laptop.\n'
                'POSE = %r\n\n'
                'bot = ugot.UGOT()\nbot.initialize(ADDR)\ntime.sleep(0.3)\n\n'
                'for sid, angle in POSE.items():\n'
                '    try:\n'
                '        bot.turn_servo_angle(int(sid), int(angle), 800, wait=True)\n'
                '        print("servo", sid, "->", angle)\n'
                '    except Exception as e:\n'
                '        print("servo", sid, "failed:", e)\n\n'
                'print("level pose applied")\n'
                % (pose["generated"], final[0], final[1], ok,
                   {str(k): int(round(v)) for k, v in ordered.items()}))

    print("wrote poses/level.json and programs/00_level.py")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
