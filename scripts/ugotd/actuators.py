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

RESEND_S = 0.08   # a held speed is re-sent this often; the firmware stops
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
        self._sent_at = {}   # (kind, dev) -> when the last write landed
        self.errors = 0      # writes that raised since the last clean flush

    # ---------------------------------------------------------------- intent
    def servo(self, j, speed, ttl=TTL_S):
        with self._lk:
            self._want[(SERVO, int(j))] = [int(speed), time.time() + ttl]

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
                if prev and prev[0] == speed and now - prev[1] < RESEND_S:
                    continue
                todo.append((key, speed))
            stale = [k for k in self._sent if k not in self._want]
            for key in [k for k in stale if self._sent[k][0] == 0]:
                self._sent.pop(key, None)
            stopping = [k for k in stale if k in self._sent]
            locks, self._locks = self._locks, []

        written = 0
        for (kind, dev), speed in todo:
            try:
                if kind == SERVO:
                    bot.turn_servo_speed(dev, speed)
                else:
                    bot.turn_motor_speed(dev, speed)
                with self._lk:
                    self._sent[(kind, dev)] = [speed, now]
                    self._sent_at[(kind, dev)] = now
                written += 1
            except Exception:
                with self._lk:
                    self.errors += 1

        for kind, dev in stopping:
            try:
                if kind == SERVO:
                    bot.turn_servo_speed(dev, 0)
                    bot.stop_servo(dev, lock=False)
                else:
                    bot.turn_motor_speed(dev, 0)
                    bot.stop_motor(dev, lock=False)
                with self._lk:
                    self._sent[(kind, dev)] = [0, now]
                    self._sent_at[(kind, dev)] = now
                written += 1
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
