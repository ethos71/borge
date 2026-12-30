"""parkvision.py on made-up pictures: a blue tape U on a brown floor, seen at an angle.
Skips when OpenCV is missing. No real photos."""
import sys
import unittest
from pathlib import Path

import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if cv2 is not None:
    import parkvision  # noqa: E402
    import autopark    # noqa: E402

W, H = 640, 480


def scene(centre, axis_deg, arm=60, half_w=65, back_skew=0.0, seed=3):
    """Floor + blue U whose arms point opposite axis_deg (axis = way in, toward the back tape)."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), (60, 90, 120), np.uint8)                     # BGR brown
    img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
    a = np.deg2rad(axis_deg); ax = np.array([np.cos(a), np.sin(a)])
    pp = np.array([-ax[1], ax[0]])
    c = np.array(centre, float)
    back = c + ax * arm / 2
    c1, c2 = back + pp * half_w, back - pp * half_w * (1 + back_skew)
    t1, t2 = c1 - ax * arm, c2 - ax * arm
    blue = (200, 60, 20)                                                  # BGR strong blue
    for p, q in ((c1, c2), (c1, t1), (c2, t2)):
        cv2.line(img, tuple(map(int, p)), tuple(map(int, q)), blue, 13)
    return img


@unittest.skipIf(cv2 is None, "needs opencv-python-headless")
class BoxGeometry(unittest.TestCase):
    def check(self, centre, axis_deg, **kw):
        img = scene(centre, axis_deg, **kw)
        tape, mask = parkvision.find_tape(img)
        self.assertIsNotNone(tape)
        g = parkvision.box_geometry(mask)
        self.assertIsNotNone(g)
        c, ax, half_len, half_wid = g
        got = np.degrees(np.arctan2(ax[1], ax[0]))
        self.assertLess(abs((got - axis_deg + 180) % 360 - 180), 4, f"axis {got:.1f} vs {axis_deg}")
        # box_geometry's centre sits ~9 px toward the opening (the arm ends near the back are cleared
        # with the back strip); autopark's target T = centre + DEEP_PX * axis lands on the real centre
        T = c + ax * autopark.DEEP_PX
        self.assertLess(np.hypot(*(T - centre)), 5, f"target {T} vs {centre}")
        return g

    def test_like_the_first_real_box(self):      # measured 2026-12-30: axis_in 137.8 deg
        self.check((213, 358), 138)

    def test_other_ways_in(self):
        for deg in (0, 45, 90, -60, 170):
            with self.subTest(deg=deg):
                self.check((320, 360), deg)

    def test_robot_hiding_part_of_the_back(self):
        img = scene((300, 360), 138)
        cv2.rectangle(img, (270, 330), (330, 420), (90, 160, 190), -1)     # yellow-ish robot over the back
        _, mask = parkvision.find_tape(img)
        c, ax, _, _ = parkvision.box_geometry(mask)
        got = np.degrees(np.arctan2(ax[1], ax[0]))
        self.assertLess(abs((got - 138 + 180) % 360 - 180), 8)

    def test_no_tape(self):
        img = scene((300, 360), 138)
        img[:] = (60, 90, 120)
        tape, mask = parkvision.find_tape(img)
        self.assertIsNone(tape)
        self.assertIsNone(parkvision.box_geometry(mask))


@unittest.skipIf(cv2 is None, "needs opencv-python-headless")
class Tracker(unittest.TestCase):
    def test_follows_a_moved_patch(self):
        rng = np.random.default_rng(5)
        g = (rng.random((H, W)) * 255).astype(np.uint8)
        g = cv2.GaussianBlur(g, (5, 5), 0)
        t = parkvision.Tracker(g, (200, 200, 80, 90))
        moved = np.roll(np.roll(g, 25, axis=1), -15, axis=0)
        box, score = t.update(moved)
        self.assertEqual(box[:2], (225, 185))
        self.assertGreater(score, 0.9)


if __name__ == "__main__":
    unittest.main()
