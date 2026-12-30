"""A pretend borgE OS on a pseudo-terminal, for tests without the robot.

The tools open the pty's slave path exactly like /dev/ttyUSB0. The fake reads
commands from the master side and answers with the same reply lines as
borgE OS (the robot's firmware). Nothing here touches real hardware.
"""
import os

os.environ.setdefault("BORGE_LIVE", "off")   # tests never write the parking view's live file
import select
import threading
import time


class FakeBorge:
    def __init__(self, start="still", a4=31, a5=31, guard=10, stop_blocked_after=None,
                 drive_reply=None):
        self.master, self.slave = os.openpty()
        self.path = os.ttyname(self.slave)
        self.start = start
        self.a4, self.a5, self.guard = a4, a5, guard
        self.stop_blocked_after = stop_blocked_after   # seconds into a drive
        self.drive_reply = drive_reply                 # force a reply to `drive`
        self.mode = "still"
        self.commands = []
        self._buf = b""
        self._run = True
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    # what a real board prints after a reset
    def boot(self):
        self.mode = self.start
        self.write(f"borgE OS v1 reset=2 start={self.start}")
        if self.start == "seek":
            self.write("MODE seek")

    def open_and_boot(self, open_fn):
        """Use as run_step(open_fn=...): open the port, then 'reset' the board
        (the boot line must come after the open, which flushes old input)."""
        def _open(path):
            fd = open_fn(path)
            threading.Timer(0.05, self.boot).start()
            return fd
        return _open

    def write(self, line):
        os.write(self.master, line.encode() + b"\r\n")

    def status_line(self):
        return (f"S t=1234 mode={self.mode} a5={self.a5} a4={self.a4} a3=20 raw=0,0,0 "
                f"L=0 R=0 head=off maxspeed=160 left=m4 guard={self.guard} person=12 "
                f"spin=58 ons=7 bo=0")

    def _handle(self, cmd):
        self.commands.append(cmd)
        parts = cmd.split()
        if cmd == "stop":
            if self.mode == "seek":
                self.mode = "still"
                self.write("MODE still")
            self.write("OK stop")
        elif cmd == "status":
            self.write(self.status_line())
        elif parts[:1] == ["mode"] and len(parts) == 2:
            self.mode = parts[1]
            self.write(f"MODE {parts[1]}")
            self.write("OK mode")
        elif parts[:1] == ["drive"]:
            if self.drive_reply:
                self.write(self.drive_reply)
                return
            if self.mode != "remote":
                self.write("ERR not in remote mode (send: mode remote)")
                return
            L, R = int(parts[1]), int(parts[2])
            ms = int(parts[3]) if len(parts) > 3 else 300
            fwd = L > 0 or R > 0
            if fwd and self.guard and min(self.a4, self.a5) <= self.guard:
                self.write("ERR blocked: something in front")
                return
            self.write(f"OK drive L={L} R={R} ms={ms}")
            if self.stop_blocked_after is not None and fwd:
                threading.Timer(self.stop_blocked_after,
                                lambda: self.write("STOP blocked: something in front")).start()
        elif cmd == "log":
            self.write("LOG last 3 0@0.0")
            self.write("LOG before 0")
        else:
            self.write("ERR bad args")

    def _loop(self):
        while self._run:
            r, _, _ = select.select([self.master], [], [], 0.05)
            if not r:
                continue
            try:
                data = os.read(self.master, 256)
            except OSError:
                return
            self._buf += data
            while b"\n" in self._buf:
                raw, self._buf = self._buf.split(b"\n", 1)
                cmd = raw.decode().strip()
                if cmd:
                    self._handle(cmd)

    def wait_for(self, cmd, timeout=2.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cmd in self.commands:
                return True
            time.sleep(0.01)
        return False

    def close(self):
        self._run = False
        self._t.join(timeout=1)
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass
