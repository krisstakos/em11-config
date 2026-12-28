"""ProtoArc EM11 Pro configuration protocol over Linux hidraw.

The mouse has a vendor HID collection (usage page 0xFF02) with report ID 8:
16-byte payloads in both directions.

    byte  0     command
          1     status (0 = ok, 1 = not supported / rejected)
          2..3  flash address, big endian
          4     data length (0..10)
          5..14 data
          15    checksum: report id + all 16 payload bytes == 0x55 (mod 256)

Nearly all settings are bytes in a small flash map, read with command 8 and
written with command 7. Records in flash end in their own checksum byte, such
that the record sums to 0x55. The USB receiver relays the same packets to the
mouse, so nothing here depends on how the mouse is connected.
"""
from __future__ import annotations

import errno
import glob
import os
import random
import select
import time
from dataclasses import dataclass, field

from . import keys

REPORT_ID = 8
VENDOR_COLLECTION = bytes.fromhex("0602ff0902a1018508")  # page FF02, usage 2, report ID 8

VENDOR_IDS = {0x260D, 0x3554}
PRODUCT_IDS = {0x1282, 0x1291, 0xF818, 0xF819}
COMPANY_ID = 123
MODEL_IDS = {4, 6}

CMD_IDENTIFY, CMD_ONLINE, CMD_BATTERY = 1, 3, 4
CMD_WRITE, CMD_READ, CMD_RESET, CMD_CHANGED = 7, 8, 9, 10
CMD_VERSION, CMD_SET_RANGE, CMD_GET_RANGE, CMD_DONGLE_VERSION = 18, 22, 23, 29

ADDR_STAGES, ADDR_STAGE = 2, 4
ADDR_DPI, ADDR_COLOR, ADDR_KEYS = 12, 44, 96
ADDR_DEBOUNCE, ADDR_PERF_ON, ADDR_PERF_TIME = 169, 181, 183
ADDR_SHORTCUT, SHORTCUT_SIZE = 256, 32
ADDR_MACRO, MACRO_SIZE = 768, 384
FLASH_SIZE, SLOTS = 16384, 16
MAX_EVENTS = 70

DPI_MIN, DPI_MAX, MAX_STAGES = 200, 7200, 6
MAX_DEBOUNCE, SAFE_DEBOUNCE = 20, 8

# Sensor 3104: raw register value for 200, 300, ... 4000 DPI. Above 4000 the
# value for half the DPI is stored together with a "double" flag per axis.
DPI_VALUES = [5, 8, 11, 13, 16, 18, 21, 23, 26, 29, 31, 34, 37, 39, 42, 45, 47, 50, 52, 55,
              58, 60, 63, 66, 68, 71, 74, 76, 79, 82, 84, 87, 89, 92, 95, 97, 100, 103, 105]
DPI_DOUBLE = 0x11

(ACT_NONE, ACT_MOUSE, ACT_DPI, ACT_HSCROLL, ACT_FIRE, ACT_KEYS, ACT_MACRO, ACT_DRAG,
 ACT_VSCROLL) = (0, 1, 2, 3, 4, 5, 6, 8, 11)

LOOP_HOLD, LOOP_OTHER, LOOP_TOGGLE = 254, 255, 253

# (flash slot, name, hint). Models without the remappable thumb wheel skip 12 and 13.
BUTTONS = [
    (0, "Left button", ""),
    (1, "Right button", ""),
    (2, "Wheel click", ""),
    (5, "DPI button", "The orange one behind the wheel"),
    (4, "Thumb button, front", ""),
    (3, "Thumb button, rear", ""),
    (12, "Thumb wheel up", ""),
    (13, "Thumb wheel down", ""),
]
THUMB_WHEEL_SLOTS = {12, 13}

_BATTERY_MV = [3050, 3420, 3480, 3540, 3600, 3660, 3720, 3760, 3800, 3840, 3880,
               3920, 3940, 3960, 3980, 4000, 4020, 4040, 4060, 4080, 4110]


class MouseError(Exception):
    """Something went wrong talking to the mouse."""


