"""Main window."""
import argparse
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import __version__  # noqa: E402
from .dialogs import ActionPage  # noqa: E402
from .picture import Dot  # noqa: E402
from .protocol import (DPI_MAX, DPI_MIN, MAX_DEBOUNCE, MAX_STAGES, SAFE_DEBOUNCE,  # noqa: E402
                       snap_dpi)
from .simulator import DEFAULT_KEYS  # noqa: E402
from .view3d import MouseStage  # noqa: E402
from .worker import (ASLEEP, FAILED, NO_MOUSE, NO_PERMISSION, READY, Worker,  # noqa: E402
                     backup_name)

APP_ID = "io.github.em11config"
UDEV_SCRIPT = Path(__file__).resolve().parent.parent / "install-udev.sh"  # not in the .deb
PERF_TIMES = [(1, "10 seconds"), (6, "1 minute"), (30, "5 minutes"), (90, "15 minutes"),
              (180, "30 minutes")]
SETTLE_MS = 500  # wait for a spin button to settle before writing to flash
TYPING_MS = 900  # a pause this long means a typed number is finished

CSS = """
.badge { min-width: 24px; min-height: 24px; border-radius: 12px; font-weight: bold;
         font-size: 0.85em; background: alpha(currentColor, 0.12); }
row:hover .badge { background: @accent_bg_color; color: @accent_fg_color; }
.battery { padding: 0 6px; }
"""

STATUS_PAGES = {
    NO_MOUSE: ("input-mouse-symbolic", "No mouse found",
               "Plug in the USB receiver or cable, or connect the mouse over Bluetooth."),
    NO_PERMISSION: ("dialog-password-symbolic", "Permission needed",
                    "The mouse is connected, but your user may not configure it yet. "
                    + ("Run this once in a terminal:" if UDEV_SCRIPT.exists() else
                       "Unplug the receiver or cable and plug it back in.")),
    ASLEEP: ("weather-clear-night-symbolic", "The mouse is asleep",
             "Move it or click a button to wake it up."),
    FAILED: ("dialog-warning-symbolic", "Could not talk to the mouse", ""),
}


