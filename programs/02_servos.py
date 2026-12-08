"""Jog each servo once, and read its angle back.

Lift the robot off the table first, or set it on its side. A servo that
tries to move a wheel into the floor will stall and trip protection, and
then you will think the servo is dead.

Servo IDs are physical. The build guide tells you which ID sits where;
the numbers in SERVO_IDS are a guess at the common case and you will
probably have to correct them. Nothing here is destructive: +20 degrees,
back to zero, next servo.

If an ID does not exist, the call may block or raise. Each one is wrapped,
so one bad ID does not stop the run.
"""

import time
from ugot import ugot

ADDR = "127.0.0.1"
SERVO_IDS = [1, 2, 3, 4]

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

print("before:")
try:
    print("  angles:", bot.read_servo_angle(SERVO_IDS))
except Exception as e:
    print("  read failed:", e)

for sid in SERVO_IDS:
    print()
    print("servo", sid)
    try:
        bot.turn_servo_angle(sid, 20, 500, wait=True)
        print("  +20 -> read", bot.read_servo_angle(sid))
        time.sleep(0.3)
        bot.turn_servo_angle(sid, 0, 500, wait=True)
        print("  back to 0 -> read", bot.read_servo_angle(sid))
    except Exception as e:
        print("  no answer:", e)
    time.sleep(0.3)

print()
print("all servos returned to 0 and stopped.")
try:
    bot.stop_all_servos()
except Exception as e:
    print("stop_all_servos failed:", e)
