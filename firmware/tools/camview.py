#!/usr/bin/env python3
"""borgE camera page: live view of a USB webcam, Take picture, Start/Stop
recording, on this laptop only.

  python3 firmware/tools/camview.py [--device /dev/video0] [--mic <pulse source>] [--port 8765]

Open http://127.0.0.1:8765/ in a browser. It listens on 127.0.0.1 only.
Pictures and videos are saved to --out / $BORGE_CAMERA_DIR (default
~/borge/camera), outside the repo: raw pictures of a room never go on GitHub.

Endpoints (the page uses them; so can a script or an agent):
  GET  /             the page
  GET  /stream       live MJPEG
  GET  /frame.jpg    the latest frame
  POST /snap         save the latest frame      -> {"file": ...}
  POST /rec/start    start recording            -> {"file": ...}
  POST /rec/stop     stop and finish the file   -> {"file": ..., "seconds": ...}
  POST /camera/stop  camera off (webcam released) until /camera/start
  POST /camera/start camera on
  GET  /status       {"camera", "off_reason", "recording", "file", "seconds", "recent": [...]}

Lens cover: when the picture is uniform black for 3 s (the webcam's cover closed) the camera
turns off by itself: recording finished, webcam released. While the cover is closed it opens
the webcam for about a second every 3 s, and turns back on when the cover is open.

Needs ffmpeg on PATH. The camera is read as MJPEG (most USB webcams offer it:
`ffmpeg -f v4l2 -list_formats all -i /dev/video0`). Sound is recorded only with
--mic (a PulseAudio/PipeWire source name: `pactl list short sources`); the
device can also come from $BORGE_CAMERA_DEVICE and the mic from
$BORGE_CAMERA_MIC, so no machine-specific name has to be written in a file.
"""
import argparse
import http.server
import json
import os
import signal
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camlib  # noqa: E402

try:
    from PIL import Image
except ImportError:          # pragma: no cover - no cover detection without Pillow
    Image = None

# Lens cover (same rule as Dominick's vi camera app, bin/camera-app.py): a covered lens is
# uniform black, so the test is low VARIATION and dark, not darkness alone (a dim room still
# has structure). vi measured covered = mean 2.6/7.6, std 2.2/1.7; a dim room = mean 21.8,
# std 33.1. borgE's webcam with the cover closed read mean 0.0, std 0.0 (2026-12-30).
DARK_MEAN, DARK_STD, DARK_HITS = 15.0, 6.0, 3     # 3 one-second samples in a row
PROBE_S, PROBE_FRAMES = 3.0, 20                   # cover closed: look again every 3 s


def covered(jpg):
    """True if this JPEG looks like a closed lens cover (uniform black)."""
    if Image is None or not jpg:
        return False
    import io
    try:
        im = Image.open(io.BytesIO(jpg))
        im.draft("L", (160, 120))
        g = im.convert("L").resize((80, 60))
    except Exception:            # noqa: BLE001 - a broken frame is not a cover
        return False
    from PIL import ImageStat
    st = ImageStat.Stat(g)
    return st.mean[0] < DARK_MEAN and st.stddev[0] < DARK_STD


def stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def grab_cmd(device, size="640x480", fps=15):
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "v4l2",
            "-input_format", "mjpeg", "-video_size", size, "-framerate", str(fps),
            "-i", device, "-c:v", "copy", "-f", "mjpeg", "pipe:1"]


