"""Tray icon showing the ProtoArc EM11 Pro's battery level: the brand's arc as a gauge.

Runs as its own program, em11-tray: tray icons need GTK 3, and the settings window is GTK 4.
"""
import argparse
import fcntl
import json
import math
import os
import select
import shutil
import signal
import sys
import tempfile
import threading
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as Indicator, Gio, GLib, Gtk  # noqa: E402

from . import __version__  # noqa: E402
from .protocol import CMD_BATTERY, CMD_ONLINE, REPORT_ID, checksum, find_nodes  # noqa: E402

CONFIG_APP = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "em11-config")
CONFIG_PAGES = (("Buttons", "buttons"), ("Pointer speed", "pointer"), ("Advanced", "advanced"))
REPLY_TIMEOUT = 1.0
# A battery query goes over the radio to the mouse, so on battery it is only sent when the
# mouse has just woken up or is being used. Whether it is awake costs the mouse nothing to
# find out: the receiver knows. Plugging the cable in or out wakes or moves the mouse.
TICK_SECONDS = 3
FOLLOW_UPS = (6, 15)  # seconds after the last movement, for a voltage that changes late
POLL_SECONDS = 300  # only where there is no receiver to ask, such as over Bluetooth
RETRY_SECONDS = 20  # while there is no fresh reading
HIDE_AFTER_SECONDS = 600  # without an answer: long enough to be off, not just asleep
LOW_PERCENT, CRITICAL_PERCENT = 20, 10
RECOVERED_PERCENT = 30  # readings wobble by about 5, so don't warn again before this
TREND_SECONDS = 1800  # how far back to compare voltages
CHARGE_RISE_MV, UNPLUG_DROP_MV = 20, 15  # the cable makes about 40 mV difference
HOLD_SECONDS = 10  # charging has spikes of 80 mV; a voltage counts once held this long
STEP_MV, CONFIRM_SECONDS = 10, 1.5  # a bigger change must still be there after this long
RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
STATE_FILE = os.path.join(RUNTIME_DIR, "mouse-battery-state.json")
LOCK_FILE = os.path.join(RUNTIME_DIR, "mouse-battery.lock")


class Unavailable(Exception):
    """No reading right now; the message is shown in the menu."""


class NotConnected(Unavailable):
    """Neither the receiver nor the mouse itself is attached."""


class NoAnswer(Unavailable):
    """Attached, but the mouse is asleep, off or out of range."""


# ------------------------------------------------------------------ mouse

def find_devices():
    return [node.path for node in find_nodes()]


def decode(reply):
    """(percent, charging flag, millivolts) from a 17-byte battery reply, or None if it is no reading."""
    if reply[16] != checksum(reply[:16]) or reply[2] != 0:
        return None
    level = reply[11] if reply[10] == 1 else reply[6]
    millivolts = reply[8] << 8 | reply[9]
    if level > 100 or (level == 0 and millivolts == 0):
        return None
    return level, reply[7] == 1, millivolts


def ask(path, command):
    """The mouse's or receiver's 17-byte reply to a query, or None."""
    body = bytes([REPORT_ID, command]) + bytes(14)
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    try:
        os.write(fd, body + bytes([checksum(body)]))
        deadline = time.monotonic() + REPLY_TIMEOUT
        while (left := deadline - time.monotonic()) > 0:
            if not select.select([fd], [], [], left)[0]:
                break
            reply = os.read(fd, 64)
            if len(reply) >= 17 and reply[0] == REPORT_ID and reply[1] == command:
                return reply
    finally:
        os.close(fd)
    return None


def mouse_awake():
    """Ask the receiver, without using the radio. None if there is nothing to ask."""
    for path in find_devices():
        try:
            reply = ask(path, CMD_ONLINE)
        except OSError:
            continue
        if reply and reply[2] == 0 and reply[16] == checksum(reply[:16]):
            return reply[6] == 1
    return None


