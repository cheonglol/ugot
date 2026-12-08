"""Sweep one joint through a range and print the body attitude at each stop.

Use it to find where a joint actually has authority, instead of assuming the
slope measured at one pose holds everywhere.

    .venv/bin/python scripts/sweep.py 61 -6 12 2
    .venv/bin/python scripts/sweep.py 61 -6 12 2 --keep

--keep leaves the joint at the best attitude found; without it the joint returns
to where it started. "Best" is the smallest |pitch| + |roll|.
"""

import sys
import time

from ugot import ugot

SAFE_FROM = -170
SAFE_TO = 180

args = [a for a in sys.argv[1:] if not a.startswith("--")]
KEEP = "--keep" in sys.argv

if len(args) < 4:
    print(__doc__)
    raise SystemExit(2)

ADDR, SID, LO, HI, STEP = args[0], int(args[1]), float(args[2]), float(args[3]), float(args[4])

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)


def measure():
    ps, rs = [], []
    for _ in range(4):
        g = bot.read_gyro_data()
        ps.append(float(g[0]))
        rs.append(float(g[1]))
        time.sleep(0.05)
    return sum(ps) / 4.0, sum(rs) / 4.0


def goto(a):
    a = max(SAFE_FROM, min(SAFE_TO, a))
    bot.turn_servo_angle(SID, int(round(a)), 600, wait=True)
    time.sleep(0.9)
    return measure()


start = float(bot.read_servo_angle(SID)[str(SID)])
print("joint %s starts at %.1f" % (SID, start))
p, r = measure()
print("  now    pitch %+6.2f  roll %+6.2f" % (p, r))

best = (abs(p) + abs(r), start, p, r)
targets = []
a = LO
while a <= HI + 1e-6:
    targets.append(a)
    a += STEP

print()
print("   angle      pitch     roll")
for t in targets:
    p, r = goto(t)
    mark = ""
    if abs(p) + abs(r) < best[0]:
        best = (abs(p) + abs(r), t, p, r)
        mark = "  < best"
    print("  %+7.1f   %+7.2f  %+7.2f%s" % (t, p, r, mark))

if KEEP:
    _, t, p, r = best
    print()
    print("keeping joint at %+.1f -> pitch %+.2f roll %+.2f" % (t, p, r))
    goto(t)
else:
    print()
    print("returning joint to %.1f" % start)
    goto(start)
