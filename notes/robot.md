# Live inventory, 2026-12-08

Read from the robot over the SDK at `192.168.100.46:50051`. Read-only pass:
angle and speed read-back, nothing commanded to move.

| Field | Value |
|---|---|
| Device name | UGOT_0638 |
| MAC | 64:82:14:8b:06:38 |
| Wi-Fi | `SG-2410080029`, WPA2, RSSI -50 dBm |
| Battery | 74 %, not charging, status 0 (normal) |
| SDK package | `ugot 0.2.13` |
| gRPC port used | **50051** |
| Advertised mDNS port | 8800 (`_uExplore_channel_server._tcp`) |

## Devices that answer

| Type | IDs | Notes |
|---|---|---|
| Servo | 21, 51, 52, 53, 54, 55, 61 | seven, not four |
| Motor | 31, 61 | two |
| Clamp | 51 | firmware V1.2.7, serial ZEV098UBT40007191 |
| Infrared / TOF | 11 | reads 10.8 cm |
| Power module | 71 | firmware 1.0.17 |

Angles read back at standstill:

| Servo ID | Angle |
|---|---|
| 21 | 47 |
| 51 | -81 |
| 52 | -165 |
| 53 | 73 |
| 54 | 100 |
| 55 | 27 |
| 61 | 0 |

IMU: pitch -2.47, roll -2.28, yaw 89.79, accel_z 9.67. Attitude reports
`is_screen_up = True`.

## The discrepancy worth resolving

The ERXH101 sheet says four servos and two gear motors. Seven servo IDs answer,
and a **Clamp** device is present, which the Basic Kit parts list does not
mention. Three explanations fit, and only a hand on the hardware tells them apart:

1. The list includes devices that are not physically there. The controller may
   report bus slots rather than populated parts.
2. IDs repeat per port, so one physical servo answers on two numbers. Note 51
   appears as both servo and Clamp, 61 as both servo and motor.
3. The unit shipped with more hardware than the Basic Kit sheet lists, clamp
   included.

Do not trust the type field alone. `read_servo_angle` answering proves a servo
motor is on that ID; it does not prove the kit matches the sheet.

## Ports, corrected

The first write-up said the control channel was 8800. Both are open and both
matter:

- **8800** — `_uExplore_channel_server._tcp`, the port mDNS advertises. This is
  the channel the uCode/uPython tools and the mobile app use.
- **50051** — the gRPC port the Python SDK actually connects to.

## Joint roles, 2026-12-08

Owner's description: several servos drive an arm, two or three serve the wheels,
and the front pair of wheels can be raised and lowered.

Measured, by probing each ID and watching pitch and roll:

| ID | Behaviour | Best guess |
|---|---|---|
| 61 | strongest pitching joint: -0.81 deg body per deg joint at a 4 deg probe, but only 0.05-0.10 per deg at a 1 deg probe | front-wheel lift, near the end of its travel |
| 53 | drifts 2-3 deg at rest with nothing commanded | free joint, not holding |
| 21 | drifts slowly, slope 0.03 pitch / -0.09 roll | arm joint, unloaded |
| 51, 52, 54, 55 | hold position, no body tilt when moved | arm joints, off the ground |

The slope shrinking by an order of magnitude between a 4 deg probe and a 1 deg
probe is the signature of a linkage at its stop, not a broken servo. The trim
therefore converges to about 1 degree and no further.

Roll of about 2 deg is not addressable: no joint that holds position changes it,
so it comes from how the chassis sits, not from a servo angle.

## Why it cannot be leveled in software

Swept joint 61 from -9 to +12 in 3 degree steps and recorded the IMU:

| angle | pitch | roll |
|---|---|---|
| -9 | -1.12 | -2.06 |
| -6 | -1.09 | -2.07 |
| -3 | -1.17 | -2.06 |
| 0 | -1.71 | -1.92 |
| +3 | -6.38 | -4.62 |
| +6 | -9.04 | -6.10 |
| +12 | -10.67 | -6.30 |

