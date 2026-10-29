# TODO — borgE

Status: ✅ done · 🟡 in progress · ⬜ not started · 🔒 blocked (on Dominick).
Every top-level open item carries a `**(Model: <tier>)**` tag (eval-enforced).
Rules: `CLAUDE.md`. How to reach the Pi: `.github/skills/pi-contact/SKILL.md`.

## Milestone 0 — Know what it is

- [ ] **Identify the hardware from Dominick's photos.** **(Model: sonnet)**
      Pi model, any HAT or driver board, camera, distance sensors, servos and
      motors, battery, power switch, SD card slot. Board markings are
      evidence; a guess is not. Verify: `docs/HARDWARE.md` has a row per
      part with the photo it came from, and unknowns are marked unknown.

## Milestone 1 — Back it up, read it

- [ ] **Image the SD card before anything else.** **(Model: sonnet)**
      Power off, pull the card, image it on the laptop to a path outside
      the repo, record size and sha256. Dominick handles the card. Verify:
      the image's partitions mount read-only and the sha256 is in memory.
- [ ] **Read the image.** **(Model: sonnet)** OS and version, hostname,
      user accounts, whether SSH is enabled, which WiFi it expects, and the
      robot program: where it lives, what language, how it starts. Verify:
      `docs/HARDWARE.md` "Software" section names the start mechanism and
      the main file.

## Milestone 2 — Get talking to it

- [ ] **Get it on the home network with SSH.** **(Model: sonnet)** Add the
      home WiFi and an SSH key from the laptop (Dominick types any password).
      Verify: `ssh borge 'cat /proc/device-tree/model'` prints the model.
- [ ] **Run the live inventory.** **(Model: haiku)** Verify:
      `inventory.sh` output saved to `docs/inventory/` with IPs and serials
      stripped, and `docs/HARDWARE.md` updated from it.

## Milestone 3 — A control channel

- [ ] **Small control service on the Pi.** **(Model: opus)** Endpoints for
      status, sensor readings and camera snapshot first (read-only), then
      look and move behind an explicit enable and a stop. Original behavior
      keeps working. Verify: read-only endpoints answer from the laptop;
      motion tested only with Dominick beside it.
- [ ] **MCP tools on the laptop** so a Claude session can call the control
      service. **(Model: sonnet)** Verify: a session reads a sensor value
      through the tool.

## 🟢 Ideas (Dominick picks)

- [ ] **Pick the first cool thing.** **(Model: haiku)** Candidates: talks
      back through a speaker in a Borg voice; follows a person with the
      camera; patrols and reports what it sees; responds to voice commands.
      Verify: Dominick's choice recorded here as a milestone.
