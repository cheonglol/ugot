"""Turn a recorded telemetry CSV into one self-contained HTML page.

    .venv/bin/python scripts/report.py runs/telemetry-20261208-175428.csv

Writes docs/telemetry-<stamp>.html: the same chart as the live server, but
frozen, with a legend and the attitude range printed. No network, no scripts
from anywhere else, so it opens from the repo years later.
"""

import csv
import json
import os
import sys
import time

SRC = sys.argv[1]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTD = os.path.join(HERE, "docs")
os.makedirs(OUTD, exist_ok=True)

rows = []
if SRC.endswith(".jsonl"):
    with open(SRC) as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
else:
    with open(SRC) as f:
        for r in csv.DictReader(f):
            rows.append(r)

if not rows:
    raise SystemExit("empty csv")

step = max(1, len(rows) // 240)
rows = rows[::step]

def col(name):
    out = []
    for r in rows:
        v = r.get(name, "")
        try:
            out.append(round(float(v), 2))
        except (TypeError, ValueError):
            out.append(None)
    return out

d = {
    "t": col("t"),
    "p": col("pitch"),
    "r": col("roll"),
    "y": col("yaw"),
    "s53": col("s53"),
    "s54": col("s54"),
}
lo = min(v for v in d["p"] if v is not None)
hi = max(v for v in d["p"] if v is not None)
name = "telemetry-%s.html" % time.strftime("%Y%m%d-%H%M%S")
path = os.path.join(OUTD, name)

html = """<!doctype html><html><head><meta charset="utf-8"><title>UGOT telemetry</title>
<style>
 body{font:13px/1.5 system-ui,sans-serif;margin:0;padding:18px;background:#fff;color:#111}
 h1{font-size:15px;font-weight:600;margin:0 0 2px}
 .sub{color:#666;margin-bottom:12px}
 canvas{width:100%;height:240px;display:block;border:1px solid #e3e3e3;border-radius:6px}
 .row{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:#555;margin:8px 0 16px}
 .sw{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px;vertical-align:middle}
 table{border-collapse:collapse;font-size:12px}
 th,td{border-bottom:1px solid #e8e8e8;padding:4px 10px;text-align:left}
 td{font-variant-numeric:tabular-nums}
 .empty{color:#999}
</style></head><body>
<h1>UGOT_0638 telemetry</h1>
<div class="sub">%SOURCE% &middot; %N% samples plotted &middot; pitch range %LO% to %HI% degrees</div>
<canvas id="att"></canvas>
<div class="row">
  <span><span class="sw" style="background:#4ea1ff"></span>pitch, left axis</span>
  <span><span class="sw" style="background:#ff9f40"></span>roll, left axis</span>
  <span><span class="sw" style="background:#43d17a"></span>yaw, dashed, own scale</span>
</div>
<canvas id="jt"></canvas>
<div class="row">
  <span><span class="sw" style="background:#e35d6a"></span>servo 53, own scale</span>
  <span><span class="sw" style="background:#b07cff"></span>servo 54, own scale</span>
</div>
<script>
const D=%DATA%;
function panel(id,h,series,lo,hi){
 const c=document.getElementById(id); c.style.height=h+'px';
 c.width=c.clientWidth*devicePixelRatio; c.height=h*devicePixelRatio;
 const x=c.getContext('2d'); x.scale(devicePixelRatio,devicePixelRatio);
 const W=c.clientWidth,H=h, n=D.t.length;
 x.clearRect(0,0,W,H);
 x.strokeStyle='#eee'; x.lineWidth=1;
 for(let i=0;i<=5;i++){const y=6+(H-16)*i/5;x.beginPath();x.moveTo(0,y);x.lineTo(W,y);x.stroke();
   x.fillStyle='#999';x.font='11px system-ui';x.fillText((hi-(hi-lo)*i/5).toFixed(0)+'\\u00b0',3,y-2);}
 const Y=v=>6+(H-16)*(1-(v-lo)/(hi-lo));
 series.forEach(([key,col,dash])=>{
   x.strokeStyle=col;x.lineWidth=1.6;x.setLineDash(dash||[]);x.beginPath();
   D[key].forEach((v,i)=>{ if(v==null)return; const px=i/(n-1)*W, py=Y(v); i?x.lineTo(px,py):x.moveTo(px,py);});
   x.stroke(); x.setLineDash([]);
 });
}
panel('att',240,[['p','#4ea1ff'],['r','#ff9f40'],['y','#43d17a',[3,3]]],%LO%,%HI%);
panel('jt',150,[['s53','#e35d6a'],['s54','#b07cff']],40,115);
</script></body></html>"""

html = (html.replace("%DATA%", json.dumps(d))
            .replace("%SOURCE%", os.path.basename(SRC))
            .replace("%N%", str(len(rows)))
            .replace("%LO%", str(lo)).replace("%HI%", str(hi)))

with open(path, "w") as f:
    f.write(html)
print("wrote", path)