class Window(Adw.ApplicationWindow):
    def __init__(self, app, demo, flat):
        super().__init__(application=app, title="EM11 Config", default_width=1000,
                         default_height=680, width_request=360, height_request=400)
        self.state = None
        self.flat = flat
        self.loading = False  # True while widgets are being filled from the mouse
        self.timers = {}  # key: (GLib source, function to run when it fires)
        self.spin_rows = {}

        self.toasts = Adw.ToastOverlay()
        self.stack = Gtk.Stack()
        self.toasts.set_child(self.stack)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(self._build_header())
        self.bottom_switcher = Adw.ViewSwitcherBar()
        view.add_bottom_bar(self.bottom_switcher)
        self.set_content(view)

        self.status = Adw.StatusPage()
        self.command = Gtk.Button(halign=Gtk.Align.CENTER, tooltip_text="Copy",
                                  label=f"sudo '{UDEV_SCRIPT}'")
        self.command.get_child().set_wrap(True)
        self.command.get_child().set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.command.connect("clicked", self._copy_command)
        self.status.set_child(self.command)
        self.stack.add_named(self.status, "status")
        self.tabs = Adw.ViewStack()
        self.stack.add_named(self.tabs, "tabs")
        self.switcher.set_stack(self.tabs)
        self.bottom_switcher.set_stack(self.tabs)
        self._build_buttons()
        self._build_dpi()
        self._build_advanced()
        self.narrow = False
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        narrow.connect("apply", lambda *_: self._set_narrow(True))
        narrow.connect("unapply", lambda *_: self._set_narrow(False))
        self.add_breakpoint(narrow)

        self.worker = Worker(lambda state: GLib.idle_add(self._show, state), demo)
        self.connect("close-request", self._closing)
        self._show_status(NO_MOUSE, "")
        self.worker.start()

    # layout

    def _build_header(self):
        self.header = header = Adw.HeaderBar()
        self.switcher = Adw.ViewSwitcher(policy=Adw.ViewSwitcherPolicy.WIDE)
        self.window_title = Adw.WindowTitle(title="EM11 Config")
        header.set_title_widget(self.window_title)
        self.battery = Gtk.Box(spacing=6, css_classes=["battery"], visible=False)
        self.battery_icon = Gtk.Image()
        self.battery_label = Gtk.Label(css_classes=["numeric"])
        self.battery.append(self.battery_icon)
        self.battery.append(self.battery_label)
        header.pack_start(self.battery)
        menu = Gio.Menu()
        for label, name, handler in (("Save settings to file…", "export", self._export),
                                     ("Load settings from file…", "import", self._import),
                                     ("Reset to factory settings…", "reset", self._reset)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)
            menu.append(label, f"win.{name}")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text="Menu"))
        return header

    def _build_buttons(self):
        self.buttons_box = Gtk.Box()
        self.tabs.add_titled_with_icon(self.buttons_box, "buttons", "Buttons",
                                       "input-mouse-symbolic")
        self.stage = MouseStage(self.flat)
        self.stage.connect("hovered", self._stage_hovered)
        self.stage.connect("picked", lambda _s, slot: self._open_button(slot))
        self.buttons_box.append(self.stage)
        page = Adw.PreferencesPage()
        self.panel = Adw.NavigationView(width_request=340)
        self.panel.add(Adw.NavigationPage(title="Buttons", tag="buttons", child=page))
        self.panel.connect("notify::visible-page", self._panel_moved)
        self.panel_clamp = Adw.Clamp(child=self.panel, hexpand=False)
        self.buttons_box.append(self.panel_clamp)
        self._set_panel_width(False)
        self.button_group = Adw.PreferencesGroup(
            title="Buttons", description="Click one here or on the mouse to change it.")
        page.add(self.button_group)
        self.button_rows = {}

    def _build_dpi(self):
        page = Adw.PreferencesPage()
        self.tabs.add_titled_with_icon(page, "dpi", "Pointer", "find-location-symbolic")
        group = Adw.PreferencesGroup(
            title="Pointer speed",
            description="The DPI button on the mouse steps through these levels. "
                        "Select the one to use now.")
        page.add(group)
        self.dpi_rows, self.dpi_spins, self.dpi_scales = [], [], []
        self.dpi_checks, self.dpi_dots = [], []
        for i in range(MAX_STAGES):
            row = Adw.ActionRow(title=f"Level {i + 1}", title_lines=1)
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, tooltip_text="Use this level now",
                                    group=self.dpi_checks[0] if self.dpi_checks else None)
            check.connect("toggled", self._stage_picked, i)
            dot = Dot()
            row.add_prefix(dot)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            adjustment = Gtk.Adjustment(lower=DPI_MIN, upper=DPI_MAX, step_increment=100,
                                        page_increment=500)
            scale = Gtk.Scale(adjustment=adjustment, draw_value=False, width_request=260,
                              valign=Gtk.Align.CENTER)
            scale.connect("change-value", self._scale_moved, adjustment)
            scale.update_property([Gtk.AccessibleProperty.LABEL], [f"DPI of level {i + 1}"])
            spin = Gtk.SpinButton(adjustment=adjustment, numeric=True, width_chars=4,
                                  valign=Gtk.Align.CENTER)
            spin.connect("value-changed", self._dpi_changed, i)
            self._watch_typing(f"dpi{i}", spin)
            row.add_suffix(scale)
            row.add_suffix(spin)
            for items, item in ((self.dpi_rows, row), (self.dpi_spins, spin),
                                (self.dpi_scales, scale), (self.dpi_checks, check),
                                (self.dpi_dots, dot)):
                items.append(item)
            group.add(row)

        group = Adw.PreferencesGroup()
        page.add(group)
        self.stage_count = Adw.SpinRow.new_with_range(1, MAX_STAGES, 1)
        self.stage_count.set_title("Number of levels")
        self.stage_count.set_subtitle("Fewer levels means fewer presses of the DPI button")
        self.stage_count.connect("notify::value", self._stages_changed)
        self._watch_typing("stages", self.stage_count)
        group.add(self.stage_count)

    def _set_panel_width(self, narrow):
        for name in ("maximum-size", "tightening-threshold"):
            self.panel_clamp.set_property(name, 720 if narrow else 440)

    def _set_narrow(self, narrow):
        """Stack the picture above the list and move the tabs to the bottom."""
        self.narrow = narrow
        self.buttons_box.set_orientation(
            Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL)
        self.stage.set_vexpand(not narrow)
        self.stage.set_size_request(-1, 250 if narrow else -1)
        self.panel_clamp.set_vexpand(True)
        self._set_panel_width(narrow)
        for scale in self.dpi_scales:
            scale.set_visible(not narrow)
        self._place_switcher()

    def _place_switcher(self):
        ready = self.stack.get_visible_child_name() == "tabs"
        self.header.set_title_widget(
            self.switcher if ready and not self.narrow else self.window_title)
        self.bottom_switcher.set_reveal(ready and self.narrow)

    def _build_advanced(self):
        page = Adw.PreferencesPage()
        self.tabs.add_titled_with_icon(page, "advanced", "Advanced", "emblem-system-symbolic")
        group = Adw.PreferencesGroup(title="Clicks")
        page.add(group)
        self.debounce = Adw.SpinRow.new_with_range(0, MAX_DEBOUNCE, 1)
        self.debounce.set_title("Click debounce (ms)")
        self.debounce.set_subtitle(f"Raise it if single clicks register twice. Below "
                                   f"{SAFE_DEBOUNCE} ms may cause false double clicks.")
        self.debounce.connect("notify::value", lambda row, _: self._later(
            "debounce", lambda m, v=int(row.get_value()): m.set_debounce(v)))
        self._watch_typing("debounce", self.debounce)
        group.add(self.debounce)
        self.long_range = Adw.SwitchRow(
            title="Extended range", subtitle="Stronger 2.4 GHz signal. Uses more battery.")
        self.long_range.connect("notify::active", lambda row, _: self._change(
            lambda m, v=row.get_active(): m.set_long_range(v)))
        self.wireless_group = Adw.PreferencesGroup(title="Wireless")
        self.wireless_group.add(self.long_range)

        group = Adw.PreferencesGroup(title="Sensor")
        page.add(group)
        self.performance = Adw.SwitchRow(
            title="Maximum sensor performance",
            subtitle="Keeps the sensor at full power for a while after you stop moving. "
                     "Uses more battery.")
        self.performance.connect("notify::active", self._performance_changed)
        group.add(self.performance)
        self.perf_time = Adw.ComboRow(
            title="Stay at full power for",
            model=Gtk.StringList.new([label for _, label in PERF_TIMES]))
        self.perf_time.connect("notify::selected", self._performance_changed)
        group.add(self.perf_time)

        page.add(self.wireless_group)
        group = Adw.PreferencesGroup(title="Device")
        page.add(group)
        self.info_rows = {}
        for key, title in (("connection", "Connected by"), ("firmware", "Mouse firmware"),
                           ("receiver", "Receiver firmware")):
            row = Adw.ActionRow(title=title, css_classes=["property"])
            self.info_rows[key] = row
            group.add(row)

    # state from the worker

    def _show(self, state):
        self.state = state
        if state.status != READY:
            self._show_status(state.status, state.detail)
            return
        s = state.settings
        self.loading = True
        self.stack.set_visible_child_name("tabs")
        self._place_switcher()
        self._enable_menu(True)
        self._show_battery(state.battery)

        slots = [slot for slot, *_ in state.buttons]
        if slots != list(self.button_rows):
            for row in self.button_rows.values():
                self.button_group.remove(row)
            self.button_rows = {}
            for number, (slot, name, hint) in enumerate(state.buttons, 1):
                self._add_button_row(number, slot, name, hint)
            self.stage.set_slots(slots)
        for slot, action in s.actions.items():
            label = self.button_rows[slot].value_label
            label.set_label(action.label())
            label.set_tooltip_text(action.label())
            changed = (action.kind, action.param) != DEFAULT_KEYS[slot]
            label.set_css_classes(["accent" if changed else "dim-label"])

        if not self._pending("stages"):
            self.stage_count.set_value(s.stages)
        for i, row in enumerate(self.dpi_rows):
            row.set_visible(i < s.stages)
            if s.dpis[i] and not self._pending(f"dpi{i}"):
                self.dpi_spins[i].set_value(s.dpis[i])
            self.dpi_checks[i].set_active(i == s.stage)
            self.dpi_dots[i].set_rgb(s.colors[i])

        if not self._pending("debounce"):
            self.debounce.set_value(s.debounce)
        self.wireless_group.set_visible(s.long_range is not None)
        self.long_range.set_active(bool(s.long_range))
        self.performance.set_active(s.perf_on)
        self.perf_time.set_sensitive(s.perf_on)
        self.perf_time.set_selected(
            next((i for i, (v, _) in enumerate(PERF_TIMES) if v >= s.perf_time), 0))
        for key, row in self.info_rows.items():
            value = getattr(state, key)
            row.set_visible(bool(value))
            row.set_subtitle(value or "")
        self.loading = False

    def _add_button_row(self, number, slot, name, hint):
        row = Adw.ActionRow(title=name, subtitle=hint, activatable=True)
        row.add_prefix(Gtk.Label(label=str(number), css_classes=["badge"],
                                 valign=Gtk.Align.CENTER))
        label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)
        row.add_suffix(label)
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"]))
        row.connect("activated", lambda *_: self._open_button(slot))
        row.value_label = label
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self.stage.highlight(slot))
        motion.connect("leave", lambda *_: self.stage.highlight(-1))
        row.add_controller(motion)
        self.button_rows[slot] = row
        self.button_group.add(row)

    def _stage_hovered(self, _stage, hovered):
        name = next((name for slot, name, _ in self.state.buttons if slot == hovered), None)
        self.stage.set_caption(
            f"{name}: {self.state.settings.actions[hovered].label()}" if name else None)
        for slot, row in self.button_rows.items():
            if slot == hovered:
                row.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
            else:
                row.unset_state_flags(Gtk.StateFlags.PRELIGHT)

    def _show_battery(self, battery):
        self.battery.set_visible(battery is not None)
        if battery is None:
            return
        level = battery.percent // 10 * 10
        self.battery_icon.set_from_icon_name(
            f"battery-level-{level}{'-charging' if battery.charging else ''}-symbolic")
        self.battery_label.set_label(f"{battery.percent}%")
        low = battery.percent <= 15 and not battery.charging
        self.battery.set_css_classes(["battery", "error" if low else "dim-label"])
        self.battery.set_tooltip_text(
            f"Mouse battery{', charging' if battery.charging else ''}")

    def _show_status(self, status, detail):
        for source, _ in self.timers.values():
            GLib.source_remove(source)
        self.timers = {}
        icon, title, text = STATUS_PAGES[status]
        self.status.set_icon_name(icon)
        self.status.set_title(title)
        self.status.set_description(GLib.markup_escape_text(detail or text))
        self.command.set_visible(status == NO_PERMISSION and UDEV_SCRIPT.exists())
        self._show_battery(None)
        self._enable_menu(False)
        self.stack.set_visible_child_name("status")
        self._place_switcher()

    def _enable_menu(self, on):
        for name in ("export", "import", "reset"):
            self.lookup_action(name).set_enabled(on)

    # changes made by the user

    def _toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text)))

    def _change(self, fn, success=None, then=None):
        """Run fn(mouse) on the worker. The new state is shown when it finishes."""
        if self.loading:
            return

        def done(result, error):
            if error:
                GLib.idle_add(self._toast, str(error))
            else:
                if then:
                    GLib.idle_add(then, result)
                if success:
                    GLib.idle_add(self._toast, success)
        self.worker.submit(fn, done)

    def _later(self, key, fn):
        """Like _change, but waits until the value stops changing."""
        if self.loading:
            return
        self._start_timer(key, SETTLE_MS, lambda: self._change(fn))

    def _start_timer(self, key, delay, fn):
        """Run fn after the delay. Starting the same timer again replaces it."""
        self._cancel_timer(key)

        def fire():
            del self.timers[key]
            fn()
            return False
        self.timers[key] = GLib.timeout_add(delay, fire), fn

    def _cancel_timer(self, key):
        if key in self.timers:
            GLib.source_remove(self.timers.pop(key)[0])

    def _pending(self, key):
        return key in self.timers or f"{key}-typing" in self.timers

    def _watch_typing(self, key, row):
        """GTK applies a typed number only on Enter or focus loss. Apply it after a pause too."""
        self.spin_rows[key] = row
        row.connect("changed", lambda *_: self._typed(key, row))

    def _typed(self, key, row):
        if self.loading:
            return
        self._cancel_timer(f"{key}-typing")
        text, limits = row.get_text().strip(), row.get_adjustment()
        if (text.isdecimal() and limits.get_lower() <= int(text) <= limits.get_upper()
                and int(text) != row.get_value()):
            self._start_timer(f"{key}-typing", TYPING_MS, row.update)

    def _closing(self, *_):
        for suffix in ("-typing", ""):  # typed numbers first: applying them starts a write timer
            for key in self.spin_rows:
                if key + suffix in self.timers:
                    fn = self.timers[key + suffix][1]
                    self._cancel_timer(key + suffix)
                    fn()
        self.set_visible(False)
        self.get_display().flush()
        self.worker.stop()
        self.worker.join(4)
        return False

    def _open_button(self, slot):
        """Show the actions for a button in the side panel."""
        name = next(name for s, name, _ in self.state.buttons if s == slot)

        def picked(action):
            self._change(lambda m: m.set_action(slot, action))
            self.panel.pop_to_tag("buttons")
        page = ActionPage(name, self.state.settings.actions[slot], picked)
        page.slot = slot
        if isinstance(self.panel.get_visible_page(), ActionPage):
            self.panel.replace([self.panel.find_page("buttons"), page])
        else:
            self.panel.push(page)

    def _panel_moved(self, panel, _):
        self.stage.select(getattr(panel.get_visible_page(), "slot", -1))

    def _stages_changed(self, row, _):
        self._later("stages", lambda m, v=int(row.get_value()): m.set_stages(v))

    def _stage_picked(self, check, index):
        if check.get_active():
            self._change(lambda m: m.set_stage(index))

    @staticmethod
    def _scale_moved(_scale, _scroll, value, adjustment):
        adjustment.set_value(snap_dpi(value))
        return True

    def _dpi_changed(self, row, index):
        if self.loading:
            return
        value, old = int(row.get_value()), self.state.settings.dpis[index] or 0
        # Above 4000 the mouse only does even hundreds: move on in the same direction.
        if value > 4000 and value % 200 == 100:
            value += 100 if value > old else -100
        self._later(f"dpi{index}", lambda m, v=snap_dpi(value): m.set_dpi(index, v))

    def _performance_changed(self, *_):
        on, units = self.performance.get_active(), PERF_TIMES[self.perf_time.get_selected()][0]
        self._change(lambda m: m.set_performance(on, units))

    # menu

    def _copy_command(self, button):
        self.get_clipboard().set(button.get_label())
        self._toast("Copied")

    def _export(self, *_):
        dialog = Gtk.FileDialog(initial_name=backup_name())

        def chosen(_dialog, result):
            try:
                path = dialog.save_finish(result).get_path()
            except GLib.Error:
                return
            self._change(lambda m: Path(path).write_bytes(m.export_bin()), "Settings saved")
        dialog.save(self, None, chosen)

    def _import(self, *_):
        dialog = Gtk.FileDialog()

        def chosen(_dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            self._change(lambda m: m.import_bin(Path(path).read_bytes()), "Settings loaded")
        dialog.open(self, None, chosen)

    def _reset(self, *_):
        dialog = Adw.AlertDialog(
            heading="Reset to factory settings?",
            body="All button assignments, macros and DPI levels on the mouse will be erased.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Reset")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, response: response == "reset" and self._change(
            lambda m: m.factory_reset(), "Mouse reset"))
        dialog.present(self)


PAGES = {"buttons": "buttons", "pointer": "dpi", "advanced": "advanced"}  # --page: tab


class App(Adw.Application):
    def __init__(self, demo, flat=False):
        super().__init__(application_id=APP_ID + (".Demo" if demo else ""),
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.demo, self.flat = demo, flat

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_command_line(self, command_line):
        """Runs in the first instance, also when the app is started again."""
        self.activate()
        page = command_line.get_arguments()[1:]
        if page:
            self.get_active_window().tabs.set_visible_child_name(PAGES[page[0]])
        return 0

    def do_activate(self):
        (self.get_active_window() or Window(self, self.demo, self.flat)).present()


def main():
    parser = argparse.ArgumentParser(prog="em11-config",
                                     description="Configure a ProtoArc EM11 Pro mouse")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--demo", action="store_true", help="use a simulated mouse")
    parser.add_argument("--no-3d", action="store_true", help="show a flat drawing of the mouse")
    parser.add_argument("--page", choices=PAGES, help="open on this page")
    args = parser.parse_args()
    return App(args.demo, args.no_3d).run(sys.argv[:1] + ([args.page] if args.page else []))