Below -3 the joint is against its stop and the attitude does not move. Above 0
the nose dives about 5 degrees in three degrees of travel. The curve goes from
-1.1 to -6.4 and **never crosses zero**, so no joint angle makes the IMU read
level. Best achievable is about -1.1 pitch, -2.0 roll.

Two explanations remain, and a yaw test separates them:

- the surface is tilted, in which case the robot is right and the IMU is honest;
- the assembly or the IMU mount sits at an offset, in which case the fix is
  mechanical: re-seat the lift arm one spline, or shim one side.

Rotating the robot 180 degrees about vertical in place tells them apart: a
table tilt inverts the pitch and roll signs, a fixed offset keeps them.

Pose frozen at joint 61 = -9: pitch -1.15, roll -1.96.

## Camera, 2026-12-08

| Field | Value |
|---|---|
| API | `open_camera()`, then `read_camera_data()` |
| Payload | raw JPEG **bytes** (18507 bytes on the first frame), not the base64 string the docs promise |
| Decoded size | 640 × 480 RGB, downscaled from the 1 MP sensor |
| Latency | frame available on the first read after `open_camera()` |
| Mount | low, near the front of the chassis, looking forward |
| In peripheral list | no — it is on USB-C, not the UBT bus |

`scripts/snapshot.py` saves a frame; PIL decodes it, so numpy and opencv are not
needed for stills. `scripts/visual_probe.py` needs both and uses camera motion to
classify joints.

## The floor is carpet

The first camera frame shows carpet, a desk with a glass top, a window with
blinds, and two cardboard boxes. The surface under the wheels is soft.

That matters for leveling. Carpet compresses unevenly, so a couple of degrees of
roll is inside what the floor does to a rigid chassis, and the lift joint's
apparent dead zone below -3 is partly it pressing into pile. Leveling to 0.0 deg
on carpet is not a meaningful target; on a hard floor the same angles will read
different numbers.

## Joint map after camera + gyro probing, 2026-12-08

Every move was measured twice: image shift from the camera, and pitch, roll and
yaw from the gyro. A joint only counts as "moves the body" when both agree.

| Action | image dx,dy | dPitch | dRoll | dYaw | Verdict |
|---|---|---|---|---|---|
| idle, 1 s | 0, 0 | +0.01 | -0.00 | +0.00 | noise floor |
| servo 21 +10 | +4, -4 | -5.52 | -8.06 | +3.46 | **moves the body** |
| servo 51 +10 | 0, 0 | +0.29 | +0.37 | +0.23 | inert |
| servo 52 +10 | 0, 0 | -0.08 | -0.42 | +0.27 | inert |
| servo 53 +10 | 0, 0 | +0.12 | +0.02 | +0.17 | inert |
| servo 54 +10 | 0, 0 | +0.06 | -0.10 | +0.10 | inert |
| servo 55 +10 | 0, 0 | +0.08 | -0.13 | +0.04 | inert |
| servo 61 +10 | 0, 0 | -0.44 | -0.08 | +0.21 | near inert |
| motor 31, 0.8 s | +2, 0 | -0.09 | -0.02 | +1.15 | drives, turns the robot |
| motor 61, 0.8 s | 0, 0 | +0.02 | +0.00 | +0.13 | does nothing |

Joint 21 is the suspension/lift. 5.5 degrees of pitch and 8.1 degrees of roll per
10 degrees of joint is the only real authority in the machine.

## Leveling run with joint 21

| step | joint | pitch | roll |
|---|---|---|---|
| start (hanging) | 27 | -12.50 | -9.43 |
| after one move | 22 | -1.75 | -1.53 |
| sweep 14 to 31 | 14-31 | -1.16 to -1.42 | -1.63 to -1.87 |

