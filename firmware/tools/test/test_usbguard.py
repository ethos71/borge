"""usbguard.py against a pretend robot on a pseudo-terminal."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import borge_link  # noqa: E402
import usbguard    # noqa: E402
from fake_borge import FakeBorge  # noqa: E402


class Guard(unittest.TestCase):
    def run_guard(self, fake, unplug_after):
        fd = fake.open_and_boot(borge_link.open_port)(fake.path)
        link = borge_link.Link(fd)
        link.port_path = fake.path
        lines, checks = [], [0]

        def exists(_):
            checks[0] += 1
            return checks[0] < unplug_after

        try:
            with self.assertRaises(OSError):
                usbguard.guard(link, exists, lambda *a: lines.append(" ".join(map(str, a))),
                               status_after=0.2, log_after=0.4)
        finally:
            import os
            os.close(fd)
            fake.close()
        return lines

    def test_seek_start_is_stopped_then_status_and_diary(self):
        fake = FakeBorge(start="seek")
        lines = self.run_guard(fake, unplug_after=4)
        self.assertEqual(fake.commands, ["stop", "status", "log", "telemetry on"])
        text = "\n".join(lines)
        self.assertIn("start=seek", text)
        self.assertIn("S t=", text)
        self.assertIn("LOG last", text)

    def test_still_start_is_left_alone(self):
        fake = FakeBorge(start="still")
        self.run_guard(fake, unplug_after=4)
        self.assertEqual(fake.commands, ["status", "log", "telemetry on"])


class Catch(unittest.TestCase):
    def test_retries_until_it_opens(self):
        tries = []

        def open_fn(p):
            tries.append(p)
            if len(tries) < 3:
                raise OSError("busy")
            return 42

        self.assertEqual(usbguard.catch("/dev/x", open_fn, lambda p: True, lambda s: None), 42)
        self.assertEqual(len(tries), 3)

    def test_gives_up_when_port_vanishes(self):
        seq = iter([True, False])

        def open_fn(p):
            raise OSError("busy")

        self.assertIsNone(usbguard.catch("/dev/x", open_fn, lambda p: next(seq), lambda s: None))


if __name__ == "__main__":
    unittest.main()
