"""Dialogs for choosing what a button does."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import keys  # noqa: E402
from .protocol import (ACT_FIRE, ACT_KEYS, ACT_MACRO, LOOP_HOLD, LOOP_OTHER,  # noqa: E402
                       LOOP_TOGGLE, MAX_EVENTS, SIMPLE_ACTIONS, Action, Macro, MacroEvent,
                       fire_action, media_action)


def hid_from_keycode(keycode):
    """GTK hardware keycodes on Linux are evdev codes + 8."""
    return keys.EVDEV_TO_HID.get(keycode - 8)


class SubDialog(Adw.Dialog):
    """A dialog with Cancel / Save in the header."""

    def __init__(self, title, on_save, width=440, height=-1):
        super().__init__(title=title, content_width=width, content_height=height)
        self.on_save = on_save
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        self.save = Gtk.Button(label="Save", css_classes=["suggested-action"])
        self.save.connect("clicked", self._save)
        header.pack_start(cancel)
        header.pack_end(self.save)
        self.page = Adw.PreferencesPage()
        view = Adw.ToolbarView(content=self.page)
        view.add_top_bar(header)
        self.set_child(view)

    def _save(self, *_):
        action = self.result()
        self.close()
        self.on_save(action)


class ActionPage(Adw.NavigationPage):
    """Pick an action from a list, or open one of the editors."""

    def __init__(self, button_name, current, on_pick):
        super().__init__(title=button_name)
        self.current, self.on_pick = current, on_pick
        page = Adw.PreferencesPage()
        self.search = Gtk.SearchEntry(placeholder_text="Search actions", hexpand=True)
        self.search.connect("search-changed", self._filter)
        self.groups = []  # (group, [(row, searchable text)])

        custom = Adw.PreferencesGroup()
        page.add(custom)
        rows = []
        for title, subtitle, icon, kind, editor in (
                ("Key combination…", "Any key with Ctrl, Shift, Alt or Super",
                 "input-keyboard-symbolic", ACT_KEYS, ComboDialog),
                ("Macro…", "A recorded series of keys and clicks",
                 "media-record-symbolic", ACT_MACRO, MacroDialog),
                ("Rapid fire…", "Repeated left clicks",
                 "media-seek-forward-symbolic", ACT_FIRE, FireDialog)):
            row = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True)
            row.add_prefix(Gtk.Image(icon_name=icon))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", self._edit, editor, current if current.kind == kind else None)
            custom.add(row)
            rows.append((row, f"{title} {subtitle}".lower()))
        self.groups.append((custom, rows))

        groups = SIMPLE_ACTIONS + [
            ("Shortcuts", [(n, Action(ACT_KEYS, 0, combo)) for n, combo in keys.SHORTCUT_PRESETS]),
            ("Media and apps", [(n, media_action(u)) for u, n in keys.MEDIA_KEYS])]
        for title, items in groups:
            group = Adw.PreferencesGroup(title=title)
            rows = []
            for name, action in items:
                row = Adw.ActionRow(title=name, activatable=True)
                if action.kind == ACT_KEYS and action.keys[0][0] != keys.MEDIA:
                    row.add_suffix(Gtk.Label(label=action.key_text(), css_classes=["dim-label"]))
                if action.label() == current.label():
                    row.add_suffix(Gtk.Image(icon_name="object-select-symbolic",
                                             css_classes=["accent"]))
                row.connect("activated", self._pick, action)
                group.add(row)
                rows.append((row, f"{title} {action.label()}".lower()))
            page.add(group)
            self.groups.append((group, rows))

        self.stack = Gtk.Stack()
        self.stack.add_named(page, "list")
        self.stack.add_named(Adw.StatusPage(icon_name="edit-find-symbolic", title="No actions found",
                                            css_classes=["compact"]), "empty")
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar(
            show_start_title_buttons=False, show_end_title_buttons=False,
            title_widget=Adw.WindowTitle(title=button_name, subtitle=f"Now: {current.label()}")))
        bar = Gtk.Box(margin_start=12, margin_end=12, margin_bottom=6)
        bar.append(self.search)
        view.add_top_bar(bar)
        self.set_child(view)

    def _filter(self, entry):
        words = entry.get_text().lower().split()
        found = False
        for group, rows in self.groups:
            matches = 0
            for row, text in rows:
                match = all(word in text for word in words)
                row.set_visible(match)
                matches += match
            group.set_visible(matches > 0)
            found = found or matches > 0
        self.stack.set_visible_child_name("list" if found else "empty")

    def _pick(self, _row, action):
        self.on_pick(action)

    def _edit(self, _row, editor, current):
        editor(current, lambda action: self._pick(None, action)).present(self)


class KeyPicker(Adw.ComboRow):
    """Searchable list of keys."""

    def __init__(self, title):
        super().__init__(title=title, enable_search=True,
                         model=Gtk.StringList.new([label for _, label in keys.KEYS]),
                         expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))

    @property
    def usage(self):
        return keys.KEYS[self.get_selected()][0]

    @usage.setter
    def usage(self, value):
        self.set_selected(next(i for i, (u, _) in enumerate(keys.KEYS) if u == value))


class ComboDialog(SubDialog):
    def __init__(self, current, on_save):
        super().__init__("Key combination", on_save, height=300)
        combo = current.keys if current else ()
        if any(kind not in (keys.MODIFIER, keys.KEY) for kind, _ in combo):
            combo = ()
        group = Adw.PreferencesGroup(
            description="Press the main key here, or choose it from the list. Tick the modifiers.")
        self.page.add(group)
        self.key = KeyPicker("Main key")
        self.key.usage = next((v for k, v in combo if k == keys.KEY and v in keys.KEY_NAMES), 6)
        group.add(self.key)
        row = Adw.ActionRow(title="Modifiers")
        box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        row.add_suffix(box)
        self.modifiers = {}
        for value in (1, 2, 4, 8):
            button = Gtk.ToggleButton(label=keys.MODIFIERS[value],
                                      active=(0, value) in combo or (0, value * 16) in combo)
            self.modifiers[value] = button
            box.append(button)
        group.add(row)
        controller = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed", self._pressed)
        self.add_controller(controller)

    def _pressed(self, _controller, _keyval, keycode, _state):
        focus = self.get_root().get_focus() if self.get_root() else None
        if isinstance(focus, Gtk.Text):  # typing in the key list's search box
            return False
        hid = hid_from_keycode(keycode)
        if hid and hid[0] == keys.KEY:
            self.key.usage = hid[1]
            return True
        return False

    def result(self):
        mods = tuple((keys.MODIFIER, v) for v, b in self.modifiers.items() if b.get_active())
        return Action(ACT_KEYS, 0, mods + ((keys.KEY, self.key.usage),))


class FireDialog(SubDialog):
    def __init__(self, current, on_save):
        super().__init__("Rapid fire", on_save, height=270)
        interval, times = (current.param >> 8, current.param & 0xFF) if current else (50, 0)
        group = Adw.PreferencesGroup(description="With 0 clicks it keeps firing while held.")
        self.page.add(group)
        self.times = Adw.SpinRow.new_with_range(0, 3, 1)
        self.times.set_title("Clicks per press")
        self.interval = Adw.SpinRow.new_with_range(10, 255, 5)
        self.interval.set_title("Interval (ms)")
        self.times.set_value(times)
        self.interval.set_value(interval)
        group.add(self.times)
        group.add(self.interval)

    def result(self):
        return fire_action(int(self.interval.get_value()), int(self.times.get_value()))


class MacroDialog(SubDialog):
    REPEATS = [(1, "A set number of times"), (LOOP_HOLD, "While the button is held"),
               (LOOP_TOGGLE, "Until the button is pressed again"),
               (LOOP_OTHER, "Until another button is pressed")]

    def __init__(self, current, on_save):
        super().__init__("Macro", on_save, 480, 640)
        macro = current.macro if current and current.macro else Macro("Macro")
        self.events = list(macro.events)
        self.recording = False
        self.last_time = 0
        self.held = set()

        group = Adw.PreferencesGroup()
        self.page.add(group)
        self.name = Adw.EntryRow(title="Name", text=macro.name)
        self.name.connect("changed", lambda *_: self._validate())
        group.add(self.name)
        self.repeat = Adw.ComboRow(
            title="Repeat", model=Gtk.StringList.new([label for _, label in self.REPEATS]))
        self.repeat.set_selected(
            next((i for i, (v, _) in enumerate(self.REPEATS) if v == macro.repeat), 0))
        self.times = Adw.SpinRow.new_with_range(1, 250, 1)
        self.times.set_title("Times")
        self.times.set_value(macro.repeat if 1 <= macro.repeat <= 250 else 1)
        self.repeat.connect("notify::selected", self._repeat_changed)
        group.add(self.repeat)
        group.add(self.times)

        self.list_group = Adw.PreferencesGroup(title="Steps")
        self.page.add(self.list_group)
        buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.record = Gtk.ToggleButton(label="Record keys")
        self.record.connect("toggled", self._toggle_record)
        click = Gtk.MenuButton(label="Add click")
        popover = Gtk.Popover()
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for value, label in keys.MOUSE_BUTTONS.items():
            item = Gtk.Button(label=label, css_classes=["flat"])
            item.connect("clicked", self._add_click, value, popover)
            choices.append(item)
        popover.set_child(choices)
        click.set_popover(popover)
        clear = Gtk.Button(label="Clear")
        clear.connect("clicked", self._clear)
        for widget in (self.record, click, clear):
            buttons.append(widget)
        self.list_group.set_header_suffix(buttons)
        self.rows = []

        controller = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed", self._key, True)
        controller.connect("key-released", self._key, False)
        self.add_controller(controller)
        self._repeat_changed()
        self._refresh()

    def _repeat_changed(self, *_):
        self.times.set_visible(self.repeat.get_selected() == 0)

    def _toggle_record(self, button):
        self.recording = button.get_active()
        button.set_label("Stop" if self.recording else "Record keys")
        self.set_can_close(not self.recording)  # so Esc can be recorded
        if self.recording:
            self.last_time = 0
        else:
            for hid in list(self.held):  # never leave a key stuck down
                self._append(MacroEvent(False, *hid))
            self.held.clear()
        self._refresh()

    def _key(self, _controller, _keyval, keycode, _state, press):
        if not self.recording:
            return False
        hid = hid_from_keycode(keycode)
        if hid is None or press == (hid in self.held):  # unknown, auto-repeat, stray release
            return True
        now = GLib.get_monotonic_time() // 1000
        if self.last_time and self.events:
            last = self.events[-1]
            self.events[-1] = MacroEvent(last.press, last.kind, last.value,
                                         max(1, min(0xFFFF, now - self.last_time)))
        self.last_time = now
        if press and len(self.events) + len(self.held) + 2 > MAX_EVENTS:
            self.record.set_active(False)
            return True
        (self.held.add if press else self.held.discard)(hid)
        self._append(MacroEvent(press, *hid))
        self._refresh()
        return True

    def _append(self, event):
        self.events.append(event)

    def _add_click(self, _button, value, popover):
        popover.popdown()
        if len(self.events) + 2 <= MAX_EVENTS:
            self._append(MacroEvent(True, keys.MOUSE, value))
            self._append(MacroEvent(False, keys.MOUSE, value))
            self._refresh()

    def _clear(self, *_):
        self.events.clear()
        self.held.clear()
        self._refresh()

    def _remove(self, _button, index):
        """Remove a step together with its matching press or release."""
        event = self.events[index]
        same = lambda e: (e.kind, e.value) == (event.kind, event.value)  # noqa: E731
        search = range(index + 1, len(self.events)) if event.press else range(index - 1, -1, -1)
        partner = next((i for i in search if same(self.events[i])), None)
        doomed = {index}
        if partner is not None and self.events[partner].press != event.press:
            doomed.add(partner)
        self.events = [e for i, e in enumerate(self.events) if i not in doomed]
        self._refresh()

    def _set_delay(self, spin, index):
        e = self.events[index]
        self.events[index] = MacroEvent(e.press, e.kind, e.value, int(spin.get_value()))

    def _refresh(self):
        for row in self.rows:
            self.list_group.remove(row)
        self.rows = []
        for i, e in enumerate(self.events):
            row = Adw.ActionRow(title=GLib.markup_escape_text(
                f"{'Press' if e.press else 'Release'} {keys.name(e.kind, e.value)}"))
            delay = Gtk.SpinButton.new_with_range(0, 65535, 10)
            delay.set_value(e.delay)
            delay.set_valign(Gtk.Align.CENTER)
            delay.set_tooltip_text("Wait after this step, in ms")
            delay.connect("value-changed", self._set_delay, i)
            remove = Gtk.Button(icon_name="edit-delete-symbolic", valign=Gtk.Align.CENTER,
                                css_classes=["flat"], tooltip_text="Remove")
            remove.connect("clicked", self._remove, i)
            row.add_suffix(delay)
            row.add_suffix(Gtk.Label(label="ms", css_classes=["dim-label"]))
            row.add_suffix(remove)
            row.set_sensitive(not self.recording)
            self.rows.append(row)
            self.list_group.add(row)
        self.list_group.set_description(
            "Recording: type now, then press Stop" if self.recording
            else f"{len(self.events)} of {MAX_EVENTS} steps" if self.events
            else "Record keys or add a click to begin")
        self._validate()

    def _validate(self):
        self.save.set_sensitive(bool(self.events) and not self.recording
                                and bool(self.name.get_text().strip()))

    def result(self):
        repeat = self.REPEATS[self.repeat.get_selected()][0]
        if repeat == 1:
            repeat = int(self.times.get_value())
        macro = Macro(self.name.get_text().strip(), tuple(self.events), repeat)
        return Action(ACT_MACRO, macro=macro)
