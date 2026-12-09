# Architecture

What the pieces are, and how the rest of the split should go.

## Today

```
scripts/telemetry.py   1461 lines   everything: state, poller, controllers, HTTP routes
src/config.py            61          joint ids, motor groups, limits, speeds
src/page.html           540          the browser app, served from disk
u                                   one-shot CLI over HTTP
serve.sh                            start / stop / restart / status / log
poses/*.json                        neutral, flex, tilt, captured poses, calibration
runs/*.jsonl                        telemetry logs, gitignored
```

## Why it is one file

Every HTTP handler mutates module-level state that the poller thread reads:
`drive`, `jog`, `grab`, `flex`, `tiltroll`, `nudge`, `tts`, `clamp`, `offsets`.
That state, not the code, is the thing holding it together. Splitting files
without moving the state first just creates circular imports.

## The split that works

Move the **state** first, then everything that touches it.

```
src/state.py       all the mutable dicts, one lock, stop_event, sdk handle
src/robot.py       connect, reconnects, tracked turn_servo_speed wrapper
src/sensors.py     one read per call: gyro, angles, motors, tof, camera, battery
src/actuators.py   drive, jog, flex, grab, tiltroll, nudge, clamp, tts
src/guards.py      stall guard, hand detection, roll ceiling, known stops
src/poller.py      the session loop: read, apply, append; supervises itself
src/routes.py      the HTTP handler, given a context object
scripts/telemetry.py   twenty lines: build state, start threads, serve
```

Order of work, each step ending with "server starts, page loads, /data advances":

1. `state.py` — move the dicts, import them by module: `state.buf`, `state.drive`.
   Rebinding matters: `devices` is reassigned, so it must be `state.devices = ...`,
   never `from state import devices`.
2. `sensors.py` and `robot.py` — pure functions plus the SDK handle.
3. `actuators.py` — the controllers, each taking `state` and the bot.
4. `guards.py` — the three guards, which only read state and write one field.
5. `routes.py` — last, because the page contract lives there.
6. The launcher.

## Rules that came out of tonight

- **Never edit a 1400-line file by string replacement without a syntax check.**
  Half the regressions were a patch landing at the wrong indent level.
- **State is rebound, not always mutated.** `from module import name` breaks the
  moment something reassigns it.
- **One writer per piece of hardware.** The command path and the sensor path must
  not both drive the servos.
- **A client that dies silently must be detected**, not assumed alive: reads
  returning empty are not an exception.