class Disconnected(MouseError):
    """The hidraw node disappeared."""


class Asleep(MouseError):
    """The receiver is there but the mouse does not answer."""


class NotSupported(MouseError):
    """The mouse rejected the command."""


# ---------------------------------------------------------------- encoding

def checksum(data) -> int:
    return (0x55 - sum(data)) & 0xFF


def seal(data) -> bytes:
    """Append the checksum byte that ends every flash record."""
    data = bytes(data)
    return data + bytes([checksum(data)])


def sealed(data) -> bool:
    return sum(data) & 0xFF == 0x55


def snap_dpi(dpi) -> int:
    dpi = max(DPI_MIN, min(DPI_MAX, int(dpi)))
    step = 100 if dpi <= 4000 else 200
    return (dpi + step // 2) // step * step


def encode_dpi(dpi) -> bytes:
    dpi = snap_dpi(dpi)
    flags = 0
    if dpi > 4000:
        dpi, flags = dpi // 2, DPI_DOUBLE
    raw = DPI_VALUES[(dpi - 200) // 100]
    return seal([raw, raw, flags])


def decode_dpi(record):
    """X-axis DPI from a 4-byte record, or None if it isn't a value we know."""
    if not sealed(record) or record[0] not in DPI_VALUES:
        return None
    dpi = DPI_VALUES.index(record[0]) * 100 + 200
    return dpi * 2 if record[2] & 1 else dpi


@dataclass(frozen=True)
class MacroEvent:
    press: bool
    kind: int
    value: int
    delay: int = 10  # ms to wait after this event


@dataclass(frozen=True)
class Macro:
    name: str
    events: tuple = ()
    repeat: int = 1  # 1..250 times, or one of LOOP_*


@dataclass(frozen=True)
class Action:
    """What a button does. `keys` or `macro` is set for the kinds that need it."""
    kind: int
    param: int = 0
    keys: tuple = ()
    macro: Macro | None = None

    @property
    def is_left_click(self):
        return self.kind == ACT_MOUSE and self.param == 0x0100

    def key_text(self) -> str:
        return " + ".join(keys.name(k, v) for k, v in self.keys)

    def label(self) -> str:
        if self.kind == ACT_MACRO:
            return f"Macro: {self.macro.name or 'unnamed'}" if self.macro else "Macro"
        if self.kind == ACT_KEYS and self.keys:
            text = self.key_text()
            preset = next((n for n, p in keys.SHORTCUT_PRESETS if p == self.keys), None)
            return f"{preset} ({text})" if preset else text
        if self.kind == ACT_FIRE:
            times = self.param & 0xFF
            how = f"{times} clicks" if times else "while held"
            return f"Rapid fire: {how}, every {self.param >> 8} ms"
        return SIMPLE_LABELS.get((self.kind, self.param),
                                 f"Unknown ({self.kind:#x}, {self.param:#06x})")


SIMPLE_ACTIONS = [
    ("Mouse", [
        ("Left click", Action(ACT_MOUSE, 0x0100)), ("Right click", Action(ACT_MOUSE, 0x0200)),
        ("Middle click", Action(ACT_MOUSE, 0x0400)), ("Forward", Action(ACT_MOUSE, 0x1000)),
        ("Back", Action(ACT_MOUSE, 0x0800)), ("Do nothing", Action(ACT_NONE))]),
    ("Scrolling", [
        ("Scroll left", Action(ACT_HSCROLL, 0x0100)), ("Scroll right", Action(ACT_HSCROLL, 0x0200)),
        ("Scroll up", Action(ACT_VSCROLL, 0x0100)), ("Scroll down", Action(ACT_VSCROLL, 0x0200)),
        ("Drag scroll", Action(ACT_DRAG))]),
    ("DPI", [
        ("Next DPI level", Action(ACT_DPI, 0x0100)), ("DPI up", Action(ACT_DPI, 0x0200)),
        ("DPI down", Action(ACT_DPI, 0x0300))]),
]
SIMPLE_LABELS = {(a.kind, a.param): n for _, group in SIMPLE_ACTIONS for n, a in group}


def media_action(usage) -> Action:
    return Action(ACT_KEYS, usage, ((keys.MEDIA, usage),))


def fire_action(interval, times) -> Action:
    if not (10 <= interval <= 255 and 0 <= times <= 3):
        raise ValueError("interval must be 10-255 ms and times 0-3")
    return Action(ACT_FIRE, interval << 8 | times)


def encode_shortcut(combo) -> bytes:
    if not 1 <= len(combo) <= 5:
        raise ValueError("a shortcut needs 1 to 5 keys")
    out = [len(combo) * 2]
    for flag, items in ((0x80, combo), (0x40, reversed(combo))):
        for kind, value in items:
            out += [flag | kind, value & 0xFF, value >> 8]
    return seal(out)


def decode_shortcut(data) -> tuple:
    count = data[0]
    if count % 2 or not 2 <= count <= 10 or not sealed(data[:count * 3 + 2]):
        return ()
    return tuple((data[i * 3 + 1] & 15, data[i * 3 + 2] | data[i * 3 + 3] << 8)
                 for i in range(count // 2))


def encode_macro(macro) -> bytes:
    name = macro.name.strip().encode()[:30].decode(errors="ignore").encode()
    if not name:
        raise ValueError("the macro needs a name")
    if not 1 <= len(macro.events) <= MAX_EVENTS:
        raise ValueError(f"a macro needs 1 to {MAX_EVENTS} events")
    body = [len(macro.events)]
    for e in macro.events:
        delay = max(0, min(0xFFFF, e.delay))
        body += [(0x80 if e.press else 0x40) | e.kind, e.value & 0xFF, e.value >> 8,
                 delay >> 8, delay & 0xFF]
    return (bytes([len(name)]) + name).ljust(31, b"\xff") + seal(body)


def decode_macro(data, repeat=1):
    size, count = data[0], data[31]
    if not 1 <= size <= 30 or not 1 <= count <= MAX_EVENTS:
        return None
    if not sealed(data[31:33 + count * 5]):
        return None
    events = []
    for i in range(count):
        flags, lo, hi, dhi, dlo = data[32 + i * 5:37 + i * 5]
        events.append(MacroEvent(flags >> 6 != 1, flags & 15, lo | hi << 8, dhi << 8 | dlo))
    return Macro(data[1:1 + size].decode(errors="replace"), tuple(events), repeat)


def battery_percent(mv, charging) -> int:
    table = _BATTERY_MV
    if mv > table[-1]:
        return 99 if charging else 100
    above = next((i for i, v in enumerate(table) if mv < v), len(table) - 1)
    if above == 0:
        return 0
    low, high = table[above - 1], table[above]
    return round((above - 1 + (mv - low) / (high - low)) * 5)


# --------------------------------------------------------------- transport

@dataclass(frozen=True)
class Node:
    path: str
    bus: int  # 3 = USB, 5 = Bluetooth

    @property
    def readable(self):
        return os.access(self.path, os.R_OK | os.W_OK)


def find_nodes(sysfs="/sys/class/hidraw") -> list:
    nodes = []
    for entry in sorted(glob.glob(f"{sysfs}/hidraw*")):
        try:
            with open(f"{entry}/device/uevent") as f:
                info = dict(line.strip().split("=", 1) for line in f if "=" in line)
            with open(f"{entry}/device/report_descriptor", "rb") as f:
                descriptor = f.read()
            bus, vid, pid = (int(x, 16) for x in info["HID_ID"].split(":"))
        except (OSError, KeyError, ValueError):
            continue
        if vid in VENDOR_IDS and pid in PRODUCT_IDS and VENDOR_COLLECTION in descriptor:
            nodes.append(Node(f"/dev/{os.path.basename(entry)}", bus))
    # The receiver has two identical interfaces, and only the second one replies.
    return nodes[::-1]


class HidrawTransport:
    def __init__(self, node):
        self.fd = os.open(node.path, os.O_RDWR | os.O_NONBLOCK)
        self.timeout = 0.6 if node.bus == 5 else 0.25

    def write(self, payload):
        try:
            os.write(self.fd, bytes([REPORT_ID]) + payload)
        except OSError as e:
            if e.errno in (errno.ENODEV, errno.EIO, errno.ESHUTDOWN):
                raise Disconnected("The mouse was disconnected") from e
            raise MouseError(f"Could not send to the mouse: {e.strerror}") from e

    def read(self, timeout):
        """Next config packet (16 bytes) or None. Movement reports are skipped."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if not select.select([self.fd], [], [], max(0, left))[0]:
                return None
            try:
                data = os.read(self.fd, 64)
            except BlockingIOError:
                continue
            except OSError as e:
                raise Disconnected("The mouse was disconnected") from e
            if not data:
                raise Disconnected("The mouse was disconnected")
            if data[0] == REPORT_ID and len(data) >= 17:
                return data[1:17]
            if left <= 0:
                return None

    def close(self):
        os.close(self.fd)


# ------------------------------------------------------------------- mouse

@dataclass(frozen=True)
class Battery:
    percent: int
    charging: bool


@dataclass(frozen=True)
class Settings:
    """Everything the UI shows, decoded from the flash copy."""
    stages: int
    stage: int
    dpis: tuple
    colors: tuple  # one (r, g, b) per DPI level
    debounce: int
    perf_on: bool
    perf_time: int
    long_range: bool | None  # None: not available on this connection
    actions: dict = field(default_factory=dict)


class Mouse:
    RETRIES = 5

    def __init__(self, transport):
        self.io = transport
        self.flash = bytearray(b"\xff" * FLASH_SIZE)
        self.changed = 0  # flags from unsolicited "something changed" packets
        self.long_range = None
        self.model = self.link = None

    # packets

    def _note(self, packet):
        if packet[0] == CMD_CHANGED:
            self.changed |= packet[5]

    def request(self, cmd, data=b"", addr=0, length=None, retries=None):
        head = bytes([cmd, 0, addr >> 8, addr & 0xFF, len(data) if length is None else length])
        body = head + bytes(data).ljust(10, b"\0")
        packet = body + bytes([checksum(bytes([REPORT_ID]) + body)])
        for _ in range(retries or self.RETRIES):
            self.io.write(packet)
            deadline = time.monotonic() + self.io.timeout
            while (left := deadline - time.monotonic()) > 0:
                reply = self.io.read(left)
                if reply is None:
                    break
                if reply[0] != cmd:
                    self._note(reply)
                elif reply[1] == 1:
                    raise NotSupported(f"The mouse rejected command {cmd}")
                elif cmd not in (CMD_READ, CMD_WRITE) or reply[:5] == head:
                    return reply
        raise Asleep("The mouse is not answering")

    def poll(self, timeout) -> int:
        """Collect change notifications for up to `timeout`; returns and clears the flags."""
        packet = self.io.read(timeout)
        if packet:
            self._note(packet)
        flags, self.changed = self.changed, 0
        return flags

    # flash

    def read_flash(self, start, size):
        for addr in range(start, start + size, 10):
            n = min(10, start + size - addr)
            reply = self.request(CMD_READ, addr=addr, length=n)
            self.flash[addr:addr + n] = reply[5:5 + n]
        return bytes(self.flash[start:start + size])

    def write_flash(self, start, data):
        """Write, then read back: a radio link is no place to assume success."""
        data = bytes(data)
        self.require_online()
        for i in range(0, len(data), 10):
            self.request(CMD_WRITE, data[i:i + 10], addr=start + i)
        if self.read_flash(start, len(data)) != data:
            raise MouseError("The mouse did not store the new value")

    def write_value(self, addr, value):
        self.write_flash(addr, seal([value]))

    # device

    def identify(self, retries=2):
        nonce = bytes(random.randrange(256) for _ in range(4)) + bytes(4)
        reply = self.request(CMD_IDENTIFY, nonce, retries=retries)
        self.model, self.link = (reply[9], reply[10]), reply[11]
        return self.model

    @property
    def supported(self):
        return self.model[0] == COMPANY_ID and self.model[1] in MODEL_IDS

    @property
    def buttons(self):
        return [b for b in BUTTONS if self.model[1] == 6 or b[0] not in THUMB_WHEEL_SLOTS]

    def online(self) -> bool:
        return self.request(CMD_ONLINE)[5] == 1

    def require_online(self):
        if not self.online():
            raise Asleep("The mouse is asleep. Move it and try again")

    def battery(self):
        r = self.request(CMD_BATTERY)
        charging, mv = r[6] == 1, r[7] << 8 | r[8]
        if r[9] == 1:
            percent = r[10]
        else:
            percent = battery_percent(mv, charging) if mv else r[5]
        return Battery(min(100, percent), charging)

    def version(self, cmd=CMD_VERSION):
        try:
            r = self.request(cmd, retries=2)
        except MouseError as e:
            if isinstance(e, Disconnected):
                raise
            return None
        return f"{r[5]}.{r[6]:02x}"

    def load(self):
        """Read all settings into the local flash copy."""
        self.read_flash(0, 256)
        for slot, *_ in self.buttons:
            kind = self.flash[ADDR_KEYS + slot * 4]
            if kind == ACT_KEYS:
                self._load_shortcut(slot)
            elif kind == ACT_MACRO:
                self._load_macro(slot)
        try:
            self.long_range = self.request(CMD_GET_RANGE, retries=2)[5] == 1
        except (NotSupported, Asleep):
            self.long_range = None

    def _load_shortcut(self, slot):
        self.read_flash(ADDR_SHORTCUT + slot * SHORTCUT_SIZE, SHORTCUT_SIZE)

    def _load_macro(self, slot):
        base = ADDR_MACRO + slot * MACRO_SIZE
        count = self.read_flash(base, 32)[31]
        if 1 <= count <= MAX_EVENTS:
            self.read_flash(base + 32, count * 5 + 1)

    def action(self, slot) -> Action:
        record = self.flash[ADDR_KEYS + slot * 4:][:4]
        kind, param = record[0], record[1] << 8 | record[2]
        if kind == ACT_KEYS:
            base = ADDR_SHORTCUT + slot * SHORTCUT_SIZE
            return Action(kind, param, decode_shortcut(self.flash[base:base + SHORTCUT_SIZE]))
        if kind == ACT_MACRO:
            base = ADDR_MACRO + slot * MACRO_SIZE
            return Action(kind, param,
                          macro=decode_macro(self.flash[base:base + MACRO_SIZE], record[2]))
        return Action(kind, param)

    def settings(self) -> Settings:
        f = self.flash
        return Settings(
            stages=f[ADDR_STAGES], stage=f[ADDR_STAGE],
            dpis=tuple(decode_dpi(f[ADDR_DPI + i * 4:ADDR_DPI + i * 4 + 4])
                       for i in range(MAX_STAGES)),
            colors=tuple(tuple(f[ADDR_COLOR + i * 4:ADDR_COLOR + i * 4 + 3])
                         for i in range(MAX_STAGES)),
            debounce=f[ADDR_DEBOUNCE], perf_on=f[ADDR_PERF_ON] == 1, perf_time=f[ADDR_PERF_TIME],
            long_range=self.long_range,
            actions={slot: self.action(slot) for slot, *_ in self.buttons})

    # setters

    def set_action(self, slot, action):
        others = [self.action(s) for s, *_ in self.buttons if s != slot]
        if not action.is_left_click and not any(a.is_left_click for a in others):
            raise MouseError("One button has to stay on left click")
        param = action.param
        # The key list or macro goes first, so the button never points at stale data.
        if action.kind == ACT_KEYS:
            self.write_flash(ADDR_SHORTCUT + slot * SHORTCUT_SIZE, encode_shortcut(action.keys))
        elif action.kind == ACT_MACRO:
            self.write_flash(ADDR_MACRO + slot * MACRO_SIZE, encode_macro(action.macro))
            param = slot << 8 | action.macro.repeat
        self.write_flash(ADDR_KEYS + slot * 4, seal([action.kind, param >> 8, param & 0xFF]))

    def set_dpi(self, stage, dpi):
        self.write_flash(ADDR_DPI + stage * 4, encode_dpi(dpi))

    def set_stage(self, stage):
        self.write_value(ADDR_STAGE, stage)

    def set_stages(self, count):
        if self.flash[ADDR_STAGE] >= count:
            self.set_stage(count - 1)
        self.write_value(ADDR_STAGES, count)

    def set_debounce(self, ms):
        self.write_value(ADDR_DEBOUNCE, max(0, min(MAX_DEBOUNCE, ms)))

    def set_performance(self, on, time_units):
        self.write_value(ADDR_PERF_TIME, time_units)
        self.write_value(ADDR_PERF_ON, int(on))

    def set_long_range(self, on):
        self.require_online()
        self.request(CMD_SET_RANGE, bytes([int(on)]).ljust(10, b"\0"))
        self.long_range = self.request(CMD_GET_RANGE)[5] == 1

    def factory_reset(self):
        self.require_online()
        self.request(CMD_RESET)
        time.sleep(0.5)
        self.load()

    # backups, in the same .bin format that hub.protoarc.com exports

    def export_bin(self) -> bytes:
        trailer = bytearray(64)
        for offset, text in ((0, b"Compx Inc"), (32, b"mouse"), (48, b"3104")):
            trailer[offset:offset + len(text)] = text
        return bytes(self.flash) + bytes(trailer)

    def import_bin(self, blob):
        trailer = blob[FLASH_SIZE:]
        if (len(blob) != FLASH_SIZE + 64 or not trailer.startswith(b"Compx Inc")
                or trailer[32:48].rstrip(b"\0") != b"mouse"
                or trailer[48:].rstrip(b"\0") != b"3104"):
            raise MouseError("This is not an EM11 Pro settings file")
        if not any(blob[ADDR_KEYS + s * 4:][:3] == b"\x01\x01\x00" for s, *_ in self.buttons):
            raise MouseError("No button in this file is set to left click")
        for slot, *_ in self.buttons:
            kind = blob[ADDR_KEYS + slot * 4]
            if kind == ACT_KEYS:
                base = ADDR_SHORTCUT + slot * SHORTCUT_SIZE
                combo = decode_shortcut(blob[base:base + SHORTCUT_SIZE])
                if combo:
                    self.write_flash(base, encode_shortcut(combo))
            elif kind == ACT_MACRO:
                base = ADDR_MACRO + slot * MACRO_SIZE
                macro = decode_macro(blob[base:base + MACRO_SIZE])
                if macro:
                    self.write_flash(base, encode_macro(macro))
        # Only the settings this app understands, not calibration or radio bytes.
        ranges = [(ADDR_STAGES, 2), (ADDR_STAGE, 2), (ADDR_DEBOUNCE, 2), (ADDR_PERF_ON, 2),
                  (ADDR_PERF_TIME, 2)]
        ranges += [(ADDR_DPI + i * 4, 4) for i in range(MAX_STAGES)]
        ranges += [(ADDR_KEYS + slot * 4, 4) for slot, *_ in self.buttons]
        for addr, size in ranges:
            record = blob[addr:addr + size]
            if sealed(record) and record != self.flash[addr:addr + size]:
                self.write_flash(addr, record)
        self.load()


def connect(nodes=None):
    """Open the first node that answers as an EM11 Pro. Returns (mouse, node)."""
    nodes = find_nodes() if nodes is None else nodes
    error = None
    for node in nodes:
        try:
            transport = HidrawTransport(node)
        except OSError as e:
            error = error or MouseError(f"Cannot open {node.path}: {e.strerror}")
            continue
        mouse = Mouse(transport)
        try:
            mouse.identify()
            if mouse.supported:
                return mouse, node
            error = MouseError("Unsupported model %d/%d" % mouse.model)
        except MouseError as e:
            error = e
        transport.close()
    raise error or Disconnected("No mouse found")
