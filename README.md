# EM11 Config

A Linux app and battery tray icon for the **ProtoArc EM11 Pro** vertical mouse. Change its buttons, macros and DPI
without opening Chrome: it does the job of ProtoArc's web page, works offline, and talks to the mouse through its own wireless receiver.

![Pointing at buttons turns the 3D mouse to them, clicking one opens its settings](pictures/demo.gif)

| | |
|---|---|
| ![](pictures/buttons.png) Turn the mouse around and click a button on it | ![](pictures/button-settings.png) Pick what the button does |
| ![](pictures/macro.png) Record and edit macros | ![](pictures/pointer.png) Up to six DPI levels |

- Remap every button: clicks, scrolling, key combinations, media keys, rapid fire
- Macros of up to 70 steps, recorded from the keyboard or put together by hand
- DPI levels from 200 to 7200
- Click debounce, sensor performance and extended 2.4 GHz range
- Save and load all settings as a `.bin` file, in the same format as ProtoArc's page
- Battery level in the tray, with a warning when it runs low

Changes are stored in the mouse itself, so they keep working on other computers and without this app.

The [wiki](https://github.com/krisstakos/em11-config/wiki) explains every setting and helps when something doesn't work.

## Install

**Ubuntu 24.04, Pop!_OS 24.04, Debian 13 and newer:**

    cd /tmp
    wget https://github.com/krisstakos/em11-config/releases/latest/download/em11-config.deb
    sudo apt install ./em11-config.deb

That is everything: **EM11 Config** is in the app launcher, your user may talk to the mouse, and the tray icon starts at every login.
To see the icon without logging out, open **EM11 battery** from the launcher. On GNOME it needs the AppIndicator extension, which Ubuntu already has.

Run the same commands again to update. `sudo apt purge em11-config` uninstalls it.

<details>
<summary><b>Fedora, Arch and others</b></summary>

Needs Python 3.10, GTK 4, GTK 3 (for the tray icon) and libadwaita 1.5 or newer.

    sudo dnf install git python3-gobject python3-cairo gtk3 gtk4 libadwaita libayatana-appindicator-gtk3 libepoxy    # Fedora
    sudo pacman -S --needed git python-gobject python-cairo gtk3 gtk4 libadwaita libayatana-appindicator libepoxy    # Arch

    git clone https://github.com/krisstakos/em11-config.git
    cd em11-config
    sudo ./install-udev.sh    # once: lets your user talk to the mouse
    ./install.sh              # adds both to the launcher and the tray icon to every login

Keep the folder: the launcher entries point into it. To update, run `git pull` in it.
To uninstall, run `./install.sh --uninstall` and `sudo rm /etc/udev/rules.d/60-protoarc-em11.rules`, then delete the folder.

</details>

No mouse at hand? `em11-config --demo` runs with a simulated one.

| Option | |
|---|---|
| `--demo` | Use a simulated mouse |
| `--page pointer` | Open on a page: `buttons`, `pointer` or `advanced` |
| `--no-3d` | Show a flat drawing instead of the 3D model. Automatic without OpenGL |
| `--version` | Show the version |

## What is tested

This is a young project, tested on one mouse: an EM11 Pro on its 2.4 GHz receiver, with firmware 1.26, on Pop!_OS 24.04 with COSMIC.
On Ubuntu, Debian, Fedora and Arch, installing it was tested, but not with a mouse.

| | |
|---|---|
| Reading all settings and the battery | Works |
| Changing DPI | Works |
| Buttons, macros, debounce, sensor settings, reset, loading a file | Only tried on the simulated mouse so far |
| USB cable, Bluetooth | Should work, not tried |
| The version with a remappable thumb wheel | Not tried |

Every change is read back from the mouse to check that it arrived. The first time the app reads your mouse, it also saves the
settings it finds to `~/.local/share/em11-config/original-settings.bin`, so you can load them again from the menu.

If you try something from the lower rows, please open an issue and say how it went.

**Not included:** firmware updates and pairing a receiver. Use [ProtoArc's page](https://hub.protoarc.com) for those. Polling rate and
DPI light are left out because that page hides them for this mouse too.

## Tray icon

![85 %, 50 %, charging, low, and not known yet](pictures/tray.png)

The arc fills up with charge: orange is normal, green with a bolt is charging, and all of it turns red at 20 % or less.
A notification appears at 20 % and again at 10 %. Click the icon for details and to open the settings from the **Mouse settings** submenu.

It is careful with the battery it measures. The mouse is only asked when it has just woken up, is being used or is charging. The rest
of the time the icon only asks the receiver whether the mouse is awake, which uses no radio.

The icon disappears when the receiver is unplugged, or when the mouse has been asleep or off for 10 minutes, and comes back when the mouse does.

The mouse doesn't say when it is charging, so that is worked out from its voltage: it jumps up by about 40 mV when plugged in
and drops back when unplugged. That takes a few seconds to show.

## How it works

The mouse has a vendor HID channel with 16-byte packets, and keeps nearly all settings as bytes in a small flash map. The packet
format and the map are described at the top of [`em11/protocol.py`](em11/protocol.py). They were worked out from the JavaScript of ProtoArc's page.

| | |
|---|---|
| `em11/protocol.py` | Packets, flash map, finding the mouse |
| `em11/worker.py` | Background thread that owns the mouse |
| `em11/app.py`, `em11/dialogs.py` | The settings window (GTK 4) |
| `em11/view3d.py`, `em11/render.py`, `em11/gl.py` | The 3D mouse, drawn with plain OpenGL |
| `em11/picture.py` | The flat drawing |
| `em11/tray.py` | The tray icon, a program of its own because tray icons need GTK 3 |
| `em11/simulator.py` | The simulated mouse for `--demo` and the tests |
| `tools/build_model.py` | Generates the 3D model. Needs numpy, scipy and Pillow; the app does not |
| `packaging/build-deb.sh` | Builds the `.deb` package |

Run the tests with `python3 -m unittest`. They don't need a mouse.

## License

[MIT](LICENSE). This project is not affiliated with or endorsed by ProtoArc. ProtoArc and EM11 are names of their owner.
The 3D model was made from scratch for this app and is not ProtoArc's.
