"""Shared live state for the parking view: what borgE last reported over USB and what the laptop
tool holding the port is doing. Every tool that talks to borgE (through borge_link.Link, or by
calling line() itself) writes it; parkview.py reads it and draws it.

File: $BORGE_LIVE, default $BORGE_CAMERA_DIR/live.json (~/borge/camera/live.json).
BORGE_LIVE=off turns it off (the tests do that). Never raises: a failure here must not stop a drive.
"""
import json
import os
import re
import time
from pathlib import Path

EVENTS = 16                      # last commands / replies kept
_last = 0.0


def path():
    p = os.environ.get("BORGE_LIVE")
    if p == "off":
        return None
    if p:
        return Path(p)
    return Path(os.environ.get("BORGE_CAMERA_DIR", Path.home() / "borge" / "camera")) / "live.json"


def _load(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(p, d):
    tmp = p.with_suffix(".tmp%d" % os.getpid())
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, p)


def parse_report(text):
    """'T t=.. mode=seek a5=31 ...' or 'S ...' -> dict of the key=value fields (numbers as int)."""
    out = {}
    for k, v in re.findall(r"(\w+)=(\S+)", text):
        out[k] = int(v) if re.fullmatch(r"-?\d+", v) else v
    return out


def update(**kw):
    """Merge kw into the live state now."""
    try:
        p = path()
        if p is None or not p.parent.is_dir():
            return
        d = _load(p)
        d.update(kw)
        d["updated"] = time.time()
        _save(p, d)
    except Exception:        # noqa: BLE001 - never let the display break a tool
        pass


def note(tool=None, doing=None):
    """What the laptop is doing right now (shown on the parking view)."""
    kw = {}
    if tool is not None:
        kw["tool"] = tool
    if doing is not None:
        kw["doing"] = doing
        kw["doing_t"] = time.time()
    update(**kw)


def line(direction, text):
    """A line sent ('>') to or received ('<') from borgE. Reports (T/S lines) become the sensor
    state; everything else goes in the event list. T lines are written at most 5 times a second."""
    global _last
    try:
        p = path()
        if p is None or not p.parent.is_dir():
            return
        now = time.time()
        is_report = direction == "<" and (text.startswith("T ") or text.startswith("S "))
        if is_report and now - _last < 0.2 and text.startswith("T "):
            return
        d = _load(p)
        if is_report:
            r = parse_report(text)
            r["at"] = now
            d["borge"] = {**d.get("borge", {}), **r}
            _last = now
        else:
            ev = d.get("events", [])
            ev.append([now, direction, text[:90]])
            d["events"] = ev[-EVENTS:]
            if direction == "<" and text.startswith("MODE "):
                d.setdefault("borge", {})["mode"] = text.split()[1]
        d["updated"] = now
        _save(p, d)
    except Exception:        # noqa: BLE001
        pass