From 14 to 31 the attitude is flat to within a quarter of a degree: the body has
come to rest on the floor and the joint no longer carries it. Best seen was joint
31, pitch -1.16, roll -1.87.

So the residual is not a control problem. Pitch -1.2 and roll -1.9 is how the
chassis sits on carpet once supported. Yaw drifts slowly, about +0.05 per move.

## Calibration that made the camera usable

- Exposure ramps for about 3 s after `open_camera()`. Measured brightness went
  106.8 to 110.2. Every frame taken inside that window is untrustworthy; a still
  scene read as 22.6 difference.
- Modern approach: wait until brightness varies by under 0.4 across three
  consecutive frames, normalise each frame to zero mean and unit variance, then
  compare.
- Noise floor after that: 2.29 mean, 2.75 max over successive pairs. Threshold
  for "something moved": 5.0.
- Edge maps are worse than normalised grey (7.8 vs 1.8), because exposure change
  moves every edge.

## Owner's naming, 2026-12-08

- **5x** = neck, a five-joint arm (51, 52, 53, 54, 55).
- **6x** = wheel (61), which reports as both servo and motor.
- 21 = the joint with the strongest measured body authority.
- 31 = the motor that drives and yaws the robot.

## Ground contact, from the fire sequence

Ran `scripts/fire.py` while `scripts/telemetry.py` recorded at 4 Hz for 136 s.
Slopes were fitted from intervals where only one joint moved:

| Joint | dPitch/dθ | dRoll/dθ | clean moves | Reading |
|---|---|---|---|---|
| 53 | +1.09 | +0.93 | 5 | presses the ground, lifts the chassis |
| 51 | +0.76 | +0.86 | 8 | coupled, weaker |
| 52 | -0.27 | -0.16 | 45 | small but consistent |
| 54 | 0.00 | 0.00 | 27 | 27 clean moves, no chassis response: in the air |
| 55 | +0.01 | -0.02 | 16 | in the air |
| 21 | +0.02 | -0.01 | 15 | inert in this stance |
| 61 | 0.00 | 0.00 | 2 | wheel, unloaded |

At t = 33 s the command for joint 53 at +6 degrees drove the chassis from -1.0 to
-43.9 pitch and -41.6 roll, then it returned to -1.0 when the arm released. That
is the arm finding the floor and lifting the body: the only ground contact in the
run. 54 and 55 swing freely, so they never touch.

Zero slope across many clean moves is proof of "in the air", not of a broken joint:
the servo tracked its angle and the chassis did not react.

## Telemetry server

`scripts/telemetry.py <addr> <port>` serves `http://localhost:8765/`: live chart of
pitch, roll, yaw, every servo angle and motor speed at 4 Hz, plus `/data`, `/csv`
and `/mark?name=...`. One poller thread owns the gRPC connection; HTTP handlers only
read the buffer. Every run is saved to `runs/telemetry-<stamp>.csv`, which is
gitignored.

## Rebuild, 18:00: forward-wheel levers on ports 2 and 5

The bus changed after the rebuild:

| Port | Devices |
|---|---|
| 1 | 11, Infrared / TOF |
| 2 | 21, servo — front-left wheel lever |
| 3 | 31, motor — the only drive that turns the robot |
| 5 | 51, reports as both servo and motor — front-right wheel lever |
| 6 | 61, 62, 63, 64, 65 — neck |
| 7 | 71, power |

Sweeps over both levers, 18 positions total:

| Joint | Range swept | Attitude span | Camera diff (noise 2.36) |
|---|---|---|---|
| 21 | -15 to +25 | 0.55 deg | 4.80 |
| 51 | -38 to +2 | 0.07 deg | 12.45 |

Both levers move their wheels, and the camera proves it. Neither moves the
chassis by more than noise. Drive test: motor 31 gives 0.99 deg of yaw per 0.8 s
pulse at speed 25; motor 51 gives 0.03.

