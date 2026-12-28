"""HID key tables: names, evdev keycodes and the (type, value) pairs the mouse stores."""

MODIFIER, KEY, MEDIA, MOUSE = 0, 1, 2, 4

MODIFIERS = {1: "Ctrl", 2: "Shift", 4: "Alt", 8: "Super",
             16: "Right Ctrl", 32: "Right Shift", 64: "Right Alt", 128: "Right Super"}

# (HID usage, evdev keycode, label)
_KEYS = [
    (41, 1, "Esc"), (58, 59, "F1"), (59, 60, "F2"), (60, 61, "F3"), (61, 62, "F4"),
    (62, 63, "F5"), (63, 64, "F6"), (64, 65, "F7"), (65, 66, "F8"), (66, 67, "F9"),
    (67, 68, "F10"), (68, 87, "F11"), (69, 88, "F12"), (70, 99, "Print Screen"),
    (71, 70, "Scroll Lock"), (72, 119, "Pause"),
    (53, 41, "`"), (30, 2, "1"), (31, 3, "2"), (32, 4, "3"), (33, 5, "4"), (34, 6, "5"),
    (35, 7, "6"), (36, 8, "7"), (37, 9, "8"), (38, 10, "9"), (39, 11, "0"),
    (45, 12, "-"), (46, 13, "="), (42, 14, "Backspace"), (43, 15, "Tab"),
    (20, 16, "Q"), (26, 17, "W"), (8, 18, "E"), (21, 19, "R"), (23, 20, "T"), (28, 21, "Y"),
    (24, 22, "U"), (12, 23, "I"), (18, 24, "O"), (19, 25, "P"), (47, 26, "["), (48, 27, "]"),
    (49, 43, "\\"), (57, 58, "Caps Lock"),
    (4, 30, "A"), (22, 31, "S"), (7, 32, "D"), (9, 33, "F"), (10, 34, "G"), (11, 35, "H"),
    (13, 36, "J"), (14, 37, "K"), (15, 38, "L"), (51, 39, ";"), (52, 40, "'"), (40, 28, "Enter"),
    (29, 44, "Z"), (27, 45, "X"), (6, 46, "C"), (25, 47, "V"), (5, 48, "B"), (17, 49, "N"),
    (16, 50, "M"), (54, 51, ","), (55, 52, "."), (56, 53, "/"), (44, 57, "Space"),
    (73, 110, "Insert"), (74, 102, "Home"), (75, 104, "Page Up"), (76, 111, "Delete"),
    (77, 107, "End"), (78, 109, "Page Down"),
    (82, 103, "Up"), (80, 105, "Left"), (81, 108, "Down"), (79, 106, "Right"),
    (83, 69, "Num Lock"), (84, 98, "Num /"), (85, 55, "Num *"), (86, 74, "Num -"),
    (87, 78, "Num +"), (88, 96, "Num Enter"), (99, 83, "Num ."),
    (89, 79, "Num 1"), (90, 80, "Num 2"), (91, 81, "Num 3"), (92, 75, "Num 4"),
    (93, 76, "Num 5"), (94, 77, "Num 6"), (95, 71, "Num 7"), (96, 72, "Num 8"),
    (97, 73, "Num 9"), (98, 82, "Num 0"), (100, 86, "ISO \\"), (101, 127, "Menu"),
]
KEYS = [(usage, label) for usage, _, label in _KEYS]
KEY_NAMES = dict(KEYS)

EVDEV_TO_HID = {ev: (KEY, usage) for usage, ev, _ in _KEYS}
EVDEV_TO_HID.update({29: (0, 1), 42: (0, 2), 56: (0, 4), 125: (0, 8),
                     97: (0, 16), 54: (0, 32), 100: (0, 64), 126: (0, 128)})

MOUSE_BUTTONS = {1: "Left click", 2: "Right click", 4: "Middle click", 8: "Back", 16: "Forward"}

MEDIA_KEYS = [
    (0x00CD, "Play / Pause"), (0x00B5, "Next track"), (0x00B6, "Previous track"),
    (0x00B7, "Stop"), (0x00E2, "Mute"), (0x00E9, "Volume up"), (0x00EA, "Volume down"),
    (0x0183, "Media player"), (0x018A, "Email"), (0x0192, "Calculator"),
    (0x0194, "File manager"), (0x0223, "Browser home"), (0x0221, "Search"),
    (0x0224, "Browser back"), (0x0225, "Browser forward"), (0x0226, "Browser stop"),
    (0x0227, "Browser refresh"),
]
MEDIA_NAMES = dict(MEDIA_KEYS)

C, S, A, W = (0, 1), (0, 2), (0, 4), (0, 8)
SHORTCUT_PRESETS = [
    ("Copy", (C, (1, 6))), ("Paste", (C, (1, 25))), ("Cut", (C, (1, 27))),
    ("Undo", (C, (1, 29))), ("Redo", (C, S, (1, 29))),
    ("Zoom in", (C, (1, 46))), ("Zoom out", (C, (1, 45))),
    ("New tab", (C, (1, 23))), ("Close tab", (C, (1, 26))),
    ("Reopen closed tab", (C, S, (1, 23))),
    ("Switch window", (A, (1, 43))), ("Close window", (A, (1, 61))),
    ("Screenshot", ((1, 70),)), ("Super key", (W,)),
]


def name(kind, value):
    if kind == MODIFIER:
        return MODIFIERS.get(value, f"mod 0x{value:x}")
    if kind == KEY:
        return KEY_NAMES.get(value, f"key 0x{value:x}")
    if kind == MEDIA:
        return MEDIA_NAMES.get(value, f"media 0x{value:04x}")
    if kind == MOUSE:
        return MOUSE_BUTTONS.get(value, f"mouse 0x{value:x}")
    return f"{kind}:0x{value:x}"
