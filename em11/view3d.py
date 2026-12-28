"""The rotatable 3D mouse, with the flat drawing as a fallback where OpenGL is missing."""
import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, GLib, GObject, Gsk, Gtk  # noqa: E402

from . import gl  # noqa: E402
from .picture import BADGE_RADIUS, MousePicture, accent_color, draw_badge, point  # noqa: E402
from .render import NOTHING, Camera, Model, Renderer, project, view_of  # noqa: E402

HOME = (24.0, 56.0)  # yaw and pitch of the resting view
INTRO = (-75.0, 30.0)
LABEL_DISTANCE = 30  # how far the numbers float above the surface, in model units
LABEL_LINE = 34  # shortest line from a button to its number, in pixels
LABEL_GAP = 2 * BADGE_RADIUS + 5  # room each number needs, in pixels
HINT = "Drag to rotate, scroll to zoom"
CLICK_SLACK = 5  # pixels the pointer may move and still count as a click
TURN_DELAY = 140  # ms on a list row before the model turns to it
SPEED = 7.0  # how quickly the view settles, per second


def smoothstep(low, high, x):
    t = max(0.0, min(1.0, (x - low) / (high - low)))
    return t * t * (3 - 2 * t)


class Labels(Gtk.Widget):
    """Numbers floating over the model. Drawn by GTK so that the text is sharp."""

    def __init__(self, view):
        super().__init__(can_target=False, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.view = view

    def do_snapshot(self, s):
        accent = accent_color(self)
        for slot, (x, y), (sx, sy), alpha in self.view.label_places():
            on = slot == self.view.current
            s.push_opacity(alpha)
            line = Gsk.PathBuilder()
            line.move_to(sx, sy)
            line.line_to(x, y)
            color = accent if on else Gdk.RGBA(0.72, 0.74, 0.78, 0.9)
            s.append_stroke(line.to_path(), Gsk.Stroke.new(1.5), color)
            draw_badge(self, s, x, y, self.view.numbers[slot], on, accent)
            s.pop()


class MouseView3D(Gtk.Overlay):
    def __init__(self, stage):
        super().__init__()
        self.stage = stage
        self.model = Model()
        self.renderer = None
        self.camera = Camera(*HOME)
        self.goal = HOME
        self.zoom_goal = 1.0
        self.numbers = {}
        self.hovered = self.selected = -1
        self.shown, self.glow = -1, 0.0  # the button being lit, and how much
        self.dragging = False
        self.hint_text = HINT  # shown until the first drag
        self.tick = self.last_frame = self.turn_timer = 0

        self.area = Gtk.GLArea(has_depth_buffer=False, focusable=False)
        self.area.connect("realize", self._realize)
        self.area.connect("unrealize", self._unrealize)
        self.area.connect("render", self._render)
        self.set_child(self.area)
        self.labels = Labels(self)
        self.add_overlay(self.labels)

        bar = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=6)
        self.hint = Gtk.Label(label=HINT, css_classes=["dim-label"], wrap=True,
                              justify=Gtk.Justification.CENTER)
        reset = Gtk.Button(icon_name="view-restore-symbolic", tooltip_text="Reset the view",
                           css_classes=["flat", "circular"])
        reset.connect("clicked", lambda *_: self.go_home())
        bar.append(self.hint)
        bar.append(reset)
        self.add_overlay(bar)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.area.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        motion.connect("leave", lambda _c: self._point_at(-1))
        self.area.add_controller(motion)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._scroll)
        self.area.add_controller(scroll)

    # OpenGL

    def _realize(self, area):
        area.make_current()
        try:
            if area.get_error():
                raise gl.GLError(area.get_error().message)
            self.renderer = Renderer(self.model)
        except (gl.GLError, OSError, ValueError) as e:
            self.stage.fall_back(e)
            return
        if self._animated():
            self.camera.yaw, self.camera.pitch = INTRO
        self._wake()

    def _unrealize(self, _area):
        self.renderer = None  # GTK drops the context and everything in it
        if self.tick:
            self.area.remove_tick_callback(self.tick)
            self.tick = 0

    def _render(self, area, _context):
        if self.renderer is None:
            return False
        scale = area.get_scale_factor()
        accent = accent_color(self)
        dark = self.get_color().red > 0.5  # light text means a dark theme
        try:
            self.renderer.draw(
                max(1, area.get_width() * scale), max(1, area.get_height() * scale), self.camera,
                hot=self.shown if self.shown >= 0 else NOTHING, glow=self.glow,
                accent=(accent.red, accent.green, accent.blue), shadow=0.55 if dark else 0.3)
        except gl.GLError as e:
            GLib.idle_add(self.stage.fall_back, e)
        return True

    # animation: runs only while something is still moving

    def _animated(self):
        return self.get_settings().get_property("gtk-enable-animations")

    def _wake(self):
        if not self.tick and self.area.get_realized():
            self.last_frame = 0
            self.tick = self.area.add_tick_callback(self._advance)
        self._redraw()

    def _redraw(self):
        self.area.queue_render()
        self.labels.queue_draw()

    def _advance(self, _area, clock):
        now = clock.get_frame_time() / 1e6
        step = min(0.05, now - self.last_frame) if self.last_frame else 0.016
        self.last_frame = now
        share = 1 - math.exp(-SPEED * step) if self._animated() else 1.0
        cam, moving = self.camera, False
        if not self.dragging:
            yaw = (self.goal[0] - cam.yaw + 180) % 360 - 180  # the short way round
            pitch = self.goal[1] - cam.pitch
            cam.yaw += yaw * share
            cam.pitch += pitch * share
            moving = abs(yaw) + abs(pitch) > 0.05
        cam.zoom += (self.zoom_goal - cam.zoom) * share
        moving = moving or abs(self.zoom_goal - cam.zoom) > 0.001
        wanted = self.current
        if wanted != self.shown and self.glow < 0.05:
            self.shown, self.glow = wanted, 0.0
        target = 1.0 if wanted >= 0 and wanted == self.shown else 0.0
        self.glow += (target - self.glow) * min(1.0, share * 2.5)
        moving = moving or abs(target - self.glow) > 0.01 or wanted != self.shown
        self._redraw()
        if not moving:
            self.glow = target
            self.tick = 0
        return moving

    # what is highlighted

    @property
    def current(self):
        return self.hovered if self.hovered >= 0 else self.selected

    def set_slots(self, slots):
        self.numbers = {slot: i + 1 for i, slot in enumerate(slots)}
        self._redraw()

    def highlight(self, slot):
        """Light up a button, and turn to it if it faces away."""
        self.hovered = slot
        self._cancel_turn()
        if slot >= 0:
            self.turn_timer = GLib.timeout_add(TURN_DELAY, self._turn_to, slot)
        self._wake()

    def select(self, slot):
        self.selected = slot
        if slot >= 0:
            self._turn_to(slot)
        self._wake()

    def _cancel_turn(self):
        if self.turn_timer:
            GLib.source_remove(self.turn_timer)
            self.turn_timer = 0

    def _turn_to(self, slot):
        self.turn_timer = 0
        goal = Camera(*self.goal)
        if self._facing(slot, goal) < 0.55:
            self.goal = view_of(self.model.anchors[slot][1])
            self._wake()
        return False

    def _facing(self, slot, camera):
        return sum(a * b for a, b in zip(self.model.anchors[slot][1], camera.offset()))

    def set_caption(self, text):
        self.hint.set_label(text or self.hint_text)

    def go_home(self):
        self.goal, self.zoom_goal = HOME, 1.0
        self._wake()

    def label_places(self):
        """(slot, label centre, button centre, opacity), all in widget pixels."""
        width, height = self.area.get_width(), self.area.get_height()
        if self.renderer is None or not width or not height:
            return
        matrix = self.camera.matrix(width / height)
        places = []
        for slot in self.numbers:
            alpha = smoothstep(0.16, 0.28, self._facing(slot, self.camera))
            if alpha > 0:
                p, n = self.model.anchors[slot]
                bx, by = project(matrix, p, width, height)
                tx, ty = project(matrix, [a + b * LABEL_DISTANCE for a, b in zip(p, n)], width, height)
                dx, dy = tx - bx, ty - by - 4  # upwards when the button faces the viewer
                length = math.hypot(dx, dy) or 1
                reach = max(LABEL_LINE, length)
                places.append([slot, bx + dx / length * reach, by + dy / length * reach, bx, by, alpha])
        self._spread(places, width, height)
        for slot, x, y, bx, by, alpha in places:
            yield slot, (x, y), (bx, by), alpha

    @staticmethod
    def _spread(places, width, height):
        """Push numbers apart, and off the buttons, until they no longer overlap."""
        for _ in range(24):
            moved = False
            for i, a in enumerate(places):
                for j, b in enumerate(places):
                    if j > i:  # number against number
                        dx, dy = b[1] - a[1], b[2] - a[2]
                        gap = math.hypot(dx, dy) or 0.01
                        if gap < LABEL_GAP:
                            push = (LABEL_GAP - gap) / 2 / gap
                            dx, dy = (dx or 0.01) * push, dy * push
                            a[1], a[2], b[1], b[2] = a[1] - dx, a[2] - dy, b[1] + dx, b[2] + dy
                            moved = True
                    if j != i:  # number against another button
                        dx, dy = a[1] - b[3], a[2] - b[4]
                        gap = math.hypot(dx, dy) or 0.01
                        if gap < BADGE_RADIUS + 9:
                            push = (BADGE_RADIUS + 9 - gap) / gap
                            a[1], a[2] = a[1] + (dx or 0.01) * push, a[2] + dy * push
                            moved = True
            for a in places:
                a[1] = max(BADGE_RADIUS + 2, min(width - BADGE_RADIUS - 2, a[1]))
                a[2] = max(BADGE_RADIUS + 2, min(height - BADGE_RADIUS - 2, a[2]))
            if not moved:
                break

    # pointer

    def _slot_at(self, x, y):
        for slot, (lx, ly), _, alpha in self.label_places():
            if alpha > 0.5 and math.hypot(x - lx, y - ly) <= BADGE_RADIUS + 2:
                return slot
        width, height = self.area.get_width(), self.area.get_height()
        if self.renderer is None or not (0 <= x < width and 0 <= y < height):
            return -1
        self.area.make_current()
        slot = self.renderer.pick(width, height, self.camera, x, y)
        return slot if slot in self.numbers else -1

    def _point_at(self, slot):
        if slot != self.hovered:
            self._cancel_turn()
            self.hovered = slot
            self.area.set_cursor_from_name("pointer" if slot >= 0 else "grab")
            self.stage.emit("hovered", slot)
            self._wake()

    def _motion(self, _controller, x, y):
        if not self.dragging:
            self._point_at(self._slot_at(x, y))

    def _drag_begin(self, _gesture, _x, _y):
        self._cancel_turn()
        self.start = (self.camera.yaw, self.camera.pitch)

    def _drag_update(self, _gesture, dx, dy):
        if not self.dragging and math.hypot(dx, dy) > CLICK_SLACK:
            self.dragging = True
            self._point_at(-1)
            self.area.set_cursor_from_name("grabbing")
            self.hint_text = ""
            self.hint.set_label("")
        if self.dragging:
            self.camera.yaw = self.start[0] - dx * 0.45
            self.camera.pitch = max(-5.0, min(89.0, self.start[1] + dy * 0.4))
            self.goal = (self.camera.yaw, self.camera.pitch)
            self._redraw()

    def _drag_end(self, gesture, _dx, _dy):
        if self.dragging:
            self.dragging = False
            self.area.set_cursor_from_name("grab")
            return
        ok, x, y = gesture.get_start_point()
        slot = self._slot_at(x, y) if ok else -1
        if slot >= 0:
            self.stage.emit("picked", slot)

    def _scroll(self, _controller, _dx, dy):
        self.zoom_goal = max(0.8, min(2.2, self.zoom_goal * 1.12 ** -dy))
        self._wake()
        return True


