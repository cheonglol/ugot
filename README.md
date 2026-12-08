# UBTECH UGOT

Notes and official references for the UBTECH UGOT modular robotics kit.

UGOT is a reconfigurable STEM kit: a single controller, actuators and structural
parts that click together with a knob-lock system, with no tools. One kit becomes
several robot forms. The controller runs AI models locally on a 1 TOPS NPU.

## Models

| Code | Kit | Parts | Servos | Gear motors | Forms |
|---|---|---|---|---|---|
| ERXH101 | Basic Kit | 38 parts, 17 types | 4 | 2 | 2 (self-balancing car, wheeled-legged robot) |
| ERXI101 | Full Kit | 85 parts, 29 types | 8 | 4 | 7 (adds mecanum car, engineer vehicle, transforming car, quadruped, spider) |

The codes differ by one letter, H versus I. A listing that says "Basic Kit" and a
model number of ERXI101 is wrong: ERXI101 is the Full Kit.

## Controller

The same unit ships in both kits.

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

## Software

- **uCode** — visual block programming, ships for Windows, macOS, web, Android and UnionTech OS.
- **uPython** — text programming from a PC.
- PRP (pose-record-play) for servo poses.
- Speech chain: local VAD, online ASR, online TTS, NLP, 3-mic noise reduction.
- Vision: lane tracking, QR, AprilTag, traffic signs, plates, colours, faces, postures,
  text, hand signals, emotion and mask detection, plus custom CNN training.
- Motion: adaptive, gait, self-balancing and odometry algorithms.

## Layout

```
ugot/
  README.md          this file
  erxh101/           Basic Kit
    spec.md          full spec from the official sheet
    refs/            the official PDF, unmodified
  erxi101/           Full Kit
    spec.md
    refs/
```

## Sources

Both spec sheets are the official UBTECH product specifications, retrieved
2026-12-08 from the RobotShop CDN:

- Basic Kit (ERXH101): <https://cdn.robotshop.com/media/U/Ubt/RB-Ubt-27/pdf/ubtech-ugot-ai-modular-robotic-kit-basic-kit-specifications.pdf>
- Full Kit (ERXI101): <https://cdn.robotshop.com/media/U/Ubt/RB-Ubt-26/pdf/ugot-full-kit-specification.pdf>

The CDN rejects requests without a browser user-agent and referer; both downloads
needed `curl -A '<browser UA>' -e 'https://www.robotshop.com/'`. The copies under
each `refs/` folder are byte-identical to those files.

Manufacturer page: <https://www.ubtrobot.com/en/ai-education/products/ugot>

## Known defects in the official sheets

1. **The Full Kit sheet's introduction says "UGOT Basic Kit".** Copy-paste from the
   Basic sheet; the model number on the same document is ERXI101.
2. **"Memory 32 GB, Flash memory 2 GB" is inverted.** Every retail and press listing
   says 2 GB LPDDR4 RAM and 32 GB eMMC storage, which is the normal split for this
   class of board. Some press coverage claims 4 GB RAM. Treat RAM as unconfirmed
   until a unit is inspected.
3. **The camera module is listed as 1 MP**, not 720p. 1 MP is 1280×720, so both
   claims are consistent; retailers just round it up.
