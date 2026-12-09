"""One place for the wiring. Change a port here, not in twelve places.

The robot has been rebuilt three times in one session. Each rebuild renumbered
things, and the numbers were spread through the server. This file is the map:

    src/config.py   <- edit this
    scripts/telemetry.py, src/page.html   <- read it
"""

# --- servos, by role -------------------------------------------------------
J_BASE = 61        # swivel, rotates the whole arm
J_BICEP = 62       # shoulder, the big lift
J_FOREARM = 63     # elbow
J_WRIST = 64       # the vice pivot; opening/closing is the Clamp, not this

# front-wheel arms: raising these tilts the chassis and aims the camera up
J_TILT_L = 21
J_TILT_R = 51

ARM_JOINTS = (J_BASE, J_BICEP, J_FOREARM, J_WRIST)
LIFT_JOINTS = (J_BICEP, J_FOREARM)     # W/S coordinated lift; wrist stays put
TILT_JOINTS = (J_TILT_L, J_TILT_R)

# --- motors ---------------------------------------------------------------
MOTORS_ALL = (21, 31, 41, 51)
DRIVE_L = (21, 31)      # two per side, mirrored in the hardware
DRIVE_R = (41, 51)
DRIVE_INVERT = {"l": -1, "r": -1}

# --- limits and speeds ----------------------------------------------------
SERVO_MIN = -172                # never drive past the stop
SERVO_MAX = 172
JOG_ACCEL = 900.0               # units/s: ramp on every held key
JOG_GAIN = 2.5                  # jog speed cap reached per degree of error
JOG_KICK = 10                   # below this a servo does not move at all
STALL_WINDOW_FAST = 0.9         # seconds before a fast joint counts as stalled
STALL_WINDOW_SLOW = 2.2
STALL_MIN_DEG = 0.3
DEADMAN = 0.6                   # drive stops if no command arrives for this long
JOG_DEADMAN = 0.3
DRIVE_MAX = 100

# --- keys, as the page binds them ----------------------------------------
KEYS = {
    "a": (J_BASE, 20), "d": (J_BASE, -20),
    "q": (J_BICEP, 22), "e": (J_BICEP, -22),
}


# --- what each servo is, from measurement on 2026-12-09 ------------------
SERVO_INFO = {
    J_BASE:    {"role": "base swivel", "range": (-180, 180), "note": "aims the whole arm"},
    J_BICEP:   {"role": "bicep",       "range": (-179, 176), "note": "largest travel; stalls under load"},
    J_FOREARM: {"role": "forearm",     "range": (-180, 180), "note": "responsive, 25-50 deg per 0.5 s"},
    J_WRIST:   {"role": "wrist/vice pivot", "range": (-68, 95), "note": "swings passively; jaws are the Clamp"},
    J_TILT_L:  {"role": "fore-wheel arm L", "range": (-60, 60), "note": "negative raises roll"},
    J_TILT_R:  {"role": "fore-wheel arm R", "range": (-60, 60), "note": "positive raises roll; mirrored"},
}

# True zeros still missing for 61-64: each is a guess until a pose is captured.
ZERO = {"61": 0.0, "62": 0.0, "63": 0.0, "64": 0.0}