class MouseStage(Gtk.Box):
    """Shows the 3D view, or the drawing if 3D fails. Both have the same few methods."""
    __gsignals__ = {
        "hovered": (GObject.SignalFlags.RUN_FIRST, None, (int,)),  # slot, or -1
        "picked": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, flat=False):
        super().__init__(hexpand=True, vexpand=True)
        self.slots = []
        self.view = None
        try:
            view = None if flat else MouseView3D(self)
        except (OSError, ValueError, KeyError) as e:
            print(f"em11-config: no 3D model: {e}")
            view = None
        self._show(view or self._drawing())

    def _show(self, view):
        if self.view:
            self.remove(self.view)
        self.view = view
        view.set_hexpand(True)
        view.set_vexpand(True)
        view.set_slots(self.slots)
        self.append(view)

    def _drawing(self):
        picture = MousePicture()
        picture.connect("hovered", lambda _p, slot: self.emit("hovered", slot))
        picture.connect("picked", lambda _p, slot: self.emit("picked", slot))
        return picture

    def fall_back(self, error):
        if isinstance(self.view, MouseView3D):
            print(f"em11-config: showing the flat drawing, 3D is not available: {error}")
            GLib.idle_add(lambda: self._show(self._drawing()) and False)
        return False

    def set_slots(self, slots):
        self.slots = slots
        self.view.set_slots(slots)

    def highlight(self, slot):
        self.view.highlight(slot)

    def select(self, slot):
        self.view.select(slot)

    def set_caption(self, text):
        """Describe the button under the pointer. The drawing has no caption."""
        if isinstance(self.view, MouseView3D):
            self.view.set_caption(text)