The camera frame at 18:03 shows a wheel at the left edge at floor level and a
thick frame bar crossing the lower view. The body is resting on the frame, not on
the wheels, so the wheels carry no weight and the drive motor has almost nothing
to push against. Until the wheels sit below that frame contact, no lever position
can "feel the ground" - there is no load transfer to detect.

## The arm is a leg, 18:20

The port-6 arm dropped between two recordings: joint 62 moved -24 degrees and 63
moved +38 without a command, between two reads minutes apart. The chassis
attitude improved at the same time, from pitch -10.6 roll -8.2 to pitch -3.0
roll -2.2.

That is the answer to "why will it not level". The arm is a third contact point.
While it hangs, it either props the body up on one side or holds it tilted; when
it drops to the floor the body settles closer to flat. Moving joint 62 up by 30
degrees improved the score by 3.7 degrees in the same way, because that lifts the
arm off the floor.

Consequences:

- Neutral is a resting stance, not a commanded pose. `poses/neutral.json` now
  records the dropped pose: arm 61 -92, 62 -131, 63 +102, 64 +55, 65 +27; levers
  21 +23, 51 -2; attitude pitch -3.0, roll -2.2.
- The servos do not hold the chain's weight. It dropped under gravity, so any
  pose that puts load on the arm will sag unless the joints are driven against it.
- Leveling with the levers cannot win while the arm is a contact point. Either the
  arm is lifted clear, or it is the stance and the levers trim around it.

## What the camera actually sees, 18:40

Three frames with joints moved between them: the dark diagonal bar lying across
the lens **is the arm**. Joint 62 rotates the whole bar; joint 63 changes its
angle in the lower right. The arm sits between the camera and the room, so the
arm occupies roughly the lower-left third of every frame.

That contaminates any motion measurement: an arm swing fills a third of the image
and looks like the body moving. Calibration against it:

| Zone | Idle | Arm 62 moves | Lever 21 moves | Arm 64 moves |
|---|---|---|---|---|
| full frame | 0.03 | 0.11 | 0.47 | 0.14 |
| scene only, upper-right 55% x 45% | 0.03 | 0.12 | 0.36 | 0.07 |

Numbers are mean absolute difference on frames normalised to zero mean and unit
variance. The scene ROI cuts the arm's local motion (64 drops from 0.14 to 0.07)
while the lever still moves it by 0.36, because a lever lifts the whole body and
shifts the entire scene. So: measure body motion in the upper-right ROI, use the
full frame only to see the arm itself. Threshold is 0.06, twice the idle floor.

## Position commands are dead; speed commands work

This is the important one, and it invalidated every angle sweep before it.

| Command | Result on joint 62 |
|---|---|
| `turn_servo_angle(62, +30)` | moved 2 degrees |
| `turn_servo_speed(62, 25)` for 0.4 s | moved 41 degrees |
| `turn_servo_angle` again, +20 | moved 0 |
| `turn_servo_angle` again, -30 | moved 4 |

Position control is ignored by this firmware. Speed control is not. Closed-loop
driving fixed it: read the angle, pulse the speed in proportion to the error,
lock, repeat.

| Joint | Target | Reached | Error | Pulses | Time |
|---|---|---|---|---|---|
| 62 | -90 | -87 | +3 | 6 | 1.8 s |
| 62 | -40 | -35 | +5 | 1 | 0.4 s |
| 63 | +40 | +42 | +2 | 5 | 1.5 s |
| 63 | +100 | +98 | -2 | 3 | 1.0 s |
| 61 | -60 | -61 | -1 | 4 | 1.2 s |
| 64 | +80 | +77 | -3 | 14 | 5.1 s |

Converges to a few degrees, worst case five seconds. `programs/00_neutral.py` now
drives the neutral pose this way; every earlier script that used
`turn_servo_angle` was commanding a joint that did not move.

## Drive geometry, 19:05

