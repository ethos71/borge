#!/usr/bin/env python3
"""borgE camera page: live view of a USB webcam, Take picture, Start/Stop
recording, on this laptop only.

  python3 firmware/tools/camview.py [--device /dev/video0] [--mic <pulse source>] [--port 8765]

Open http://127.0.0.1:8765/ in a browser. It listens on 127.0.0.1 only.
Pictures and videos are saved to --out / $BORGE_CAMERA_DIR (default
~/borge-camera), outside the repo: raw pictures of a room never go on GitHub.

Endpoints (the page uses them; so can a script or an agent):
  GET  /             the page
  GET  /stream       live MJPEG
  GET  /frame.jpg    the latest frame
  POST /snap         save the latest frame      -> {"file": ...}
  POST /rec/start    start recording            -> {"file": ...}
  POST /rec/stop     stop and finish the file   -> {"file": ..., "seconds": ...}
  GET  /status       {"recording", "file", "seconds", "recent": [...]}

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
        return {"recording": on, "file": f if on else None,
                "seconds": round(self.clock() - t0, 1) if on else 0, "recent": recent}


def read_camera(cam, device, popen=subprocess.Popen):
    """Feed frames from the webcam (through ffmpeg) into cam until it ends."""
    p = popen(grab_cmd(device), stdout=subprocess.PIPE)
    buf = b""
    while True:
        chunk = p.stdout.read(65536)
        if not chunk:
            print("camera stream ended (is the device right? is it in use?)",
                  file=sys.stderr, flush=True)
            return
        frames, buf = camlib.split_jpegs(buf + chunk)
        for f in frames:
            cam.feed(f)


PAGE = b"""<!doctype html><html><head><title>borgE camera</title><meta charset="utf-8">
<style>
body{margin:0;background:#111;color:#ddd;font:16px sans-serif;text-align:center}
img{max-width:100vw;max-height:78vh;display:block;margin:6px auto}
button{font-size:20px;padding:10px 22px;margin:4px 8px;border-radius:8px;border:0;cursor:pointer}
#snap{background:#3a6} #rec{background:#c33;color:#fff} #rec.on{background:#600}
#st{margin:4px} #recent{font-size:13px;color:#999}
</style></head><body>
<div>borgE camera (live; files are saved on this laptop)</div>
<img src="/stream">
<button id="snap">Take picture</button><button id="rec">Start recording</button>
<div id="st"></div><div id="recent"></div>
<script>
const st=document.getElementById('st'), rb=document.getElementById('rec'), rc=document.getElementById('recent');
async function post(p){const r=await fetch(p,{method:'POST'});return r.json();}
document.getElementById('snap').onclick=async()=>{const j=await post('/snap');st.textContent=j.file?('Saved '+j.file.split('/').pop()):j.error;refresh();};
rb.onclick=async()=>{const s=await (await fetch('/status')).json();
  const j=await post(s.recording?'/rec/stop':'/rec/start');
  st.textContent=s.recording?('Saved '+(j.file||'').split('/').pop()+' ('+j.seconds+' s)'):'Recording...';refresh();};
async function refresh(){const s=await (await fetch('/status')).json();
  rb.textContent=s.recording?('Stop recording ('+s.seconds+' s)'):'Start recording';
  rb.className=s.recording?'on':''; rc.textContent='Recent: '+s.recent.join('  ');}
setInterval(refresh,1000); refresh();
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
            routes = {"/snap": cam.snap, "/rec/start": cam.rec_start, "/rec/stop": cam.rec_stop}
            if self.path not in routes:
                return self.send_error(404)
            self.send_json(routes[self.path]())

        def do_GET(self):
            if self.path == "/":
                return self.send_body(PAGE, "text/html; charset=utf-8")
            if self.path == "/status":
                return self.send_json(cam.status())
            if self.path == "/frame.jpg":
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
    ap.add_argument("--out", help="where files go (default $BORGE_CAMERA_DIR or ~/borge-camera)")
    a = ap.parse_args(argv)
    cam = Camera(camlib.camera_dir(a.out), a.mic)
    threading.Thread(target=read_camera, args=(cam, a.device), daemon=True).start()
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
