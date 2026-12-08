"""Sanity check. Run on the robot, or from a laptop on the same Wi-Fi.

Two addresses, and getting this wrong is the first hour wasted:

  "127.0.0.1"     the code runs ON the robot. This is the editor path:
                  uPython > open this file > UGOT > Upload and Run.
  "192.168.x.x"   the code runs on your laptop. Use the robot's IP from
                  Settings > About on its screen.

Everything below is read-only. Nothing moves.
"""

import time
from ugot import ugot

ADDR = "127.0.0.1"  # change to the robot's IP when running from a laptop

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

print("device :", bot.get_device_name())
print("mac    :", bot.get_mac_address())
print("wifi   :", bot.get_wifi_status())
print("power  :", bot.get_power_status())

print()
print("peripherals:")
devices = bot.get_peripheral_devices_list() or []
print("  count:", len(devices))
for d in devices:
    print("  ", d)

print()
print("attitude:", bot.get_attitude())
print("gyro    :", bot.read_gyro_data())

print()
print("done. if the peripheral list is empty, no servo or motor is talking.")
