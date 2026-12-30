"""Parking vision (OpenCV): find the blue tape U on the floor, its centre and its way in; track borgE
by template matching; draw both and the planner overlay. Used by parkview.py and autopark.py."""
import time
import cv2, numpy as np

def find_tape(bgr):
    """Bright blue floor tape -> (hull points, centroid) or None."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (100, 150, 110), (125, 255, 255))
    m[: bgr.shape[0] // 2] = 0                     # floor only (lower half); skips blue things on shelves
    if cv2.countNonZero(m) < 2500:   # good strict pictures had 3000+; 13:30-14:00 light gave 600-1600
        # Bright afternoon light washes the tape out (measured 2026-12-30 13:30: tape S ~138,
        # V ~227; the blue rug S ~91, V ~105). Only used when the strict rule finds almost nothing,
        # because in the evening the rug's edge passes this looser rule.
        m = cv2.inRange(hsv, (100, 80, 160), (125, 255, 255))
        m[: bgr.shape[0] // 2] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cs = [c for c in cs if cv2.contourArea(c) > 150]
    keep = np.zeros_like(m); cv2.drawContours(keep, cs, -1, 255, -1); m = cv2.bitwise_and(m, keep)
    if not cs: return None, m
    pts = np.vstack(cs)
    hull = cv2.convexHull(pts)
    M = cv2.moments(hull)
    c = (int(M["m10"] / M["m00"]), int(M["m01"] / M["m00"])) if M["m00"] else None
    return (hull, c, pts), m

class Tracker:
    """Normalised cross-correlation in a window around the last position; template refreshed when sure."""
    def __init__(self, gray, box):
        self.box = box; x, y, w, h = box; self.tpl = gray[y:y + h, x:x + w].copy(); self.score = 1.0
    def update(self, gray):
        x, y, w, h = self.box; pad = 60
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(gray.shape[1], x + w + pad), min(gray.shape[0], y + h + pad)
        win = gray[y0:y1, x0:x1]
        if win.shape[0] < h or win.shape[1] < w: return self.box, 0.0
        r = cv2.matchTemplate(win, self.tpl, cv2.TM_CCOEFF_NORMED)
        _, s, _, loc = cv2.minMaxLoc(r)
        self.score = s
        if s > 0.45: self.box = (x0 + loc[0], y0 + loc[1], w, h)
        if s > 0.8: nx, ny = self.box[:2]; self.tpl = gray[ny:ny + h, nx:nx + w].copy()
        return self.box, s

def draw(bgr, tape, box, score, note=""):
    out = bgr.copy()
    if tape:
        hull, c, pts = tape
        cv2.polylines(out, [hull], True, (255, 200, 0), 2)
        if c:
            cv2.drawMarker(out, c, (255, 200, 0), cv2.MARKER_CROSS, 18, 2)
            cv2.putText(out, "parking box", (c[0] - 45, c[1] + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 1, cv2.LINE_AA)
    if box:
        x, y, w, h = box
        col = (0, 220, 0) if score > 0.6 else (0, 200, 255) if score > 0.45 else (0, 0, 255)
        cv2.rectangle(out, (x, y), (x + w, y + h), col, 2)
        foot = (x + w // 2, y + h - 8)
        cv2.circle(out, foot, 5, col, -1)
        cv2.putText(out, f"borgE {score:.2f}", (x, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2, cv2.LINE_AA)
        if tape and tape[1]:
            c = tape[1]; cv2.arrowedLine(out, foot, c, (255, 0, 255), 2, tipLength=0.15)
            d = int(np.hypot(c[0] - foot[0], c[1] - foot[1]))
            cv2.putText(out, f"to box: {d}px", (foot[0] + 8, foot[1] + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 1, cv2.LINE_AA)
    if note:
        cv2.rectangle(out, (0, 0), (out.shape[1], 24), (0, 0, 0), -1)
        cv2.putText(out, note, (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return out

def _ransac_line(P, thr=7.0, iters=300, rng=np.random.default_rng(1)):
    best = None
    for _ in range(iters):
        a, b = P[rng.choice(len(P), 2, replace=False)]
        d = b - a; n = np.hypot(*d)
        if n < 15: continue
        d = d / n; nrm = np.array([-d[1], d[0]])
        inl = np.abs((P - a) @ nrm) < thr
        if best is None or inl.sum() > best.sum(): best = inl
    if best is None or best.sum() < 2: return None   # all points within 15 px: no line
    Q = P[best]; m = Q.mean(0)  # fit centre line of a filled strip
    _, _, vt = np.linalg.svd(Q - m); d = vt[0]
    t = (Q - m) @ d
    return best, m, d, m + d * t.min(), m + d * t.max()

def box_geometry(mask):
    """U-shaped tape -> (centre, axis_in, half_len, half_wid). Three strips fitted as lines (RANSAC):
    the longest is the back, the other two are the arms. axis_in points from the open side to the back,
    i.e. the way borgE travels while reversing in. The centre comes out ~9 px toward the opening
    (the arms' back ends are cleared along with the back strip); autopark.DEEP_PX adds it back."""
    yx = np.argwhere(mask > 0)
    if len(yx) < 60: return None
    P = yx[:, ::-1].astype(np.float64)[:: max(1, len(yx) // 1500)]
    segs = []
    for _ in range(3):
        if len(P) < 20: break
        fit = _ransac_line(P)
        if fit is None: break
        inl, m, d, e0, e1 = fit
        n = np.array([-d[1], d[0]]); clear = np.abs((P - m) @ n) < 11
        segs.append((np.hypot(*(e1 - e0)), m, d, e0, e1)); P = P[~clear]
    if len(segs) < 3: return None
    segs.sort(key=lambda s: -s[0])
    back = segs[0]; bm, bd = back[1], back[2]; bn = np.array([-bd[1], bd[0]])
    corners, tips = [], []
    for _, m, d, e0, e1 in segs[1:]:
        if abs(np.dot(e0 - bm, bn)) < abs(np.dot(e1 - bm, bn)): corners.append(e0); tips.append(e1)
        else: corners.append(e1); tips.append(e0)
    corners, tips = np.array(corners), np.array(tips)
    v = (corners - tips); axis = v.sum(0); axis /= np.hypot(*axis)
    centre = (corners.mean(0) + tips.mean(0)) / 2
    half_len = np.hypot(*v.T).mean() / 2; half_wid = np.hypot(*(corners[0] - corners[1])) / 2
    return centre, axis, half_len, half_wid


def draw_plan(out, ov):
    """Planner overlay: yellow = parking target, orange = believed heading, white dots = planned path."""
    P = lambda k: tuple(int(v) for v in ov[k]) if ov.get(k) else None
    T, Sg, R = P("T"), P("S"), P("P")
    if T:
        cv2.drawMarker(out, T, (0, 255, 255), cv2.MARKER_TILTED_CROSS, 16, 2)
        cv2.putText(out, "target", (T[0] + 8, T[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
    if Sg:
        cv2.circle(out, Sg, 7, (255, 255, 255), 2)
        cv2.putText(out, "line-up", (Sg[0] + 9, Sg[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    pts = [p for p in (R, Sg if ov.get("phase") == "approach" else None, T) if p]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(np.hypot(b[0] - a[0], b[1] - a[1]) // 10))
        for i in range(n + 1):
            cv2.circle(out, (int(a[0] + (b[0] - a[0]) * i / n), int(a[1] + (b[1] - a[1]) * i / n)), 2, (255, 255, 255), -1)
    if R and ov.get("h") is not None:
        h = np.deg2rad(ov["h"]); e = (int(R[0] + 45 * np.cos(h)), int(R[1] + 45 * np.sin(h)))
        cv2.arrowedLine(out, R, e, (0, 140, 255), 3, tipLength=0.3)
        cv2.putText(out, "front", (e[0] + 4, e[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 140, 255), 1, cv2.LINE_AA)
    if ov.get("text"):
        cv2.rectangle(out, (0, out.shape[0] - 24), (out.shape[1], out.shape[0]), (0, 0, 0), -1)
        cv2.putText(out, ov["text"], (6, out.shape[0] - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)


# ---------------------------------------------------------------- live sensors + code panel
GUARD_IN, PERSON_IN, GHOST_IN, HEAD_C = 10, 12, 8, 135    # firmware defaults (logic.h / README)
STATES = {0: "SEARCH", 1: "FOUND", 2: "STUCK"}
F = cv2.FONT_HERSHEY_SIMPLEX


def _txt(img, s, p, col=(235, 235, 235), sc=0.45, th=1):
    cv2.putText(img, s, p, F, sc, (0, 0, 0), th + 2, cv2.LINE_AA)
    cv2.putText(img, s, p, F, sc, col, th, cv2.LINE_AA)


def _num(b, k):
    v = b.get(k)
    return v if isinstance(v, int) else None


def explain(b, age):
    """Readings (a parsed T/S line) -> (title, [(line, active)]): which layer of the firmware is
    in charge, worked out on the laptop from the same numbers the firmware uses."""
    if not b or age is None or age > 5:
        return "no live data", [("borgE isn't sending readings", True),
                                ("(laptop not connected, or telemetry off)", False)]
    mode = b.get("mode", "?")
    a3, a4, a5 = _num(b, "a3"), _num(b, "a4"), _num(b, "a5")
    head = _num(b, "head")
    L, R = _num(b, "L") or 0, _num(b, "R") or 0
    guard = _num(b, "guard") or GUARD_IN
    person = _num(b, "person") or PERSON_IN
    if mode == "boot":
        return "starting up", [("power-on: waits, then picks still or play", True)]
    if mode == "still":
        return "STILL mode", [("motors off, head off", True),
                              ("waiting for laptop commands", True),
                              ("(the laptop holds it here while plugged in)", False)]
    if mode == "remote":
        moving = "driving L=%d R=%d" % (L, R) if (L or R) else "tracks stopped"
        blocked = a4 is not None and a5 is not None and min(a4, a5) <= guard
        return "REMOTE mode", [("drives only when the laptop says", True), (moving, bool(L or R)),
                               ("front guard: forward blocked" if blocked else "front guard: clear", blocked)]
    if mode == "seek":
        st = STATES.get(_num(b, "st"), "?")
        floor = a4 is not None and a5 is not None and min(a4, a5) <= guard
        centred = head is not None and abs(head - HEAD_C) <= 12
        eye_p = a3 is not None and GHOST_IN < a3 <= person
        ghost = a3 is not None and 0 < a3 <= GHOST_IN
        rows = [("1 waiting (found / stuck)", st != "SEARCH"),
                ("2 search timer (30 s) -> word 2", False),
                ("3 escape: sweeps all the same", False),
                ("4 avoid: floor sensor <= %d in" % guard, st == "SEARCH" and floor),
                ("5 found: eye 9-%d in, head ahead, x3" % person, st == "SEARCH" and not floor and eye_p and centred),
                ("6 explore: sweep head, drive forward", st == "SEARCH" and not floor and not (eye_p and centred))]
        if ghost and st == "SEARCH":
            rows.append(("eye %d in: ghost range, not counted" % a3, False))
        return "PLAY mode: %s" % st, rows
    return "mode " + str(mode), []


def draw_live(out, box, live, now=None):
    """Draw borgE's sensors on it (tracked box) and add a panel on the right. Returns a new image."""
    now = now or time.time()
    b = (live or {}).get("borge") or {}
    age = now - b["at"] if b.get("at") else None
    fresh = age is not None and age <= 5
    a3, a4, a5 = _num(b, "a3"), _num(b, "a4"), _num(b, "a5")
    guard = _num(b, "guard") or GUARD_IN
    person = _num(b, "person") or PERSON_IN
    if box and fresh:
        x, y, w, h = box
        def col(v, near):
            return (0, 0, 255) if v is not None and v <= near else (0, 220, 0)
        # floor sensors: the two front corners (a5 = left, a4 = right, from borgE's view; the
        # camera looks at borgE, so positions are labels, not exact)
        for v, p, name in ((a5, (x, y + h + 16), "floor L"), (a4, (x, y + h + 32), "floor R")):
            if v is not None:
                _txt(out, f"{name} {v}in", p, col(v, guard), 0.42)
        if a3 is not None:
            c = (0, 255, 255) if a3 <= GHOST_IN else col(a3, person)
            tag = " ghost?" if 0 < a3 <= GHOST_IN and b.get("head") not in (None, "off") else ""
            _txt(out, f"eye {a3}in{tag}", (x, y - 42), c, 0.5, 1)
            ln = int(np.clip(a3, 0, 60) * 2)        # eye bar: 2 px per inch, to 60 in
            cv2.rectangle(out, (x, y - 37), (x + 120, y - 32), (60, 60, 60), -1)
            cv2.rectangle(out, (x, y - 37), (x + min(ln, 120), y - 32), c, -1)
        L, R = _num(b, "L") or 0, _num(b, "R") or 0
        for v, xx in ((L, x - 10), (R, x + w + 10)):          # track arrows: up = forward
            if v:
                yc = y + h // 2; d = int(np.sign(v) * min(40, 10 + abs(v) // 8))
                cv2.arrowedLine(out, (xx, yc), (xx, yc - d), (255, 120, 0), 3, tipLength=0.35)
        hd = b.get("head")
        _txt(out, "head " + (f"{hd}" if hd != "off" else "off"), (x + w + 6, y + 12), (255, 255, 255), 0.42)

    W = 330
    panel = np.full((out.shape[0], W, 3), 24, np.uint8)
    y = 22
    def line(s, c=(220, 220, 220), sc=0.48, step=19):
        nonlocal y
        cv2.putText(panel, s[:44], (10, y), F, sc, c, 1, cv2.LINE_AA); y += step
    line("borgE right now", (0, 220, 255), 0.6, 24)
    title, rows = explain(b, age)
    line(title, (255, 255, 255), 0.55, 22)
    for s, on in rows:
        line(("> " if on else "  ") + s, (0, 230, 0) if on else (130, 130, 130), 0.42, 18)
    y += 6
    if fresh:
        line("readings (%.1f s ago)" % age, (0, 220, 255), 0.5, 20)
        line("eye %s in   floor L %s  R %s" % (a3, a5, a4), sc=0.45)
        line("tracks L=%s R=%s   head %s" % (b.get("L"), b.get("R"), b.get("head")), sc=0.45)
        y += 4
    lt = (live or {}).get("tool"); ld = (live or {}).get("doing")
    if ld:
        line("laptop: " + (lt or ""), (0, 220, 255), 0.5, 20)
        words = ld.split(); cur = ""
        for wd in words:
            if len(cur) + len(wd) > 40: line(cur, sc=0.42, step=17); cur = ""
            cur += wd + " "
        if cur: line(cur, sc=0.42, step=17)
        y += 4
    ev = (live or {}).get("events") or []
    if ev:
        line("last messages", (0, 220, 255), 0.5, 20)
        for t, d, s in ev[-max(0, (out.shape[0] - y) // 16):]:
            line("%s %s %s" % (time.strftime("%H:%M:%S", time.localtime(t)), "laptop>" if d == ">" else "borgE<", s),
                 (200, 200, 120) if d == ">" else (170, 200, 230), 0.38, 16)
    return np.hstack([out, panel])


# ---------------------------------------------------------------- AprilTag on borgE
# borgE carries an AprilTag (tag36h11 id 0, printed by maketag.py) flat on top, its FRONT
# arrow (the tag's top edge) toward borgE's front. From the tag's four corners we get, from any
# camera angle: where borgE is, which way it faces, and (from the tag's tilt and its height
# above the floor) the floor point under it - the point parking steers to the box.
TAG_FAMILY = cv2.aruco.DICT_APRILTAG_36h11
TAG_ID = 0


def camera_matrix(w, h, hfov_deg=70.0):
    """Pinhole camera with no distortion. hfov is an estimate for a typical USB webcam (not
    measured); the floor point mostly depends on tag size and height, not on this."""
    f = (w / 2) / np.tan(np.radians(hfov_deg) / 2)
    return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], float)


_tag_det = None


def _detector():
    global _tag_det
    if _tag_det is None:
        p = cv2.aruco.DetectorParameters()
        p.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        _tag_det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(TAG_FAMILY), p)
    return _tag_det


def find_tag(bgr, tag_cm=5.0, height_cm=0.0, K=None, up_hint=None, floor_up=None):
    """borgE's tag in the picture -> dict or None:
      corners (4x2 px, tag's TL TR BR BL), c (tag centre px), size (px),
      ground (px: floor point under the tag), h (image heading deg of borgE's front, measured
      at floor level, same convention as autopark: atan2(dy, dx)), up (unit floor normal in
      camera coordinates, for the next frame's up_hint), err (reprojection error px).
    floor_up: the floor normal averaged over many frames (the camera doesn't move): used for
    the floor point and heading instead of this one frame's tilt, which is noisy for a small tag."""
    g = bgr if bgr.ndim == 2 else cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = _detector().detectMarkers(g)
    if ids is None or TAG_ID not in ids.ravel():
        return None
    q = corners[list(ids.ravel()).index(TAG_ID)].reshape(4, 2).astype(float)
    K = camera_matrix(g.shape[1], g.shape[0]) if K is None else K
    s = tag_cm / 2
    obj = np.array([[-s, s, 0], [s, s, 0], [s, -s, 0], [-s, -s, 0]], float)   # IPPE_SQUARE order
    best = None
    try:
        n, rvecs, tvecs, errs = cv2.solvePnPGeneric(obj, q, K, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
    except cv2.error:
        n = 0
    for i in range(n):
        R, _ = cv2.Rodrigues(rvecs[i])
        up = R[:, 2]                                  # tag normal = floor normal, camera coords
        if up[2] > 0:                                 # must face the camera
            continue
        # a small tag fits two tilts (the known planar-pose ambiguity). The floor's "up" points
        # up the picture for any upright camera looking down at the floor (camera y is down),
        # and stays put while the camera does: prefer the fit closest to the last one, else
        # the one pointing up the picture
        score = -float(np.dot(up, up_hint)) if up_hint is not None else float(up[1])
        if best is None or score < best[0]:
            best = (score, rvecs[i], tvecs[i], up, float(np.ravel(errs[i])[0]))
    c = q.mean(axis=0)
    size = float(np.mean([np.hypot(*(q[i] - q[(i + 1) % 4])) for i in range(4)]))
    out = {"corners": q, "c": c, "size": size}
    if best is None:                                  # no pose: heading from the corners only
        front = (q[0] + q[1]) / 2
        out.update(ground=c, h=float(np.degrees(np.arctan2(*(front - c)[::-1]))), up=None, err=None)
        return out
    _, rv, tv, up, err = best
    R, _ = cv2.Rodrigues(rv)
    n_ = up if floor_up is None else np.asarray(floor_up, float) / np.linalg.norm(floor_up)
    fwd = R[:, 1] - np.dot(R[:, 1], n_) * n_                          # tag's front, along the floor
    fwd /= np.linalg.norm(fwd)
    g3 = tv.reshape(3) - height_cm * n_                               # floor point (camera coords)
    im, _ = cv2.projectPoints(np.array([g3, g3 + s * fwd]), np.zeros(3), np.zeros(3), K, None)
    im = im.reshape(-1, 2)
    d = im[1] - im[0]
    out.update(ground=im[0], h=float(np.degrees(np.arctan2(d[1], d[0]))), up=up, err=err)
    return out


def draw_tag(out, t):
    """Tag outline, the floor point under it and an arrow to borgE's front."""
    if not t:
        return
    q = t["corners"].astype(int)
    cv2.polylines(out, [q], True, (0, 255, 0), 2)
    cv2.line(out, tuple(q[0]), tuple(q[1]), (0, 0, 255), 3)          # front edge
    g = tuple(int(v) for v in t["ground"])
    cv2.line(out, tuple(int(v) for v in t["c"]), g, (0, 255, 0), 1)
    cv2.circle(out, g, 5, (0, 255, 0), -1)
    h = np.radians(t["h"]); e = (int(g[0] + 45 * np.cos(h)), int(g[1] + 45 * np.sin(h)))
    cv2.arrowedLine(out, g, e, (0, 128, 255), 3, tipLength=0.3)
    _txt(out, f"tag: borgE faces {t['h']:.0f} deg", (q[:, 0].min(), q[:, 1].min() - 8), (0, 255, 0), 0.45)
