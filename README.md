# UBTECH UGOT — Basic Kit

Notes and official references for the UBTECH UGOT Basic Kit (ERXH101), a
reconfigurable modular robotics kit.

UGOT is a STEM kit built from powered modules: one controller, four servos, two
gear motors, a camera and a TOF sensor. Parts click together with a knob-lock
system, no tools. The controller runs AI models locally on a 1 TOPS NPU and can
also be driven from a PC over Wi-Fi with the `ugot` Python SDK.

## Model

| Field | Value |
|---|---|
| Code | ERXH101 |
| Parts | 38 parts, 17 types |
| Forms | 2 — self-balancing car, wheeled-legged robot |
| Servos | 4 |
| Gear motors | 2 |
| Package | 345 × 155 × 478 mm |

The code matters when buying parts or filters: **ERXI101 is the Full Kit**, which
is a different product (85 parts, 8 servos, 4 motors, 7 forms). This repo covers
ERXH101 only.

## Controller

One controller in the kit, and it is the same unit the Full Kit ships with.

| Item | Value |
|---|---|
| CPU | Cortex-A55 × 4 |
| NPU | 1 TOPS |
| Memory / flash | listed as "32 GB memory, 2 GB flash" in the official sheet — see note below |
| Screen | 2.4-inch LCD touchscreen |
| Audio | 3 digital microphones, 1 W speaker |
| IMU | 3-axis accelerometer, 3-axis magnetometer, 3-axis gyroscope |
| Radio | Bluetooth 5.0, Wi-Fi 2.4 GHz (b/g/n) and 5 GHz (a/n/ac) |
| Ports | 6 custom UBT, USB-A 2.0, USB-A 3.0, USB-C (firmware), 9-pin (battery), GPIO |
| Power | 10.8 V DC, 200 mA; 2600 mAh lithium polymer battery box |

## Actuators and sensors

| Part | Count | Key figures |
|---|---|---|
| Servo | 4 | 9.6–14.4 V, ≥60 RPM, ~13.0 kgf·cm, 0–360°, 1° accuracy no-load, ∅40 × 50 mm |
| Gear motor | 2 | 9.6–14.4 V, ≥360 RPM, ~2.0 kgf·cm, ∅40 × 50 mm |
| Camera | 1 | 5 V, 1 MP (1280×720), 106° FOV, USB-C, 34 × 38 × 29 mm |
| TOF | 1 | 5 V, 4–200 cm, 940 nm, 34 × 38 × 29 mm |

Every actuator uses the custom UBT connector and bus. Six ports carry all of them,
addressed by ID.

## Programming

- **uCode** — visual block programming: Windows, macOS, web, Android, UnionTech OS.
- **uPython** — text programming from a PC, with the `ugot` Python SDK
  (`pip install ugot`, Python 3.7+, robot reached by IP on the LAN).
- Per-servo control by ID: angle, speed, measured angle readback, stop with lock.
- PID controller, digital pins 4–6, PWM on pins 1–2, serial 1200–115200 baud.
- PRP (pose-record-play) for servo poses.
- Speech: local VAD, online ASR, online TTS, NLP, 3-mic noise reduction.
- Vision: lanes, QR, AprilTag, traffic signs, plates, colours, faces, postures, text,
  hand signals, mask/emotion detection, custom CNN training.
- Motion: adaptive, self-balancing, odometry.

## Layout

```
ugot/
  README.md                                       this file
  erxh101/
    spec.md                                       full spec, transcribed from the PDF
    refs/ugot-basic-kit-ERXH101-specification.pdf official UBTECH sheet, unmodified
  programs/                                       Python for the robot, ordered by test
    01_hello.py                                   what the controller sees on the bus
    02_servos.py                                  jog each servo, read the angle
    03_motors.py                                  spin each motor, read the speed
    04_sensors.py                                 IMU axes and TOF distance
  scripts/
    probe.py                                      laptop-side LAN scan and state dump
  .venv/                                          local, gitignored
```

Open `programs/` in the uPython editor with **File → Open from local**. Code run
that way executes on the robot and addresses `127.0.0.1`; code run from the laptop
venv addresses the robot's LAN IP. Details in `programs/README.md`.

## Source

Official UBTECH product specification, retrieved 2026-12-08 from the RobotShop CDN:
<https://cdn.robotshop.com/media/U/Ubt/RB-Ubt-27/pdf/ubtech-ugot-ai-modular-robotic-kit-basic-kit-specifications.pdf>

The CDN rejects requests without a browser user-agent and referer; the download
needed `curl -A '<browser UA>' -e 'https://www.robotshop.com/'`. The copy under
`refs/` is byte-identical to that file.

Manufacturer page: <https://www.ubtrobot.com/en/ai-education/products/ugot>
Developer docs: <https://docs.ubtrobot.com/ugot/#/en-us/>

## Known defects in the official sheet

1. **"Memory 32 GB, Flash memory 2 GB" is inverted.** Retail listings say 2 GB RAM
   and 32 GB storage, which is the normal split for this board class. Some press
   coverage claims 4 GB RAM. Treat RAM as unconfirmed until a unit is inspected.
2. **The camera is listed as 1 MP**, not 720p. 1 MP is 1280×720, so both claims
   describe the same sensor.

## Note on the Full Kit sheet

The Full Kit specification (ERXI101) has the same page layout and the same
controller table, but its introduction paragraph is copy-pasted from the Basic Kit
and still says "Basic Kit". Do not trust the model line on a listing that was
derived from that paragraph; go by the code.

## Rules when moving the robot

Learned the hard way on this machine, keep them:

1. **Check the gyro on every move, not just the camera.** The camera sees what
   moved; the gyro says whether the body tilted. A move that changes neither is
   not a move. Record pitch, roll and yaw before and after.
2. **Wait for exposure before trusting the camera.** Brightness ramps for about
   three seconds after `open_camera()`. Take frames only once it varies by under
   0.4 across three consecutive reads.
3. **Normalise frames before differencing.** Mean and standard deviation, then
   compare. Raw grey gives a noise floor near 3; normalised gives 1.8.
4. **One action per measurement.** Two joints at once and the table tells you
   nothing.
5. **Small steps on a linkage.** A 4 degree probe crossed the whole travel of the
   lift and read "saturated" for a joint that works fine at 1 degree.
6. **Trust the read-back over the command.** `read_servo_angle` matched the
   command exactly every time; when it does not, the joint is stalled or the ID
   is wrong.
7. **`turn_servo_angle` does nothing on this firmware.** Measured: +30 moved
   joint 62 by 2 degrees, while a 0.4 s `turn_servo_speed` pulse at 25 moved it
   41. Drive joints with speed pulses against angle feedback; the `goto()` in
   `programs/00_neutral.py` converges to a few degrees in one to five seconds.
8. **The arm is in front of the camera.** The dark diagonal bar across every
   frame is the arm chain. Measure body motion in the upper-right scene ROI and
   reserve the full frame for watching the arm itself.

## Watching the robot

```bash
.venv/bin/python scripts/telemetry.py 192.168.100.46 8765   # live server
```

Open <http://localhost:8765/>. The legend under the chart carries live values for
pitch, roll, yaw and the selected servo; the chips above it switch which servo the
red line follows. Only pitch and roll use the printed axis: yaw and the servo are
scaled to their own ranges so they stay visible, which is stated under the legend.

Recordings go to `runs/` (gitignored). Freeze one into the repo with:

```bash
.venv/bin/python scripts/report.py runs/telemetry-20261208-175428.csv
```

That writes a self-contained `docs/telemetry-<stamp>.html` — same chart, no server,
opens from disk years later. `docs/telemetry-20261208-175906.html` is the first fire
sequence, the run where neck joint 53 lifted the chassis 44 degrees.

### What the live page shows

