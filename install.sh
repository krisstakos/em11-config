#!/bin/sh
# For the current user: adds EM11 Config and its battery tray icon to the app launcher and to
# ~/.local/bin, and starts the tray icon at every login. "./install.sh --uninstall" undoes it.
# On Ubuntu, Debian and Pop!_OS, the .deb package does all of this and the mouse permission too.
set -e
here="$(dirname "$(readlink -f "$0")")"
bin=~/.local/bin apps=~/.local/share/applications autostart=~/.config/autostart

if [ "$1" = --uninstall ]; then
    rm -f "$bin/em11-config" "$bin/em11-tray" "$autostart/em11-tray.desktop" \
        "$apps/io.github.em11config.desktop" "$apps/em11-tray.desktop"
    echo "Uninstalled. To also remove the mouse permission, run:"
    echo "sudo rm -f /etc/udev/rules.d/60-protoarc-em11.rules"
    exit
fi

mkdir -p "$bin" "$apps" "$autostart"
for name in em11-config em11-tray; do
    ln -sf "$here/$name" "$bin/$name"
done
for file in io.github.em11config em11-tray; do
    sed "s|^Exec=\(.*\)|Exec=\"$here/\1\"|" "$here/packaging/$file.desktop" > "$apps/$file.desktop"
done
cp "$apps/em11-tray.desktop" "$autostart/"
echo "Installed. If the app says it needs permission, run: sudo '$here/install-udev.sh'"
