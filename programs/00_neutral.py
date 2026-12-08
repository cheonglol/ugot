"""Neutral pose for UGOT_0638, generated 2026-12-08T10:18:14Z.

Why this file does not use turn_servo_angle: it does not work on this machine.
Measured on 2026-12-08: a +30 position command moved joint 62 by 2 degrees,
while a 0.4 s speed command at 25 moved it 41 degrees. Position commands are
ignored; speed commands are not. So every move here is a short speed pulse with
the angle read back between pulses, which converges to within a few degrees in
one to five seconds.

Run on the robot (upload) or from the laptop with its IP.
"""

import time
from ugot import ugot

ADDR = "127.0.0.1"     # on the robot. Use the robot's IP from a laptop.

POSE = {21: 23, 51: -3, 61: -60, 62: -47, 63: 113, 64: 78}


def read(bot, j):
    return float(bot.read_servo_angle(j)[str(j)])


def goto(bot, j, target, tol=2.0, iters=25):
    """Drive joint j to target degrees using speed pulses and feedback."""
    pulse = 0
    for pulse in range(iters):
        err = target - read(bot, j)
        if abs(err) <= tol:
            break
        speed = int(max(-45, min(45, err * 2.5)))
        bot.turn_servo_speed(j, speed)
        time.sleep(0.10)
        bot.stop_servo(j, lock=True)
        time.sleep(0.12)
    return read(bot, j), pulse


def main():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.3)
    for sid, angle in POSE.items():
        final, pulses = goto(bot, int(sid), float(angle))
        print("servo %s -> %+.0f (wanted %+.0f, %d pulses)" % (sid, final, angle, pulses))
    g = bot.read_gyro_data()
    print("neutral applied, attitude pitch %+.2f roll %+.2f" % (float(g[0]), float(g[1])))


if __name__ == "__main__":
    main()
