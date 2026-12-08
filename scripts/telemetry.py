"""Live telemetry server for the UGOT: every servo angle, motor speed, and the IMU.

One poller thread owns the SDK connection and samples at a fixed rate; HTTP
handlers only read the buffer, so nothing else touches gRPC.

    .venv/bin/python scripts/telemetry.py 192.168.100.46 8765

    http://localhost:8765/          live chart
    http://localhost:8765/data      JSON buffer
    http://localhost:8765/mark?name=servo51   drop a marker line
    http://localhost:8765/csv       download the recording

Every sample is also appended to runs/telemetry-<stamp>.csv.
"""

import json
import math
import os
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
RATE = 4.0
SERVOS = [21, 51, 52, 53, 54, 55, 61]
MOTORS = [31, 61]
CAP = 2400

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "runs")
os.makedirs(OUT, exist_ok=True)
CSVPATH = os.path.join(OUT, "telemetry-%s.csv" % time.strftime("%Y%m%d-%H%M%S"))

lock = threading.Lock()
buf = deque(maxlen=CAP)
marks = []
t0 = time.time()


def now():
    return round(time.time() - t0, 3)


def poller():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.3)
    fields = ["t", "pitch", "roll", "yaw"] + ["s%d" % s for s in SERVOS] + ["m%d" % m for m in MOTORS]
    with open(CSVPATH, "w") as f:
        f.write(",".join(fields) + "\n")
        f.flush()
        while True:
            try:
                g = bot.read_gyro_data()
                ang = bot.read_servo_angle(SERVOS)
                spd = bot.read_motor_speed(MOTORS)
                rec = {
                    "t": now(),
                    "pitch": round(float(g[0]), 2),
                    "roll": round(float(g[1]), 2),
                    "yaw": round(float(g[2]), 2),
                }
                for s in SERVOS:
                    rec["s%d" % s] = ang.get(str(s))
                for m in MOTORS:
                    rec["m%d" % m] = spd.get(str(m))
                with lock:
                    buf.append(rec)
                f.write(",".join("" if rec.get(x) is None else str(rec.get(x)) for x in fields) + "\n")
                f.flush()
            except Exception as e:
                with lock:
                    buf.append({"t": now(), "err": str(e)})
            time.sleep(1.0 / RATE)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>UGOT telemetry</title>
