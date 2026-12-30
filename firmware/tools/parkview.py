#!/usr/bin/env python3
"""Parking view: the camera page's live picture with what the parking helper sees drawn on it
(OpenCV): the blue tape box, borgE (tracked), an arrow to the box, a status line, the
planner's overlay from autopark.py, borgE's sensor readings drawn on it, and a panel on the
right with what its program is doing (from livestate.py's file, written by the USB tools). Serves http://127.0.0.1:8766/ (or $BORGE_PARKVIEW_PORT).

  python3 firmware/tools/parkview.py --tag-height-cm H [--tag-cm 5]   # borgE wears its AprilTag
  python3 firmware/tools/parkview.py X Y W H                          # no tag: box around borgE

borgE is found by its AprilTag (maketag.py prints it) from any camera angle, anywhere in the
picture: position, which way it faces, and the floor point under the tag (needs the tag's
height above the floor, --tag-height-cm, and its printed size, --tag-cm). When the tag is
hidden for a moment a template tracker, re-aimed at every tag sighting, carries on.

Endpoints: / (page), /stream (MJPEG), /frame.jpg (drawn), /raw.jpg (camera), /state (JSON:
P = borgE's floor point, h = heading deg or null, src = "tag"/"tracker", box, score, time);
POST /note (text), POST /seed ("x y w h": re-aim the tracker), POST /overlay (JSON from
autopark.py). Needs opencv-python-headless and numpy.
"""
import argparse, os, sys, json, threading, time, urllib.request, http.server, socketserver
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import parkvision as detect  # noqa: E402
import livestate  # noqa: E402
CAM = os.environ.get("BORGE_CAMERA_URL", "http://127.0.0.1:8765").rstrip("/")
PORT = int(os.environ.get("BORGE_PARKVIEW_PORT", "8766"))
ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("seed", nargs="*", type=int, help="X Y W H: starting box around borgE (only without the tag)")
ap.add_argument("--tag-cm", type=float, default=float(os.environ.get("BORGE_TAG_CM", "5")), help="printed tag size (black square), cm")
ap.add_argument("--tag-height-cm", type=float, default=float(os.environ["BORGE_TAG_HEIGHT_CM"]) if os.environ.get("BORGE_TAG_HEIGHT_CM") else None,
                help="tag's height above the floor, cm (measured on borgE)")
ap.add_argument("--hfov", type=float, default=70.0, help="camera's horizontal field of view, deg (estimate)")
A = ap.parse_args()
if A.seed and len(A.seed) != 4: raise SystemExit("seed is X Y W H")
state = {"jpg": None, "note": "watching", "seed": tuple(A.seed) if A.seed else None}
lock = threading.Lock()

def frames():
    """Fresh pictures from the camera page, one GET /frame.jpg each (a long MJPEG stream hung
    for good when the camera page turned the camera off for the lens cover). None = no picture
    (camera off or page down)."""
    while True:
        try:
            with urllib.request.urlopen(CAM + "/frame.jpg", timeout=3) as r:
                yield r.read()
        except Exception:          # noqa: BLE001 - 503 while the camera is off, or page down
            yield None
            time.sleep(1)

