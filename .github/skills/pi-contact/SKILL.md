---
name: pi-contact
description: Find borgE's Raspberry Pi on the network, back up its SD card, get SSH access, and take a read-only inventory. Use before any change to the Pi, and whenever the Pi can't be reached.
---

# pi-contact

Order matters. Each step is read-only until step 4.

1. **Find it.** Power the robot on near the router and run
   `scripts/find-pi.sh`. It lists neighbors whose MAC belongs to the
   Raspberry Pi Foundation, plus anything advertising itself over mDNS.
   No hit after two minutes powered on usually means it doesn't know the
   home WiFi. Go to step 2 and read the card.
2. **Back up the SD card** (power off first). Dominick pulls the card and
   puts it in the laptop's reader. Identify the device with `lsblk`, then
   image the whole device to a path outside this repo and record the sha256
   in `docs/robots/MEMORY.md`. Read the image's partitions mounted
   read-only. `references/first-contact.md` lists what to read.
3. **Get on the network.** Use whatever the OS on the card supports
   (NetworkManager connection or `wpa_supplicant.conf` on older images; on
   Raspberry Pi OS Bookworm and later, a NetworkManager file). Add an SSH
   public key for the laptop. Dominick types the WiFi password. Nothing
   with a secret in it is committed.
4. **Inventory.** `ssh borge 'bash -s' < scripts/inventory.sh` prints
   model, OS, buses, cameras, services and the likely robot program. It
   only reads.

Motion is out of scope for this skill. See CLAUDE.md rule 3.