def record_cmd(out_file, mic=None):
    """ffmpeg reading JPEG frames on stdin (and the mic, if any) into an mp4."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "mjpeg", "-use_wallclock_as_timestamps", "1", "-i", "pipe:0"]
    if mic:
        cmd += ["-f", "pulse", "-i", mic]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-fps_mode", "vfr"]
    if mic:
        cmd += ["-c:a", "aac", "-b:a", "96k", "-shortest"]
    return cmd + [str(out_file)]


class Camera:
    """Latest frame, snapshots and recording. Frames come in through feed(),
    from the ffmpeg reader thread or from a test."""

    def __init__(self, out_dir, mic=None, popen=subprocess.Popen, clock=time.time):
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.mic = mic
        self.popen = popen
        self.clock = clock
        self.cond = threading.Condition()
        self.jpg = None
        self.lock = threading.Lock()
        self.proc = None
        self.file = None
        self.t0 = 0.0
        self.on = True           # camera wanted on
        self.reason = None       # why it is off: "cover closed" or "stopped"

    def feed(self, jpg):
        with self.cond:
            self.jpg = jpg
            self.cond.notify_all()
        with self.lock:
            p = self.proc
            if p and p.poll() is None:
                try:
                    p.stdin.write(jpg)
                except (BrokenPipeError, ValueError, OSError):
                    pass

    def latest(self, wait=0.0):
        with self.cond:
            if wait:
                self.cond.wait(timeout=wait)
            return self.jpg

    def snap(self):
        jpg = self.latest()
        if not jpg:
            return {"error": "no frame yet"}
        now = self.clock()
        f = self.out / f"borge-{stamp()}-{int(now * 1000) % 1000:03d}.jpg"
        f.write_bytes(jpg)
        return {"file": str(f)}

    def turn_off(self, reason):
        """Camera off: recording finished, last picture dropped, webcam released by the
        reader loop. "cover closed" comes back on by itself when the cover opens; "stopped"
        only with Start (POST /camera/start)."""
        with self.cond:
            self.on, self.reason, self.jpg = False, reason, None
            self.cond.notify_all()
        out = self.rec_stop() if self.recording() else {}
        print(time.strftime("%H:%M:%S"), "camera off:", reason, flush=True)
        return {"camera": "off", "reason": reason, **({"saved": out.get("file")} if out.get("file") else {})}

    def turn_on(self, why="started"):
        with self.cond:
            was = self.on
            self.on, self.reason = True, None
        if not was:
            print(time.strftime("%H:%M:%S"), "camera on:", why, flush=True)
        return {"camera": "on"}

    def recording(self):
        return bool(self.proc and self.proc.poll() is None)

    def rec_start(self):
        with self.lock:
            if self.recording():
                return {"file": self.file, "note": "already recording"}
            f = str(self.out / f"borge-{stamp()}.mp4")
            self.proc = self.popen(record_cmd(f, self.mic), stdin=subprocess.PIPE)
            self.file, self.t0 = f, self.clock()
            return {"file": f}

    def rec_stop(self):
        with self.lock:
            p, f, t0 = self.proc, self.file, self.t0
            self.proc = None
        if not p:
            return {"note": "not recording"}
        try:
            p.stdin.close()                 # video ends; -shortest ends the sound with it
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.send_signal(signal.SIGINT)    # ffmpeg finishes the file cleanly on Ctrl-C
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        return {"file": f, "seconds": round(self.clock() - t0, 1)}

    def status(self):
        with self.lock:
            on = self.recording()
            f, t0 = self.file, self.t0
        recent = sorted((p.name for p in self.out.iterdir() if p.suffix in (".jpg", ".mp4")),
                        reverse=True)[:8]
        return {"camera": "on" if self.on else "off", "off_reason": self.reason,
                "recording": on, "file": f if on else None,
                "seconds": round(self.clock() - t0, 1) if on else 0, "recent": recent}


def reap(p):
    """Stop ffmpeg for real: close its pipe first (else it can block writing and never act on
    SIGTERM, keeping the webcam busy - seen in vi's camera app), then terminate/kill."""
    for f in (p.stdout, p.stderr):
        try:
            if f:
                f.close()
        except Exception:        # noqa: BLE001
            pass
    try:
        p.terminate()
        p.wait(timeout=3)
    except Exception:            # noqa: BLE001
        try:
            p.kill()
            p.wait(timeout=3)
        except Exception:        # noqa: BLE001
            pass


def read_camera(cam, device, popen=subprocess.Popen, clock=time.monotonic):
    """Feed frames from the webcam into cam until the camera is turned off or the stream
    ends. A closed lens cover (DARK_HITS one-second samples in a row) turns it off."""
    p = popen(grab_cmd(device), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)   # ffmpeg moans "broken pipe" when stopped
    buf, dark, last = b"", 0, 0.0
    try:
        while cam.on:
            chunk = p.stdout.read(65536)
            if not chunk:
                print("camera stream ended (is the device right? is it in use?)",
                      file=sys.stderr, flush=True)
                return False
            frames, buf = camlib.split_jpegs(buf + chunk)
            for f in frames:
                cam.feed(f)
            if frames and clock() - last >= 1.0:
                last = clock()
                dark = dark + 1 if covered(frames[-1]) else 0
                if dark >= DARK_HITS:
                    cam.turn_off("cover closed")
        return True
    finally:
        reap(p)


def cover_open(device, popen=subprocess.Popen):
    """Open the webcam for about a second (PROBE_FRAMES frames) and say if any frame is not
    covered. The webcam is released again straight away."""
    cmd = grab_cmd(device)
    cmd[cmd.index("pipe:1"):cmd.index("pipe:1")] = ["-frames:v", str(PROBE_FRAMES)]
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        data = p.stdout.read()
    finally:
        reap(p)
    frames, _ = camlib.split_jpegs(data)
    return any(not covered(f) for f in frames)


def camera_loop(cam, device, popen=subprocess.Popen, sleep=time.sleep, loops=None):
    """Run the webcam while cam.on; while off because the cover is closed, look every
    PROBE_S seconds and turn it back on when the cover opens."""
    n = 0
    while loops is None or n < loops:
        n += 1
        if cam.on:
            if not read_camera(cam, device, popen):
                sleep(2.0)                       # stream broke: try again
        elif cam.reason == "cover closed":
            if cover_open(device, popen):
                cam.turn_on("cover opened")
            else:
                sleep(PROBE_S)
        else:
            sleep(0.5)                           # stopped with the button


PAGE = b"""<!doctype html><html><head><title>borgE camera</title><meta charset="utf-8">
<style>
body{margin:0;background:#111;color:#ddd;font:16px sans-serif;text-align:center}
img{max-width:100vw;max-height:78vh;display:block;margin:6px auto}
button{font-size:20px;padding:10px 22px;margin:4px 8px;border-radius:8px;border:0;cursor:pointer}
#snap{background:#3a6} #rec{background:#c33;color:#fff} #rec.on{background:#600} #cam{background:#46a;color:#fff}
#st{margin:4px} #recent{font-size:13px;color:#999}
</style></head><body>
<div>borgE camera (live; files are saved on this laptop)</div>
<img id="v" src="/frame.jpg">
<button id="snap">Take picture</button><button id="rec">Start recording</button><button id="cam">Stop camera</button>
<div id="st"></div><div id="recent"></div>
<script>
const st=document.getElementById('st'), rb=document.getElementById('rec'), rc=document.getElementById('recent'), cb=document.getElementById('cam');
let camOn=true;
cb.onclick=async()=>{await post(camOn?'/camera/stop':'/camera/start'); setTimeout(()=>location.reload(),1500);};
async function post(p){const r=await fetch(p,{method:'POST'});return r.json();}
document.getElementById('snap').onclick=async()=>{const j=await post('/snap');st.textContent=j.file?('Saved '+j.file.split('/').pop()):j.error;refresh();};
rb.onclick=async()=>{const s=await (await fetch('/status')).json();
  const j=await post(s.recording?'/rec/stop':'/rec/start');
  st.textContent=s.recording?('Saved '+(j.file||'').split('/').pop()+' ('+j.seconds+' s)'):'Recording...';refresh();};
async function refresh(){const s=await (await fetch('/status')).json();
  rb.textContent=s.recording?('Stop recording ('+s.seconds+' s)'):'Start recording';
  rb.className=s.recording?'on':''; rc.textContent='Recent: '+s.recent.join('  ');
  camOn=s.camera==='on'; cb.textContent=camOn?'Stop camera':'Start camera';
  const v=document.getElementById('v'); v.style.opacity=camOn?1:0.15;
  if(!camOn) st.textContent=s.off_reason==='cover closed'?'Camera off: cover closed. It comes back on when you open the cover.':'Camera off. Press Start camera.';}
setInterval(refresh,1000); refresh();
// a fresh picture 5 times a second (a long /stream hangs in the browser when the camera turns off)
const v=document.getElementById('v'); let busy=false;
setInterval(()=>{ if(busy||!camOn) return; busy=true; const n=new Image();
  n.onload=()=>{v.src=n.src;busy=false;}; n.onerror=()=>{busy=false;}; n.src='/frame.jpg?t='+Date.now(); },200);
</script></body></html>"""


def make_handler(cam):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send_body(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send_body(json.dumps(obj).encode(), "application/json", code)

        def do_POST(self):
            routes = {"/snap": cam.snap, "/rec/start": cam.rec_start, "/rec/stop": cam.rec_stop,
                      "/camera/start": cam.turn_on, "/camera/stop": lambda: cam.turn_off("stopped")}
            if self.path not in routes:
                return self.send_error(404)
            self.send_json(routes[self.path]())

        def do_GET(self):
            if self.path == "/":
                return self.send_body(PAGE, "text/html; charset=utf-8")
            if self.path == "/status":
                return self.send_json(cam.status())
            if self.path.split("?")[0] == "/frame.jpg":
                jpg = cam.latest()
                if not jpg:
                    return self.send_json({"error": "no frame yet"}, 503)
                return self.send_body(jpg, "image/jpeg")
            if self.path != "/stream":
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    jpg = cam.latest(wait=2)
                    if jpg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(cam, port, host="127.0.0.1"):
    return Server((host, port), make_handler(cam))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="See firmware/tools/README.md.")
    ap.add_argument("--device", default=os.environ.get("BORGE_CAMERA_DEVICE", "/dev/video0"))
    ap.add_argument("--mic", default=os.environ.get("BORGE_CAMERA_MIC") or None,
                    help="PulseAudio source to record sound from (default: no sound)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--out", help="where files go (default $BORGE_CAMERA_DIR or ~/borge/camera)")
    a = ap.parse_args(argv)
    cam = Camera(camlib.camera_dir(a.out), a.mic)
    threading.Thread(target=camera_loop, args=(cam, a.device), daemon=True).start()
    srv = serve(cam, a.port)
    print(f"camera page: http://127.0.0.1:{a.port}/  saving to {cam.out}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cam.rec_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
