# What to read on borgE's SD card

Mount both partitions read-only from the image (or the card), then record
the answers in `docs/HARDWARE.md`.

## Boot partition (FAT)

- `config.txt`: enabled interfaces (`dtparam=i2c_arm=on`, `spi`, camera
  overlays, `dtoverlay=` lines name the HATs and sensors).
- `cmdline.txt`: anything unusual at boot.
- `ssh` or `userconf.txt`: whether SSH and a user were preset (older
  Raspberry Pi OS).

## Root partition (ext4)

- `/etc/os-release`: OS and version.
- `/etc/hostname`: the name it uses on the network.
- `/etc/passwd`: accounts with a home directory (`/home/*`).
- WiFi it knows: `/etc/NetworkManager/system-connections/` or
  `/etc/wpa_supplicant/wpa_supplicant.conf`. Read the network names only;
  never copy a password into notes.
- How the robot program starts: `/etc/systemd/system/*.service`,
  `/etc/rc.local`, `/var/spool/cron/crontabs/*`, `~/.config/autostart/`,
  `~/.bashrc` tail lines.
- The program itself: usually under `/home/<user>/`. Look for Python files
  importing `gpiozero`, `RPi.GPIO`, `adafruit_*`, `picamera2`/`cv2`,
  `smbus`, or a vendor kit library. The vendor library names the kit,
  and the kit names the pins.
- `pip list` equivalents: `/usr/local/lib/python3*/dist-packages/`,
  `~/.local/lib/python3*/site-packages/`, any `venv/` in the home dir.
