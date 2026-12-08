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
