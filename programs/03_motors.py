"""Spin each gear motor briefly, and read its speed back.

Put the robot on its back or hold it up. A wheeled robot that drives off
the table loses a servo arm on landing.

Motor IDs are physical, same as servo IDs. Correct MOTOR_IDS to match
your build guide.
"""

import time
from ugot import ugot

ADDR = "127.0.0.1"
MOTOR_IDS = [1, 2]
SPEED = 30          # in [-140, 140]; keep it low for the first run
SECONDS = 1

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

for mid in MOTOR_IDS:
    print()
    print("motor", mid)
    for direction in (SPEED, -SPEED):
        try:
            bot.turn_motor_speed(mid, direction)
            time.sleep(SECONDS)
            print("  speed", direction, "-> read", bot.read_motor_speed(mid))
        except Exception as e:
            print("  no answer:", e)
        finally:
            try:
                bot.stop_motor(mid, lock=False)
            except Exception:
                pass
            time.sleep(0.5)

print()
print("done. motors stopped.")
