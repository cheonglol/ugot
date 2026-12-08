"""Grab a frame from the robot's camera and save it.

The docs say read_camera_data() returns a "decoded base64 image string", and the
official sample feeds it straight into cv2.imdecode, which implies bytes of an
encoded image. This handles both: a str gets base64-decoded, bytes pass through,
and PIL does the decode so numpy and opencv are not needed.

    .venv/bin/python scripts/snapshot.py 192.168.100.46

Files land in snapshots/, which is gitignored: they are pictures of your room.
"""

import base64
import io
import os
import sys
import time

from PIL import Image
from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "snapshots")

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)
print("device:", bot.get_device_name())

try:
    bot.open_camera()
    print("camera opened")
except Exception as e:
    print("open_camera failed:", e)

frame = None
for attempt in range(25):
    try:
        frame = bot.read_camera_data()
    except Exception as e:
        print("read failed:", e)
        frame = None
    if frame:
        print("frame on attempt", attempt, "type", type(frame).__name__,
              "len", len(frame) if hasattr(frame, "__len__") else "?")
        break
    time.sleep(0.3)

if not frame:
    print("no frame. the camera module may not be plugged in, or the form has it detached.")
    raise SystemExit(1)

raw = frame
if isinstance(frame, str):
    raw = base64.b64decode(frame)
elif isinstance(frame, (bytes, bytearray)):
    raw = bytes(frame)

try:
    img = Image.open(io.BytesIO(raw))
    img.load()
except Exception as e:
    print("PIL could not decode the frame:", e)
    print("first bytes:", raw[:16])
    raise SystemExit(2)

os.makedirs(OUT, exist_ok=True)
path = os.path.join(OUT, "cam-%s.png" % time.strftime("%Y%m%d-%H%M%S"))
img.save(path)
print("saved", path)
print("size", img.size, "mode", img.mode)
