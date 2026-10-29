# borgE — the modded WALL-E robot

A small WALL-E figure rebuilt around a Raspberry Pi with sensors: it looks
around, makes simple movements and avoids obstacles. It arrived already
modded, and nobody here knows its code yet. Chain of command:
`.dom/BOSS.md`. Session memory: `docs/robots/MEMORY.md`. Work list:
`TODO.md`. Hardware record: `docs/HARDWARE.md`.

## Commands

```bash
bash .github/skills/pi-contact/scripts/find-pi.sh            # look for the Pi on the LAN (read-only)
ssh borge 'bash -s' < .github/skills/pi-contact/scripts/inventory.sh   # read-only hardware + software inventory
.github/skills/eval-enforcement/scripts/check-policy.sh      # the ship gate
```

## Rules

1. **Back up before you write.** Image the SD card before the first change
   to the Pi and record its sha256 in `docs/robots/MEMORY.md`. Images live
   outside the repo, never on GitHub.
2. **Read before you change.** Find the program that runs today and how it
   starts (systemd unit, cron, rc.local, autostart) and write it down in
   `docs/HARDWARE.md` before changing anything. Don't disable or replace the
   original behavior until Dominick says so.
3. **Motion needs a human present.** Never send a motor or servo command
   unless Dominick is beside the robot and has said go in this session.
   First moves are small, slow and short. Have a stop ready (a kill command
   or the power switch) before the first move.
4. **Readings, not theories.** Say what you measured and how. If you
   don't know something, say so. Don't guess at pin numbers or part
   models; get them from a photo, a board marking, or the Pi itself.
5. **Public repo.** No WiFi passwords, keys, tokens, IP addresses, disk
   images, raw photos, or anything about the household. Credentials go
   onto the SD card or into `~/.ssh` on the laptop, never into a commit.
6. **No passwords or codes typed by Claude.** Dominick enters any password
   himself.
