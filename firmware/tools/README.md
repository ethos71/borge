# Camera-guided moves on the USB cord

Laptop tools for driving borgE a little at a time while a webcam on the floor
watches. The loop: take a picture with the robot at its start spot (the
**baseline**), drive one short step, take a picture, compare it with the
baseline, decide the next step, repeat. An agent (or a person) can run every
step from the command line.

Python 3 with numpy and Pillow, plus ffmpeg on PATH for the camera page. The
serial port settings come from `firmware/borge-cli.py`. The tools talk to
**borgE OS**, the program on the robot's Arduino, with a few one-line
commands (`status`, `mode remote`, `drive L R MS`, `stop`, `log`). borgE OS
itself isn't in this repo yet. Opening the serial port needs the `dialout`
group.

## Safety rules

- **Motion only with a person beside the robot**, hand near the underside
  switch. **The switch is the stop.** `step.py` won't move without
  `--person-present`; pass it only when that is true.
- **Every connect is a restart.** Opening the serial port resets the board
  (borgE OS then starts in still mode). Treat a connect like a move.
- **On the cord, no more than about 3 s of driving in all** (the USB cord is
  about 6 ft; a cord pulled tight has flipped the robot). `step.py` counts every
  step against a session budget (default 3000 ms) and refuses once it is used.
  Reset it with `--new-session` only when the camera shows the robot back at
  the start spot.
- **One step is at most 1 s** (`step.py` refuses longer; the firmware's
  deadman stops every drive by itself too).
- **Forward is refused when something is close in front**: the same rule as the
  firmware's guard (a low front sensor at or under `guard` inches, default 10).
  Backing up is still allowed.
- Pictures and videos stay on the laptop (`~/borge/camera` by default), never
  in the repo.

Speeds are -255..255, capped by the firmware's `maxspeed` (default 160), so
255 means 160. Measured on the floor: below about 122 the tracks only buzz.
`drive L R`: both positive = forward, both negative = back, opposite signs =
turn on the spot.

## The tools

| File | What it does |
|---|---|
| `camview.py` | Camera page on http://127.0.0.1:8765/: live view, Take picture, Start/Stop recording, Start/Stop camera (`/snap`, `/rec/start`, `/rec/stop`, `/camera/start`, `/camera/stop`, `/status`, `/frame.jpg`, `/stream`). Turns itself off when the webcam's lens cover closes (picture uniform black for 3 s; recording finished, webcam released) and back on when it opens (checked every 3 s), the same rule as the vi camera app. |
| `darkwatch.py` | Stops the recording when the picture stays dark for 2 s (camera cover closed), so the person beside the robot can end it. |
| `recwait.py` | Waits until a recording finishes and prints the file. |
| `usbguard.py` | Opens the port the moment borgE appears on USB (that resets it into still), stops it if it still started seek, prints `status` and the run diary, and holds it still until unplugged. |
| `step.py` | One step: connect, check the front sensors, `mode remote`, one `drive`, `stop` (always), picture. Prints JSON. |
| `locate.py` | Finds the robot in a picture and reports its offset in pixels from the baseline, and from a coloured tape marker. Prints JSON. |
| `livestate.py` | Shared live file (`~/borge/camera/live.json`): every USB tool writes borgE's last readings and its commands/replies there; `parkview.py` draws them. `BORGE_LIVE=off` turns it off. |
| `maketag.py` | Print sheet for borgE's AprilTag (tag36h11 id 0, 4/5/6 cm, with a FRONT arrow): `~/borge/camera/borge-apriltag.pdf`. Print at 100 %, stick flat on top of borgE, arrow to its front. |
| `parkview.py` | Parking view on http://127.0.0.1:8766/: the live picture with the tape box, the tracked robot, the planner's target, line-up point, path and believed heading drawn on it (OpenCV), borgE's sensor readings on the robot (eye and floor in inches: green clear, red near, yellow = ghost range 8 in or less; track arrows; head), and a panel on the right with which part of borgE's program is in charge (worked out from its readings), what the laptop tool is doing, and the last messages. Live while `usbguard.py` holds the port: it turns telemetry on. `/state` gives the tracked box as JSON. |
| `autopark.py` | Parks borgE in a blue tape U by itself: reads the robot's place from `parkview.py`, learns its heading from each straight move, turns and backs in, every move through `step.py`. |
| `parkvision.py` | Tape-box finder (three strips fitted as lines) and template tracker shared by the two above. |
| `borge_link.py`, `camlib.py` | Shared serial and camera helpers. |

## Settings

Everything has a flag; these environment variables set the defaults, so no
machine-specific name has to be written into a file:

| Variable | Default | Used by |
|---|---|---|
| `BORGE_PORT` | `/dev/ttyUSB0` | step, usbguard |
| `BORGE_CAMERA_DEVICE` | `/dev/video0` | camview |
| `BORGE_CAMERA_MIC` | none (no sound) | camview (a PulseAudio source: `pactl list short sources`) |
| `BORGE_CAMERA_DIR` | `~/borge/camera` | camview, step (session file) |
| `BORGE_CAMERA_URL` | `http://127.0.0.1:8765` | step, darkwatch, recwait |
| `BORGE_DRIVE_BUDGET_MS` | `3000` | step |
| `BORGE_NAV_STATE` | `$BORGE_CAMERA_DIR/nav-session.json` | step |

## A session