def read_battery():
    paths = find_devices()
    if not paths:
        raise NotConnected("Mouse not connected")
    denied = False
    for path in paths:
        try:
            reply = ask(path, CMD_BATTERY)
            if reply and (reading := decode(reply)):
                return reading
        except PermissionError:
            denied = True
        except OSError:
            continue
    if denied:
        raise Unavailable("No permission to read the mouse (see README)")
    raise NoAnswer("Mouse is asleep or off")


class Movement:
    """Tells whether the mouse was used since the last call, without waking up for it.

    The kernel queues reports for each open device, so looking now and then is enough.
    """

    def __init__(self):
        self.fds = {}

    def watch(self, paths):
        for path in set(self.fds) - set(paths):
            os.close(self.fds.pop(path))
        for path in set(paths) - set(self.fds):
            try:
                self.fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                pass

    def seen(self):
        moved = False
        for path, fd in list(self.fds.items()):
            try:
                for _ in range(64):  # the size of the kernel's queue
                    moved |= os.read(fd, 64)[:1] != bytes([REPORT_ID])
            except BlockingIOError:
                pass
            except OSError:  # unplugged
                os.close(self.fds.pop(path))
        return moved


def read_settled(previous):
    """A reading that isn't a passing spike, as happens just after plugging in."""
    reading = read_battery()
    for _ in range(4):
        if previous is not None and abs(reading[2] - previous) < STEP_MV:
            break
        previous = reading[2]
        time.sleep(CONFIRM_SECONDS)
        reading = read_battery()
    return reading


class ChargeDetector:
    """Works out charging from the voltage.

    The EM11 Pro leaves the charging flag at 0 even on the charger. But its voltage jumps
    up when plugged in, climbs while charging, and drops back when unplugged.
    """

    def __init__(self, history=(), charging=False, peak=0):
        self.history = [tuple(h) for h in history]  # (time, millivolts)
        self.charging = charging
        self.peak = peak  # highest voltage held while charging
        self.recent = []  # readings of the last HOLD_SECONDS, and the one before

    def state(self):
        return {"history": self.history, "charging": self.charging, "peak": self.peak}

    def update(self, now, millivolts, flag=False):
        if not millivolts:
            return flag or self.charging
        self.history = [h for h in self.history if 0 <= now - h[0] <= TREND_SECONDS]
        last = self.history[-1] if self.history else (0, 0)
        if last[1] != millivolts or now - last[0] >= 60:
            self.history.append((now, millivolts))

        if self.charging:
            self.recent.append((now, millivolts))
            while len(self.recent) > 1 and self.recent[1][0] <= now - HOLD_SECONDS:
                self.recent.pop(0)
            if self.recent[0][0] <= now - HOLD_SECONDS:
                self.peak = max(self.peak, min(mv for _, mv in self.recent))
            if millivolts <= self.peak - UNPLUG_DROP_MV:
                self.charging = False
                self.history = [(now, millivolts)]  # look for a new rise from here
        else:
            lowest = min(mv for _, mv in self.history)
            if millivolts >= lowest + CHARGE_RISE_MV:
                self.charging = True
                self.peak = lowest + CHARGE_RISE_MV  # this reading may be a spike itself
                self.recent = [(now, millivolts)]
        return flag or self.charging


# ------------------------------------------------------------------- icon

COSMIC_CONFIG = os.path.expanduser("~/.config/cosmic")
PANEL_ICON_PX = {"XS": 16, "S": 20, "M": 28, "L": 32, "XL": 48}
ORANGE, RED, GREEN = (0.957, 0.643, 0.188), (0.95, 0.33, 0.28), (0.36, 0.78, 0.42)


def cosmic_setting(name, default):
    try:
        with open(f"{COSMIC_CONFIG}/{name}") as f:
            return f.read().strip()
    except OSError:
        return default


