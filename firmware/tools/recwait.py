#!/usr/bin/env python3
"""Wait until a recording on the camera page finishes, then print its file.

  python3 firmware/tools/recwait.py [--camera-url URL] [--timeout SECONDS]

Useful in the background while a person runs a test: it returns when they
press Stop (or close the camera cover with darkwatch.py running).
Exit 0 = finished; 1 = timed out.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camlib  # noqa: E402


def wait_finished(get_status, sleep=time.sleep, clock=time.monotonic, timeout=None,
                  settle=2.0, every=1.0):
    """Poll get_status() until a recording that was seen running stops.
    Returns the file name, or None on timeout. Status errors are retried."""
    seen, f = False, None
    end = None if timeout is None else clock() + timeout
    while end is None or clock() < end:
        try:
            s = get_status()
        except Exception:     # noqa: BLE001 — the page may be restarting
            sleep(2)
            continue
        if s.get("recording"):
            seen, f = True, s.get("file")
        elif seen:
            sleep(settle)     # ffmpeg is finishing the file
            return f
        sleep(every)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--camera-url")
    ap.add_argument("--timeout", type=float)
    a = ap.parse_args(argv)
    f = wait_finished(lambda: camlib.status(a.camera_url), timeout=a.timeout)
    if f is None:
        print("timed out")
        return 1
    print("finished:", f, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
