#!/usr/bin/env python3
"""Where is borgE in the picture? Compares camera pictures from a fixed webcam
and reports the robot's position in pixels and its offset from the start spot.

  python3 firmware/tools/locate.py --baseline start.jpg --current now.jpg --background empty.jpg
  python3 firmware/tools/locate.py --baseline start.jpg --current now.jpg --box 380,250,110,140
  python3 firmware/tools/locate.py ... --target blue --annotate cmp.jpg

baseline    picture with the robot at its start spot
current     picture taken now (after a step)
background  (best) the same view with no robot in it. The robot is the largest
            region that differs from the background, in both pictures.
box         x,y,w,h of the robot in the baseline picture (when there is no
            background picture). The robot is found in the current picture by
            matching that patch (normalised cross-correlation).
            With neither, it lists the regions that changed between baseline
            and current: the robot's old and new places, unlabelled.
target      also find a coloured tape marker (blue/green/red) and report the
            robot's offset from its centre.

The camera must not move between pictures. Pixels are in the full-size picture;
x grows to the right, y grows down (down = towards the camera, usually).
Prints JSON. numpy + Pillow only.
"""
import argparse
import json
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageDraw

WORK_WIDTH = 320            # pictures are shrunk to this width to work on
DIFF_THRESHOLD = 60         # summed |R|+|G|+|B| change (0..765) that counts
MIN_AREA_FRAC = 0.002       # ignore regions smaller than this share of the picture


# ── pictures ─────────────────────────────────────────────────────────────────

def load(path_or_img, width=WORK_WIDTH):
    """RGB float32 array shrunk to `width`, and the factor back to full size."""
    if isinstance(path_or_img, Image.Image):
        im = path_or_img.convert("RGB")
    else:
        with Image.open(path_or_img) as f:
            im = f.convert("RGB")
    scale = im.size[0] / width if width and im.size[0] > width else 1.0
    if scale != 1.0:
        im = im.resize((width, max(1, round(im.size[1] / scale))), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32), scale


def box_blur(a, r):
    """Mean over a (2r+1)^2 square, same shape (edges use the pixels there are)."""
    if r <= 0:
        return a
    pad = np.pad(a, r, mode="edge")
    c = pad.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s / (k * k)


def change_map(a, b):
    """How much each pixel changed from a to b, after matching b's overall
    brightness per colour to a's (webcams re-adjust exposure on their own)."""
    gain = a.reshape(-1, 3).mean(0) / np.maximum(b.reshape(-1, 3).mean(0), 1e-3)
    d = np.abs(a - b * gain).sum(-1)
    return box_blur(d, 1)


# ── regions ──────────────────────────────────────────────────────────────────