def panel_look():
    """(icon size in pixels, dark theme?). Drawing at the exact size keeps it sharp."""
    size = cosmic_setting("com.system76.CosmicPanel.Panel/v1/size", "S")
    dark = cosmic_setting("com.system76.CosmicTheme.Mode/v1/is_dark", "true") == "true"
    return PANEL_ICON_PX.get(size, 20), dark


def draw_icon(path, percent, charging, px, dark):
    """The ProtoArc arc as a gauge that fills from its foot, with the number in its curve.

    percent is None while the level is unknown. Laid out on a 20x20 grid.
    """
    ink = (0.93, 0.93, 0.93) if dark else (0.13, 0.13, 0.13)
    if percent is not None and percent <= LOW_PERCENT and not charging:
        ink = RED  # all of it: the filled part alone is too small to notice
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, px, px)
    c = cairo.Context(surface)
    c.scale(px / 20, px / 20)

    # From the foot (bottom right), up and round the bend, to the tip (top left).
    c.move_to(18, 20)
    c.line_to(18, 16)
    c.arc_negative(4, 16, 14, 0, -math.pi / 2)
    c.line_to(2, 2)
    arc = c.copy_path()
    length = 4 + 14 * math.pi / 2 + 2
    c.set_line_width(4)
    c.set_source_rgba(*ink, 0.45 if ink == RED else 0.25)
    c.stroke()
    if percent:
        c.append_path(arc)
        c.set_dash([length * percent / 100, 1000])
        c.set_source_rgb(*(GREEN if charging else RED if ink == RED else ORANGE))
        c.stroke()

    if charging:  # a bolt over the tip of the arc, with a gap cut around it
        for x, y in ((5, 0), (0.5, 5.5), (3.5, 5.5), (2, 10), (7.5, 4), (4.5, 4), (6.5, 0)):
            c.line_to(x, y)
        c.close_path()
        c.set_dash([])
        c.set_line_width(3)
        c.set_operator(cairo.OPERATOR_CLEAR)
        c.stroke_preserve()
        c.set_operator(cairo.OPERATOR_OVER)
        c.set_source_rgb(*GREEN)
        c.fill()

    options = cairo.FontOptions()
    options.set_antialias(cairo.ANTIALIAS_GRAY)
    options.set_hint_style(cairo.HINT_STYLE_FULL)
    c.set_font_options(options)
    text = "?" if percent is None else str(percent)
    family, size = ("Fira Sans Compressed", 10) if len(text) > 2 else ("Fira Sans Condensed", 14)
    c.select_font_face(family, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(size)
    extents = c.text_extents(text)
    c.set_source_rgb(*ink)
    c.move_to(round(14 + (len(text) > 2) - extents.width - extents.x_bearing), 20)
    c.show_text(text)
    surface.write_to_png(path)


# ------------------------------------------------------------------- tray

def notify(title, body, critical):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    hints = {"urgency": GLib.Variant("y", 2 if critical else 1)}
    bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
             "org.freedesktop.Notifications", "Notify",
             GLib.Variant("(susssasa{sv}i)", ("Mouse battery", 0, "input-mouse", title, body,
                                              [], hints, -1)),
             None, Gio.DBusCallFlags.NONE, -1, None, notified)


def notified(bus, result):
    try:
        bus.call_finish(result)
    except GLib.Error as e:
        print(f"Could not show a notification: {e.message}", file=sys.stderr)


def open_config(page):
    command = [CONFIG_APP, "--page", page]
    if shutil.which("systemd-run"):
        # In a scope of its own, or quitting the tray would close the settings window too.
        command = ["systemd-run", "--user", "--scope", "--collect", "--quiet", "--", *command]
    try:
        GLib.spawn_async(command, flags=GLib.SpawnFlags.SEARCH_PATH)
    except GLib.Error as e:
        notify("Could not open the mouse settings", e.message, False)


