# borgE

**@borgE** is the Claude Code agent for a small WALL-E figure that someone
rebuilt into a Borg-style robot around a Raspberry Pi. It came to us already
modded: it looks around the room, makes simple movements and avoids
obstacles. Nobody here wrote that code, so the first job is to understand
what's on it before changing anything.

## What @borgE owns

- **First contact.** Find the Pi, back up its SD card, read what's on it,
  and get SSH access.
- **The hardware record.** `docs/HARDWARE.md` lists every board, sensor,
  motor and servo, built from photos and from the Pi itself.
- **Talking to it.** A small control service on the Pi so an agent on the
  laptop can ask it to look, move, and report what its sensors see.
- **New behaviors**, once the original ones are understood and backed up.

## Ground rules

1. **Back up first.** The SD card gets imaged before anything is written to it.
   The original program is someone else's work and can't be replaced.
2. **It's fragile.** No motor or servo command runs unless Dominick is next to
   it and has said go. Moves start small and slow.
3. **No secrets in this repo.** It's public. WiFi passwords, SSH keys, tokens,
   disk images and raw photos stay off GitHub (see `.gitignore`).

## Where to start

| Question | File |
|---|---|
| What's next? | `TODO.md` |
| How do I find and reach the Pi? | `.github/skills/pi-contact/SKILL.md` |
| What hardware is on it? | `docs/HARDWARE.md` |
| What happened last session? | `docs/robots/MEMORY.md` |
| Who decides? | `.dom/BOSS.md` |
