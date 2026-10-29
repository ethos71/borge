#!/usr/bin/env bash
# Look for a Raspberry Pi on the local network. Read-only: it pings the
# local subnet once to fill the neighbor table, then reads it, then lists
# mDNS services. Prints nothing secret; don't paste its output into commits.
set -uo pipefail

# Raspberry Pi Foundation / Raspberry Pi Trading MAC prefixes
OUIS='b8:27:eb|dc:a6:32|e4:5f:01|28:cd:c1|2c:cf:67|d8:3a:dd'

subnet=$(ip -4 route show default | awk '{print $3}' | head -1 | sed 's/\.[0-9]*$//')
if [[ -n "$subnet" ]]; then
  echo "Pinging ${subnet}.1-254 once to fill the neighbor table..."
  for i in $(seq 1 254); do ping -c1 -W1 "${subnet}.$i" >/dev/null 2>&1 & done
  wait
fi

echo
echo "== Raspberry Pi MAC prefixes in the neighbor table"
ip neigh | grep -i -E "$OUIS" || echo "(none)"

echo
echo "== mDNS hosts (raspberrypi / ssh / workstation)"
if command -v avahi-browse >/dev/null; then
  timeout 8 avahi-browse -art 2>/dev/null | grep -E 'hostname|_ssh|_workstation' \
    | grep -i -E 'raspberry|pi|borg|wall|_ssh|_workstation' | sort -u || echo "(none)"
else
  echo "(avahi-browse not installed)"
fi
