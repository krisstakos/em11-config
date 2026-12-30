#!/bin/sh
# Builds dist/em11-config.deb, for Ubuntu 24.04, Debian 13, Pop!_OS 24.04 and newer.
set -e
cd "$(dirname "$(readlink -f "$0")")/.."
version="$(python3 -c 'import em11; print(em11.__version__)')"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
umask 022

app="$root/usr/share/em11-config"
install -Dm755 -t "$app" em11-config em11-tray
install -Dm644 -t "$app/em11" em11/*.py em11/mouse.model
install -Dm644 -t "$root/usr/share/applications" packaging/*.desktop
install -Dm644 -t "$root/etc/xdg/autostart" packaging/em11-tray.desktop
install -Dm644 -t "$root/usr/lib/udev/rules.d" 60-protoarc-em11.rules
install -Dm644 LICENSE "$root/usr/share/doc/em11-config/copyright"
mkdir -p "$root/usr/bin"
ln -s ../share/em11-config/em11-config ../share/em11-config/em11-tray "$root/usr/bin/"

install -Dm755 -t "$root/DEBIAN" packaging/postinst packaging/prerm
echo /etc/xdg/autostart/em11-tray.desktop > "$root/DEBIAN/conffiles"
cat > "$root/DEBIAN/control" <<END
Package: em11-config
Version: $version
Architecture: all
Maintainer: krisstakos <5090779+krisstakos@users.noreply.github.com>
Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-gtk-3.0, gir1.2-adw-1 (>= 1.5), gir1.2-ayatanaappindicator3-0.1, libepoxy0, udev
Section: utils
Priority: optional
Homepage: https://github.com/krisstakos/em11-config
Description: settings app and battery tray icon for the ProtoArc EM11 Pro mouse
 Change the buttons, macros and DPI of a ProtoArc EM11 Pro vertical mouse,
 and see its battery level in the tray. Works offline, without Chrome.
END

mkdir -p dist
SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" dpkg-deb --root-owner-group --build "$root" dist/em11-config.deb
