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



@unittest.skipIf(cv2 is None, "needs opencv")
class Live(unittest.TestCase):
    """The right-hand panel names the firmware layer in charge from the same numbers it uses."""
    def ex(self, **b):
        b.setdefault("at", 1); return parkvision.explain(b, 0.5)

    def test_modes(self):
        self.assertEqual(parkvision.explain({}, None)[0], "no live data")
        self.assertEqual(self.ex(mode="still")[0], "STILL mode")
        self.assertEqual(self.ex(mode="remote", a4=5, a5=31)[1][2], ("front guard: forward blocked", True))

    def active(self, **b):
        return [s for s, on in self.ex(mode="seek", **b)[1] if on]

    def test_seek_layers(self):
        self.assertTrue(self.active(st=0, a3=30, a4=31, a5=31, head=135)[0].startswith("6 explore"))
        self.assertTrue(self.active(st=0, a3=30, a4=6, a5=31, head=135)[0].startswith("4 avoid"))
        self.assertTrue(self.active(st=0, a3=10, a4=31, a5=31, head=135)[0].startswith("5 found"))
        self.assertTrue(self.active(st=0, a3=7, a4=31, a5=31, head=135)[0].startswith("6 explore"))  # ghost range
        self.assertTrue(self.active(st=2, a3=30, a4=31, a5=31, head=135)[0].startswith("1 waiting"))

    def test_draw_adds_panel(self):
        img = np.zeros((360, 640, 3), np.uint8)
        out = parkvision.draw_live(img, [100, 100, 80, 80], {"borge": {"at": 10, "mode": "seek", "a3": 7, "st": 0}}, now=10.5)
        self.assertEqual(out.shape, (360, 640 + 330, 3))

if __name__ == "__main__":
    unittest.main()


def render_tag(K, rvec, tvec, tag_cm, W=640, H=480, bg=150):
    """Picture of the tag lying flat at pose (rvec, tvec), like on top of borgE."""
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    m = cv2.aruco.generateImageMarker(d, 0, 400, borderBits=1)
    m = cv2.copyMakeBorder(m, 100, 100, 100, 100, cv2.BORDER_CONSTANT, value=255)   # white margin
    s = tag_cm / 2 * 600 / 400                                          # margin included
    obj = np.array([[-s, s, 0], [s, s, 0], [s, -s, 0], [-s, -s, 0]], float)
    im, _ = cv2.projectPoints(obj, rvec, tvec, K, None)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [600, 0], [600, 600], [0, 600]]), np.float32(im.reshape(4, 2)))
    img = cv2.warpPerspective(m, M, (W, H), borderValue=bg)
    ok, enc = cv2.imencode(".jpg", cv2.GaussianBlur(img, (3, 3), 0), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return cv2.cvtColor(cv2.imdecode(enc, 0), cv2.COLOR_GRAY2BGR)


@unittest.skipIf(cv2 is None, "needs opencv-python-headless")
class AprilTag(unittest.TestCase):
    """Tag on top of borgE seen from different camera heights and robot headings."""
    def pose(self, cam_tilt_deg, yaw_deg, x_cm, dist_cm, height_cm):
        # camera looks down at cam_tilt_deg; floor z=0; tag on borgE at (x, dist) facing yaw
        t = np.radians(cam_tilt_deg)
        Rcw = np.array([[1, 0, 0], [0, -np.sin(t), -np.cos(t)], [0, np.cos(t), -np.sin(t)]])   # world->cam
        cam_pos = np.array([0.0, 0.0, dist_cm * np.tan(t)])            # above the floor
        y = np.radians(yaw_deg)
        Rwt = np.array([[np.cos(y), -np.sin(y), 0], [np.sin(y), np.cos(y), 0], [0, 0, 1]])   # tag->world
        tag_world = np.array([x_cm, dist_cm, height_cm])
        R = Rcw @ Rwt; tvec = Rcw @ (tag_world - cam_pos)
        rvec, _ = cv2.Rodrigues(R)
        def proj(pw):
            p, _ = cv2.projectPoints(np.array([pw], float), np.zeros(3), np.zeros(3), self.K, None)
            return p.reshape(2)
        pc = lambda pw: Rcw @ (np.array(pw) - cam_pos)   # noqa: E731
        g = proj(pc([x_cm, dist_cm, 0])); f = proj(pc([x_cm + 10 * -np.sin(y), dist_cm + 10 * np.cos(y), 0]))
        true_h = np.degrees(np.arctan2(*(f - g)[::-1]))
        return rvec, tvec, g, true_h

    def setUp(self):
        self.K = parkvision.camera_matrix(640, 480)

    def test_position_and_heading_from_many_views(self):
        worst_p = worst_h = 0
        for tilt in (40, 55, 70):         # camera looking down 40-70 deg
            for yaw in (0, 70, 135, 200, 290):
                for x in (-12, 0, 10):
                    rvec, tvec, g, th = self.pose(tilt, yaw, x, 45, 14)
                    img = render_tag(self.K, rvec, tvec, 5.0)
                    t = parkvision.find_tag(img, 5.0, 14, self.K)
                    self.assertIsNotNone(t, (tilt, yaw, x))
                    worst_p = max(worst_p, float(np.hypot(*(t["ground"] - g))))
                    worst_h = max(worst_h, abs((t["h"] - th + 180) % 360 - 180))
        self.assertLess(worst_p, 10.0)     # px, from one picture
        self.assertLess(worst_h, 5.0)      # deg

    def test_averaged_floor_tilt_is_better(self):
        # the parking view averages the floor normal over many pictures (fixed camera)
        worst = 0
        for yaw in (0, 70, 135, 200, 290):
            for x in (-12, 0, 10):
                rvec, tvec, g, th = self.pose(70, yaw, x, 45, 14)
                t = np.radians(70); true_up = np.array([0, -np.cos(t), -np.sin(t)])   # floor up, camera coords
                f = parkvision.find_tag(render_tag(self.K, rvec, tvec, 5.0), 5.0, 14, self.K, floor_up=true_up)
                worst = max(worst, float(np.hypot(*(f["ground"] - g))))
        self.assertLess(worst, 3.0)

    def test_too_flat_a_view_is_not_found(self):
        # camera only 30 deg down and the tag 14 cm up: seen nearly edge-on (50 x 12 px)
        rvec, tvec, g, th = self.pose(30, 0, 0, 45, 14)
        self.assertIsNone(parkvision.find_tag(render_tag(self.K, rvec, tvec, 5.0), 5.0, 14, self.K))

    def test_no_tag(self):
        self.assertIsNone(parkvision.find_tag(np.full((480, 640, 3), 128, np.uint8)))
