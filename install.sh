#!/bin/sh
# For the current user: adds EM11 Config to the app launcher and to ~/.local/bin, and starts
# the battery tray icon at every login.
set -e
here="$(dirname "$(readlink -f "$0")")"
mkdir -p ~/.local/bin ~/.local/share/applications ~/.config/autostart
ln -sf "$here/em11-config" ~/.local/bin/em11-config
cat > ~/.local/share/applications/io.github.em11config.desktop <<EOF
[Desktop Entry]
Type=Application
Name=EM11 Config
Comment=Buttons, DPI and macros for the ProtoArc EM11 Pro mouse
Exec="$here/em11-config"
Icon=input-mouse
Categories=Settings;HardwareSettings;
Keywords=mouse;protoarc;dpi;macro;
EOF
cat > ~/.config/autostart/em11-tray.desktop <<EOF
[Desktop Entry]
Type=Application
Name=EM11 battery
Comment=Battery level of the ProtoArc EM11 Pro in the tray
Exec="$here/em11-tray"
Icon=input-mouse
StartupNotify=false
Terminal=false
EOF
echo "Installed. If the app says it needs permission, run: sudo $here/install-udev.sh"
