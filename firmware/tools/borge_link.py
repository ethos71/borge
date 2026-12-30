"""Talk to borgE OS over USB serial: the shared part of the tools in this folder.

Opening the port resets the board (Arduino auto-reset); borgE OS then starts in
**still** mode (nothing moves) and prints `borgE OS v1 reset=<flags> start=still`.
The port settings come from firmware/borge-cli.py (open_port), so there is one
copy of them.

Standard library only. Works on any file descriptor that behaves like a tty, so
the tests use a pseudo-terminal in place of the robot.
"""
import importlib.util
import os
import re
import select
import time
from pathlib import Path

try:
    import livestate          # parking view: what borgE reports (never raises)
except ImportError:           # pragma: no cover
    livestate = None

DEFAULT_PORT = "/dev/ttyUSB0"
REPLY_PREFIXES = ("OK", "ERR", "STOP", "MODE", "LOG", "borgE", "S ", "T ")

_CLI = Path(__file__).resolve().parents[1] / "borge-cli.py"


def port_from_env(arg=None):
    """--port, else $BORGE_PORT, else /dev/ttyUSB0."""
    return arg or os.environ.get("BORGE_PORT") or DEFAULT_PORT


def open_port(path):
    """Open the serial port at 9600 8N1, raw (firmware/borge-cli.py open_port)."""
    spec = importlib.util.spec_from_file_location("borge_cli", _CLI)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    return cli.open_port(path)


_KV = re.compile(r"(\w+)=(\S+)")


def parse_status(line):
    """Parse a `status` reply (`S t=.. mode=.. a5=.. a4=.. a3=.. ... guard=..`)
    into a dict. Numbers become ints; anything else stays a string.
    Returns None if the line is not a status line."""
    if not line.startswith(("S ", "T ")):
        return None
    out = {}
    for k, v in _KV.findall(line):
        try:
            out[k] = int(v)
        except ValueError:
            out[k] = v
    return out


def forward_blocked(status):
    """Same rule as the firmware's forwardBlocked(): a front (low) sensor A4 or A5
    reads at or under `guard` inches. guard 0 = the guard is off. A status line
    without the sensor or guard fields counts as blocked (unknown = not safe)."""
    try:
        guard = status["guard"]
        a4, a5 = status["a4"], status["a5"]
    except (KeyError, TypeError):
        return True
    if guard == 0:
        return False
    return a4 <= guard or a5 <= guard


class Link:
    """Line-based conversation with borgE OS on an open file descriptor."""

    def __init__(self, fd, echo=None, clock=time.monotonic):
        self.fd = fd
        self.buf = b""
        self.lines = []          # every line received, in order
        self.echo = echo         # callable(str) for logging, or None
        self.clock = clock
        self.t0 = clock()

    def send(self, cmd):
        if self.echo:
            self.echo(f"{self.clock() - self.t0:5.2f} > {cmd}")
        os.write(self.fd, cmd.encode("ascii") + b"\n")
        if livestate:
            livestate.line(">", cmd)

    def read(self, seconds, until=None):
        """Read lines for up to `seconds`. If `until` (a tuple of prefixes) is
        given, return as soon as a line starting with one of them arrives.
        Returns the new lines; raises OSError if the port goes away."""
        new = []
        end = self.clock() + seconds
        while True:
            left = end - self.clock()
            if left <= 0:
                return new
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                continue
            data = os.read(self.fd, 256)
            if not data:
                raise OSError("serial port closed")
            self.buf += data
            while b"\n" in self.buf:
                raw, self.buf = self.buf.split(b"\n", 1)
                line = raw.decode("ascii", "replace").strip()
                if not line:
                    continue
                self.lines.append(line)
                new.append(line)
                if livestate:
                    livestate.line("<", line)
                if self.echo:
                    self.echo(f"{self.clock() - self.t0:5.2f} < {line}")
                if until and line.startswith(until):
                    return new

    def ask(self, cmd, until, seconds=1.0):
        """Send `cmd` and wait for the first line starting with a prefix in
        `until`. Returns that line, or None on timeout."""
        self.send(cmd)
        for line in self.read(seconds, until=until):
            if line.startswith(until):
                return line
        return None

    def status(self, seconds=1.0):
        """Send `status`; return the parsed reply or None."""
        line = self.ask("status", ("S ",), seconds)
        return parse_status(line) if line else None
