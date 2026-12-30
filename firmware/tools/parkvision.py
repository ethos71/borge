"""Parking vision (OpenCV): find the blue tape U on the floor, its centre and its way in; track borgE
by template matching; draw both and the planner overlay. Used by parkview.py and autopark.py."""
import cv2, numpy as np

def find_tape(bgr):
    """Bright blue floor tape -> (hull points, centroid) or None."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (100, 150, 110), (125, 255, 255))
    m[: bgr.shape[0] // 2] = 0                     # floor only (lower half); skips blue things on shelves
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
        inl, m, d, e0, e1 = _ransac_line(P)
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
