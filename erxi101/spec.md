# UGOT Full Kit — ERXI101

Transcribed from the official product specification (PDF in `refs/`). Figures are
verbatim. The sheet's introduction paragraph is copied from the Basic Kit sheet and
still says "Basic Kit"; the model number on the same document is ERXI101.

## General

| Field | Value |
|---|---|
| Model | ERXI101 |
| Form | Unrestricted |
| Material | ABS and PC-ABS plastics |
| Quantity | ≥85 PCS |
| Package dimensions | 345 × 155 × 478 mm |
| Parts | 85 parts of 29 types |
| Buildable forms | Self-balancing car, mecanum wheel car, engineer vehicle, transforming car, wheeled-and-legged robot, quadruped robot, spider robot |

## Main controller ×1

Identical to the Basic Kit controller.

| Field | Value |
|---|---|
| Operating voltage | 10.8 V DC |
| Operating current | 200 mA |
| Microphone | Three digital microphones |
| Loudspeaker | 1 W |
| Screen | 2.4-inch LCD touchscreen |
| Gyroscope | 3-axis accelerometer, 3-axis magnetometer, 3-axis gyroscope |
| Processor | Cortex-A55 × 4 |
| NPU | 1 TOPS |
| Memory | 32 GB |
| Flash memory | 2 GB |
| Communication | Bluetooth 5.0; Wi-Fi 2.4 GHz (802.11 b/g/n), 5 GHz (802.11 a/n/ac) |
| USB | USB 2.0 port and USB 3.0 port, for cameras |
| Custom UBT | 6 UBT ports for actuators and sensors |
| Type C | Manual firmware upgrades |
| 9-pin | Battery connection |
| Open-source interface | GPIO for open-source sensors |

## Battery box ×1

| Field | Value |
|---|---|
| Type | Lithium polymer |
| Capacity | 2600 mAh |

## Servos ×8

| Field | Value |
|---|---|
| Operating voltage | 9.6–14.4 V |
| Control accuracy | 1° no-load, 2° with load |
| Maximum speed | ≥60 RPM |
| Maximum torque | approx. 13.0 kgf·cm |
| Angle range | 0–360° |
| Communication | Custom UBT |
| Dimensions | ∅40 × 50 mm |

## Gear motors ×4

| Field | Value |
|---|---|
| Operating voltage | 9.6–14.4 V |
| Maximum speed | ≥360 RPM |
| Maximum torque | approx. 2.0 kgf·cm |
| Communication | Custom UBT |
| External dimensions | ∅40 × 50 mm |

## Camera module ×1

| Field | Value |
|---|---|
| Operating voltage | 5 V |
| Field of view | 106° |
| Pixels | 1 MP |
| Communication | USB-C |
| Dimensions | 34 × 38 × 29 mm |

## TOF module ×1

| Field | Value |
|---|---|
| Operating voltage | 5 V |
| Detection distance | 4–200 cm |
| Communication | Custom UBT |
| Operating frequency band | 940 nm |
| Dimensions | 34 × 38 × 29 mm |

## Accessories

- Power adapter ×1

## Software (from the same sheet)

Same stack as the Basic Kit, plus gait algorithms in the motion-control list:
uCode, uPython, PRP, the speech chain (VAD, ASR, TTS, NLP), the vision set
including custom CNN training, and adaptive / gait / self-balancing / odometry
motion control.