<style>
 body{font:13px/1.4 system-ui,sans-serif;background:#111;color:#ddd;margin:0;padding:12px}
 h1{font-size:14px;font-weight:600;margin:0 0 8px}
 canvas{width:100%;height:340px;background:#181818;border-radius:6px}
 .row{display:flex;gap:16px;flex-wrap:wrap;margin-top:8px}
 .k{color:#888}
 .v{font-variant-numeric:tabular-nums}
 .sw{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle}
 .chip{background:#1f1f1f;border:1px solid #2e2e2e;color:#bbb;border-radius:14px;padding:3px 10px;
       font-size:12px;cursor:pointer}
 .chip[aria-pressed="true"]{background:#2a3a4d;border-color:#4ea1ff;color:#e8f1ff}
 .legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:#9aa0a6;margin-top:6px}
 .legend b{color:#ddd;font-weight:500;font-variant-numeric:tabular-nums}
 .note{color:#666;font-size:11px;margin-top:2px}
</style></head><body>
<h1>UGOT_0638 <span class="k">live, 4 Hz</span></h1>
<div class="row" id="chips"></div>
<canvas id="c"></canvas>
<div class="legend" id="legend"></div>
<div class="note">pitch and roll share the left axis, -15 to +15 degrees. yaw and the servo line are scaled separately; the axis ticks belong to attitude only.</div>
<div class="row" id="now"></div>
<script>
const SERVOS=[21,51,52,53,54,55,61], COL=["#4ea1ff","#ff9f40","#43d17a","#e35d6a","#b07cff","#22d3ee","#f6d365"];
let sel=21, data=null;
const c=document.getElementById('c'), x=c.getContext('2d');
function chips(){
  const box=document.getElementById('chips');
  box.innerHTML='<span class="k" style="align-self:center">servo line:</span>'+
    SERVOS.map(s=>`<button class="chip" data-sid="${s}" aria-pressed="${s===sel}">${s}</button>`).join('');
  box.querySelectorAll('button').forEach(b=>b.onclick=()=>{sel=+b.dataset.sid;chips();draw();});
}
function draw(){
  if(!data) return;
  const d=data.samples, W=c.clientWidth, H=c.clientHeight;
  c.width=W*devicePixelRatio; c.height=H*devicePixelRatio; x.scale(devicePixelRatio,devicePixelRatio);
  x.clearRect(0,0,W,H);
  if(!d.length) return;
  const t0=d[0].t, t1=d[d.length-1].t, span=Math.max(1,t1-t0);
  const Y=v=>H-((v+15)/30)*H;
  x.strokeStyle='#2a2a2a'; x.lineWidth=1;
  for(let g=-15;g<=15;g+=5){ x.beginPath(); x.moveTo(0,Y(g)); x.lineTo(W,Y(g)); x.stroke();
    x.fillStyle='#555'; x.fillText(g+'°',3,Y(g)-3);}
  const line=(key,col)=>{ x.strokeStyle=col; x.lineWidth=1.5; x.beginPath();
    let first=true;
    d.forEach(p=>{ if(p[key]==null) return; const px=(p.t-t0)/span*W, py=Y(p[key]);
      if(first){x.moveTo(px,py);first=false} else x.lineTo(px,py)});
    x.stroke(); };
  line('pitch','#4ea1ff'); line('roll','#ff9f40'); line('yaw','#43d17a');
  const s='s'+sel;
  x.strokeStyle='#e35d6a'; x.lineWidth=1; x.beginPath(); let f=true;
  d.forEach(p=>{ if(p[s]==null) return; const px=(p.t-t0)/span*W, py=H-((p[s]+180)/360)*H;
    if(f){x.moveTo(px,py);f=false} else x.lineTo(px,py)}); x.stroke();
  x.strokeStyle='#666'; x.setLineDash([2,4]);
  (data.marks||[]).forEach(m=>{ const px=(m.t-t0)/span*W; x.beginPath(); x.moveTo(px,0); x.lineTo(px,H); x.stroke(); });
  x.setLineDash([]);
  x.fillStyle='#888'; x.fillText('yaw and servo are scaled to their own ranges', 6, H-6);
  const last=d[d.length-1];
  document.getElementById('legend').innerHTML =
    [['pitch','#4ea1ff'],['roll','#ff9f40']].map(([k,col])=>
      `<span><span class="sw" style="background:${col}"></span>${k} <b>${(last[k]??0).toFixed(2)}°</b></span>`).join('')
    + `<span><span class="sw" style="background:#43d17a"></span>yaw <b>${(last.yaw??0).toFixed(1)}°</b> <span style="color:#666">dashed, own scale</span></span>`
    + `<span><span class="sw" style="background:#e35d6a"></span>servo ${sel} <b>${last['s'+sel]??'—'}°</b> <span style="color:#666">own scale</span></span>`;
  document.getElementById('now').innerHTML =
    SERVOS.map(s=>`<span class="k">s${s} <span class="v" style="color:#ddd">${last['s'+s]??'—'}</span></span>`).join('')
    + '<span class="k">m31 <span class="v" style="color:#ddd">'+((last.m31)??'—')+'</span></span>'
    + '<span class="k">m61 <span class="v" style="color:#ddd">'+((last.m61)??'—')+'</span></span>';
}
function load(){ fetch('/data').then(r=>r.json()).then(j=>{data=j;draw()}).catch(()=>{}); }
chips(); setInterval(load, 350); load();
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            self._send(200, PAGE.encode(), "text/html")
        elif u.path == "/data":
            with lock:
                payload = {"samples": list(buf), "marks": list(marks), "csv": CSV_PATH}
            self._send(200, json.dumps(payload).encode())
        elif u.path == "/mark":
            name = (parse_qs(u.query).get("name") or ["mark"])[0]
            with lock:
                marks.append({"t": now(), "name": name})
            self._send(200, b'{"ok":true}')
        elif u.path == "/csv":
            try:
                with open(CSV_PATH, "rb") as f:
                    self._send(200, f.read(), "text/csv")
            except Exception as e:
                self._send(500, str(e).encode(), "text/plain")
        else:
            self._send(404, b'{"error":"no route"}')


if __name__ == "__main__":
    CSV_PATH = CSVPATH
    threading.Thread(target=poller, daemon=True).start()
    print("csv:", CSVPATH)
    print("serving on http://localhost:%d/" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