def off_picture(note):
    img = np.full((480, 640, 3), 30, np.uint8)
    cv2.putText(img, "camera off", (210, 220), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 200, 255), 2, cv2.LINE_AA)
    cv2.putText(img, "(lens cover closed, or camera page not running)", (95, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
    return img

def clip_box(b, W, H):
    x, y, w, h = (int(round(v)) for v in b)
    w, h = max(8, min(w, W)), max(8, min(h, H))
    return (min(max(0, x), W - w), min(max(0, y), H - h), w, h)

def worker():
    tr = None; last = 0; up = None; n_up = 0; off = None; last_tag = 0.0
    while True:
        try:
            for jpg in frames():
                now = time.time()
                if now - last < 0.1: time.sleep(0.1 - (now - last))
                last = time.time()
                img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR) if jpg else None
                if img is None:
                    lp = livestate.path()
                    try: live = json.loads(lp.read_text()) if lp else None
                    except (OSError, ValueError): live = None
                    out = detect.draw_live(off_picture(""), None, live)
                    ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    with lock: state["jpg"] = enc.tobytes(); state["t"] = time.time()
                    continue
                g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); H, W = g.shape
                with lock: seed = state.pop("newseed", None); note = state["note"]
                if seed or (tr is None and state["seed"]): tr = detect.Tracker(g, clip_box(seed or state["seed"], W, H))
                K = detect.camera_matrix(W, H, A.hfov)
                t = detect.find_tag(img, A.tag_cm, A.tag_height_cm or 0.0, K, up_hint=up,
                                    floor_up=up if n_up >= 10 else None)
                P = hd = None; src = None; box = None; s = 0.0
                if t:
                    if t["up"] is not None and t["err"] is not None and t["err"] < 2.0 and t["size"] > 20:
                        up = t["up"] if up is None else (0.95 * up + 0.05 * t["up"]) / np.linalg.norm(0.95 * up + 0.05 * t["up"])
                        n_up += 1
                    side = 2.6 * t["size"]; c = t["c"]
                    box = clip_box((c[0] - side / 2, c[1] - side * 0.35, side, side * 1.1), W, H)
                    tr = detect.Tracker(g, box)               # re-aim the fallback at every sighting
                    P, hd, src, s, last_tag = t["ground"], t["h"], "tag", 1.0, now
                    off = np.asarray(P) - np.array([box[0] + box[2] / 2, box[1] + box[3] / 2])
                elif tr is not None:
                    box, s = tr.update(g)
                    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
                    P = (np.array([cx, cy]) + off) if off is not None else np.array([cx, box[1] + box[3] - 8.0])
                    src = "tracker"
                tape, _ = detect.find_tape(img)
                with lock: ov = state.get("overlay")
                out = detect.draw(img, tape, box, s, note)
                if t:
                    detect.draw_tag(out, t)
                    if A.tag_height_cm is None:
                        detect._txt(out, "tag height not set (--tag-height-cm): floor point = tag", (6, 44), (0, 200, 255), 0.45)
                if ov: detect.draw_plan(out, ov)
                lp = livestate.path()
                try: live = json.loads(lp.read_text()) if lp else None
                except (OSError, ValueError): live = None
                out = detect.draw_live(out, [int(v) for v in box] if box else None, live)
                ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 80])
                with lock:
                    state.update(jpg=enc.tobytes(), raw=jpg, t=now, score=float(s), src=src,
                                 box=[int(v) for v in box] if box else None,
                                 P=[round(float(v), 1) for v in P] if P is not None else None,
                                 h=round(float(hd), 1) if hd is not None else None,
                                 tag_age=round(now - last_tag, 1) if last_tag else None)
        except Exception as ex:
            print("stream:", ex, flush=True); time.sleep(1)

PAGE = b"""<!doctype html><title>borgE - parking view</title><body style="margin:0;background:#111;color:#ddd;font-family:sans-serif">
<p style="margin:6px">What the parking helper sees (OpenCV): <span style="color:#0cf">cyan = tape box</span>, <span style="color:#0d0">green = borgE</span>, <span style="color:#f0f">pink = way to the box</span>, <span style="color:#ff0">yellow X = target</span>, white = line-up point and plan, <span style="color:#f80">orange = where it thinks the front points</span></p>
<p style="margin:6px">On borgE: eye and floor readings in inches (<span style="color:#0d0">green = clear</span>, <span style="color:#f33">red = near</span>, <span style="color:#ff0">yellow = ghost range</span>), blue arrows = tracks. Right: what borgE's program is doing, from its own readings over USB.</p>
<img id="v" src="/frame.jpg" style="width:100%;max-width:1300px">
<p id="t" style="margin:6px;color:#888"></p>
<script>
// a fresh picture every second (the MJPEG stream stalled in some browsers)
const v = document.getElementById("v"), t = document.getElementById("t");
setInterval(() => {
  const n = new Image();
  n.onload = () => { v.src = n.src; t.textContent = "updated " + new Date().toLocaleTimeString(); };
  n.src = "/frame.jpg?t=" + Date.now();
}, 1000);
</script></body>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/":
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE); return
        if self.path.split("?")[0] == "/frame.jpg":
            with lock: j = state["jpg"]
            self.send_response(200 if j else 503); self.send_header("Content-Type", "image/jpeg"); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(j or b""); return
        if self.path == "/raw.jpg":
            with lock: j = state.get("raw")
            self.send_response(200 if j else 503); self.send_header("Content-Type", "image/jpeg"); self.end_headers(); self.wfile.write(j or b""); return
        if self.path == "/state":
            with lock: d = {k: state.get(k) for k in ("P", "h", "src", "tag_age", "box", "score", "t")}
            b = json.dumps(d).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b); return
        if self.path == "/stream":
            self.send_response(200); self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f"); self.end_headers()
            try:
                while True:
                    with lock: j = state["jpg"]
                    if j: self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\n\r\n" + j + b"\r\n")
                    time.sleep(0.1)
            except Exception: return
        self.send_response(404); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); raw = self.rfile.read(min(n, 20000)); body = raw.decode("utf-8", "replace")[:120]
        with lock:
            if self.path == "/note": state["note"] = body
            elif self.path == "/overlay":
                try: state["overlay"] = json.loads(raw) or None
                except ValueError: pass
            elif self.path == "/seed": state["newseed"] = tuple(int(v) for v in body.split()[:4])
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True
threading.Thread(target=worker, daemon=True).start()
print(f"parkview: http://127.0.0.1:{PORT}/", flush=True)
S(("127.0.0.1", PORT), H).serve_forever()
