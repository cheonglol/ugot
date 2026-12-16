"""The one path from this program to the robot's actuators.

Every controller - drive, jog, latch, flex, tilt, pose, spin, clamp - says what
it wants for the joint or motor it owns. Nothing calls turn_servo_speed or
turn_motor_speed except the bus.

Two rules make that safe:

* An intent expires. A controller that stops asking for motion stops the device
  within TTL_S, whether it crashed, was cancelled, or was overruled. There is no
  separate deadman to forget to reset.
* One write per device per tick. If two controllers want the same joint, the
  later call wins that tick and the wire sees a single speed, never a race.

The bus keeps a small log of what it last sent, which is what the page shows as
"commanded" next to the robot's measured angle.
"""

import threading
import time

RESEND_S = 0.02   # a held speed is re-sent this often. The firmware stops a
                  # servo after about 150 ms without a command, so 150 ms was
                  # exactly the shoot-stop cycle. Writes are batched now, so
                  # 20 ms matches what kept the wheels steady in a direct test.
                  # moving after ~150 ms without a command (measured)
TTL_S = 0.30      # an intent older than this is dead, and its device is stopped

SERVO = "s"
MOTOR = "m"


class Actuators:
    def __init__(self):
        self._lk = threading.Lock()
        self._want = {}      # (kind, dev) -> [speed, expires]
        self._sent = {}      # (kind, dev) -> [speed, sent_at]
        self._locks = []     # joints to hold with the servo lock on
        self._unlock = []    # joints to release from lock before writing a speed
        self._sent_at = {}   # (kind, dev) -> when the last write landed
        self.errors = 0      # writes that raised since the last clean flush
        self.resend_s = RESEND_S   # set from TUNE["cycle_hz"]
        self.last_error = None
        self.limits = {}     # joint -> (min, max) travel, from config
        self.position = None  # callable(joint) -> last known angle, or None

    # ---------------------------------------------------------------- intent
    def configure(self, limits, position):
        """limits: joint -> (min, max). position: joint -> last known angle.

        Every controller writes through servo(), so a joint's own travel is
        enforced here once, instead of in nine places that forgot.
        """
        self.limits = {int(k): v for k, v in limits.items()}
        self.position = position

    def _out_of_travel(self, j, speed):
        if not self.limits or self.position is None:
            return False
        rng = self.limits.get(int(j))
        if not rng:
            return False
        ang = self.position(int(j))
        if ang is None:
            return False
        lo, hi = rng
        return (ang >= hi and speed > 0) or (ang <= lo and speed < 0)

    def servo(self, j, speed, ttl=TTL_S):
        speed = int(speed)
        if speed and self._out_of_travel(j, speed):
            speed = 0        # already at the stop: do not push into it
        with self._lk:
            self._want[(SERVO, int(j))] = [speed, time.time() + ttl]

    def motor(self, m, speed, ttl=TTL_S):
        with self._lk:
            self._want[(MOTOR, int(m))] = [int(speed), time.time() + ttl]

    def stop_servo(self, j):
        """Stop now, and forget the intent so nothing re-sends it."""
        with self._lk:
            self._want.pop((SERVO, int(j)), None)

    def stop_motor(self, m):
        with self._lk:
            self._want.pop((MOTOR, int(m)), None)

    def lock_servos(self, joints):
        with self._lk:
            self._locks.extend(int(j) for j in joints)

    def unlock(self, joints):
        """A locked servo ignores speed commands: unlock before driving it."""
        with self._lk:
            self._unlock.extend(int(j) for j in joints)

    def clear(self):
        with self._lk:
            self._want.clear()

    # ---------------------------------------------------------------- writer
    def flush(self, bot, now=None):
        """Send one command per device. Returns the number of devices written."""
        now = time.time() if now is None else now
        with self._lk:
            for key in [k for k, v in self._want.items() if v[1] < now]:
                self._want.pop(key, None)
            todo = []
            for key, (speed, _exp) in self._want.items():
                prev = self._sent.get(key)
                if prev and prev[0] == speed and now - prev[1] < self.resend_s:
                    continue
                todo.append((key, speed))
            stale = [k for k in self._sent if k not in self._want]
            for key in [k for k in stale if self._sent[k][0] == 0]:
                self._sent.pop(key, None)
            stopping = [k for k in stale if k in self._sent]
            locks, self._locks = self._locks, []
            unlocks, self._unlock = self._unlock, []

        for j in unlocks:
            try:
                bot.stop_servo(j, lock=False)
            except Exception:
                pass

        written = 0
        # One call per (kind, speed) group. The SDK takes a list, and a call costs
        # 19-37 ms: four wheels written one at a time started up to 100 ms apart,
        # which is the "not all wheels at once" you can feel.
        groups = {}
        for (kind, dev), speed in todo:
            groups.setdefault((kind, speed), []).append(dev)
        for (kind, speed), devs in groups.items():
            try:
                target = devs[0] if len(devs) == 1 else devs
                if kind == SERVO:
                    bot.turn_servo_speed(target, speed)
                else:
                    bot.turn_motor_speed(target, speed)
                with self._lk:
                    for dev in devs:
                        self._sent[(kind, dev)] = [speed, now]
                        self._sent_at[(kind, dev)] = now
                written += len(devs)
            except Exception as e:
                with self._lk:
                    self.errors += 1
                    self.last_error = "%s %s: %s" % (kind, devs, str(e)[:60])

        stop_groups = {}
        for kind, dev in stopping:
            stop_groups.setdefault(kind, []).append(dev)
        for kind, devs in stop_groups.items():
            target = devs[0] if len(devs) == 1 else devs
            try:
                if kind == SERVO:
                    bot.turn_servo_speed(target, 0)
                    for dev in devs:
                        bot.stop_servo(dev, lock=False)
                else:
                    bot.turn_motor_speed(target, 0)
                    for dev in devs:
                        bot.stop_motor(dev, lock=False)
                with self._lk:
                    for dev in devs:
                        self._sent[(kind, dev)] = [0, now]
                        self._sent_at[(kind, dev)] = now
                written += len(devs)
            except Exception:
                with self._lk:
                    self.errors += 1

        for j in locks:
            try:
                bot.stop_servo(j, lock=True)
                written += 1
            except Exception:
                pass
        return written

    # -------------------------------------------------------------- reporting
    def servo_sent_at(self, j):
        """When a servo speed last reached the robot; 0 if never."""
        with self._lk:
            return self._sent_at.get((SERVO, int(j)), 0.0)

    def snapshot(self):
        """What the bus is asking for right now, for the page to display."""
        with self._lk:
            out = {"servo": {}, "motor": {}}
            for (kind, dev), (speed, _exp) in self._want.items():
                out["servo" if kind == SERVO else "motor"][str(dev)] = speed
            return out

    def sent(self):
        with self._lk:
            return {("%s%d" % (k, d)): v[0] for (k, d), v in self._sent.items()}
