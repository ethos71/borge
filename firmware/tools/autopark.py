#!/usr/bin/env python3
"""autopark: camera-guided parking of borgE into the blue tape U, one short move at a time.

Each cycle: read borgE's position from the live tracker (parkview.py /state), pick a turn and a straight
move, run them through step.py (one connect per command, <= 1000 ms each), look again.
Heading is not seen directly: it is measured from how the robot moved on the last straight move
(forward = front direction, reverse = back), and turns are predicted with a learned image-degrees-per-ms.

  python3 firmware/tools/autopark.py --person-present [--max-moves 25] [--dry]

Needs camview.py and parkview.py running (parkview tracking borgE), the robot on USB, and a person
beside it (the underside switch is the stop). Every move goes through step.py, so its rules hold:
<= 1000 ms per command, forward refused when a front sensor reads close, `stop` always sent.
Stops by itself when: the tracker loses borgE, 25 moves, 25 s of driving, or borgE is further
than FENCE_PX from the box. Log: $BORGE_CAMERA_DIR/autopark-log.jsonl (default ~/borge/camera).
"""
import argparse, json, math, os, subprocess, sys, time, urllib.request
from pathlib import Path
import numpy as np, cv2

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import parkvision as detect  # noqa: E402
try:
    import livestate as borge_link_live  # noqa: E402
except ImportError:
    borge_link_live = None
STEP = str(HERE / "step.py")
SV = "http://127.0.0.1:" + os.environ.get("BORGE_PARKVIEW_PORT", "8766")
CAMDIR = Path(os.environ.get("BORGE_CAMERA_DIR", Path.home() / "borge" / "camera"))
LOG = str(CAMDIR / "autopark-log.jsonl")
NAV_STATE = str(CAMDIR / "autopark-session.json")
BORGE_PIC = CAMDIR / "autopark-borge.png"  # borgE as it looked at the end of the last good park
FIND_MIN = 0.7                # whole-picture match needed to re-aim the tracker (after play: 0.81-0.88)
BOX_FILE = CAMDIR / "autopark-box.json"   # the last box seen, for when borgE covers the tape

FULL = 255                    # firmware caps to maxspeed 160
STRAIGHT_MAX = 1000           # ms per straight command
TURN_MAX = 250                # ms per turn command. Was 1000: on fresh batteries (2026-12-30 13:41) one
                              # 763 ms spin changed borgE's look so much that the tracker jumped to the shelf
STAGE_PX = 110                # line-up point this far out of the box, on its axis
DEEP_PX = 9                   # final foot point this far past box_geometry's centre (measured on the
                              # 2026-12-30 parks; also = that centre's bias, see test_parkvision)
FENCE_PX = 330                # stop if borgE goes further than this from the target
TOTAL_MS = 25000              # driving budget per run
PROBE_MS = 800                # first move, to learn the heading. Far from the camera 400 ms moved only
                              # 8 px in the picture (2026-12-30), so 500 ms could look like no move
MIN_SEEN_PX = 6               # a straight move shorter than this in the picture doesn't set the heading
MIN_STRAIGHT_MS = 400         # shorter straight moves give a heading too noisy to steer by (7 px -> 37 deg off)
LANE_PX = 8                   # side error allowed to skip the line-up point and back straight in
RETRY_LAT_PX = 10             # in the last stretch, more side error than this = pull out and line up again
PARKED_PX = 12                # "parked" only when this close to the target


def get(path):
    return urllib.request.urlopen(SV + path, timeout=5).read()

def post(path, body):
    try: urllib.request.urlopen(urllib.request.Request(SV + path, data=body, method="POST"), timeout=3).read()
    except Exception: pass

def note(t):
    post("/note", t.encode())
    if borge_link_live: borge_link_live.note("autopark", t)

def overlay(**kw): post("/overlay", json.dumps(kw).encode())

def ang(v): return math.degrees(math.atan2(v[1], v[0]))

def wrap(a): return (a + 180) % 360 - 180

def foot(box):
    x, y, w, h = box; return np.array([x + w / 2, y + h - 8], float)

def refresh_tracker(settle=0.6):
    """After a move: if the tracker still has borgE (not the tag), take a new template there.
    Returns the tracker score (1.0 when the tag is in charge)."""
    time.sleep(settle)
    try: st = json.loads(get("/state"))
    except Exception: return 0.0
    if st.get("src") == "tag": return 1.0
    if st.get("box") and st.get("score", 0) > 0.45:
        post("/seed", " ".join(str(int(v)) for v in st["box"]).encode())
    return float(st.get("score") or 0.0)

def raw_gray():
    return cv2.imdecode(np.frombuffer(get("/raw.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)

def save_borge_pic():
    """After a good park: keep borgE's picture (the tracker's box) for find_borge() next time."""
    try:
        st = json.loads(get("/state")); x, y, w, h = st["box"]
        cv2.imwrite(str(BORGE_PIC), raw_gray()[y:y + h, x:x + w])
    except Exception: pass

def find_borge():
    """Search the whole picture for borgE's last parked look (play runs move it out of the tracker's
    small search window). Re-aims the tracker and returns the match score, or 0.0."""
    tpl = cv2.imread(str(BORGE_PIC), cv2.IMREAD_GRAYSCALE)
    if tpl is None: return 0.0
    g = raw_gray(); best = (0.0, None, 1.0)
    for sc in (0.85, 0.92, 1.0, 1.08, 1.15):
        t = cv2.resize(tpl, None, fx=sc, fy=sc)
        if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]: continue
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED))
        if v > best[0]: best = (v, loc, sc)
    v, loc, sc = best
    if v >= FIND_MIN:
        h, w = int(tpl.shape[0] * sc), int(tpl.shape[1] * sc)
        post("/seed", f"{loc[0]} {loc[1]} {w} {h}".encode()); time.sleep(1.0)
    return float(v)

SEEN = {"h": None}             # heading from borgE's AprilTag in the last look(), or None

def look(wait=0.7):
    """borgE's floor point and tracker score; with the AprilTag also its heading (SEEN["h"])."""
    time.sleep(wait)
    st = json.loads(get("/state"))
    SEEN["h"] = st.get("h") if st.get("src") == "tag" else None
    if st.get("P") is not None:
        return np.array(st["P"], float), st["score"]
    if not st.get("box"):
        raise RuntimeError("borgE not in view (no tag, no tracker)")
    return foot(st["box"]), st["score"]

def geometry(tries=5):
    """The box from a fresh picture; a few pictures are tried, as one can miss the tape in changing light."""
    for i in range(tries):
        img = cv2.imdecode(np.frombuffer(get("/raw.jpg"), np.uint8), cv2.IMREAD_COLOR)
        _, m = detect.find_tape(img)
        g = detect.box_geometry(m)
        if g is not None:
            try: BOX_FILE.write_text(json.dumps({"t": time.time(), "g": [g[0].tolist(), g[1].tolist(), float(g[2]), float(g[3])]}))
            except OSError: pass
            return g
        time.sleep(0.5)
    # borgE (or someone) can cover the tape: use the box seen last, if it was seen in the last 2 hours
    # (the camera may have been moved since then; a long gap means look again)
    try:
        d = json.loads(BOX_FILE.read_text())
        if time.time() - d["t"] < 2 * 3600:
            c, ax, hl, hw = d["g"]; note("box hidden: using the box seen at " + time.strftime("%H:%M", time.localtime(d["t"])))
            return np.array(c), np.array(ax), hl, hw
    except (OSError, ValueError, KeyError): pass
    raise SystemExit("no tape box found")


