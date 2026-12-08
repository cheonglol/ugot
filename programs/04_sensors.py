"""Read the IMU and the distance sensor. Read-only, nothing moves.

read_distance_data(id) wants the TOF sensor's ID, not a port number.
The docs example uses 11. If that returns -1 every time, try other IDs —
-1 means "no data", not "out of range", so a wrong ID and a missing
sensor look identical.

Watch pitch and roll in read_gyro_data while you tilt the robot by hand.
That tells you the axes are mapped the way you think before you write a
balance loop against them.
"""

import time
from ugot import ugot

ADDR = "127.0.0.1"
TOF_IDS = [11, 1, 2]

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

print("tilting the robot by hand should move pitch/roll. ctrl-c to stop.")
print()

try:
    for _ in range(20):
        gyro = bot.read_gyro_data()
        print("pitch %6.1f  roll %6.1f  yaw %6.1f  gyro_z %6.2f" % (
            gyro[0], gyro[1], gyro[2], gyro[5]))
        time.sleep(0.25)
except KeyboardInterrupt:
    print("stopped")

print()
print("attitude:", bot.get_attitude())
print()
print("distance by ID:")
for tid in TOF_IDS:
    try:
        print("  id %-3s -> %s cm" % (tid, bot.read_distance_data(tid)))
    except Exception as e:
        print("  id %-3s -> error %s" % (tid, e))
