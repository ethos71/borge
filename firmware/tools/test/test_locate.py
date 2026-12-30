"""locate.py on made-up pictures: a textured 'floor', a yellow-ish 'robot'
with a dark grille, a strip of blue 'tape'. No real photos."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import locate  # noqa: E402

W, H = 640, 480
RW, RH = 90, 110          # robot size in pixels


def floor(seed=1):
    rng = np.random.default_rng(seed)
    base = np.array([150, 115, 80], dtype=np.float32)              # brown planks
    planks = (np.arange(W)[None, :] // 70 % 2) * 12.0
    grain = rng.normal(0, 6, (H, W))
    img = base[None, None, :] + (planks + grain)[..., None]
    return img


def robot_patch():
    rng = np.random.default_rng(7)
    p = np.zeros((RH, RW, 3), dtype=np.float32) + [200, 170, 60]    # yellow body
    p[30:70, 20:70] = [40, 35, 30]                                   # dark grille
    p[10:25, 15:40] = [230, 230, 220]                                # eye
    p[10:25, 50:75] = [230, 230, 220]
    p[RH - 20:, :15] = p[RH - 20:, -15:] = [30, 30, 30]              # tracks
    return p + rng.normal(0, 4, p.shape)


def scene(robot_xy=None, tape_xy=None, gain=1.0, seed_noise=0):
    img = floor()
    if tape_xy:
        tx, ty = tape_xy
        img[ty:ty + 14, tx:tx + 160] = [70, 135, 230]               # bright blue tape
        img[0:80, 0:200] = [30, 50, 125]                            # bigger, dim blue: shadow/rug
    if robot_xy:
        x, y = robot_xy
        img[y:y + RH, x:x + RW] = robot_patch()
    img = img * gain + np.random.default_rng(100 + seed_noise).normal(0, 2, img.shape)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def centre(xy):
    return xy[0] + (RW - 1) / 2, xy[1] + (RH - 1) / 2


class Locate(unittest.TestCase):
    START, NOW = (380, 250), (300, 200)

    def assertNear(self, got, want, tol=3.0):
        self.assertIsNotNone(got)
        self.assertLessEqual(abs(got[0] - want[0]), tol, f"{got} vs {want}")
        self.assertLessEqual(abs(got[1] - want[1]), tol, f"{got} vs {want}")

    def test_background_method(self):
        r = locate.locate(scene(self.START, seed_noise=1), scene(self.NOW, seed_noise=2),
                          background=scene(None, seed_noise=3))
        self.assertEqual(r["method"], "background")
        self.assertNear(r["start"], centre(self.START))
        self.assertNear(r["now"], centre(self.NOW))
        self.assertNear(r["offset"], (-80, -50))
        self.assertAlmostEqual(r["distance"], float(np.hypot(80, 50)), delta=4)

    def test_background_method_survives_exposure_change(self):
        r = locate.locate(scene(self.START), scene(self.NOW, gain=1.15, seed_noise=2),
                          background=scene(None, seed_noise=3))
        self.assertNear(r["offset"], (-80, -50))

    def test_template_method(self):
        box = (*self.START, RW, RH)
        r = locate.locate(scene(self.START, seed_noise=1), scene(self.NOW, seed_noise=2), box=box)
        self.assertEqual(r["method"], "template")
        self.assertGreater(r["score"], 0.8)
        self.assertNear(r["offset"], (-80, -50))

    def test_template_search_window(self):
        box = (*self.START, RW, RH)
        r = locate.locate(scene(self.START), scene(self.NOW, seed_noise=2), box=box, search=120)
        self.assertNear(r["offset"], (-80, -50))

    def test_no_reference_lists_changed_regions(self):
        r = locate.locate(scene(self.START), scene((100, 60), seed_noise=2))
        self.assertEqual(r["method"], "changes")
        self.assertIsNone(r["start"])
        centres = sorted((c["cx"], c["cy"]) for c in r["changed"][:2])
        self.assertNear(centres[0], centre((100, 60)))
        self.assertNear(centres[1], centre(self.START))

    def test_robot_missing(self):
        r = locate.locate(scene(self.START), scene(None, seed_noise=2),
                          background=scene(None, seed_noise=3))
        self.assertIsNone(r["now"])
        self.assertIn("not found", r["note"])

    def test_blue_tape_target(self):
        tape = (60, 360)
        r = locate.locate(scene(self.START, tape), scene(self.NOW, tape, seed_noise=2),
                          background=scene(None, tape, seed_noise=3), target="blue")
        self.assertNear(r["target"], (tape[0] + 79.5, tape[1] + 6.5))
        want = (tape[0] + 79.5 - centre(self.NOW)[0], tape[1] + 6.5 - centre(self.NOW)[1])
        self.assertNear(r["to_target"], want)

    def test_sizes_must_match(self):
        small = scene(self.START).resize((320, 240))
        with self.assertRaises(ValueError):
            locate.locate(scene(self.START), small)


class Pieces(unittest.TestCase):
    def test_blobs(self):
        m = np.zeros((20, 30), bool)
        m[2:6, 2:6] = True          # 16
        m[10:18, 20:25] = True      # 40
        b = locate.blobs(m)
        self.assertEqual([x["area"] for x in b], [40, 16])
        self.assertEqual((b[0]["x0"], b[0]["y0"], b[0]["x1"], b[0]["y1"]), (20, 10, 24, 17))
        self.assertEqual(locate.blobs(m, min_area=20)[0]["area"], 40)
        self.assertEqual(len(locate.blobs(m, min_area=20)), 1)

    def test_ncc_finds_exact_patch(self):
        rng = np.random.default_rng(3)
        img = rng.random((60, 80)).astype(np.float32)
        m = locate.ncc_map(img, img[20:35, 30:50])
        self.assertEqual(np.unravel_index(int(np.argmax(m)), m.shape), (20, 30))
        self.assertAlmostEqual(float(m.max()), 1.0, places=3)

    def test_box_blur_keeps_mean_of_flat(self):
        a = np.full((10, 12), 5.0)
        np.testing.assert_allclose(locate.box_blur(a, 2), a)


class Cli(unittest.TestCase):
    def test_cli_with_annotation(self):
        with tempfile.TemporaryDirectory() as td:
            p = {n: str(Path(td) / f"{n}.png") for n in ("base", "now", "bg", "out")}
            scene((380, 250)).save(p["base"])
            scene((300, 200), seed_noise=2).save(p["now"])
            scene(None, seed_noise=3).save(p["bg"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = locate.main(["--baseline", p["base"], "--current", p["now"],
                                  "--background", p["bg"], "--annotate", p["out"]])
            self.assertEqual(rc, 0)
            r = json.loads(buf.getvalue())
            self.assertEqual(r["annotated"], p["out"])
            with Image.open(p["out"]) as im:
                self.assertEqual(im.size, (2 * W, H))

    def test_cli_bad_file(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = locate.main(["--baseline", "/nonexistent.jpg", "--current", "/nonexistent.jpg"])
        self.assertEqual(rc, 1)
        self.assertIn("error", json.loads(buf.getvalue()))


if __name__ == "__main__":
    unittest.main()