```bash
python3 firmware/tools/camview.py --device /dev/video0 &        # open http://127.0.0.1:8765/
python3 firmware/tools/darkwatch.py &                           # optional: cover closed = stop recording

# Robot at the start spot, person beside it:
curl -s -X POST http://127.0.0.1:8765/snap             # -> {"file": ".../borge-...jpg"}  = baseline
# (best) also a picture of the same view with the robot lifted out = background
python3 firmware/tools/step.py --new-session

# One step: 0.6 s back, then compare
sg dialout -c 'python3 firmware/tools/step.py --person-present -160 -160 600 --baseline BASE.jpg'
python3 firmware/tools/locate.py --baseline BASE.jpg --current NOW.jpg --background EMPTY.jpg \
    --target blue --annotate cmp.jpg
python3 firmware/tools/step.py --budget                         # driving left this session
```

`step.py` exits 0 when it drove, 2 when it refused (nothing moved; the JSON
says why), 1 on an error (`stop` has still been sent if the port was open).

`locate.py` has three ways to find the robot:

- `--background EMPTY.jpg` (best): the robot is the largest region that
  differs from the empty view, in the baseline and in the current picture.
- `--box x,y,w,h`: where the robot is in the baseline; it is found in the
  current picture by matching that patch (`score` near 1 = a good match).
- neither: it lists the regions that changed (the robot's old and new places).

Brightness changes (webcams re-adjust exposure) are evened out before
comparing. The camera must not move between pictures. Pixel offsets are not
distances: up in the picture is usually away from the camera, and the same
offset is fewer inches near the camera than far from it.

## Tests

No robot, camera or ffmpeg needed: a pretend borgE OS on a pseudo-terminal,
made-up pictures, a fake ffmpeg process.

```bash
python3 -m unittest discover -s firmware/tools/test -v
```

The ship gate runs them too (`.github/evals/tools/test_nav_tools.py`).

## Finding borgE from any angle (AprilTag)

borgE wears an AprilTag (an open-source fiducial marker from robotics research, detected with
OpenCV's `aruco` module) flat on top. In every picture the parking view finds it anywhere and
from any camera angle, with no starting box: the tag's corners give borgE's heading, and its
tilt plus its height above the floor give the floor point under it, which is what parking
steers into the box. The floor's tilt is averaged over many pictures (the camera stays put),
which also picks the right one of the two tilts a small tag fits. When the tag is hidden for a
moment, the old template tracker, re-aimed at every sighting, carries on. `autopark.py` takes
the heading straight from the tag, so it no longer needs a test move to learn it.

```bash
python3 firmware/tools/maketag.py                       # print ~/borge/camera/borge-apriltag.pdf
python3 firmware/tools/parkview.py --tag-cm 5 --tag-height-cm H   # H = tag's height above the floor
```

Tested on rendered pictures (camera 40-70 deg down, borgE turned any way, off-centre): floor
point within 10 px from one picture and 3 px with the averaged tilt, heading within 5 deg.
Limit: the camera has to look down at borgE; from 30 deg down the tag is seen nearly edge-on
and isn't found. The tag must be at least about 20 px across in the picture.

## Self-parking (autopark)

A blue painter's-tape U on the floor, open side facing out, a bit wider than
the robot. `parkview.py` and `autopark.py` need OpenCV
(`pip install opencv-python-headless numpy`).

```bash
python3 firmware/tools/camview.py --device /dev/video0 &
python3 firmware/tools/parkview.py X Y W H &      # a box around the robot in the picture
# open http://127.0.0.1:8766/ and check the green box is on the robot
# person beside the robot, hand near the switch:
sg dialout -c 'python3 firmware/tools/autopark.py --person-present'
```

What it does: finds the box centre and the way in from the tape; one 0.8 s
probe move to learn which way the front points; drives to a line-up point
110 px out on the box's axis; backs in, steering at the target, straight for
the last stretch; squares up to within 4 degrees. It stops by itself if the
tracker loses the robot, after 25 moves or 25 s of driving, or if the robot
gets more than 330 px from the box. Each move is logged to
`~/borge/camera/autopark-log.jsonl`.

Measured on borgE (2026-12-30, laptop webcam on the floor, robot on the USB
cord): two runs from about 1.5 ft out. Run 1: 8 moves, 5.0 s of driving,
ended about 8 degrees crooked with the left track on the tape (end check was
12 degrees then). Run 2, after the fix: 9 moves, 4.5 s, 2 px from target,
within 1 degree, both tracks inside the tape.

Run 3, starting far from the camera: stopped itself after
the probe, because 0.5 s moved the robot under 10 px in the picture (fixed:
0.8 s probe, 6 px). Run 4: said "parked" but was 34 px to the side; it had
started backing in 30 px off the line with a heading measured from a 7 px move
(fixed: line up within 8 px, straight moves at least 0.4 s, pull out and retry
when more than 10 px off in the last stretch, "parked" only within 12 px, exit
code 3 otherwise). Run 5, from where run 4 ended: 12 moves, 7.7 s, 2 px from
target, both tracks inside (left track at the tape's inner edge).

Run 8 (2026-12-30, after about 1.5 h of tests on one battery): hit the 25-move
limit. Turns came out at a quarter of the asked angle and straight moves at
half speed (0.02 px/ms against 0.044), and the turn rate wasn't learned because
measurements under 0.4x were thrown away. Now it learns from 0.1x to 3x, also
while backing in. Run 9, same spot: 15 moves, 9.1 s, 7 px from target.