class Robot:
    def __init__(self, dry):
        self.dry = dry; self.used = 0; self.moves = 0
    def cmd(self, L, R, ms):
        ms = int(min(max(ms, 0), 1000))
        if ms < 60: return "skip"
        self.moves += 1; self.used += ms
        note(f"move {self.moves}: drive {L} {R} {ms} ms")
        if self.dry: return "dry"
        out = subprocess.run([sys.executable, "-I", STEP, "--person-present", "--no-snap", "--state", NAV_STATE,
                              "--budget-ms", str(TOTAL_MS + 2000), str(L), str(R), str(ms)],
                             capture_output=True, text=True, timeout=30).stdout
        try: res = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError): raise RuntimeError(f"step.py gave no result: {out[-200:]!r}")
        if res.get("result") == "refused":
            if "blocked" in res.get("why", ""): return "blocked"
            raise RuntimeError("step refused: " + res.get("why", "?"))
        r = res.get("result")
        if r == "error": raise RuntimeError("step error: " + res.get("why", "?"))
        if r == "blocked": return "blocked"
        if r != "driven": raise RuntimeError(f"step result {r!r}")
        return "ok"
    def turn(self, deg, rate):
        """deg > 0 = clockwise on screen = spin right (L+, R-). Short steps, and the tracker's
        picture of borgE is renewed after each one, so its look only changes a little at a time."""
        ms = abs(deg) / rate; L, R = (FULL, -FULL) if deg > 0 else (-FULL, FULL)
        res = []; left = ms
        while left >= 60:
            k = min(left, TURN_MAX); res.append(self.cmd(L, R, k)); left -= k
            if not self.dry and refresh_tracker() < 0.45: break   # lost: the main loop stops
        return ("blocked" if "blocked" in res else "ok"), ms
    def straight(self, sign, ms):
        return self.cmd(FULL * sign, FULL * sign, ms)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--person-present", action="store_true")
    ap.add_argument("--max-moves", type=int, default=25)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if not a.person_present and not a.dry:
        raise SystemExit("refusing: motion needs a person beside borgE (--person-present)")

    if not a.dry:   # fresh drive budget for this run (step.py keeps the count in NAV_STATE)
        CAMDIR.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-I", STEP, "--new-session", "--state", NAV_STATE,
                        "--budget-ms", str(TOTAL_MS + 2000)], capture_output=True, timeout=30)
    C, axis, half_len, half_wid = geometry()
    T = C + axis * DEEP_PX
    S = T - axis * STAGE_PX
    h_goal = ang(-axis)                   # front points out of the box
    perp = np.array([-axis[1], axis[0]])
    rob = Robot(a.dry)
    v = 0.055                             # image px per ms of straight driving (learned)
    rate = 63 / 1450                      # image degrees per ms of spinning (learned)
    h = None                              # believed image heading of the front
    phase = "approach"
    retries = 0
    found = find_borge()
    if found: note(f"found borgE by its last parked look (match {found:.2f})"); print(f"whole-picture match {found:.2f}", flush=True)
    P, score = look(0)
    if score < 0.5: raise SystemExit(f"can't see borgE (tracker {score:.2f}, whole-picture match {found:.2f})")
    log = open(LOG, "a")
    def rec(**kw):
        kw.update(t=time.strftime("%H:%M:%S"), P=[round(float(x), 1) for x in P], h=h, phase=phase,
                  v=round(v, 4), rate=round(rate, 4), moves=rob.moves, used=rob.used)
        log.write(json.dumps(kw) + "\n"); log.flush()
    def show(text):
        if borge_link_live: borge_link_live.note("autopark", f"{phase}: {text}")
        overlay(T=T.tolist(), S=S.tolist(), P=P.tolist(), h=h, phase=phase, text=text)
    rec(ev="start", C=C.tolist(), axis=axis.tolist(), score=score)
    show("autopark: start")
    print(f"box centre {C.round(1)} axis_in {ang(axis):.1f} deg, target {T.round(1)}, line-up {S.round(1)}, borgE {P.round(1)} score {score:.2f}", flush=True)

    def drive(sign, ms):
        """straight move, then measure heading + speed from the displacement."""
        nonlocal P, h, v, score
        P0 = P.copy(); r = rob.straight(sign, ms)
        P, score = look()
        d = P - P0; dist = float(np.hypot(*d))
        if SEEN["h"] is not None:
            h = SEEN["h"]                    # the tag says which way it faces
        elif r == "ok" and dist > MIN_SEEN_PX and ms >= 250:
            h = wrap(ang(d) + (0 if sign > 0 else 180))
        if r == "ok" and dist > MIN_SEEN_PX and ms >= 250:
            v = 0.6 * v + 0.4 * (dist / ms)
        return r, dist

    def turn_to(target_deg, tol):
        """spin so the front points at target_deg; returns the turn made (for rate learning)."""
        nonlocal h, P, score
        err = wrap(target_deg - h)
        if abs(err) <= tol: return 0.0, "ok"
        r, ms = rob.turn(err, rate)
        h = wrap(h + err)                # prediction until the next straight move measures it
        P, score = look()
        if SEEN["h"] is not None: h = SEEN["h"]
        return err, r

    try:
        # 1) heading: from the AprilTag, or one short straight move to learn which way it points
        h, dist = SEEN["h"], 0.0
        if h is None:
            r, dist = drive(+1, PROBE_MS)
        if h is None:
            r, dist = drive(-1, PROBE_MS)
        if h is None: raise RuntimeError("could not measure heading (no movement seen)")
        rec(ev="probe", dist=dist); show(f"heading {h:.0f} deg")

        while True:
            if score < 0.5: raise RuntimeError(f"lost borgE (tracker score {score:.2f})")
            if rob.moves >= a.max_moves: raise RuntimeError("move limit")
            if rob.used >= TOTAL_MS: raise RuntimeError("driving budget used")
            if np.hypot(*(P - T)) > FENCE_PX: raise RuntimeError("outside the fence")
            d = T - P; along = float(d @ axis); lat = float(d @ perp)

            if phase == "approach":
                e = S - P; dist = float(np.hypot(*e))
                inside_lane = abs(lat) < LANE_PX and 0 < along < STAGE_PX + 40
                if dist < 30 or inside_lane:
                    phase = "back-in"; rec(ev="phase"); continue
                fwd_err = wrap(ang(e) - h); rev_err = wrap(ang(e) + 180 - h)
                sign, want = (+1, ang(e)) if abs(fwd_err) <= abs(rev_err) else (-1, ang(e) + 180)
                h_before = h
                turned, r = turn_to(want, 10)
                if r == "blocked":
                    show("turn blocked: backing off"); drive(-1, 400); continue
                ms = min(STRAIGHT_MAX, max(MIN_STRAIGHT_MS, dist / v))
                r, moved = drive(sign, ms)
                if r == "blocked":
                    show("blocked: other way"); drive(-sign, 400); continue
                if abs(turned) > 15 and moved > 10:      # learn the spin rate from predicted vs measured
                    actual = wrap(h - h_before)
                    # wide range: on a tired battery turns came out at 1/4 of the asked angle
                    # (2026-12-30, after about 1.5 h of tests on one battery)
                    k = actual / turned
                    if 0.1 < k < 3.0: rate = max(0.006, 0.5 * rate + 0.5 * rate * k)
                rec(ev="approach", turned=turned, moved=moved); show(f"approach: {dist:.0f}px to line-up")

            else:   # back-in: reverse along the axis, steering at the target
                if along < 6:
                    break
                if along < 55 and abs(lat) > RETRY_LAT_PX:
                    retries += 1
                    if retries > 2: raise RuntimeError(f"{abs(lat):.0f}px off the line after 2 retries")
                    phase = "approach"; rec(ev="retry", lat=lat); show(f"{lat:+.0f}px off the line: pulling out to line up again")
                    continue
                if along < 55:
                    # last stretch: the box is only a few px wider than borgE, so go in straight;
                    # steer at most 5 deg for the side error
                    want = wrap(h_goal + max(-5.0, min(5.0, lat * 0.4)))   # same sign as the aim rule above
                    tol = 4
                else:
                    aim = axis * max(along, 25) + perp * lat * 1.5   # travel direction while reversing
                    want = wrap(ang(aim) + 180)
                    tol = 10
                h_before = h
                turned, r = turn_to(want, tol)
                if r == "blocked":
                    show("turn blocked: forward a bit"); drive(+1, 400); continue
                # last stretch: aim short (0.8x) and cap the move. On fresh batteries a 700 ms move went
                # 73 px when the one before went 19 px, and drove through the box (2026-12-30 14:05)
                ms = min(700, max(150, along / v)) if along >= 55 else min(350, max(150, 0.8 * along / v))
                r, moved = drive(-1, ms)
                if abs(turned) > 15 and moved > 10:      # learn here too
                    k = wrap(h - h_before) / turned
                    if 0.1 < k < 3.0: rate = max(0.006, 0.5 * rate + 0.5 * rate * k)
                rec(ev="back-in", along=along, lat=lat, turned=turned, moved=moved)
                show(f"backing in: {along:.0f}px to go, {lat:+.0f}px off line")
                if r == "blocked": raise RuntimeError("blocked while backing in")

        # final straighten: front out of the box
        if abs(wrap(h_goal - h)) > 4: turn_to(h_goal, 4)
        P, score = look()
        err = float(np.hypot(*(P - T))); lat = float((T - P) @ perp)
        ok = err <= PARKED_PX
        if ok and not a.dry: save_borge_pic()
        msg = (f"{'parked' if ok else 'NOT parked'}: {err:.0f}px from target ({lat:+.0f}px to the side), "
               f"{rob.moves} moves, {rob.used} ms driving")
        rec(ev="done", err=err, lat=lat, ok=ok); show(msg); note(msg); print(msg, flush=True)
        return 0 if ok else 3
    except RuntimeError as ex:
        rec(ev="stop", why=str(ex)); show(f"stopped: {ex}"); note(f"stopped: {ex}")
        print(f"stopped: {ex}  (moves {rob.moves}, {rob.used} ms)", flush=True)
        return 2
    except KeyboardInterrupt:
        rec(ev="interrupt"); print("interrupted", flush=True)


if __name__ == "__main__":
    sys.exit(main())
