"""Live telemetry server: every connected device, discovered not hardcoded.

The controller reports what is on the bus, so the server asks instead of assuming:
servos, motors and distance sensors are picked up from
get_peripheral_devices_list(), sampled, and drawn in one panel per family.

    .venv/bin/python scripts/telemetry.py 192.168.100.46 8765

    http://localhost:8765/         live chart, panels appear as devices appear
    http://localhost:8765/data     JSON buffer
    http://localhost:8765/mark?name=servo53   vertical marker line

Samples are appended to runs/telemetry-<stamp>.jsonl, one JSON object per line,
because the device set can change mid-run and a CSV header cannot.
"""

import json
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
REFRESH = 15.0

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "runs")
os.makedirs(OUT, exist_ok=True)
LOGPATH = os.path.join(OUT, "telemetry-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))

lock = threading.Lock()
buf = deque(maxlen=4800)
marks = []
devices = {}
t0 = time.time()


def now():
    return round(time.time() - t0, 3)


def discover(bot):
    """Map the bus: servo ids, motor ids, distance sensor ids."""
    found = {"servo": set(), "motor": set(), "distance": set()}
    try:
        for d in bot.get_peripheral_devices_list() or []:
            t = (d.get("type") or "").lower()
            try:
                i = int(d.get("deviceId"))
            except (TypeError, ValueError):
                continue
            if t == "servo":
                found["servo"].add(i)
            elif t == "motor":
                found["motor"].add(i)
            elif t in ("infrared", "tof", "distance"):
                found["distance"].add(i)
    except Exception:
        pass
    return found


def poller():
    bot = ugot.UGOT()
    bot.initialize(ADDR)
    time.sleep(0.3)
    global devices
    devices = discover(bot)
    last_refresh = time.time()

    with open(LOGPATH, "w") as f:
        while True:
            if time.time() - last_refresh > REFRESH:
                fresh = discover(bot)
                if fresh != devices:
                    devices = fresh
                    with open(os.path.join(OUT, "devices-%s.json" % time.strftime("%Y%m%d-%H%M%S")), "w") as g:
                        json.dump({k: sorted(v) for k, v in devices.items()}, g, indent=2)
                last_refresh = time.time()
            rec = {"t": now()}
            try:
                g = bot.read_gyro_data()
                rec["pitch"] = round(float(g[0]), 2)
                rec["roll"] = round(float(g[1]), 2)
                rec["yaw"] = round(float(g[2]), 2)
            except Exception:
                pass
            sids = sorted(devices["servo"])
            if sids:
                try:
                    ang = bot.read_servo_angle(sids)
                    for s in sids:
                        if str(s) in ang:
                            rec["s%d" % s] = ang[str(s)]
                except Exception:
                    pass
            mids = sorted(devices["motor"])
            if mids:
                try:
                    spd = bot.read_motor_speed(mids)
                    for m in mids:
                        if str(m) in spd:
                            rec["m%d" % m] = spd[str(m)]
                except Exception:
                    pass
            for d in sorted(devices["distance"]):
                try:
                    rec["d%d" % d] = bot.read_distance_data(d)
                except Exception:
                    pass
            with lock:
                buf.append(rec)
            f.write(json.dumps(rec) + "\n")
            f.flush()
            time.sleep(1.0 / RATE)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>UGOT telemetry</title>
<style>
 body{font:13px/1.5 system-ui,sans-serif;background:#111;color:#ddd;margin:0;padding:12px}
 h1{font-size:14px;font-weight:600;margin:0 0 2px}
 .sub{color:#777;font-size:12px;margin-bottom:10px}
 .panel{margin-bottom:14px}
 .ptitle{font-size:12px;color:#888;margin:0 0 4px}
 canvas{width:100%;display:block;background:#181818;border-radius:6px}
 .legend{display:flex;gap:16px;overflow-x:auto;white-space:nowrap;font-size:12px;color:#9aa0a6;margin-top:4px;padding-bottom:4px}
 .legend::-webkit-scrollbar{height:6px}
 .legend::-webkit-scrollbar-thumb{background:#333;border-radius:3px}
 .legend b{color:#ddd;font-weight:500;font-variant-numeric:tabular-nums}
 .sw{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px;vertical-align:middle}
 .k{color:#888}
</style></head><body>
<h1>UGOT_0638 <span class="k">live, 4 Hz, devices discovered</span></h1>
<div class="sub" id="devs">waiting for devices...</div>
<div id="panels"></div>
<script>
const COLORS=["#4ea1ff","#ff9f40","#43d17a","#e35d6a","#b07cff","#22d3ee","#f6d365","#8bd450","#ff6bd6","#9aa0a6"];
let data=null;
const PANELS=[
 {id:'att', title:'attitude, degrees', lo:-15, hi:15, pick:k=>['pitch','roll','yaw'].includes(k)},
 {id:'srv', title:'servo angles, degrees', lo:-180, hi:180, pick:k=>k[0]==='s'},
 {id:'mot', title:'motor speed', lo:-140, hi:140, pick:k=>k[0]==='m'},
 {id:'dst', title:'distance, cm', lo:0, hi:250, pick:k=>k[0]==='d'}
];
function last(){ return data && data.samples.length ? data.samples[data.samples.length-1] : null; }
function keys(){ const l=last(); return l? Object.keys(l).filter(k=>k!=='t') : []; }
function ensure(){
  const host=document.getElementById('panels');
  PANELS.forEach(p=>{
    const ks=keys().filter(p.pick);
    const box=document.getElementById('box-'+p.id);
    if(!ks.length){ if(box) box.remove(); return; }
    let el=box;
    if(!el){
      el=document.createElement('div'); el.className='panel'; el.id='box-'+p.id;
      el.innerHTML='<div class="ptitle">'+p.title+'</div><canvas id="cv-'+p.id+'"></canvas><div class="legend" id="lg-'+p.id+'"></div>';
      host.appendChild(el);
    }
  });
}
function drawPanel(p){
  const ks=keys().filter(p.pick); if(!ks.length) return;
  const c=document.getElementById('cv-'+p.id); if(!c) return;
  const h=Math.max(110, 60+ks.length*2);
  c.style.height=h+'px'; c.width=c.clientWidth*devicePixelRatio; c.height=h*devicePixelRatio;
  const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
  const W=c.clientWidth, H=h, d=data.samples, n=d.length;
  const t0=d[0].t, t1=d[n-1].t, span=Math.max(1e-3,t1-t0);
  x.clearRect(0,0,W,H);
  x.strokeStyle='#262626'; x.lineWidth=1;
  for(let i=0;i<=4;i++){ const y=6+(H-16)*i/4; x.beginPath(); x.moveTo(0,y); x.lineTo(W,y); x.stroke();
    x.fillStyle='#555'; x.font='11px system-ui';
    x.fillText((p.hi-(p.hi-p.lo)*i/4).toFixed(0), 3, y-2); }
  const Y=v=>6+(H-16)*(1-(v-p.lo)/(p.hi-p.lo));
  ks.forEach((k,idx)=>{
    x.strokeStyle=COLORS[idx%COLORS.length]; x.lineWidth=1.6;
    if(k==='yaw') x.setLineDash([3,3]);
    x.beginPath(); let first=true;
    d.forEach(s=>{ const v=s[k]; if(v==null) return; const px=(s.t-t0)/span*W, py=Y(v);
      if(first){x.moveTo(px,py);first=false;} else x.lineTo(px,py); });
    x.stroke(); x.setLineDash([]);
  });
  x.strokeStyle='#555'; x.setLineDash([2,4]);
  (data.marks||[]).forEach(m=>{ const px=(m.t-t0)/span*W; x.beginPath(); x.moveTo(px,0); x.lineTo(px,H); x.stroke(); });
  x.setLineDash([]);
  const l=last();
  document.getElementById('lg-'+p.id).innerHTML=ks.map((k,idx)=>
    `<span><span class="sw" style="background:${COLORS[idx%COLORS.length]}"></span>${k===('yaw')?'yaw (own scale)':k} <b>${l[k]??'—'}</b></span>`).join('');
}
function drawAll(){
  ensure();
  PANELS.forEach(drawPanel);
  const l=last();
  if(l){
    const ks=keys();
    document.getElementById('devs').textContent =
      ks.filter(k=>k[0]==='s').length+' servos, '+
      ks.filter(k=>k[0]==='m').length+' motors, '+
      ks.filter(k=>k[0]==='d').length+' distance, imu — '+
      (data.samples.length/RATE).toFixed(0)+' s buffered';
  }
}
function load(){ fetch('/data').then(r=>r.json()).then(j=>{data=j;drawAll();}).catch(()=>{}); }
setInterval(load,350); load();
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
                payload = {"samples": list(buf), "marks": list(marks),
                           "devices": {k: sorted(v) for k, v in devices.items()},
                           "log": LOGPATH}
            self._send(200, json.dumps(payload).encode())
        elif u.path == "/mark":
            name = (parse_qs(u.query).get("name") or ["mark"])[0]
            with lock:
                marks.append({"t": now(), "name": name})
            self._send(200, b'{"ok":true}')
        else:
            self._send(404, b'{"error":"no route"}')


if __name__ == "__main__":
    threading.Thread(target=poller, daemon=True).start()
    print("log:", LOGPATH)
    print("serving on http://localhost:%d/" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
