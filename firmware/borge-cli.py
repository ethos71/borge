#!/usr/bin/env python3
"""Talk to borgE OS over USB serial (standard library only).

  borge-cli.py [--port /dev/ttyUSB0] [--boot 5] [--listen 2] CMD [CMD ...]

Opening the port restarts the board (Arduino auto-reset), so the tool waits
--boot seconds for start-up (borgE OS stands still for its first 4 s), then
sends each CMD as one line and prints everything borgE says. A CMD of the
form "wait:<ms>" just waits. After the last command it listens --listen
seconds, sends "stop" (always), and closes.

Needs the dialout group:  sg dialout -c 'python3 firmware/borge-cli.py status'
"""
import argparse, os, select, sys, termios, time


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
    attrs = termios.tcgetattr(fd)
    iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
    iflag = 0
    oflag = 0
    lflag = 0
    cflag = termios.CS8 | termios.CREAD | termios.CLOCAL | termios.HUPCL
    cc[termios.VMIN] = 0
    cc[termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, termios.B9600, termios.B9600, cc])
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def pump(fd, seconds, buf):
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return buf
        r, _, _ = select.select([fd], [], [], left)
        if r:
            data = os.read(fd, 256)
            if data:
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    print("<", line.decode("ascii", "replace").rstrip("\r"), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--boot", type=float, default=5.0, help="seconds to wait after opening (board restarts)")
    ap.add_argument("--listen", type=float, default=1.0, help="seconds to listen after the last command")
    ap.add_argument("--gap", type=float, default=0.4, help="seconds to listen after each command")
    ap.add_argument("cmds", nargs="*")
    a = ap.parse_args()
    fd = open_port(a.port)
    buf = b""
    try:
        buf = pump(fd, a.boot, buf)
        for c in a.cmds:
            if c.startswith("wait:"):
                buf = pump(fd, int(c[5:]) / 1000.0, buf)
                continue
            print(">", c, flush=True)
            os.write(fd, c.encode("ascii") + b"\n")
            buf = pump(fd, a.gap, buf)
        buf = pump(fd, a.listen, buf)
    finally:
        try:
            os.write(fd, b"stop\n")
            pump(fd, 0.3, buf)
        finally:
            os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
