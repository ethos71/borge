"""Shared camera helpers: split an MJPEG byte stream into JPEG frames, talk to the
camera page (camview.py) over HTTP, and make side-by-side comparison pictures.

The camera page listens on this laptop only. Its address comes from
$BORGE_CAMERA_URL (default http://127.0.0.1:8765); pictures and videos go to
$BORGE_CAMERA_DIR (default ~/borge-camera), outside every repo, because raw
pictures of the room never go on GitHub.
"""
import json
import os
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8765"
SOI, EOI = b"\xff\xd8", b"\xff\xd9"


def camera_url(arg=None):
    return (arg or os.environ.get("BORGE_CAMERA_URL") or DEFAULT_URL).rstrip("/")


def camera_dir(arg=None):
    return Path(arg or os.environ.get("BORGE_CAMERA_DIR") or "~/borge-camera").expanduser()


def split_jpegs(buf):
    """Cut complete JPEG frames (FFD8 ... FFD9) out of `buf`.
    Returns (frames, rest): rest is the unfinished tail to keep for the next read.
    Bytes before a frame's start marker are dropped."""
    frames = []
    while True:
        s = buf.find(SOI)
        if s < 0:
            # keep a trailing 0xFF: it may be the first half of the next marker
            return frames, buf[-1:] if buf.endswith(b"\xff") else b""
        e = buf.find(EOI, s + 2)
        if e < 0:
            return frames, buf[s:]
        frames.append(buf[s:e + 2])
        buf = buf[e + 2:]


def http_json(url, method="GET", timeout=10):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def snap(base=None, timeout=10):
    """Ask the camera page to save the current frame; returns the file path."""
    j = http_json(camera_url(base) + "/snap", "POST", timeout)
    if "file" not in j:
        raise RuntimeError(f"camera page: {j.get('error', j)}")
    return j["file"]


def status(base=None, timeout=3):
    return http_json(camera_url(base) + "/status", "GET", timeout)


def rec_stop(base=None, timeout=20):
    return http_json(camera_url(base) + "/rec/stop", "POST", timeout)


def mjpeg_frames(base=None, timeout=10, chunk=32768):
    """Yield JPEG frames from the camera page's /stream."""
    with urllib.request.urlopen(camera_url(base) + "/stream", timeout=timeout) as r:
        buf = b""
        while True:
            data = r.read1(chunk)      # what has arrived; read() would wait for `chunk` bytes
            if not data:
                return
            frames, buf = split_jpegs(buf + data)
            yield from frames


def side_by_side(left, right, out, marks=None, labels=("baseline", "now")):
    """Save `left | right` as one picture (both resized to the left one's size).
    marks: optional list of (panel, x, y, colour) crosshairs in each picture's
    own pixel coordinates (panel 0 = left, 1 = right)."""
    from PIL import Image, ImageDraw

    with Image.open(left) as f:
        a = f.convert("RGB")
    with Image.open(right) as f:
        b = f.convert("RGB")
    w, h = a.size
    sx, sy = w / b.size[0], h / b.size[1]
    b = b.resize((w, h))
    c = Image.new("RGB", (w * 2, h))
    c.paste(a, (0, 0))
    c.paste(b, (w, 0))
    d = ImageDraw.Draw(c)
    for i, text in enumerate(labels):
        d.text((i * w + 6, 4), text, fill=(255, 255, 0))
    for panel, x, y, colour in marks or []:
        if panel == 1:
            x, y = x * sx, y * sy
        x += panel * w
        r = max(6, w // 60)
        d.line((x - r, y, x + r, y), fill=colour, width=2)
        d.line((x, y - r, x, y + r), fill=colour, width=2)
        d.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=2)
    c.save(out)
    return out
