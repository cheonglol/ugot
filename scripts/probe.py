"""Laptop-side probe: find the robot on the LAN, then dump its state.

Run from the repo venv:

    .venv/bin/python scripts/probe.py            # scan, then probe the first hit
    .venv/bin/python scripts/probe.py 192.168.1.42

scan_device() listens for robots announcing themselves on the local network.
If it finds nothing, the Wi-Fi is usually the problem, not the SDK: the robot
must be on the same subnet as this machine. Compare with `ip -4 addr` here and
Settings > About on the robot.
"""

import sys
import time

from ugot import ugot

bot = ugot.UGOT()

if len(sys.argv) > 1:
    addr = sys.argv[1]
    print("using address from argv:", addr)
else:
    print("scanning the local network (this can take a few seconds)...")
    found = bot.scan_device()
    print("found:", found)
    if not found:
        print()
        print("no robot answered. checks, in order:")
        print("  1. robot is powered on and past the model selection screen")
        print("  2. robot and this machine are on the same subnet")
        print("  3. the router is not isolating client-to-client traffic")
        raise SystemExit(1)
    addr = list(found.values())[0] if isinstance(found, dict) else found[0]
    print("picked:", addr)

bot.initialize(addr)
time.sleep(0.3)

print()
print("device :", bot.get_device_name())
print("mac    :", bot.get_mac_address())
print("wifi   :", bot.get_wifi_status())
print("power  :", bot.get_power_status())
print()
print("peripherals:")
for d in (bot.get_peripheral_devices_list() or []):
    print("  ", d)
print()
print("attitude:", bot.get_attitude())
print("gyro    :", bot.read_gyro_data())
