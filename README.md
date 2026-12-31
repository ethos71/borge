# borgE

borgE is a small WALL-E figure that someone rebuilt into a robot before it
came to us. Inside is an early Arduino (the "designed by tinker.it" kind)
with a ladyada.net motor shield v1.0, two Sharp GP2D12 infrared distance
sensors, and an ultrasonic sensor in one eye. Out of the box it looks
around, makes simple moves and avoids obstacles. Nobody here had its source
code, so the work started with reading what was on it before changing
anything. A Claude Code agent does most of the work, with a person beside
the robot for every move.

## What's in this repo

- **Laptop tools** (`firmware/tools/`): drive borgE one short step at a time
  on its USB cord while a webcam on the floor watches, and let it park
  itself in a box of blue painter's tape. Details: `firmware/tools/README.md`.
- **`firmware/borge-cli.py`**: send borgE a few commands over USB and print
  what it says back. The tools use its serial settings.
- **The agent setup** (`.claude/`, `.github/`, `.dom/`): skills, prompts and
  the checks every change has to pass.

Not here yet: the robot's own program (borgE OS), the hardware record built
from photos and from the chip, and notes on the original program. They are
kept in a private copy while they're checked. `docs/HARDWARE.md`, `TODO.md`,
`CLAUDE.md` and the `pi-contact` skill here are from before we knew the
robot runs on an Arduino, not a Raspberry Pi.

## How the laptop tools fit together

```
webcam --> camview.py --> parkview.py --> autopark.py --> step.py --> USB --> borgE
           camera page    OpenCV view     planner         one capped move
           :8765          :8766
```

- `camview.py` serves the live webcam picture on this laptop only
  (127.0.0.1): take pictures, start and stop recordings.
- `parkview.py` finds the blue tape box, tracks the robot, and draws what
  the planner thinks on the live picture.
- `autopark.py` learns which way the robot faces from each straight move,
  lines it up and backs it into the box.
- `step.py` makes one move: check the front sensors, drive, always send
  stop, take a picture. Every move the tools make goes through it, and
  you can also run it by hand.

Also there:

- `locate.py` compares two pictures and says how far the robot moved.
- `usbguard.py` grabs the board the moment it's plugged in, so it stays still.
- `darkwatch.py` stops a recording when the camera cover is closed;
  `recwait.py` waits for a recording to end.

Needs Python 3 with numpy and Pillow (plus OpenCV for the parking tools:
`pip install numpy pillow opencv-python-headless`) and ffmpeg. The tests need
no robot, camera or ffmpeg:

```bash
python3 -m unittest discover -s firmware/tools/test -v
```

## Safety

- **Motion needs a person beside the robot.** Nothing moves unless someone
  is right there and has said go. `step.py` and `autopark.py` refuse without
  `--person-present`; pass it only when that's true.
- **The switch on the underside is the stop.** Keep a hand near it.
- **Every USB connect is a restart.** Opening the serial port resets the
  board, so treat plugging in or connecting like a move.
- **Small and short.** One step is at most 1 second, and on the USB cord
  (about 6 ft) there's a driving budget per session. Forward is refused when
  something is close in front. The tools refuse rather than quietly change a
  request.

## Ground rules for this repo

1. **Back up first.** The robot's firmware is read off the chip before
   anything new is loaded. The original program is someone else's work.
2. **Readings, not guesses.** Pin numbers and part names come from a photo,
   a board marking, the firmware or the chip.
3. **No secrets.** This repo is public. Passwords, keys, tokens, firmware
   dumps, raw photos and videos stay off GitHub (see `.gitignore`). Camera
   files go to `~/borge/camera` on the laptop, outside the repo.

## Where to start

| Question | File |
|---|---|
| How do I drive it a step at a time with a webcam watching? | `firmware/tools/README.md` |
| How does it park itself? | `firmware/tools/README.md` (Self-parking) |
| Who decides? | `.dom/BOSS.md` |
| What checks does a change have to pass? | `docs/eval-policy.md` |

## Thank you

borgE stands on a lot of other people's open-source work.

**The laptop tools in this repo**

- [Python](https://www.python.org/): every tool, mostly the standard library.
- [OpenCV](https://opencv.org/) ([opencv-python](https://github.com/opencv/opencv-python)):
  finding the tape box, tracking the robot and drawing the parking view.
- [NumPy](https://numpy.org/): the picture maths in the locator and the parking tools.
- [Pillow](https://python-pillow.org/): reading pictures, comparison pictures, brightness.
- [FFmpeg](https://ffmpeg.org/) (with [x264](https://www.videolan.org/developers/x264.html)):
  reading the webcam and recording videos.
- [PulseAudio](https://www.freedesktop.org/wiki/Software/PulseAudio/) /
  [PipeWire](https://pipewire.org/): sound for recordings, when a mic is given.

**Reading, building and testing the robot's firmware** (that part isn't
published yet)

- [AVRDUDE](https://github.com/avrdudes/avrdude): reading the chip's flash
  and loading new programs.
- [GCC](https://gcc.gnu.org/) for AVR, [AVR-LibC](https://github.com/avrdudes/avr-libc)
  and [GNU Binutils](https://www.gnu.org/software/binutils/): building the firmware.
- [Arduino AVR core](https://github.com/arduino/ArduinoCore-avr) and
  [arduino-cli](https://github.com/arduino/arduino-cli): building borgE OS for the
  old Diecimila board.
- [Adafruit Motor Shield library (AFMotor)](https://github.com/adafruit/Adafruit-Motor-Shield-library)
  and Adafruit's [motor shield guide](https://learn.adafruit.com/adafruit-motor-shield):
  the pin map and motor control of the ladyada v1 shield that borgE OS matches.
- [simavr](https://github.com/buserror/simavr): running the firmware on a simulated
  chip on the laptop, no robot needed.
- [python_wizard](https://github.com/ptwz/python_wizard): turning a spoken word
  into Speak & Spell style speech data; its tables are used by borgE's decoder.
- [eSpeak NG](https://github.com/espeak-ng/espeak-ng): text to speech for making words.
- [SciPy](https://scipy.org/): cleaning up voice clips.
- [Graphviz](https://graphviz.org/): the wiring diagrams.

**The agent setup**

- [superpowers](https://github.com/obra/superpowers) and
  [AI-DLC workflows](https://github.com/awslabs/aidlc-workflows): the vendored
  Claude Code skills in `.claude/skills/` (see `.claude/skills/VENDORED.md`).
- [actions/checkout](https://github.com/actions/checkout) and
  [actions/github-script](https://github.com/actions/github-script): the pull
  request review workflow.

And thanks to Matt Abate for reporting issue #1.
