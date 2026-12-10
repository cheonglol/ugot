"""Every value that comes from the robot, and how old it is.

The robot drops reads. Measured on this unit at 59% battery: about one servo
read in four comes back empty, and a single read costs 190-540 ms depending on
how busy the controller is. Treating an empty reply as "the arm is gone" is what
made the whole app look broken.

So this module keeps the last good value of everything and the time it arrived.
Callers ask for a value and can ask whether it is still fresh. A guard that runs
on stale data does nothing, and a display shows the last known number with its
age instead of a blank.
"""

import contextlib
import io
import time

STALE_S = 1.5     # older than this, a value is history, not state


class Sensors:
    def __init__(self):
        self.value = {}
        self.at = {}
        self.servo_fails = 0
        self.last_error = None

    # ---------------------------------------------------------------- storage
    def put(self, key, val, now=None):
        if val is None:
            return
        now = time.time() if now is None else now
        self.value[key] = val
        self.at[key] = now

    def get(self, key, default=None):
        return self.value.get(key, default)

    def age(self, key, now=None):
        t = self.at.get(key)
        if t is None:
            return None
        now = time.time() if now is None else now
        return now - t

    def fresh(self, key, now=None, max_age=STALE_S):
        a = self.age(key, now)
        return a is not None and a <= max_age

    def snapshot(self, now=None):
        """The whole known picture, with the age of each group in seconds."""
        now = time.time() if now is None else now
        return dict(self.value), {k: round(now - t, 1) for k, t in self.at.items()}

    # ------------------------------------------------------------------ reads
    def read_gyro(self, bot, rec, now):
        try:
            g = bot.read_gyro_data()
            if g and len(g) >= 3:
                self.put("pitch", round(float(g[0]), 2), now)
                self.put("roll", round(float(g[1]), 2), now)
                self.put("yaw", round(float(g[2]), 2), now)
                rec["pitch"] = self.value["pitch"]
                rec["roll"] = self.value["roll"]
                rec["yaw"] = self.value["yaw"]
                return True
        except Exception:
            pass
        return False

    def read_servos(self, bot, ids, rec, offsets, now):
        """Offsets are applied here so every other module sees robot angles."""
        if not ids:
            return False
        try:
            got = bot.read_servo_angle(sorted(ids))
            self.last_error = None if got else "empty reply for %r" % (sorted(ids),)
        except Exception as e:
            got = None
            self.last_error = "%s: %s" % (type(e).__name__, str(e)[:80])
        if not got:
            self.servo_fails += 1
            return False
        self.servo_fails = 0
        self.last_error = None
        for s in ids:
            k = str(s)
            if k not in got:
                continue
            off = offsets.get(k, 0.0)
            val = float(got[k]) - off if off else float(got[k])
            # the controller reports past +-180 and does not wrap: 61 read 250
            # where it meant -110, so every limit check was comparing nonsense
            val = ((val + 180.0) % 360.0) - 180.0
            self.put("s%d" % s, val, now)
            rec["s%d" % s] = val
        return True

    def read_motors(self, bot, ids, rec, now):
        if not ids:
            return False
        try:
            spd = bot.read_motor_speed(sorted(ids))
        except Exception:
            spd = None
        if not spd:
            return False
        ok = False
        for m in ids:
            k = str(m)
            if k in spd:
                from .state import MOTOR_READ_SIGN
                val = spd[k] * MOTOR_READ_SIGN.get(int(m), 1)
                self.put("m%d" % m, val, now)
                rec["m%d" % m] = val
                ok = True
        return ok

    def read_motor_angles(self, bot, ids, rec, now):
        ok = False
        for mid in ids:
            try:
                ma = bot.read_motor_angle(mid)
                if ma and str(mid) in ma:
                    self.put("a%d" % mid, ma[str(mid)], now)
                    rec["a%d" % mid] = ma[str(mid)]
                    ok = True
            except Exception:
                pass
        return ok

    def read_distance(self, bot, ids, rec, now):
        ok = False
        for d in ids:
            try:
                v = bot.read_distance_data(d)
                self.put("d%d" % d, v, now)
                rec["d%d" % d] = v
                ok = True
            except Exception:
                pass
        return ok

    def read_battery(self, bot, rec, now):
        try:
            ps = bot.get_power_status()
            level = int(ps[0])
            chg = bool(ps[1]) or (len(ps) > 2 and ps[2] == 2)
            self.put("batt", level, now)
            self.put("chg", chg, now)
            rec["batt"] = level
            rec["chg"] = chg
            return True
        except Exception:
            return False

    def read_camera(self, bot, now):
        """Returns the frame, or None. Prints are swallowed: the SDK is chatty."""
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                frame = bot.read_camera_data()
            return frame or None
        except Exception:
            return None
