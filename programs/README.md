# Programs

Python for the UGOT Basic Kit. Two ways to run these, and the address in each
file decides which one you are doing.

## On the robot, from the editor

1. Open <https://py.ubtrobot.com/> in Chrome.
2. **File → Open from local**, and pick this `programs/` folder. It appears in
   the `myWorkspace` panel on the left.
3. Open a program, then **Connect to UGOT** and give it the robot's IP
   (Settings → About on the robot's screen).
4. Click the yellow **UGOT** button under the filename for **Upload and Run**.

The code now runs on the robot's own controller, so it talks to `127.0.0.1`.
That is the default in these files.

## On your laptop, over Wi-Fi

```bash
cd ~/repos/cheonglol/ugot
uv venv .venv                       # already done once
.venv/bin/python scripts/probe.py   # finds the robot and dumps its state
```

Then set `ADDR` in a program to the robot's LAN IP and run it from the venv.
Your CPU does the work, the robot just receives servo commands.

## Order

| File | What it proves | Moves? |
|---|---|---|
| `01_hello.py` | Wi-Fi, power, and which servos and motors are actually detected | no |
| `02_servos.py` | each servo turns and reports its angle | yes, small |
| `03_motors.py` | each gear motor spins both ways | yes, small |
| `04_sensors.py` | IMU axes and the TOF distance read | no |

Run them in that order. If `01_hello.py` shows an empty peripheral list, stop:
the bus is not talking and nothing below it will work.

## ID warning

Every call takes a **device ID**, not a port number. Two servos on the same port
still have different IDs. The build guide is the only source of truth for the
mapping, and a wrong ID usually looks like a dead part rather than an error.
