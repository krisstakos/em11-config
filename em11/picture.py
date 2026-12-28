"""A drawing of the mouse, seen from above and from the thumb side, with clickable buttons."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

# Drawing area in path coordinates: x, y, width, height
VIEW = (96, 88, 592, 456)

TOP_BODY = ("M196 105C206 99 222 100 236 104C268 114 285 152 300 200C310 232 326 265 336 302"
            "C352 362 350 430 325 478C305 515 265 531 226 531C165 531 125 492 112 440"
            "C104 400 116 358 131 320C138 302 144 292 142 276L127 194C126 187 130 184 137 184"
            "L150 184C160 184 166 192 172 204C178 214 184 218 187 228C188 205 176 170 176 148"
            "C177 128 186 112 196 105Z")
SIDE_BODY = ("M405 518L404 150C404 140 410 132 425 126C460 110 520 106 560 106C590 106 604 125 "
             "614 150C630 185 640 230 640 270C640 310 632 335 620 345C560 360 500 390 460 435"
             "C435 462 424 485 417 515Q412 520 405 518Z")
FLAP = "M152 186C163 188 184 212 187 229C191 245 192 262 185 262C176 262 172 240 165 220Z"
HOLLOW = ("M424 215L424 175C424 165 430 160 440 158C480 150 540 150 560 158C580 166 590 200 598 258"
          "L572 258C562 215 555 192 535 186C520 183 490 188 460 196C445 200 432 206 424 215Z")
THUMB_PANEL = ("M405 270C406 225 425 205 460 196C490 188 520 183 535 186C555 192 562 215 568 240"
               "C575 275 585 300 590 320C596 340 608 348 620 345C560 360 500 390 460 435"
               "C435 462 424 485 417 515Q412 520 405 518Z")
WHEEL_TOP_VIEW = "M141 257L155 254Q157 254 157 256L160 294Q160 296 158 297L146 300Q144 301 144 299Z"
THUMB_WHEEL = "M549 261L573 255Q576 254 577 257L588 290Q589 293 586 294L563 300Q560 301 559 298L547 265Q546 262 549 261Z"
LINES = [
    "M189 126C194 160 212 195 216 254C224 300 206 346 184 350C164 353 150 335 148 312",
    "M166 322A12 12 0 1 0 190 322A12 12 0 1 0 166 322Z",
    "M601 318A11 11 0 1 0 623 318A11 11 0 1 0 601 318Z",
    "M562 220C545 217 531 225 532 240L547 290C553 310 565 313 580 312",
]
RIDGES = [f"M{126 - i * 1.5} {372 + i * 13}C{140 - i} {440 + i * 11} {190 - i * 2} {462 + i * 11} "
          f"{233} {462 + i * 11}C{285 + i * 2} {462 + i * 11} {322 + i} {430 + i * 10} "
          f"{331 + i * 1.5} {350 + i * 13}" for i in range(6)]
GRIP_THUMB_WHEEL = ["M553 262L566 298", "M559 260L572 296", "M565 258L578 295", "M571 257L583 293"]

DARK, ORANGE, METAL = "dark", "orange", "metal"

# slot: (shape, colour, badge centre, start of the line to the badge or None)
HOTSPOTS = {
    0: ("M196 106C190 110 187 116 189 126C194 160 212 195 216 254L220 255L261 270L258 205"
        "C250 190 239 168 239 153L222 103C212 101 203 102 196 106Z", DARK, (216, 158), None),
    1: ("M223 103L241 151C255 155 266 180 265 205L265 271L280 277C292 281 299 275 299 262"
        "C299 215 280 160 252 114C243 107 232 104 223 103Z", DARK, (283, 214), None),
    2: ("M243 154C256 156 266 176 265 194C264 204 257 208 252 200C247 190 238 172 238 160"
        "C238 155 240 153 243 154Z", METAL, (336, 138), (262, 172)),
    5: ("M262 221C268 219 271 223 272 230L274 246C274 253 265 255 262 249L258 228"
        "C258 224 259 222 262 221Z", ORANGE, (346, 196), (273, 234)),
    4: ("M508 241C507 231 519 229 523 237L535 268L521 273Z", ORANGE, (466, 236), (509, 248)),
    3: ("M522 277L536 272L547 305C549 315 534 319 530 310Z", ORANGE, (482, 306), (527, 300)),
    12: ("M549 261L573 255Q576 254 577 257L582 273L553 281L547 265Q546 262 549 261Z", METAL,
         (664, 236), (581, 262)),
    13: ("M553 282L582 274L588 290Q589 293 586 294L563 300Q560 301 559 298Z", METAL,
         (664, 290), (588, 285)),
}
BADGE_RADIUS = 11
HIT_SLACK = 6  # small buttons are easier to click with a margin around them


def rgba(text, alpha=None):
    color = Gdk.RGBA()
    color.parse(text)
    if alpha is not None:
        color.alpha = alpha
    return color


def point(x, y):
    return Graphene.Point().init(x, y)


def circle(x, y, r):
    builder = Gsk.PathBuilder()
    builder.add_circle(point(x, y), r)
    return builder.to_path()


def accent_color(widget):
    found, color = widget.get_style_context().lookup_color("accent_bg_color")
    return color if found else rgba("#3584e4")


def draw_badge(widget, s, x, y, number, on, accent):
    """A numbered disc that matches the numbers in the button list."""
    disc = circle(x, y, BADGE_RADIUS)
    s.append_fill(disc, Gsk.FillRule.WINDING, accent if on else rgba("#f4f4f6"))
    s.append_stroke(disc, Gsk.Stroke.new(1), rgba("#000000", 0.35))
    layout = widget.create_pango_layout(str(number))
    font = Pango.FontDescription("Sans Bold")
    font.set_absolute_size(13 * Pango.SCALE)
    layout.set_font_description(font)
    width, height = layout.get_pixel_size()
    s.save()
    s.translate(point(x - width / 2, y - height / 2))
    s.append_layout(layout, rgba("#ffffff" if on else "#1d1d20"))
    s.restore()


FILLS = {DARK: ("#5b5e64", "#3a3c40"), ORANGE: ("#ffc658", "#e8992a"), METAL: ("#d9dade", "#85888e")}


class MousePicture(Gtk.Widget):
    __gsignals__ = {
        "hovered": (GObject.SignalFlags.RUN_FIRST, None, (int,)),  # slot, or -1
        "picked": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True,
                         accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.numbers = {}  # slot: number shown in its badge
        self.active = self.selected = -1
        parse = Gsk.Path.parse
        self.shapes = {slot: parse(h[0]) for slot, h in HOTSPOTS.items()}
        self.paths = {name: parse(p) for name, p in (
            ("top", TOP_BODY), ("side", SIDE_BODY), ("flap", FLAP), ("hollow", HOLLOW),
            ("panel", THUMB_PANEL), ("wheel_top", WHEEL_TOP_VIEW), ("wheel", THUMB_WHEEL))}
        self.lines = [parse(p) for p in LINES]
        self.ridges = [parse(p) for p in RIDGES]
        self.grip = [parse(p) for p in GRIP_THUMB_WHEEL]

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._hover(self._slot_at(x, y)))
        motion.connect("leave", lambda _c: self._hover(-1))
        self.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("released", self._clicked)
        self.add_controller(click)

    def set_slots(self, slots):
        self.numbers = {slot: i + 1 for i, slot in enumerate(slots)}
        self.queue_draw()

    def select(self, slot):
        self.selected = slot
        self.highlight(-1)

    def highlight(self, slot):
        if slot < 0:
            slot = self.selected
        if slot != self.active:
            self.active = slot
            self.queue_draw()

    # geometry

    def do_measure(self, orientation, _for_size):
        size = 200 if orientation == Gtk.Orientation.HORIZONTAL else 150
        return size, size, -1, -1

    def _transform(self):
        x, y, w, h = VIEW
        scale = min(self.get_width() / w, self.get_height() / h)
        return (scale, (self.get_width() - w * scale) / 2 - x * scale,
                (self.get_height() - h * scale) / 2 - y * scale)

    def _slot_at(self, px, py):
        scale, dx, dy = self._transform()
        if scale <= 0:
            return -1
        x, y = (px - dx) / scale, (py - dy) / scale
        for slot in self.numbers:
            bx, by = HOTSPOTS[slot][2]
            if (x - bx) ** 2 + (y - by) ** 2 <= (BADGE_RADIUS + 3) ** 2:
                return slot
        p = point(x, y)
        # Small buttons lie on top of the two big ones, so they are tried first.
        for slot in sorted(self.numbers, key=lambda s: s in (0, 1)):
            shape = self.shapes[slot]
            if shape.in_fill(p, Gsk.FillRule.WINDING):
                return slot
            if slot not in (0, 1) and shape.get_closest_point(p, HIT_SLACK)[0]:
                return slot
        return -1

    def _hover(self, slot):
        if slot != self.active:
            self.highlight(slot)
            self.set_cursor_from_name("pointer" if slot >= 0 else None)
            self.emit("hovered", slot)

    def _clicked(self, _gesture, _n, x, y):
        slot = self._slot_at(x, y)
        if slot >= 0:
            self.emit("picked", slot)

    # drawing

    def do_snapshot(self, s):
        scale, dx, dy = self._transform()
        if scale <= 0:
            return
        accent = accent_color(self)
        s.save()
        s.translate(point(dx, dy))
        s.scale(scale, scale)
        thin, edge = Gsk.Stroke.new(1), Gsk.Stroke.new(1.6)

        for name in ("top", "side"):
            self._gradient(s, self.paths[name], "#56595f", "#26272a")
        for i, ridge in enumerate(self.ridges):
            s.append_stroke(ridge, thin, rgba("#ffffff", 0.10 - i * 0.008))
        self._gradient(s, self.paths["flap"], "#8a8d93", "#4a4c51")
        self._gradient(s, self.paths["hollow"], "#1b1c1e", "#2c2d30")
        self._gradient(s, self.paths["panel"], "#5d6066", "#2b2c2f")
        s.append_stroke(self.paths["panel"], thin, rgba("#ffffff", 0.12))
        for line in self.lines:
            s.append_stroke(line, thin, rgba("#000000", 0.45))
        self._gradient(s, self.paths["wheel_top"], *FILLS[METAL])
        self._gradient(s, self.paths["wheel"], *FILLS[METAL])
        for name in ("top", "side"):
            s.append_stroke(self.paths[name], edge, rgba("#8b8e94", 0.55))

        for slot in (0, 1, 2, 5, 4, 3, 12, 13):  # big ones below small ones
            on = slot == self.active and slot in self.numbers
            shape, kind = self.shapes[slot], HOTSPOTS[slot][1]
            if slot < 12:
                self._gradient(s, shape, *FILLS[kind])
                s.append_stroke(shape, thin, rgba("#000000", 0.5))
            if on:
                s.append_fill(shape, Gsk.FillRule.WINDING, self._fade(accent, 0.75))
                s.append_stroke(shape, edge, accent)
        for line in self.grip:
            s.append_stroke(line, thin, rgba("#000000", 0.25))
        for slot, number in self.numbers.items():
            self._badge(s, slot, number, accent)
        s.restore()

    @staticmethod
    def _fade(color, alpha):
        color = color.copy()
        color.alpha = alpha
        return color

    @staticmethod
    def _gradient(s, path, top, bottom):
        ok, box = path.get_bounds()
        if not ok:
            return
        stops = []
        for offset, color in ((0, top), (1, bottom)):
            stop = Gsk.ColorStop()
            stop.offset, stop.color = offset, rgba(color)
            stops.append(stop)
        x, y = box.get_x(), box.get_y()
        s.push_fill(path, Gsk.FillRule.WINDING)
        s.append_linear_gradient(box, point(x, y),
                                 point(x + box.get_width() * 0.35, y + box.get_height()), stops)
        s.pop()

    def _badge(self, s, slot, number, accent):
        on = slot == self.active
        _, _, (x, y), start = HOTSPOTS[slot]
        if start:
            builder = Gsk.PathBuilder()
            builder.move_to(*start)
            builder.line_to(x, y)
            color = accent if on else rgba("#a5a8ae")
            s.append_stroke(builder.to_path(), Gsk.Stroke.new(1.4), color)
        draw_badge(self, s, x, y, number, on, accent)


class Dot(Gtk.Widget):
    """A small filled circle in the colour of a DPI level."""

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.color = rgba("#888888")

    def set_rgb(self, rgb):
        self.color = rgba("rgb(%d,%d,%d)" % rgb)
        self.queue_draw()

    def do_measure(self, _orientation, _for_size):
        return 14, 14, -1, -1

    def do_snapshot(self, s):
        disc = circle(self.get_width() / 2, self.get_height() / 2, 6)
        s.append_fill(disc, Gsk.FillRule.WINDING, self.color)
        s.append_stroke(disc, Gsk.Stroke.new(1), rgba("#808080", 0.6))
