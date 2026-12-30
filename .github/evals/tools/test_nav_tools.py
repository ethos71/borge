#!/usr/bin/env python3
"""Eval — the camera-guided navigation tools (firmware/tools/) keep their safety caps.

firmware/tools/step.py is the only laptop code that sends `drive` to borgE. Its caps are
the difference between a 1-second nudge and the robot dragging its USB cord off
a table: at most 1000 ms a step, a total-drive budget per session, forward
refused when a front sensor is inside the guard, `stop` sent on every path, no
motion without --person-present. firmware/tools/test/ checks each of those against a
pretend borgE OS on a pseudo-terminal, and the robot locator against made-up
pictures. No robot, camera or ffmpeg is needed.

Skips (exit 0) when numpy or Pillow is missing; exit 1 on any failing test.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TESTS = PROJECT_ROOT / "firmware" / "tools" / "test"


def main() -> int:
    print("=" * 64)
    print("EVAL: navigation tools — step caps, fake-serial step, locator")
    print("=" * 64)
    if not TESTS.is_dir():
        print("SKIPPED: firmware/tools/test not present")
        return 0
    missing = [m for m in ("numpy", "PIL") if importlib.util.find_spec(m) is None]
    if missing:
        print(f"SKIPPED: needs {', '.join(missing)} (pip install numpy pillow)")
        return 0
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(TESTS)],
        cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=300,
    )
    tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
    for line in tail:
        print("  " + line)
    print("=" * 64)
    if proc.returncode != 0:
        print(proc.stderr[-4000:])
        print("FAILED: a navigation-tool test failed")
        return 1
    print("PASSED: navigation tools")
    return 0


if __name__ == "__main__":
    sys.exit(main())
