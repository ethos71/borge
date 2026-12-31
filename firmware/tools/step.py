#!/usr/bin/env python3
"""One camera-guided step for borgE on the USB cord: connect, one short drive,
stop, take a picture.

  python3 firmware/tools/step.py --person-present L R MS [--baseline start.jpg]
  python3 firmware/tools/step.py --budget                 # how much driving is left
  python3 firmware/tools/step.py --new-session            # robot is back at the start spot

What one step does:
  1. Opens the serial port. That resets the board, and borgE OS starts in
     still mode (if it says start=seek, `stop` is sent at once).
  2. `status`: if the drive goes forward (either track > 0, the firmware's
     rule) and a front sensor (A4/A5) reads at or under `guard` inches, the
     step is refused and nothing moves.
  3. `mode remote`, then `drive L R MS`. The firmware's deadman ends the drive
     after MS; this tool also sends `stop` afterwards, always (even on error).
  4. Asks the camera page (camview.py) for a picture and, with --baseline,
     saves baseline | now side by side.

Safety caps (refused, never silently changed):
  - MS must be 1..1000 (one second per step at most).
  - Total driving per session is capped (--budget-ms, default 3000 ms, or
    $BORGE_DRIVE_BUDGET_MS): about 6 ft of USB cord. Every step's MS counts
    when it is sent, even if the firmware stops early. `--new-session` resets
    the count; only do that when the camera shows the robot back at the start.
  - --person-present is required to move: a person must be beside the robot
    with a hand on the underside switch (the switch is the stop).

Speeds: -255..255, capped by the firmware's maxspeed (default 160), so 255
means 160. Below about 122 the tracks only buzz.

Settings: --port / $BORGE_PORT (default /dev/ttyUSB0); camera page
--camera-url / $BORGE_CAMERA_URL; session file --state / $BORGE_NAV_STATE
(default $BORGE_CAMERA_DIR/nav-session.json, i.e. ~/borge/camera/...).
Prints one JSON object with what happened. Exit 0 = drove; 2 = refused;
1 = error.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import borge_link  # noqa: E402
import camlib      # noqa: E402

MAX_STEP_MS = 1000
DEFAULT_BUDGET_MS = 3000
MIN_MOVING_SPEED = 122    # measured 2026-12-29: 103 and below only buzz


class Refused(Exception):
    """The step was not driven, on purpose."""


# ── session budget ───────────────────────────────────────────────────────────

def state_path(arg=None):
    return Path(arg or os.environ.get("BORGE_NAV_STATE")
                or camlib.camera_dir() / "nav-session.json").expanduser()


def load_state(path):
    try:
        s = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(s.get("used_ms"), int) and isinstance(s.get("steps"), list):
            return s
    except (OSError, ValueError, AttributeError):
        pass
    return {"used_ms": 0, "steps": [], "started": time.strftime("%Y-%m-%d %H:%M:%S")}


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ── checks that need no robot ────────────────────────────────────────────────

def is_forward(left, right):
    """Same as the firmware's forwardBlocked(): a spin on the spot (tracks opposite ways)
    is not forward. borgE OS builds before 2026-12-30 still refuse spins near a wall
    themselves; step.py then reports "blocked"."""
    if (left > 0 and right < 0) or (left < 0 and right > 0):
        return False
    return left > 0 or right > 0


def check_request(left, right, ms, used_ms, budget_ms):
    """Raise Refused if the step breaks a cap. Returns a list of warnings."""
    if not 1 <= ms <= MAX_STEP_MS:
        raise Refused(f"ms={ms}: one step is 1..{MAX_STEP_MS} ms")
    for name, v in (("L", left), ("R", right)):
        if not -255 <= v <= 255:
            raise Refused(f"{name}={v}: speeds are -255..255")
    if left == 0 and right == 0:
        raise Refused("L and R are both 0: nothing to drive")
    if used_ms + ms > budget_ms:
        raise Refused(f"drive budget: {used_ms} of {budget_ms} ms used, this step needs "
                      f"{ms}; bring borgE back to the start, then --new-session")
    return [f"{name}={v}: below ~{MIN_MOVING_SPEED} the track only buzzes"
            for name, v in (("L", left), ("R", right)) if 0 < abs(v) < MIN_MOVING_SPEED]


# ── the step ─────────────────────────────────────────────────────────────────

def connect(link, boot_s):
    """Wait for the start-up line; stop at once if it started in seek."""
    for line in link.read(boot_s, until=("borgE",)):
        if line.startswith("borgE") and "start=seek" in line:
            link.ask("stop", ("OK",), 0.5)
    link.read(0.2)          # let the first sensor reading finish start-up


def enter_remote(link, tries=6):
    for _ in range(tries):
        reply = link.ask("mode remote", ("OK", "ERR"), 1.0)
        if reply and reply.startswith("OK"):
            return
        if reply and "starting up" in reply:
            link.read(0.5)
            continue
        raise RuntimeError(f"mode remote: {reply or 'no reply'}")
    raise RuntimeError("mode remote: board still starting up")


def drive(link, left, right, ms):
    """Send the drive and wait it out. Returns (result, lines)."""
    reply = link.ask(f"drive {left} {right} {ms}", ("OK", "ERR"), 1.0)
    if reply is None:
        return "no reply", []
    if reply.startswith("ERR blocked"):
        return "blocked", [reply]
    if reply.startswith("ERR"):
        raise RuntimeError(f"drive: {reply}")
    lines = [reply] + link.read(ms / 1000 + 0.4, until=("STOP",))
    return ("blocked" if any(l.startswith("STOP blocked") for l in lines) else "driven"), lines


def run_step(port, left, right, ms, state_file, budget_ms, boot_s=3.0, echo=None,
             open_fn=None):
    """Drive one step. Returns a result dict. Raises Refused (nothing moved) or
    RuntimeError/OSError. `stop` is always sent once the port is open."""
    state = load_state(state_file)
    warnings = check_request(left, right, ms, state["used_ms"], budget_ms)
    if borge_link.livestate:
        borge_link.livestate.note("step.py", f"one move: drive {left} {right} for {ms} ms, then stop")
    fd = (open_fn or borge_link.open_port)(port)
    link = borge_link.Link(fd, echo=echo)
    try:
        connect(link, boot_s)
        st = link.status()
        if st is None:
            raise Refused("no status reply: can't check the front sensors")
        if is_forward(left, right) and borge_link.forward_blocked(st):
            raise Refused(f"blocked: something in front (a4={st.get('a4')} a5={st.get('a5')} "
                          f"in, guard={st.get('guard')})")
        enter_remote(link)
        state["used_ms"] += ms            # counted before it moves: conservative
        state["steps"].append({"t": time.strftime("%H:%M:%S"), "L": left, "R": right, "ms": ms})
        save_state(state_file, state)
        result, lines = drive(link, left, right, ms)
        state["steps"][-1]["result"] = result
        save_state(state_file, state)
    finally:
        try:
            link.send("stop")
            link.read(0.3)
        finally:
            os.close(fd)
    return {"result": result, "L": left, "R": right, "ms": ms, "warnings": warnings,
            "status_before": st, "replies": lines,
            "used_ms": state["used_ms"], "budget_ms": budget_ms}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="See firmware/tools/README.md.")
    ap.add_argument("left", type=int, nargs="?")
    ap.add_argument("right", type=int, nargs="?")
    ap.add_argument("ms", type=int, nargs="?")
    ap.add_argument("--person-present", action="store_true",
                    help="a person is beside the robot, hand on the switch")
    ap.add_argument("--port")
    ap.add_argument("--state")
    ap.add_argument("--budget-ms", type=int,
                    default=int(os.environ.get("BORGE_DRIVE_BUDGET_MS", DEFAULT_BUDGET_MS)))
    ap.add_argument("--budget", action="store_true", help="show the session budget and exit")
    ap.add_argument("--new-session", action="store_true",
                    help="reset the drive count (robot back at the start spot)")
    ap.add_argument("--camera-url")
    ap.add_argument("--no-snap", action="store_true", help="don't take a picture")
    ap.add_argument("--baseline", help="start-spot picture: save baseline|now beside the snapshot")
    ap.add_argument("--boot", type=float, default=3.0, help="seconds to wait for start-up")
    ap.add_argument("-v", "--verbose", action="store_true", help="print the serial conversation")
    a = ap.parse_args(argv)

    sp = state_path(a.state)
    if a.new_session:
        save_state(sp, {"used_ms": 0, "steps": [], "started": time.strftime("%Y-%m-%d %H:%M:%S")})
        print(json.dumps({"session": "new", "budget_ms": a.budget_ms, "state": str(sp)}))
        return 0
    if a.budget:
        s = load_state(sp)
        print(json.dumps({"used_ms": s["used_ms"], "budget_ms": a.budget_ms,
                          "left_ms": max(0, a.budget_ms - s["used_ms"]), "steps": len(s["steps"])}))
        return 0
    if None in (a.left, a.right, a.ms):
        ap.error("give L R MS (or --budget / --new-session)")
    if not a.person_present:
        print(json.dumps({"result": "refused", "why": "motion needs a person beside the robot: "
                          "pass --person-present only when that is true"}))
        return 2

    echo = (lambda s: print(s, file=sys.stderr, flush=True)) if a.verbose else None
    try:
        out = run_step(borge_link.port_from_env(a.port), a.left, a.right, a.ms, sp,
                       a.budget_ms, a.boot, echo)
    except Refused as e:
        print(json.dumps({"result": "refused", "why": str(e)}))
        return 2
    except (OSError, RuntimeError) as e:
        print(json.dumps({"result": "error", "why": str(e)}))
        return 1

    if not a.no_snap:
        time.sleep(0.5)                       # let the picture settle
        try:
            out["snapshot"] = camlib.snap(a.camera_url)
            if a.baseline:
                cmp_path = str(Path(out["snapshot"]).with_suffix("")) + "-cmp.jpg"
                out["compare"] = camlib.side_by_side(a.baseline, out["snapshot"], cmp_path)
        except (OSError, RuntimeError, ValueError) as e:
            out["snapshot_error"] = str(e)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