Panels are built from the bus, not from a list in the code. On start the server
calls `get_peripheral_devices_list()` and refreshes every 15 seconds, so a device
plugged in mid-session gets its own line without a restart:

| Panel | Contains | Axis |
|---|---|---|
| attitude | pitch, roll | -15..15 deg; yaw dashed on its own scale |
| servo angles | every servo ID the controller reports | -180..180 deg |
| motor speed | every motor ID | -140..140 |
| distance | every Infrared/TOF ID, in cm | 0..250 |

Panels stack down the page; there are no tabs. Legends scroll sideways when a
family has more series than fit, so all of them stay listed instead of wrapping
into the chart.

## Driving it like a game

```bash
.venv/bin/python scripts/telemetry.py 192.168.100.46 8765
```

Open <http://localhost:8765/>. Live camera at the top, arrow keys or WASD below
it, and the device panels underneath.

| Control | Effect |
|---|---|
| Up / Down or W / S | both motors forward or back |
| Left / Right or A / D | differential: one motor forward, one back |
| speed slider | 10 to 90, sent to both motors |
| invert L / R | flips that motor, for when the wiring is mirrored |
| release keys | motors stop |

Safety is server-side, not in the page: `/drive` sets the target, and the poller
stops both motors if no new command arrives within 0.6 s. Closing the tab, losing
the network or releasing the key all end in a stop. `curl /stop` stops it too.

The page sends a heartbeat every 200 ms while a key is held, because the deadman
is shorter than a human hold.

Two things that do not work, both measured: `model_common_move(speed, turn)`
produces zero motor output and zero yaw on this build, so the page drives the two
motors directly. And the motors respond unevenly under load: command 60 gave 51
and 47 back on the two motors.

### Binding servos to keys

Under the arrow keys there is a bindings list, one row per servo: the key chip,
a direction button (`+` / `−`), and a speed slider. Click the key chip, press the
key you want, done. Bindings persist in the browser's localStorage, so they
survive a reload and stay per-machine.

Arrows move the robot. WASD moves the arm:

| Key | Servo | Direction |
|---|---|---|
| w / s | 62 | + / − |
| a / d | 63 | + / − |
| space | 64 | + |
| ctrl | 61 | + |

Holding a key jogs at that row's slider speed; releasing sends zero and holds the
joint. `+`/`−` flips direction, `×` deletes the row, and the add box takes any
servo id. Bindings persist under `ugot.bind2` in localStorage, so a reload keeps
them. The same 0.6 s deadman applies: a closed tab ends every motion.

Verified: `/jog?j=62&s=25` moved servo 62 from -84 to -68 in about a second and
left the chassis at -0.5 pitch.

Panels live in their own scroll box now (44 vh) rather than pushing the page, so
the camera and the pad stay on screen while you scroll the graphs.

### Key map (defaults)

| Key | Servos | Meaning |
|---|---|---|
| w / s | 62 + 63 together | arm up / down, both joints move as one |
| a / d | 61 | rotate the neck |
| space | 64 | vice grip close |
| ctrl | 64 | release |
| n | all four | drive to the neutral pose |
| arrows | motors | movement |

A binding can hold more than one servo: the add box takes `62+63`, and every key
in that row drives all of them with the same direction and speed. A held key
jogs at the row's slider speed, ramping from zero at 190 units per second and
never sending less than 16, because the servos ignore anything lower.

Speeds default to 18-20 now. At 30 a held key moved joint 62 by 109 degrees in
about half a second, which is too fast to aim.

## The form APIs, and why they do nothing yet

`docs/sdk-api.md` indexes all 161 public SDK methods, extracted with `inspect` from
the installed package. The important discovery: the SDK has a full API per robot
form, and this machine is a wheel-legged robot.

