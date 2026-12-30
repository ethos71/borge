"""camview.py, camlib.py, darkwatch.py and recwait.py without a webcam: frames
are made-up JPEGs fed straight in; ffmpeg is replaced by a fake process."""
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import camlib     # noqa: E402
import camview    # noqa: E402
import darkwatch  # noqa: E402
import recwait    # noqa: E402


def jpeg(level, size=(64, 48)):
    buf = io.BytesIO()
    Image.new("RGB", size, (level, level, level)).save(buf, "JPEG")
    return buf.getvalue()


class FakeProc:
    def __init__(self, cmd, stdin=None, stdout=None):
        self.cmd = cmd
        self.stdin = io.BytesIO()
        self.closed = False
        self.stdin.close = self._close
        self.data = b""

    def _close(self):
        self.data = self.stdin.getvalue()
        self.closed = True

    def poll(self):
        return 0 if self.closed else None

    def wait(self, timeout=None):
        return 0


class SplitJpegs(unittest.TestCase):
    def test_frames_across_chunks(self):
        a, b = jpeg(10), jpeg(200)
        stream = b"junk" + a + b + a[:10]
        frames, rest = [], b""
        for i in range(0, len(stream), 7):            # arbitrary chunking
            got, rest = camlib.split_jpegs(rest + stream[i:i + 7])
            frames += got
        self.assertEqual(frames, [a, b])
        self.assertEqual(rest, a[:10])

    def test_marker_split_in_half(self):
        a = jpeg(10)
        frames, rest = camlib.split_jpegs(b"xx\xff")
        self.assertEqual((frames, rest), ([], b"\xff"))
        frames, rest = camlib.split_jpegs(rest + a[1:])
        self.assertEqual(frames, [a])


class Commands(unittest.TestCase):
    def test_record_without_mic_has_no_audio(self):
        cmd = camview.record_cmd("/x/out.mp4")
        self.assertNotIn("pulse", cmd)
        self.assertNotIn("-shortest", cmd)
        self.assertEqual(cmd[-1], "/x/out.mp4")

    def test_record_with_mic(self):
        cmd = camview.record_cmd("/x/out.mp4", mic="some-source")
        self.assertEqual(cmd[cmd.index("pulse") + 2], "some-source")
        self.assertIn("-shortest", cmd)

    def test_grab_uses_device(self):
        self.assertIn("/dev/video9", camview.grab_cmd("/dev/video9"))


class CameraPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.procs = []

        def popen(cmd, **kw):
            p = FakeProc(cmd, **kw)
            self.procs.append(p)
            return p

        self.cam = camview.Camera(self.tmp.name, popen=popen)
        self.srv = camview.serve(self.cam, 0)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def test_snap_before_and_after_a_frame(self):
        self.assertIn("error", self.cam.snap())
        with self.assertRaises(RuntimeError):
            camlib.snap(self.url)
        f = jpeg(120)
        self.cam.feed(f)
        path = camlib.snap(self.url)
        self.assertTrue(path.startswith(self.tmp.name))
        self.assertEqual(Path(path).read_bytes(), f)
        self.assertIn(Path(path).name, camlib.status(self.url)["recent"])

    def test_frame_and_404(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.url + "/frame.jpg", timeout=3)
        self.assertEqual(e.exception.code, 503)
        self.cam.feed(jpeg(50))
        with urllib.request.urlopen(self.url + "/frame.jpg", timeout=3) as r:
            self.assertEqual(r.read(), jpeg(50))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.url + "/nope", timeout=3)
        self.assertEqual(e.exception.code, 404)
        with urllib.request.urlopen(self.url + "/", timeout=3) as r:
            self.assertIn(b"Take picture", r.read())

    def test_stream_gives_frames(self):
        a = jpeg(30)
        self.cam.feed(a)
        frames = camlib.mjpeg_frames(self.url, timeout=5)
        threading.Timer(0.2, lambda: self.cam.feed(a)).start()
        self.assertEqual(next(frames), a)
        frames.close()

    def test_recording_start_feed_stop(self):
        s = camlib.http_json(self.url + "/rec/start", "POST")
        self.assertTrue(s["file"].endswith(".mp4"))
        self.assertTrue(camlib.status(self.url)["recording"])
        again = camlib.http_json(self.url + "/rec/start", "POST")
        self.assertEqual(again["note"], "already recording")
        self.cam.feed(jpeg(1))
        self.cam.feed(jpeg(2))
        out = camlib.rec_stop(self.url)
        self.assertEqual(out["file"], s["file"])
        self.assertEqual(len(self.procs), 1)
        self.assertEqual(self.procs[0].data, jpeg(1) + jpeg(2))
        self.assertFalse(camlib.status(self.url)["recording"])
        self.assertEqual(camlib.rec_stop(self.url)["note"], "not recording")

    def test_side_by_side(self):
        a, b, out = (str(Path(self.tmp.name) / n) for n in ("a.png", "b.png", "c.png"))
        Image.new("RGB", (64, 48)).save(a)
        Image.new("RGB", (32, 24), (255, 255, 255)).save(b)
        camlib.side_by_side(a, b, out, marks=[(1, 16, 12, (255, 0, 0))])
        with Image.open(out) as im:
            self.assertEqual(im.size, (128, 48))

    def test_settings_from_env(self):
        import os
        old = {k: os.environ.get(k) for k in ("BORGE_CAMERA_URL", "BORGE_CAMERA_DIR")}
        os.environ["BORGE_CAMERA_URL"] = "http://127.0.0.1:9999/"
        os.environ["BORGE_CAMERA_DIR"] = "~/cam-test"
        try:
            self.assertEqual(camlib.camera_url(), "http://127.0.0.1:9999")
            self.assertEqual(camlib.camera_dir(), Path("~/cam-test").expanduser())
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v