class Tray:
    """Shows the icon only while there is a mouse to report on.

    COSMIC ignores a tray icon's "passive" status and drops an icon only when its
    program leaves the bus. So to hide, `restart` is set and main() starts the program
    afresh, which then waits without an icon until the mouse answers.
    """

    def __init__(self, icon_dir, demo=None):
        self.icon_dir, self.demo = icon_dir, demo
        self.indicator = self.reading = self.read_at = None
        self.last_answer = time.monotonic()
        self.warned = 0  # lowest limit warned about, or 0
        self.detector = ChargeDetector()
        self.load_state()
        self.busy = self.restart = False
        self.millivolts = self.saved = None
        self.movement = Movement()
        self.awake = None
        self.follow_ups = []
        self.due = 0  # when to read next, where there is no receiver to ask
        GLib.timeout_add(int(TICK_SECONDS * 1000), self.on_tick)

        self.menu = Gtk.Menu()
        self.status = Gtk.MenuItem(label="Mouse battery: unknown", sensitive=False)
        self.detail = Gtk.MenuItem(label="", sensitive=False)
        refresh = Gtk.MenuItem(label="Refresh")
        refresh.connect("activate", lambda _: self.refresh())
        leave = Gtk.MenuItem(label="Quit")
        leave.connect("activate", lambda _: Gtk.main_quit())
        settings = Gtk.MenuItem(label="Mouse settings")
        settings.set_submenu(Gtk.Menu())
        for label, page in CONFIG_PAGES:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _, page: open_config(page), page)
            settings.get_submenu().append(item)
        for item in (self.status, self.detail, Gtk.SeparatorMenuItem(), settings, refresh, leave):
            self.menu.append(item)
        self.menu.show_all()

        # Notice the receiver being plugged in or removed straight away.
        self.dev = Gio.File.new_for_path("/dev").monitor_directory(Gio.FileMonitorFlags.NONE)
        self.dev.connect("changed", self.on_dev_changed)
        self.check()

    def load_state(self):
        """Pick up where the last run left off, as hiding the icon restarts the program."""
        try:
            with open(STATE_FILE) as f:
                state = json.load(f)
            self.detector = ChargeDetector(**state["detector"])
            self.warned = state["warned"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # first run

    def save_state(self):
        state = json.dumps({"warned": self.warned, "detector": self.detector.state()})
        if self.demo is None and state != self.saved:
            with open(STATE_FILE, "w") as f:
                f.write(state)
            self.saved = state

    def on_dev_changed(self, _monitor, file, _other, event):
        if file.get_basename().startswith("hidraw") and event in (
                Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.DELETED):
            self.due = time.monotonic() + 2  # let udev finish setting permissions

    def icon(self, percent=None, charging=False):
        # One file per look, so the panel never shows a stale cached picture.
        look = (percent, charging, *panel_look())
        path = os.path.join(self.icon_dir, "-".join(map(str, look)) + ".png")
        if not os.path.exists(path):
            draw_icon(path, *look)
        return path

    def on_tick(self):
        self.check()
        return True

    def refresh(self):
        self.check(asked=True)

    def check(self, asked=False):
        if not self.busy:
            self.busy = True
            threading.Thread(target=self.look, args=(asked,), daemon=True).start()

    def look(self, asked):
        """Runs in a thread, one at a time: read the battery if there is reason to."""
        reading, problem = None, None
        try:
            if self.demo is not None:
                reading = self.demo, False, 0
            elif self.worth_reading() or asked:
                reading = read_settled(self.millivolts)
            elif self.awake is False:
                problem = NoAnswer("Mouse is asleep or off")
        except Unavailable as e:
            problem = e
            self.awake = None  # so that it counts as waking up when it does answer
        except Exception as e:  # keep going whatever happens
            problem = Unavailable(f"Could not read the mouse: {e}")
        GLib.idle_add(self.show, reading, problem)

    def worth_reading(self):
        now, was_awake, moved = time.monotonic(), self.awake, self.movement.seen()
        self.awake = mouse_awake()
        if self.awake is False:
            self.follow_ups = []
            return False
        if moved or (self.awake and not was_awake):
            self.follow_ups = [now + seconds for seconds in FOLLOW_UPS]
            return True
        if self.follow_ups and now >= self.follow_ups[0]:
            self.follow_ups.pop(0)
            return True
        if self.awake is None:
            return now >= self.due
        return self.reading is None or self.reading[1]  # on the charger, asking is free

    def show(self, reading, problem):
        self.busy = False
        if reading or problem:
            self.due = time.monotonic() + (RETRY_SECONDS if problem else POLL_SECONDS)
        self.movement.watch(find_devices() if self.demo is None else [])
        if reading:
            percent, flag, self.millivolts = reading
            charging = self.detector.update(time.time(), self.millivolts, flag)
            if self.reading and self.reading[1] != charging:
                print(f"{'Charging' if charging else 'Unplugged'} at {self.millivolts} mV",
                      flush=True)
            self.reading = percent, charging
            self.read_at = time.strftime("%H:%M")
            self.last_answer = time.monotonic()
            self.warn(*self.reading)
            self.save_state()
        elif not problem:  # awake, and no reason to disturb it
            self.last_answer = time.monotonic()
            if not self.reading:
                return False
        elif isinstance(problem, NotConnected) or (
                isinstance(problem, NoAnswer)
                and (not self.indicator
                     or time.monotonic() - self.last_answer > HIDE_AFTER_SECONDS
                     and not (self.reading and self.reading[1]))):  # not while it charges
            if self.indicator:
                self.restart = True
                Gtk.main_quit()
            return False

        text = "Mouse battery: unknown"
        if self.reading:
            text = f"Mouse battery: {self.reading[0]}%" + (" (charging)" if self.reading[1] else "")
        detail = str(problem) if problem else f"Read at {self.read_at}"
        if problem and self.read_at:
            detail += f" – last read at {self.read_at}"
        self.status.set_label(text)
        self.detail.set_label(detail)

        icon = self.icon(*(self.reading or ()))
        if not self.indicator:
            self.indicator = Indicator.Indicator.new(
                "mouse-battery", icon, Indicator.IndicatorCategory.HARDWARE)
            self.indicator.set_title("Mouse battery")
            self.indicator.set_menu(self.menu)
            self.indicator.set_status(Indicator.IndicatorStatus.ACTIVE)
        self.indicator.set_icon_full(icon, text)
        return False

    def warn(self, percent, charging):
        """Notify once on reaching each limit, until the battery has been charged."""
        if charging or percent >= RECOVERED_PERCENT:
            self.warned = 0
            return
        for limit in (CRITICAL_PERCENT, LOW_PERCENT):
            if percent <= limit:
                if not self.warned or limit < self.warned:
                    self.warned = limit
                    critical = limit == CRITICAL_PERCENT
                    notify("Mouse battery very low" if critical else "Mouse battery low",
                           f"{percent}% left. Time to charge your ProtoArc EM11 Pro.", critical)
                return


def main():
    parser = argparse.ArgumentParser(prog="em11-tray", description="Tray icon for the EM11 Pro's battery level.")
    parser.add_argument("--demo", type=int, metavar="PERCENT", choices=range(101),
                        help="show this level instead of reading the mouse")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args()
    if args.demo is None:
        # Held until the program ends or starts itself afresh, so there is only ever one icon.
        lock = open(LOCK_FILE, "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("The tray icon is already running")
    with tempfile.TemporaryDirectory(prefix="mouse-battery-",
                                     dir=os.environ.get("XDG_RUNTIME_DIR")) as icon_dir:
        tray = Tray(icon_dir, args.demo)
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, Gtk.main_quit)
        Gtk.main()
    if tray.restart:
        os.execv(sys.executable, [sys.executable, *sys.argv])