def blobs(mask, min_area=1):
    """Connected regions (4-neighbour) of a boolean mask, largest first.
    Each is a dict: area, cx, cy (centroid), x0, y0, x1, y1 (inclusive box)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        q = deque([(y0, x0)])
        seen[y0, x0] = True
        ys, xs = [], []
        while q:
            y, x = q.popleft()
            ys.append(y)
            xs.append(x)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        if len(ys) >= min_area:
            ys, xs = np.array(ys), np.array(xs)
            out.append({"area": int(len(ys)), "cx": float(xs.mean()), "cy": float(ys.mean()),
                        "x0": int(xs.min()), "y0": int(ys.min()),
                        "x1": int(xs.max()), "y1": int(ys.max())})
    out.sort(key=lambda b: -b["area"])
    return out


def to_full(blob, scale):
    """Blob from work size to full-size pixel coordinates."""
    if blob is None:
        return None
    b = dict(blob)
    for k in ("cx", "cy"):
        b[k] = round((b[k] + 0.5) * scale - 0.5, 1)
    for k in ("x0", "y0"):
        b[k] = int(b[k] * scale)
    for k in ("x1", "y1"):
        b[k] = int((b[k] + 1) * scale) - 1
    b["area"] = int(round(b["area"] * scale * scale))
    return b


def changed_regions(a, b, threshold=DIFF_THRESHOLD, min_area_frac=MIN_AREA_FRAC):
    m = change_map(a, b) > threshold
    return blobs(m, max(1, int(m.size * min_area_frac)))


# ── finders ──────────────────────────────────────────────────────────────────

def robot_by_background(background, img, threshold=DIFF_THRESHOLD):
    """The largest region that differs from the empty-floor picture, or None."""
    r = changed_regions(background, img, threshold)
    return r[0] if r else None


def ncc_map(img, tpl):
    """Normalised cross-correlation of a grey template over a grey picture,
    for every position where the template fits. Values -1..1."""
    th, tw = tpl.shape
    H, W = img.shape
    t = tpl - tpl.mean()
    tn = np.sqrt((t * t).sum())
    corr = np.fft.irfft2(np.fft.rfft2(img) * np.conj(np.fft.rfft2(t, s=(H, W))), s=(H, W))
    corr = corr[:H - th + 1, :W - tw + 1]
    c1 = np.pad(img.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    c2 = np.pad((img * img).cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def window(c):
        return c[th:, tw:] - c[:-th, tw:] - c[th:, :-tw] + c[:-th, :-tw]

    n = th * tw
    var = np.maximum(window(c2) - window(c1) ** 2 / n, 0)
    den = np.sqrt(var) * tn
    return np.where(den > 1e-6, corr / np.maximum(den, 1e-6), 0.0)


def robot_by_template(baseline, box, img, search=None):
    """Find the baseline patch `box` = (x, y, w, h) (work-size pixels) in `img`.
    search: only look within this many pixels of the old place (None = anywhere).
    Returns a blob-like dict with score (1.0 = identical)."""
    x, y, w, h = box
    grey = lambda a: a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)   # noqa: E731
    tpl = grey(baseline)[y:y + h, x:x + w]
    if tpl.shape != (h, w) or w < 4 or h < 4:
        raise ValueError(f"box {box} is not inside the picture")
    g = grey(img)
    ox = oy = 0
    if search is not None:
        ox, oy = max(0, x - search), max(0, y - search)
        g = g[oy:min(g.shape[0], y + h + search), ox:min(g.shape[1], x + w + search)]
    m = ncc_map(g, tpl)
    py, px = np.unravel_index(int(np.argmax(m)), m.shape)
    px, py = int(px) + ox, int(py) + oy
    return {"score": round(float(m.max()), 3), "cx": px + (w - 1) / 2, "cy": py + (h - 1) / 2,
            "x0": px, "y0": py, "x1": px + w - 1, "y1": py + h - 1, "area": w * h}


# hue ranges on Pillow's 0..255 scale (0 = red, 85 = green, 170 = blue)
TAPE_HUES = {"blue": (130, 185), "green": (60, 115), "red": (240, 12)}


def tape(img, colour="blue", min_sat=110, min_val=150, min_area_frac=0.0005):
    """Largest bright, strongly coloured region (painter's tape on the floor), or
    None. Tape is bright; dim blue (shadows under furniture, a dark rug) is not
    tape, hence min_val (checked on a real floor picture: shadows and rug ~130)."""
    hsv = np.asarray(Image.fromarray(img.astype(np.uint8)).convert("HSV"), dtype=np.int16)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    lo, hi = TAPE_HUES[colour]
    in_hue = (hue >= lo) & (hue <= hi) if lo <= hi else (hue >= lo) | (hue <= hi)
    m = in_hue & (sat >= min_sat) & (val >= min_val)
    r = blobs(m, max(1, int(m.size * min_area_frac)))
    return r[0] if r else None


# ── the whole answer ─────────────────────────────────────────────────────────

def _xy(b):
    return None if b is None else [b["cx"], b["cy"]]


def locate(baseline, current, background=None, box=None, target=None,
           width=WORK_WIDTH, threshold=DIFF_THRESHOLD, search=None):
    """baseline/current/background: paths or PIL images. box: (x, y, w, h) in
    full-size pixels. Returns a JSON-able dict (full-size pixel coordinates)."""
    base, scale = load(baseline, width)
    cur, scale_c = load(current, width)
    if base.shape != cur.shape or abs(scale - scale_c) > 1e-6:
        raise ValueError("baseline and current pictures differ in size: the camera "
                         "must not change between pictures")
    out = {"width": int(round(base.shape[1] * scale)), "height": int(round(base.shape[0] * scale))}

    if background is not None:
        bg, _ = load(background, width)
        start = to_full(robot_by_background(bg, base, threshold), scale)
        now = to_full(robot_by_background(bg, cur, threshold), scale)
        out["method"] = "background"
    elif box is not None:
        wb = [int(round(v / scale)) for v in box]
        start_b = {"cx": wb[0] + (wb[2] - 1) / 2, "cy": wb[1] + (wb[3] - 1) / 2,
                   "x0": wb[0], "y0": wb[1], "x1": wb[0] + wb[2] - 1, "y1": wb[1] + wb[3] - 1,
                   "area": wb[2] * wb[3]}
        found = robot_by_template(base, wb, cur, None if search is None else int(search / scale))
        start, now = to_full(start_b, scale), to_full(found, scale)
        now["score"] = found["score"]
        out["method"] = "template"
        out["score"] = found["score"]
    else:
        regions = [to_full(r, scale) for r in changed_regions(base, cur, threshold)[:4]]
        out["method"] = "changes"
        out["changed"] = regions
        out["note"] = ("no --background or --box: these are the regions that changed "
                       "(the robot's old and new places); give one of them to get an offset")
        start = now = None

    out["start"], out["now"] = _xy(start), _xy(now)
    out["robot_box"] = None if now is None else [now["x0"], now["y0"], now["x1"], now["y1"]]
    if start is not None and now is not None:
        dx, dy = now["cx"] - start["cx"], now["cy"] - start["cy"]
        out["offset"] = [round(dx, 1), round(dy, 1)]
        out["distance"] = round(float(np.hypot(dx, dy)), 1)
    elif out["method"] != "changes":
        out["note"] = "robot not found in " + ("baseline" if start is None else "current")

    if target:
        t = to_full(tape(cur, target), scale_c)
        out["target"] = _xy(t)
        out["target_box"] = None if t is None else [t["x0"], t["y0"], t["x1"], t["y1"]]
        if t is not None and now is not None:
            out["to_target"] = [round(t["cx"] - now["cx"], 1), round(t["cy"] - now["cy"], 1)]
    return out


def annotate(baseline, current, result, out_path):
    """Save baseline | current with the found positions marked."""
    with Image.open(baseline) as f:
        a = f.convert("RGB")
    with Image.open(current) as f:
        b = f.convert("RGB").resize(a.size)
    w, h = a.size
    c = Image.new("RGB", (2 * w, h))
    c.paste(a, (0, 0))
    c.paste(b, (w, 0))
    d = ImageDraw.Draw(c)
    r = max(6, w // 60)

    def cross(x, y, colour):
        d.line((x - r, y, x + r, y), fill=colour, width=2)
        d.line((x, y - r, x, y + r), fill=colour, width=2)
        d.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=2)

    if result.get("start"):
        cross(*result["start"], (0, 255, 0))
        cross(result["start"][0] + w, result["start"][1], (0, 160, 0))
    if result.get("now"):
        cross(result["now"][0] + w, result["now"][1], (255, 40, 40))
    if result.get("robot_box"):
        x0, y0, x1, y1 = result["robot_box"]
        d.rectangle((x0 + w, y0, x1 + w, y1), outline=(255, 40, 40), width=2)
    if result.get("target"):
        cross(result["target"][0] + w, result["target"][1], (0, 200, 255))
    for reg in result.get("changed", []):
        d.rectangle((reg["x0"] + w, reg["y0"], reg["x1"] + w, reg["y1"]), outline=(255, 200, 0))
    d.text((6, 4), "baseline", fill=(255, 255, 0))
    d.text((w + 6, 4), f"now  offset={result.get('offset')}", fill=(255, 255, 0))
    c.save(out_path)
    return out_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 2)[2])
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--current", required=True)
    ap.add_argument("--background")
    ap.add_argument("--box", help="x,y,w,h of the robot in the baseline (full-size pixels)")
    ap.add_argument("--search", type=int, help="with --box: only look this many pixels around the start")
    ap.add_argument("--target", choices=sorted(TAPE_HUES))
    ap.add_argument("--threshold", type=float, default=DIFF_THRESHOLD)
    ap.add_argument("--width", type=int, default=WORK_WIDTH)
    ap.add_argument("--annotate", help="save baseline|current with marks here")
    a = ap.parse_args(argv)
    box = None
    if a.box:
        try:
            box = tuple(int(v) for v in a.box.split(","))
            assert len(box) == 4
        except (ValueError, AssertionError):
            ap.error("--box is x,y,w,h")
    try:
        r = locate(a.baseline, a.current, a.background, box, a.target, a.width,
                   a.threshold, a.search)
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    if a.annotate:
        r["annotated"] = annotate(a.baseline, a.current, r, a.annotate)
    print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
