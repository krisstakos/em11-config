#!/bin/sh
# Gives the logged-in user access to the mouse's configuration interface.
set -e
[ "$(id -u)" = 0 ] || { echo "Run this with sudo"; exit 1; }
install -m 644 "$(dirname "$(readlink -f "$0")")/60-protoarc-em11.rules" /etc/udev/rules.d/
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --action=add
udevadm settle
echo "Done."
