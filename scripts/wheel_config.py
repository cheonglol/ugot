"""Identify the drive motors and write config/wheels.json.

Each motor gets a short pulse forward and a short pulse back. Between pulses the
script reads yaw, so the robot tells us what it did:

  a positive yaw change under a positive command means that motor, driven
  forward, turns the robot left, which makes it the right-hand wheel. Mirror it
  for the left.

Pulses are deliberately short and slow. Keep the robot where a 10 cm lurch is
harmless.

    .venv/bin/python scripts/wheel_config.py 192.168.100.46
"""

import json
import os
import sys
import time

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
MOTORS = [31, 61]
PULSE_SPEED = 15     # of [-140, 140]
PULSE_S = 0.5
SETTLE = 0.6

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def yaw(bot):
    vals = []
    for _ in range(3):
        vals.append(float(bot.read_gyro_data()[2]))
        time.sleep(0.03)
    return sum(vals) / 3.0


def pulse(bot, mid, speed):
    y0 = yaw(bot)
    bot.turn_motor_speed(mid, speed)
    time.sleep(PULSE_S)
    bot.stop_motor(mid, lock=False)
    time.sleep(SETTLE)
    y1 = yaw(bot)
    d = (y1 - y0 + 180) % 360 - 180
    return d


def main():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.3)
    print("device:", bot.get_device_name())

    devices = bot.get_peripheral_devices_list() or []
    motors = sorted({int(d["deviceId"]) for d in devices if d.get("type") == "motor"})
    print("motors reported by the controller:", motors)
    if motors:
        print("scanning those instead of the hardcoded list")
    else:
        motors = MOTORS

    out = {}
    print()
    print("  id   dir   yaw change   interpretation")
    for mid in motors:
        fwd = pulse(bot, mid, PULSE_SPEED)
        back = pulse(bot, mid, -PULSE_SPEED)
        print("  %-4s  fwd  %+9.2f    %s"
              % (mid, fwd, "turns left -> right wheel" if fwd > 1.5 else
                 ("turns right -> left wheel" if fwd < -1.5 else "no clear yaw")))
        print("  %-4s  back %+9.2f" % (mid, back))
        out[str(mid)] = {
            "forward_yaw": round(fwd, 2),
            "back_yaw": round(back, 2),
            "inverted": False,
        }
        time.sleep(0.6)

    bot.stop_chassis()
    print()
    print("all motors stopped")

    cfg = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device": bot.get_device_name(),
        "pulse_speed": PULSE_SPEED,
        "max_speed": 60,
        "turn_speed": 40,
        "motors": out,
        "note": ("forward_yaw > 0 means that motor is on the right-hand side; "
                 "set inverted=true once you find a motor that spins the wrong way"),
    }
    os.makedirs(os.path.join(HERE, "config"), exist_ok=True)
    with open(os.path.join(HERE, "config", "wheels.json"), "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    print("wrote config/wheels.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
