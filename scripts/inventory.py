"""Read-only inventory: which device IDs answer, and with what.

Nothing here moves. The peripheral list reports every device the controller can
see, including duplicates across ports (the same numeric ID can appear as a
servo and as something else), so this asks each candidate for a live reading
instead of trusting the type field.
"""

import sys
import time

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

print("device:", bot.get_device_name())
print("power :", bot.get_power_status())
print()

servos = [21, 51, 52, 53, 54, 55, 61]
motors = [31, 61]

print("servo angle read-back")
for sid in servos:
    try:
        print("  id %-3s -> %s" % (sid, bot.read_servo_angle(sid)))
    except Exception as e:
        print("  id %-3s -> error %s" % (sid, e))
    time.sleep(0.1)

print()
print("motor speed read-back")
for mid in motors:
    try:
        print("  id %-3s -> %s" % (mid, bot.read_motor_speed(mid)))
    except Exception as e:
        print("  id %-3s -> error %s" % (mid, e))
    time.sleep(0.1)

print()
print("tof distance, id 11:", bot.read_distance_data(11))
print("gyro:", bot.read_gyro_data())
print("attitude:", bot.get_attitude())
