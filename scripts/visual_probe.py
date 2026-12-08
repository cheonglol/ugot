"""Identify joints and motors from camera motion, cross-checked against the IMU.

Why: the IMU only reports how the body tilts. It cannot tell a wheel spin from an
arm waving, and it cannot see the thing that moved. The camera can, as long as
the choreography is one action at a time.

Per action the script records, before and after:

  * image rotation in degrees, from ORB features and a partial affine fit
  * image translation in pixels, from the same fit
  * pitch and roll change from the IMU, as an independent opinion
  * a crude difference score, for when the feature fit fails

Reading the table:

  wheel spin      large translation, near-zero image rotation, no IMU change
  chassis tilt    image rotation AND pitch or roll change agree in sign
  arm or limb     large difference score, little rotation, little translation
                  (the part moved across the frame without moving the body)

    .venv/bin/python scripts/visual_probe.py 192.168.100.46
"""

import sys
import time

import cv2
import numpy as np
from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
SERVOS = [21, 51, 52, 53, 54, 55, 61]
MOTORS = [31, 61]
SERVO_STEP = 6
MOTOR_SPEED = 25
MOTOR_PULSE = 0.7
SETTLE = 1.0
FEATURES = 600


def grab(bot, tries=8):
    for _ in range(tries):
        data = bot.read_camera_data()
        if data:
            arr = np.frombuffer(data, np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
            if img is not None:
                return img
        time.sleep(0.12)
    return None


def imu(bot):
    ps, rs = [], []
    for _ in range(3):
        g = bot.read_gyro_data()
        ps.append(float(g[0]))
        rs.append(float(g[1]))
        time.sleep(0.04)
    return sum(ps) / 3, sum(rs) / 3


orb = cv2.ORB_create(FEATURES)
matcher = cv2.BFMatcher(cv2.NORM_HAMMING)


def motion(a, b):
    """Rotation in degrees and translation in pixels between two frames."""
    if a is None or b is None:
        return None
    diff = float(np.mean(cv2.absdiff(a, b)))
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 12 or len(kb) < 12:
        return {"diff": diff, "rot": None, "tx": None, "ty": None}
    pairs = matcher.knnMatch(da, db, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 8:
        return {"diff": diff, "rot": None, "tx": None, "ty": None}
    src = np.float32([ka[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    M, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC)
    if M is None:
        return {"diff": diff, "rot": None, "tx": None, "ty": None}
    rot = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    return {"diff": diff, "rot": rot, "tx": float(M[0, 2]), "ty": float(M[1, 2])}


def row(label, a, b, imu_a, imu_b):
    m = motion(a, b)
    if m is None:
        print("  %-8s  no frame" % label)
        return
    rot = "%+6.2f" % m["rot"] if m["rot"] is not None else "   n/a"
    tx = "%+7.1f" % m["tx"] if m["tx"] is not None else "    n/a"
    ty = "%+7.1f" % m["ty"] if m["ty"] is not None else "    n/a"
    print("  %-8s  rot %s deg  dx %s px  dy %s px  diff %5.1f  dPitch %+6.2f  dRoll %+6.2f"
          % (label, rot, tx, ty, m["diff"], imu_b[0] - imu_a[0], imu_b[1] - imu_a[1]))


def main():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.4)
    print("device:", bot.get_device_name())
    bot.open_camera()
    time.sleep(0.6)

    base = grab(bot)
    if base is None:
        print("no camera frame")
        return 1
    print("frame", base.shape[1], "x", base.shape[0])
    print()

    # sanity: does the camera see anything move at all?
    print("control: nothing commanded, one second apart")
    a, ia = base, imu(bot)
    time.sleep(1.0)
    b, ib = grab(bot), imu(bot)
    row("idle", a, b, ia, ib)
    print()

    print("servos, one step each")
    for sid in SERVOS:
        try:
            cur = float(bot.read_servo_angle(sid)[str(sid)])
        except Exception:
            print("  %-8s  unreadable" % ("servo %s" % sid))
            continue
        a = grab(bot)
        ia = imu(bot)
        bot.turn_servo_angle(sid, int(round(cur + SERVO_STEP)), 700, wait=True)
        time.sleep(SETTLE)
        b = grab(bot)
        ib = imu(bot)
        row("servo %s" % sid, a, b, ia, ib)
        bot.turn_servo_angle(sid, int(round(cur)), 700, wait=True)
        time.sleep(SETTLE)
    print()

    print("motors, short pulse each")
    for mid in MOTORS:
        a = grab(bot)
        ia = imu(bot)
        bot.turn_motor_speed(mid, MOTOR_SPEED)
        time.sleep(MOTOR_PULSE)
        bot.stop_motor(mid, lock=False)
        time.sleep(0.5)
        b = grab(bot)
        ib = imu(bot)
        row("motor %s" % mid, a, b, ia, ib)
        time.sleep(SETTLE)

    bot.stop_chassis()
    print()
    print("all stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