def textured():
    buf = io.BytesIO()
    im = Image.new("RGB", (64, 48))
    im.putdata([((x * 9) % 256, (y * 13) % 256, 90) for y in range(48) for x in range(64)])
    im.save(buf, "JPEG")
    return buf.getvalue()


class StreamProc:
    """Fake ffmpeg grabbing: stdout gives the frames, then ends."""
    def __init__(self, frames):
        self.stdout = io.BytesIO(b"".join(frames)); self.stderr = None; self.killed = False

    def terminate(self): self.killed = True
    def kill(self): self.killed = True
    def wait(self, timeout=None): return 0
    def poll(self): return 0


class LensCover(unittest.TestCase):
    """Camera off when the cover closes, on again when it opens (vi camera-app's rule)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cam = camview.Camera(self.tmp.name, popen=FakeProc)

    def tearDown(self):
        self.tmp.cleanup()

    def test_covered_is_black_and_flat(self):
        self.assertTrue(camview.covered(jpeg(0)))
        self.assertTrue(camview.covered(jpeg(8)))
        self.assertFalse(camview.covered(jpeg(30)))      # dim but not black
        self.assertFalse(camview.covered(textured()))
        self.assertFalse(camview.covered(b"not a jpeg"))

    def test_three_dark_seconds_turn_it_off_and_finish_recording(self):
        self.cam.rec_start()
        t = iter(range(100))
        procs = []
        def popen(cmd, **kw):
            p = StreamProc([textured()] + [jpeg(0)] * 5); procs.append(p); return p
        # one chunk per read: make each read return one frame
        frames = [textured()] + [jpeg(0)] * 5
        class OneByOne(StreamProc):
            def __init__(s): super().__init__([]); s.q = list(frames)
        def popen1(cmd, **kw):
            p = OneByOne(); p.stdout.read = lambda n, p=p: p.q.pop(0) if p.q else b""; procs.append(p); return p
        camview.read_camera(self.cam, "/dev/x", popen=popen1, clock=lambda: float(next(t)))
        self.assertFalse(self.cam.on)
        self.assertEqual(self.cam.reason, "cover closed")
        self.assertFalse(self.cam.recording())             # the recording was finished
        self.assertIsNone(self.cam.latest())               # no stale picture served
        self.assertTrue(procs[0].killed)                   # webcam released
        self.assertEqual(self.cam.status()["camera"], "off")

    def test_opening_the_cover_turns_it_back_on(self):
        self.cam.turn_off("cover closed")
        shots = [[jpeg(0)] * 3, [jpeg(0), textured()]]     # still closed, then open
        cmds = []
        def popen(cmd, **kw):
            cmds.append(cmd); return StreamProc(shots.pop(0))
        camview.camera_loop(self.cam, "/dev/x", popen=popen, sleep=lambda s: None, loops=2)
        self.assertTrue(self.cam.on)
        self.assertIn("-frames:v", cmds[0])                # a short look, not the stream

    def test_stop_button_stays_off(self):
        self.cam.turn_off("stopped")
        called = []
        camview.camera_loop(self.cam, "/dev/x", popen=lambda *a, **k: called.append(1),
                            sleep=lambda s: None, loops=3)
        self.assertEqual(called, [])                       # never opens the webcam
        self.cam.turn_on()
        self.assertTrue(self.cam.on)


class DarkWatch(unittest.TestCase):
    def test_brightness(self):
        self.assertLess(darkwatch.brightness(jpeg(5)), 10)
        self.assertGreater(darkwatch.brightness(jpeg(200)), 190)

    def test_fires_once_after_hold(self):
        w = darkwatch.DarkWatch(dark=25, hold=2)
        self.assertFalse(w.feed(10, 0.0))
        self.assertFalse(w.feed(10, 1.9))
        self.assertTrue(w.feed(10, 2.0))
        self.assertFalse(w.feed(10, 3.0))          # same dark spell: once
        self.assertFalse(w.feed(100, 3.5))         # light again
        self.assertFalse(w.feed(10, 4.0))
        self.assertTrue(w.feed(10, 6.1))

    def test_flicker_does_not_fire(self):
        w = darkwatch.DarkWatch(dark=25, hold=2)
        for i in range(20):
            self.assertFalse(w.feed(10 if i % 2 else 100, i * 0.5))

    def test_watch_stops_only_a_running_recording(self):
        t = [0.0]

        def clock():
            t[0] += 0.5
            return t[0]

        frames = [jpeg(200)] * 2 + [jpeg(3)] * 8
        stops = []
        darkwatch.watch(iter(frames), darkwatch.DarkWatch(), lambda: True,
                        lambda: stops.append(1) or {"file": "x"}, clock=clock, log=lambda *a: None)
        self.assertEqual(stops, [1])
        stops.clear()
        darkwatch.watch(iter(frames), darkwatch.DarkWatch(), lambda: False,
                        lambda: stops.append(1), clock=clock, log=lambda *a: None)
        self.assertEqual(stops, [])


class RecWait(unittest.TestCase):
    def test_returns_file_when_recording_ends(self):
        seq = iter([{"recording": False}, {"recording": True, "file": "v.mp4"},
                    {"recording": True, "file": "v.mp4"}, {"recording": False}])
        self.assertEqual(recwait.wait_finished(lambda: next(seq), sleep=lambda s: None), "v.mp4")

    def test_errors_are_retried_and_timeout(self):
        calls = []

        def status():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("page restarting")
            return {"recording": False}

        t = [0.0]

        def sleep(s):
            t[0] += s

        self.assertIsNone(recwait.wait_finished(status, sleep=sleep, clock=lambda: t[0],
                                                timeout=10))
        self.assertGreater(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
