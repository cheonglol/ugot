"""Fire a slow sequence at the robot while telemetry records.

Each joint is swept in small steps, with a marker dropped before every step, so
the recorded attitude can be attributed to one command at a time. Motors get a
short pulse each.

    .venv/bin/python scripts/fire.py 192.168.100.46 8765

Needs scripts/telemetry.py already running on the same port.
"""

import sys
import time
import urllib.request

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
PORT = sys.argv[2] if len(sys.argv) > 2 else "8765"
JOINTS = [51, 52, 53, 54, 55, 61, 21]
STEP = 6
STEPS = 4
MOVE_MS = 900
SETTLE = 0.7


def mark(name):
    try:
        urllib.request.urlopen("http://127.0.0.1:%s/mark?name=%s" % (PORT, name), timeout=2).read()
    except Exception as e:
        print("mark failed:", e)


bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

for j in JOINTS:
    try:
        cur = float(bot.read_servo_angle(j)[str(j)])
    except Exception:
        continue
    print("joint", j, "from", cur)
    for i in range(1, STEPS + 1):
        tgt = cur + STEP * i
        mark("j%d+%d" % (j, STEP * i))
        bot.turn_servo_angle(j, int(round(tgt)), MOVE_MS, wait=True)
        time.sleep(SETTLE)
    mark("j%d-hold" % j)
    time.sleep(0.4)
    for i in range(STEPS - 1, -1, -1):
        tgt = cur + STEP * i
        mark("j%d-back%d" % (j, STEP * i))
        bot.turn_servo_angle(j, int(round(tgt)), MOVE_MS, wait=True)
        time.sleep(SETTLE)
    time.sleep(0.4)

for m in [31, 61]:
    mark("motor%d" % m)
    bot.turn_motor_speed(m, 30)
    time.sleep(0.8)
    bot.stop_motor(m, lock=False)
    time.sleep(1.0)

bot.stop_chassis()
mark("done")
print("sequence done")
