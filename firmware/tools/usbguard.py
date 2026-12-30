#!/usr/bin/env python3
"""Catch borgE the moment it appears on USB and keep it still.

  python3 firmware/tools/usbguard.py [--port /dev/ttyUSB0] [--once]

Opening the serial port resets the board, and after a laptop reset borgE OS
starts in still mode, so opening it at once stops a robot that was switched
on with the cord plugged in (that counts as a switch-on and starts seek).
If the start-up line still says start=seek, `stop` is sent. Then it asks for
`status` and the run diary (`log`), prints everything, and keeps the port
open (so the board stays still) until the cable goes; then it waits for the
next time. Ctrl-C to quit. Needs the dialout group.

Opening the port is a reset, and a reset is a restart: CLAUDE.md treats every
connect like a move. Run this only with a person beside the robot.
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import borge_link  # noqa: E402


def ts():
    return time.strftime("%H:%M:%S")


def wait_for_port(path, poll=0.005, exists=os.path.exists, sleep=time.sleep):
    while not exists(path):
        sleep(poll)


def catch(path, open_fn=borge_link.open_port, exists=os.path.exists, sleep=time.sleep):
    """Open the port as soon as it can be opened. Returns the fd, or None if it
    went away first."""
    while exists(path):
        try:
            return open_fn(path)
        except OSError:
            sleep(0.005)
    return None


def guard(link, exists, log, status_after=3.0, log_after=4.0, clock=time.monotonic):
    """Talk to a freshly opened board until the port goes away (OSError).
    Sends `stop` on start=seek, `status` after status_after s and `log` after
    log_after s."""
    t0 = clock()
    sent = 0
    while True:
        for line in link.read(0.5):
            log(ts(), "<", line)
            if line.startswith("borgE") and "start=seek" in line:
                link.send("stop")
        el = clock() - t0
        if sent == 0 and el > status_after:
            link.send("status")
            sent = 1
        if sent == 1 and el > log_after:
            link.send("log")
            sent = 2
        if sent == 2 and el > log_after + 1.0:
            link.send("telemetry on")     # live readings for the parking view while it's held still
            sent = 3
        if not exists(link.port_path):
            raise OSError("unplugged")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port")
    ap.add_argument("--once", action="store_true", help="quit after the first unplug")
    a = ap.parse_args(argv)
    port = borge_link.port_from_env(a.port)
    log = lambda *x: print(*x, flush=True)   # noqa: E731
    log(ts(), "usbguard waiting for", port)
    if borge_link.livestate:
        borge_link.livestate.note("usbguard", "waiting for borgE on USB (not connected)")
    try:
        while True:
            wait_for_port(port)
            t0 = time.monotonic()
            fd = catch(port)
            if fd is None:
                continue
            log(ts(), f"caught after {time.monotonic() - t0:.2f} s")
            link = borge_link.Link(fd)
            link.port_path = port
            if borge_link.livestate:
                borge_link.livestate.note("usbguard", "holding borgE still (laptop connected)")
            try:
                guard(link, os.path.exists, log)
            except OSError:
                log(ts(), "unplugged")
                if borge_link.livestate:
                    borge_link.livestate.note("usbguard", "waiting for borgE on USB (not connected)")
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if a.once:
                return 0
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
