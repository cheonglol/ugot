# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=1.2,<2"]   # 2.x renamed FastMCP; this is written for the 1.x API
# ///
"""MCP interface to the UGOT robot: the control panel and the telemetry as tools.

This is a thin client. It never touches the robot's SDK; every call goes to the
local control server (scripts/ugotd) over HTTP, which stays the single owner of
the gRPC connection. That matters: two clients on this controller starve each
other, and a second SDK handle here would reintroduce exactly that.

    uv run mcp/ugot_mcp.py        # stdio MCP server

Speech is the first group because that is what the caller asked for. Voice 0 and
voice 1 are the two the robot ships with; the page calls them male and female.
"""

import json
import os
import sys
import urllib.parse
import urllib.request

from mcp.server.fastmcp import FastMCP

BASE = os.environ.get("UGOT_URL", "http://127.0.0.1:8765")
TIMEOUT = float(os.environ.get("UGOT_TIMEOUT", "6"))

mcp = FastMCP("ugot")


def _get(path, **params):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            body = r.read()
    except Exception as e:
        raise RuntimeError("robot server unreachable at %s: %s" % (BASE, e)) from e
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"raw": body[:200].decode("utf-8", "replace")}


def _voice(name):
    """male -> 0, female -> 1, and 0/1 pass through."""
    v = str(name).strip().lower()
    if v in ("0", "male", "m", "man"):
        return 0
    if v in ("1", "female", "f", "woman"):
        return 1
    raise ValueError("voice must be male/female or 0/1, got %r" % (name,))


# --------------------------------------------------------------------- speech
@mcp.tool()
def say(text: str, voice: str = "female") -> dict:
    """Speak one line through the robot's speaker.

    voice: "female" (1) is the audible one on this build; "male" (0) is
    silent. Returns when the robot accepted the line,
    not when it finished speaking.
    """
    text = text.strip()
    if not text:
        raise ValueError("nothing to say")
    return _get("/say", text=text[:400], voice=_voice(voice))


@mcp.tool()
def say_queue(text: str, voice: str = "female") -> dict:
    """Add a line to the speech queue. Several queued lines play in order, one
    at a time, which is what you want for more than a sentence."""
    text = text.strip()
    if not text:
        raise ValueError("nothing to queue")
    return _get("/sayq", text=text[:400], voice=_voice(voice))


@mcp.tool()
def voice_status() -> dict:
    """What is speaking now and what is still queued."""
    return _get("/audio")


@mcp.tool()
def voice_clear() -> dict:
    """Drop every pending line. The line being spoken is left alone."""
    return _get("/sayq/clear")


# ------------------------------------------------------------------ telemetry
@mcp.tool()
def status() -> dict:
    """One reading of everything that matters: attitude, battery, every joint
    angle with its age in seconds, what is currently commanded, and whether the
    camera is live."""
    d = _get("/data")
    nowb = d.get("now") or {}
    s = (d.get("samples") or [{}])[-1]
    age = nowb.get("age") or {}
    angles = {k: v for k, v in s.items() if k.startswith("s") and v is not None}
    return {
        "pitch": s.get("pitch"), "roll": s.get("roll"), "yaw": s.get("yaw"),
        "battery": s.get("batt"), "charging": s.get("chg"),
        "angles": angles,
        "stale_over_1s": sorted(k for k, v in age.items() if v and v > 1.0),
        "commanded": nowb.get("cmd"),
        "drive": nowb.get("drive"),
        "held": nowb.get("held"),
        "camera_age_s": nowb.get("cam_age"),
        "devices": d.get("devices"),
        "devices_error": nowb.get("devices_error"),
        "t": nowb.get("t"),
    }


@mcp.tool()
def battery() -> dict:
    """Battery level and whether it is charging. A reading of None means the
    controller did not answer."""
    return _get("/battery")


@mcp.tool()
def logs(since: int = 0) -> dict:
    """The server's event log: connects, stalls, refused moves, deadzone runs.
    Pass the `n` of the last line you saw to get only newer ones."""
    return _get("/log", since=since)