| Family | Methods | Examples |
|---|---|---|
| wheelleg | 11 | `wheelleg_move_speed(direction, speed)`, `wheelleg_move_turn(...)`, `wheelleg_set_chassis_height(h)`, `wheelleg_start_balancing()` |
| mecanum | 10 | `mecanum_move_xyz(x, y, z)` |
| balance | 9 | `balance_start_balancing()` |
| spider / dog / transform | 7 / 10 / 11 | per-form movement |
| mechanical | 7 | `mechanical_move_axis(r, h, theta, duration)`, clamp open/close |
| clamp | 3 | `mechanical_clamp_close()`, `mechanical_clamp_release()`, status |

Measured: `wheelleg_move_speed(0, 20)` for 1.2 s moved the robot 0.2 cm.
`model_common_move` moved it 0 cm. Raw motor and servo commands do move it.

There is no SDK call to select the form. The form is chosen on the robot's own
screen at boot, by swiping to a model and tapping it. Until a wheel-legged model is
selected there, the form calls are accepted and ignored. That single fact explains
every "documented call does nothing" result in this log.

So the order is: select the wheel-leg model on the robot, then drive with
`wheelleg_move_turn`. The webapp already sends those calls and falls back to raw
motor speeds only if they raise.

### Speech

Under the camera: a text box, a voice selector (female / male), **say**, a
**listen** button and a volume slider. Enter in the box also sends.

- **Say** calls `play_audio_tts(text, voice_type)`. Verified queued and played.
- **Volume** calls `set_volume(0-100)`, applied once when it changes.
- **Listen** is the only audio input path, and it is opt-in. The microphone is
  muted by default: nothing starts ASR until you press the button.

What "listen" actually gives you is the **transcript**, not the sound. The SDK
exposes `start_audio_asr()` (text) and nothing else — there is no raw PCM stream,
no recording call, no way to monitor the microphone from this API. If real audio
monitoring is wanted, the only route is a shell on the box (dropbear is listening
on port 22) and a capture from its ALSA device.

Typing in the box does not trigger the WASD bindings; key events from inputs are
ignored by the binding handler.

## The `u` CLI

One-shot commands against the running server, instead of long shell sessions:

```bash
./u status              # battery, attitude, angles, bus
./u tilt +5             # front-wheel arms, mirrored; + = camera up
./u jog 63 20           # one servo, pulse 600 ms
./u drive 40 -40        # forward for 600 ms
./u say "hello"
./u batt                # speak the battery level
./u shot out.jpg
./u clamp close|open
./u stop                # motors off, every joint released
```

Each is one HTTP call, one line of output, then exit. Set `UGOT_PORT` to use
another port.

Measured with it: `./u tilt +6` drove roll from +19.8 to +4.3, and `./u tilt -6`
brought it back to +19.8. That is the camera's tilt axis, and it is now one
command rather than a script.

## Logs

The SDK prints "No camera data received" on every empty read, which buried the
useful lines. The poller now swallows that print and reports camera state once per
change: `camera: frames`, `camera: no frames from the robot`, or the error text.

## Starting and stopping

```bash
./serve.sh              # foreground; ctrl-c stops it
./serve.sh -d           # detached, keeps running after the terminal closes
./serve.sh status       # is it up, plus battery and attitude
./serve.sh stop
./serve.sh log          # tail the detached log
```

Robot address defaults to `192.168.100.46`, port to `8765`. Override with
`UGOT_ADDR=... UGOT_PORT=...`. It checks the venv first and tells you the exact
`uv` line if it is missing.

Then `./u status`, `./u tilt +5`, `./u say "hello"` for one-shot control.

## Lifecycle

- `./serve.sh restart` — stop, then start detached.
- **SIGTERM or SIGINT releases the hardware**: motors to zero, every joint
  limp, then the process exits. No more leaving servos locked or motors spinning
  because a shell was killed.
- **The poller supervises itself.** If the session throws, it prints one line and
  restarts after two seconds instead of leaving a server that answers HTTP and
  knows nothing.
- **Payload is 6 KB per poll, not 262 KB.** `/data` sends the last 300 samples
  with only the fields the page draws; `queue` and `heard` live on `/audio`,
  which the page asks for every 1.5 s.