Asked to explain "left only moves two wheels": each motor drives a diagonal pair.
Left command moves fore-right plus hind-left, which is one motor's pair. The other
diagonal sits still. That is wiring, not software.

Combo test through the webapp, 1 s each, measuring yaw and the distance sensor:

| Command | dyaw | d distance |
|---|---|---|
| L+40 R+40 | -15.56 | +0.3 cm |
| L+40 R-40 | -2.13 | -0.4 cm |
| L-40 R+40 | +1.35 | +0.2 cm |
| L-40 R-40 | +2.70 | +0.0 cm |

Two facts. Same-direction commands spin the chassis harder than opposite ones, so
the motors are mounted mirrored and one needs a polarity flip for straight travel.
And the distance sensor never moves more than 0.4 cm in any combination, so the
wheels are slipping rather than driving: nothing translates. Forward is not
available until the wheels carry weight.

Given that, direction is a live preference rather than a fact to compute. The page
now carries **flip direction** and **swap L/R** toggles, persisted in
localStorage, so the correct sign can be set by watching the robot instead of
guessing at it from numbers.

## Neutral routine, fixed

First version moved all four arm joints in parallel with a proportional speed and
re-sent it every 125 ms. On a chain that is unstable: each joint changes its
neighbour's load, so they chased each other and joint 61 overshot its target by
170 degrees before reversing.

Rewrite: one joint at a time, base outward, pulse 90 ms at speed limited to 28,
stop and settle 120 ms, tolerance 3 degrees, abandon a joint after 40 attempts.

Run of 2026-12-08 19:45, start to finish in 12 s:

| Joint | Start | Target | Final |
|---|---|---|---|
| 61 | -95 | -60 | -60 |
| 62 | -171 | -47 | -47 |
| 63 | 149 | 113 | 113 |
| 64 | 72 | 78 | 81 |

Attitude went from -0.25/0.08 to +1.7/-1.4, peaking at +4.9/-3.6 mid-move. No
runaway, no reversal.

## Third motor on port 4

The bus now reports motors 31, 41 and 51. One second at 45 each:

| Motor | dyaw | distance change |
|---|---|---|
| 31 | +0.01 | +0.1 cm |
| 41 | +3.42 | +0.1 cm |
| 51 | +0.14 | -0.2 cm |

Motor 41 is the one that turns the machine now. None of them translate: the
distance sensor moves 0.2 cm at most, so the wheels are still slipping rather
than gripping.

## All three motors spin free, 19:55

Two seconds per motor at speed 60:

| Motor | Commanded | Measured | dyaw | d distance |
|---|---|---|---|---|
| 41 | 60 | 58 | -0.17 | +0.1 cm |
| 31 | 60 | 58 | +0.29 | +0.1 cm |
| 51 | 60 | 58 | +0.09 | -0.1 cm |

All three reach full speed, so none of them is stalled or disconnected
electrically, and none moves the chassis. The controller is driving three motors;
the question is which of them have wheels on the end, and that cannot be answered
from the telemetry. The earlier +3.42 yaw reading on motor 41 did not reproduce
and was almost certainly settling noise.

The page now has a spin button per motor (31, 41, 51) that runs one motor for a
second, so motor-to-wheel mapping can be done by eye in three presses.

## Reversal bug, 20:15

The 250 ms grace window was measured from the last command received, and the
heartbeat sends one every 150 ms. The window therefore never closed, and every
reversal was classified as noise and thrown away. Pressing w then s only ever
moved the joint one way until it hit a stop.

Fix: measure grace from the last real change (target differs from previous
target), and treat repeats of the same target as heartbeat only. Grace is 120 ms.
Also added a stop guard: never drive a joint past +/-172 degrees in the direction
it is already pinned.

Verified on joint 63 with 1 s holds at speed 40:

| Step | Angle |
|---|---|
| start | +83 |
| hold +40 for 1 s | -172 (that is +105 through the wrap) |
| release, settle | -132 |
| hold -40 for 1 s | +129 (that is -99 back) |

