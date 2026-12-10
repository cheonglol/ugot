#!/usr/bin/env bash
# Server control for the UGOT webapp. One command, no arguments needed.
#
#   ./serve             start in the foreground (ctrl-c stops it)
#   ./serve -d          start detached, survives closing the terminal
#   ./serve stop        stop whatever is on the port
#   ./serve status      is it up, and what does the robot say
#   ./serve log          tail the detached log
#
# Robot address defaults to 192.168.100.46; override with UGOT_ADDR=...
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
PORT="${UGOT_PORT:-8765}"
ADDR="${UGOT_ADDR:-192.168.100.46}"
LOG="/tmp/opencode/ugot-server.log"
PY="$HERE/.venv/bin/python"

pid_on_port() {
  ss -ltnp 2>/dev/null | sed -n "s/.*:${PORT} .*pid=\([0-9]*\).*/\1/p" | head -1
}

build_web() {
  if [ ! -d "$HERE/src/web/dist" ]; then
    if command -v bun >/dev/null 2>&1; then
      echo "building the web app (first run)"
      ( cd "$HERE/src/web" && bun install && bun run build ) || { echo "web build failed"; exit 1; }
    else
      echo "no bun, serving the legacy page from src/page.html"
    fi
  fi
}

need_python() {
  if [ ! -x "$PY" ]; then
    echo "no venv at $HERE/.venv - run: uv venv .venv && uv pip install --python .venv/bin/python ugot" >&2
    exit 1
  fi
}

build_web

case "${1:-start}" in
  -d|--detach|detach)
    need_python
    if [ -n "$(pid_on_port)" ]; then echo "already running on $PORT"; exit 0; fi
    mkdir -p "$(dirname "$LOG")"
    nohup "$PY" -u "$HERE/scripts/telemetry.py" "$ADDR" "$PORT" >"$LOG" 2>&1 &
    sleep 2
    if [ -n "$(pid_on_port)" ]; then
      echo "started on http://localhost:$PORT/  (log: $LOG)"
    else
      echo "failed to start; last lines:"; tail -5 "$LOG"; exit 1
    fi
    ;;
  restart)
    "$0" stop
    for i in $(seq 1 15); do
      [ -z "$(pid_on_port)" ] && break
      sleep 0.2
    done
    if [ -n "$(pid_on_port)" ]; then
      p="$(pid_on_port)"; echo "port busy, forcing $p"; kill -9 "$p" 2>/dev/null
      for i in $(seq 1 15); do [ -z "$(pid_on_port)" ] && break; sleep 0.2; done
    fi
    "$0" -d
    ;;
  stop)
    pid="$(pid_on_port)"
    if [ -n "$pid" ]; then
      kill "$pid" 2>/dev/null
      for i in $(seq 1 10); do [ -z "$(pid_on_port)" ] && break; sleep 0.2; done
      [ -n "$(pid_on_port)" ] && kill -9 "$(pid_on_port)" 2>/dev/null
      echo "stopped $pid"
    else echo "nothing on $PORT"; fi
    ;;
  status)
    if [ -n "$(pid_on_port)" ]; then echo "listening on $PORT"; else echo "not running"; fi
    curl -s -m 4 "http://127.0.0.1:$PORT/data" | "$PY" -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("no reply from the server"); raise SystemExit
s=d["samples"][-1] if d.get("samples") else {}
print("battery %s%%  pitch %s  roll %s  yaw %s" % (s.get("batt"), s.get("pitch"), s.get("roll"), s.get("yaw")))
print("devices", d.get("devices"))
' 2>/dev/null
    ;;
  log)
    tail -40 "$LOG" 2>/dev/null || echo "no log at $LOG"
    ;;
  start|"")
    need_python
    if [ -n "$(pid_on_port)" ]; then echo "already running on $PORT - http://localhost:$PORT/"; exit 0; fi
    echo "starting on http://localhost:$PORT/  (robot $ADDR)"
    exec "$PY" -u "$HERE/scripts/telemetry.py" "$ADDR" "$PORT"
    ;;
  *)
    echo "usage: ./serve [start|-d|restart|stop|status|log]" >&2; exit 2
    ;;
esac