@mcp.tool()
def camera_snapshot(path: str = "/tmp/opencode/ugot-snap.jpg") -> dict:
    """Save the current camera frame to a file and return the path."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        with urllib.request.urlopen(BASE + "/snap.jpg", timeout=TIMEOUT) as r:
            data = r.read()
    except Exception as e:
        raise RuntimeError("no frame: %s" % e) from e
    with open(path, "wb") as fh:
        fh.write(data)
    return {"path": path, "bytes": len(data)}


@mcp.tool()
def joints() -> dict:
    """Joint identifiers and what each one is, so a caller can name a joint."""
    cfg = _get("/config")
    return {"joints": cfg.get("joints"), "lift": cfg.get("lift"),
            "tilt": cfg.get("tilt"), "limits": cfg.get("servo_min")}


# --------------------------------------------------------------------- motion
@mcp.tool()
def drive(left: int, right: int, seconds: float = 1.0) -> dict:
    """Drive both wheel groups for a number of seconds, then stop.

    Left and right are -100..100. The server stops the wheels on its own if it
    hears nothing for a second, so this call keeps them fed while it waits.
    """
    left = max(-100, min(100, int(left)))
    right = max(-100, min(100, int(right)))
    import time
    end = time.time() + max(0.0, min(10.0, seconds))
    while time.time() < end:
        _get("/latchdrive", l=left, r=right)
        time.sleep(0.2)
    _get("/latchdrive", l=0, r=0)
    return {"left": left, "right": right, "seconds": seconds}


@mcp.tool()
def stop() -> dict:
    """Stop every controller: wheels, latches, poses, trims, tilt."""
    return _get("/quiet")


@mcp.tool()
def joint(name: str, speed: int, seconds: float = 1.0) -> dict:
    """Drive one joint for a number of seconds, then release it.

    name is a role from joints(): base, bicep, forearm, wrist, tilt_l, tilt_r,
    or a numeric id. speed is -60..60.
    """
    import time
    cfg = _get("/config").get("joints") or {}
    jid = cfg.get(name, name)
    try:
        jid = int(jid)
    except (TypeError, ValueError):
        raise ValueError("unknown joint %r" % (name,))
    speed = max(-60, min(60, int(speed)))
    end = time.time() + max(0.0, min(10.0, seconds))
    while time.time() < end:
        _get("/latch", j=jid, s=speed)
        time.sleep(0.12)
    _get("/latch", j=jid, s=0)
    return {"joint": jid, "speed": speed, "seconds": seconds}


@mcp.tool()
def trim(degrees: float) -> dict:
    """Trim the resting angle of the fore-wheel arms by a few degrees. This
    changes where the suspension holds the chassis; it does not move the arms
    directly."""
    return _get("/level", trim=degrees)


@mcp.tool()
def level(on: bool = True) -> dict:
    """Turn the suspension on or off. On, it pulses the fore-wheel arms to hold
    the resting angle. It gives up after a few pulses rather than grinding."""
    return _get("/level", on="1" if on else "0")


@mcp.tool()
def tilt(to: str) -> dict:
    """Drive the fore-wheel arms to a stored pose: "up" or "flat"."""
    return _get("/tilt", to=to)


# ---------------------------------------------------------------------- poses
@mcp.tool()
def neutral() -> dict:
    """Move the arm to the stored neutral pose, one joint at a time."""
    return _get("/neutral")


@mcp.tool()
def pose(name: str) -> dict:
    """Move the arm to a stored pose from poses/flex.json, e.g. pickup or
    extended."""
    return _get("/grab", to=name)


@mcp.tool()
def calibrate(name: str) -> dict:
    """Declare the joint's current angle to be zero. The offset is saved."""
    cfg = _get("/config").get("joints") or {}
    jid = cfg.get(name, name)
    return _get("/zero", j=str(jid))


def selftest():
    """Read-only checks plus one spoken line. Run: uv run mcp/ugot_mcp.py --selftest"""
    print("joints:", joints())
    st = status()
    print("status: pitch %s roll %s batt %s%% cam age %s" %
          (st["pitch"], st["roll"], st["battery"], st["camera_age_s"]))
    print("logs:", logs()["lines"][-3:])
    print("say:", say("mcp link check", "male"))
    print("queue:", say_queue("second line, female", "female"))
    print("voice status:", voice_status())


def main():
    import sys
    if "--selftest" in sys.argv:
        selftest()
        return
    mcp.run()


if __name__ == "__main__":
    main()
