#!/usr/bin/env bash
# Read-only inventory of borgE's Pi. Run on the Pi:
#   ssh borge 'bash -s' < .github/skills/pi-contact/scripts/inventory.sh
# Changes nothing. Strip IPs and serial numbers before saving output to the repo.
set -uo pipefail
section() { echo; echo "== $*"; }

section "Model";       tr -d '\0' < /proc/device-tree/model 2>/dev/null; echo
section "OS";          grep -E '^(PRETTY_NAME|VERSION_CODENAME)=' /etc/os-release
section "Kernel";      uname -r
section "Uptime/temp"; uptime; command -v vcgencmd >/dev/null && vcgencmd measure_temp
section "Boot config (interfaces + overlays)"
grep -h -E '^(dtparam|dtoverlay|camera_auto_detect|start_x)' /boot/firmware/config.txt /boot/config.txt 2>/dev/null
section "I2C devices"
for b in /dev/i2c-*; do [[ -e $b ]] || continue; n=${b##*-}; echo "bus $n:"
  command -v i2cdetect >/dev/null && i2cdetect -y "$n" 2>/dev/null; done
section "USB";         lsusb 2>/dev/null
section "Cameras";     ls /dev/video* 2>/dev/null; command -v rpicam-hello >/dev/null && rpicam-hello --list-cameras 2>&1 | head -20
section "Audio";       aplay -l 2>/dev/null | grep -E '^card'; arecord -l 2>/dev/null | grep -E '^card'
section "Running services (non-default)"
systemctl list-units --type=service --state=running --no-legend 2>/dev/null \
  | awk '{print $1}' | grep -v -E '^(systemd-|dbus|ssh|cron|avahi|getty|user@|polkit|wpa_|NetworkManager|bluetooth|rsyslog|triggerhappy|ModemManager|udisks|rtkit|serial-getty|dhcpcd|alsa|colord|cups|lightdm|packagekit|accounts-daemon)'
section "Custom unit files"; ls /etc/systemd/system/*.service 2>/dev/null
section "Cron";        crontab -l 2>/dev/null; sudo -n crontab -l 2>/dev/null
section "rc.local";    grep -v -E '^\s*(#|$)' /etc/rc.local 2>/dev/null
section "Likely robot code (Python importing hardware libraries)"
grep -rl --include='*.py' -E 'gpiozero|RPi\.GPIO|adafruit|picamera|smbus|pigpio|servo|ultrasonic' /home /opt 2>/dev/null | grep -v -E '/(\.venv|venv|site-packages|dist-packages)/' | head -30
