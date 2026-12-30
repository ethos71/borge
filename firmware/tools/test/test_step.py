"""step.py and borge_link.py against a pretend robot on a pseudo-terminal."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import borge_link  # noqa: E402
import step        # noqa: E402
from fake_borge import FakeBorge  # noqa: E402


class StatusParsing(unittest.TestCase):
    def test_parse_status(self):
        s = borge_link.parse_status(FakeBorge.status_line(
            type("F", (), {"mode": "still", "a4": 9, "a5": 31, "guard": 10})()))
        self.assertEqual((s["a4"], s["a5"], s["guard"], s["mode"]), (9, 31, 10, "still"))
        self.assertIsNone(borge_link.parse_status("OK stop"))

    def test_forward_blocked_rule(self):
        fb = borge_link.forward_blocked
        self.assertTrue(fb({"a4": 10, "a5": 31, "guard": 10}))     # at the guard = blocked
        self.assertTrue(fb({"a4": 31, "a5": 4, "guard": 10}))
        self.assertFalse(fb({"a4": 11, "a5": 31, "guard": 10}))
        self.assertFalse(fb({"a4": 1, "a5": 1, "guard": 0}))       # guard off
        self.assertTrue(fb({"a4": 31, "guard": 10}))               # unknown = not safe
        self.assertTrue(fb(None))

    def test_spin_is_not_forward(self):           # same rule as the firmware since 2026-12-30
        self.assertFalse(step.is_forward(255, -255))
        self.assertFalse(step.is_forward(-255, 255))
        self.assertTrue(step.is_forward(255, 0))     # pivot on one track: nose goes forward
        self.assertTrue(step.is_forward(255, 255))
        self.assertFalse(step.is_forward(-255, -255))


class Caps(unittest.TestCase):
    def test_step_length(self):
        for ms in (0, -5, 1001, 5000):
            with self.assertRaises(step.Refused):
                step.check_request(150, 150, ms, 0, 3000)
        self.assertEqual(step.check_request(150, 150, 1000, 0, 3000), [])

    def test_speed_range_and_zero(self):
        with self.assertRaises(step.Refused):
            step.check_request(256, 0, 500, 0, 3000)
        with self.assertRaises(step.Refused):
            step.check_request(0, 0, 500, 0, 3000)

    def test_budget(self):
        step.check_request(150, 150, 1000, 2000, 3000)
        with self.assertRaises(step.Refused) as e:
            step.check_request(150, 150, 1000, 2500, 3000)
        self.assertIn("new-session", str(e.exception))

    def test_slow_speed_warns(self):
        w = step.check_request(100, -160, 500, 0, 3000)
        self.assertEqual(len(w), 1)
        self.assertIn("buzz", w[0])


class StepOnFakeRobot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "nav.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_step(self, fake, L, R, ms, budget=3000):
        try:
            return step.run_step(fake.path, L, R, ms, self.state, budget, boot_s=1.0,
                                 open_fn=fake.open_and_boot(borge_link.open_port))
        finally:
            fake.close()

    def test_drives_and_always_stops(self):
        fake = FakeBorge()
        out = self.run_step(fake, 200, 200, 300)
        self.assertEqual(out["result"], "driven")
        self.assertEqual(fake.commands, ["status", "mode remote", "drive 200 200 300", "stop"])
        self.assertEqual(json.loads(self.state.read_text())["used_ms"], 300)
        self.assertEqual(out["status_before"]["a4"], 31)

    def test_refuses_forward_when_front_sensor_close(self):
        fake = FakeBorge(a4=6)
        with self.assertRaises(step.Refused) as e:
            self.run_step(fake, 150, 150, 500)
        self.assertIn("a4=6", str(e.exception))
        self.assertNotIn("mode remote", fake.commands)
        self.assertFalse(any(c.startswith("drive") for c in fake.commands))
        self.assertEqual(fake.commands[-1], "stop")
        self.assertFalse(self.state.exists())          # nothing counted

    def test_backing_up_is_allowed_when_front_is_close(self):
        fake = FakeBorge(a4=6)
        out = self.run_step(fake, -160, -160, 400)
        self.assertEqual(out["result"], "driven")

    def test_firmware_refusal_is_reported(self):
        fake = FakeBorge(drive_reply="ERR blocked: something in front")
        out = self.run_step(fake, 150, 150, 400)
        self.assertEqual(out["result"], "blocked")
        self.assertEqual(fake.commands[-1], "stop")

    def test_stop_blocked_during_drive(self):
        fake = FakeBorge(stop_blocked_after=0.1)
        out = self.run_step(fake, 150, 150, 800)
        self.assertEqual(out["result"], "blocked")

    def test_seek_start_is_stopped_first(self):
        fake = FakeBorge(start="seek")
        self.run_step(fake, -150, -150, 200)
        self.assertEqual(fake.commands[0], "stop")
        self.assertEqual(fake.commands[-1], "stop")

    def test_error_reply_still_stops(self):
        fake = FakeBorge(drive_reply="ERR bad args")
        with self.assertRaises(RuntimeError):
            self.run_step(fake, 150, 150, 400)
        self.assertEqual(fake.commands[-1], "stop")

    def test_budget_spans_steps_and_refuses_before_connecting(self):
        for _ in range(3):
            self.run_step(FakeBorge(), -150, -150, 1000)
        opened = []
        with self.assertRaises(step.Refused):
            step.run_step("/nonexistent", -150, -150, 1000, self.state, 3000,
                          open_fn=lambda p: opened.append(p))
        self.assertEqual(opened, [])
        self.assertEqual(json.loads(self.state.read_text())["used_ms"], 3000)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = str(Path(self.tmp.name) / "nav.json")

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = step.main(["--state", self.state, *args])
        return rc, json.loads(buf.getvalue().strip().splitlines()[-1])

    def test_motion_needs_person_present(self):
        rc, out = self.main("--port", "/nonexistent", "150", "150", "500")
        self.assertEqual(rc, 2)
        self.assertIn("person", out["why"])

    def test_too_long_is_refused_not_capped(self):
        rc, out = self.main("--person-present", "--port", "/nonexistent", "150", "150", "1500")
        self.assertEqual(rc, 2)
        self.assertIn("1..1000", out["why"])

    def test_budget_and_new_session(self):
        Path(self.state).write_text(json.dumps({"used_ms": 2500, "steps": [{}]}))
        rc, out = self.main("--budget", "--budget-ms", "3000")
        self.assertEqual((rc, out["left_ms"]), (0, 500))
        self.main("--new-session")
        rc, out = self.main("--budget")
        self.assertEqual(out["used_ms"], 0)

    def test_port_from_env(self):
        old = os.environ.get("BORGE_PORT")
        os.environ["BORGE_PORT"] = "/dev/ttyACM9"
        try:
            self.assertEqual(borge_link.port_from_env(), "/dev/ttyACM9")
            self.assertEqual(borge_link.port_from_env("/dev/x"), "/dev/x")
        finally:
            if old is None:
                del os.environ["BORGE_PORT"]
            else:
                os.environ["BORGE_PORT"] = old


if __name__ == "__main__":
    unittest.main()
