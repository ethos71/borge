#!/usr/bin/env python3
"""Stop the camera page's recording when the picture goes dark: closing the
webcam's privacy cover (or a hand over the lens) for --hold seconds ends the
recording, so the person beside the robot can stop it without the laptop.

  python3 firmware/tools/darkwatch.py [--dark 25] [--hold 2] [--camera-url URL]

Runs until Ctrl-C; prints each stop. Reads frames from the camera page only
(camview.py). Brightness is the mean grey level 0..255 of a 64x48 copy.
"""
import argparse
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camlib  # noqa: E402


def brightness(jpg):
    from PIL import Image
    im = Image.open(io.BytesIO(jpg)).convert("L").resize((64, 48))
    data = im.tobytes()
    return sum(data) / len(data)


class DarkWatch:
    """feed(brightness, now) -> True when the picture has been dark for `hold`
    seconds (once per dark spell)."""

    def __init__(self, dark=25.0, hold=2.0):
        self.dark, self.hold = dark, hold
        self.since = None
        self.fired = False

    def feed(self, level, now):
        if level >= self.dark:
            self.since, self.fired = None, False
            return False
        if self.since is None:
            self.since = now
        if not self.fired and now - self.since >= self.hold:
            self.fired = True
            return True
        return False


def watch(frames, watcher, is_recording, stop, every=0.25, clock=time.time, log=print):
    """Check one frame every `every` seconds; stop the recording on a dark spell."""
    last = 0.0
    for jpg in frames:
        now = clock()
        if now - last < every:
            continue
        last = now
        level = brightness(jpg)
        if watcher.feed(level, now):
            if is_recording():
                log(time.strftime("%H:%M:%S"), f"dark ({level:.0f}) -> stopped", stop())
            else:
                watcher.fired = False       # not recording: keep watching this spell


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dark", type=float, default=25.0, help="mean brightness under this = dark")
    ap.add_argument("--hold", type=float, default=2.0, help="seconds dark before stopping")
    ap.add_argument("--camera-url")
    a = ap.parse_args(argv)
    url = camlib.camera_url(a.camera_url)
    print("darkwatch running on", url, flush=True)
    w = DarkWatch(a.dark, a.hold)
    log = lambda *x: print(*x, flush=True)   # noqa: E731
    while True:
        try:
            watch(camlib.mjpeg_frames(url), w,
                  lambda: camlib.status(url)["recording"], lambda: camlib.rec_stop(url), log=log)
        except KeyboardInterrupt:
            return 0
        except Exception as ex:      # noqa: BLE001 — page restarted, network blip: retry
            log(time.strftime("%H:%M:%S"), "reconnect:", ex)
            time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