Both directions move, and the joint stops at the mechanical limit instead of
grinding into it.

## Why the arrows died, 20:40

I routed /drive through wheelleg_move_turn. Measured: that call returns without
raising and moves nothing, so the try/except fallback never fired and the arrows
went dead. Reverted to raw motor speeds; verified /drive?l=40&r=0 spins motor 31
to -30 and back.

The pattern is now clear and worth stating once:

| Call | Result |
|---|---|
| turn_motor_speed, turn_servo_speed, stop/read | works |
| mechanical_clamp_close / release | wired, untested |
| wheelleg_*, mecanum_*, model_common_move, mechanical_move_axis | accepted, no effect |

Every no-effect call is a form or kinematics call, and all of them depend on a
model being selected on the robot's own screen. There is no SDK method to select
it. So the arm cannot be raised "properly" with mechanical_move_axis until that
screen step is done, and W/S has to remain a jog over raw servo speeds.

## Four motors, 20:55

Motor 21 appeared on the bus, so the drive map is now two motors per side:

    left  = [21, 31]
    right = [41, 51]

Verified with a forward command: m21 -38, m31 -34, m41 -35, m51 -37. All four
spin, so every corner has drive. Whether 21+31 really sit on the same physical
side is unproven; if the robot still crabs instead of tracking straight, the
pairing is wrong and the fix is to move one id between the lists.

## Arrow mapping, proven, 21:40

Measured on a live robot, 1.2 s per command:

| Sent | dyaw | d distance |
|---|---|---|
| L+R+ | -9.6 | +182.3 |
| L-R- | -57.4 | 0.0 |
| L-R+ | +0.2 | -149.9 |
| L+R- | +0.1 | +149.9 |

Opposite signs translate cleanly, matching signs spin. The two motor groups are
axles, not sides. The page now sends:

    up    L+ R-      down  L- R+
    left  L- R-      right L+ R+

Re-tested after the swap: UP gave dyaw -0.4 with 103 cm of travel, LEFT and
RIGHT gave 14-17 degrees of yaw with under a centimetre of travel. So the arrows
now do what they say.

Separately, motors report 2-3 units of speed when commanded 40, and the battery
is at 29 percent. The drive is stalling, not mis-mapped. Charge before trusting
any further drive measurement.

## The jog handler had been deleted, 22:10

Adding the neutral routine replaced a block that happened to contain the joint
jog loop. From that commit onward, W/S, A/D, [ and ] sent HTTP requests that the
server accepted and never applied. The arm was not stuck - nothing was driving it.

Restored, and it now re-sends the speed every tick instead of only on change,
because a single speed command lets the servo time out and stop.

Verified: jog 63 at +35 for 1.2 s moved it from +69 to -127, and 61, 62 and 64
moved with it.

## Smoothing and arm flex, 2026-12-09

Network jitter made the controls feel choppy because every motion depended on a
fresh packet. Now the browser sends intent and the robot ramps locally:

- sample rate 8 -> 10 Hz
- deadman 0.6 -> 1.2 s, so a late packet slows the motion instead of stopping it
- jog ramp 190 -> 140 units/s
- drive ramps at 320 units/s toward the requested speed instead of jumping

Arm flex: `/flex?to=extended|pickup` reads poses/flex.json and walks every joint
toward its target each tick with speed proportional to error, capped at 16, ending
within 3 degrees. The jog loop skips any joint the flex controller owns, otherwise
it re-sent zero and cancelled it.

Verified: from 62 -80, 63 +46, 64 +46 the flex reached 62 -160, 63 +115, 64 -1.
That is the extended pose.

Important: with the vice closed on the ball the arm cannot move at all - 62 sat at
-81 through speeds 16, 28 and 40. Opening the vice (clamp status 0) and repeating
the same command moved it to -115. The grip was stalling the whole chain.
