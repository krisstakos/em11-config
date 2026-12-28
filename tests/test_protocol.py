import unittest

from em11 import keys
from em11.protocol import *
from em11.protocol import checksum
from em11.simulator import SimulatedMouse


def make(**kw):
    sim = SimulatedMouse(**kw)
    mouse = Mouse(sim)
    mouse.identify()
    mouse.load()
    return mouse, sim


class Encoding(unittest.TestCase):
    def test_dpi_round_trip(self):
        for dpi in [*range(200, 4001, 100), *range(4200, 7201, 200)]:
            self.assertEqual(decode_dpi(encode_dpi(dpi)), dpi)

    def test_dpi_bytes_match_hub(self):
        self.assertEqual(encode_dpi(800)[:3], bytes([21, 21, 0]))
        self.assertEqual(encode_dpi(4800)[:3], bytes([63, 63, 0x11]))

    def test_snap(self):
        self.assertEqual([snap_dpi(x) for x in (0, 1649, 4100, 4300, 9999)],
                         [200, 1600, 4200, 4400, 7200])

    def test_shortcut_layout(self):
        # Ctrl+C: press ctrl, press c, release c, release ctrl
        data = encode_shortcut(((0, 1), (1, 6)))
        self.assertEqual(data[:-1], bytes([4, 0x80, 1, 0, 0x81, 6, 0, 0x41, 6, 0, 0x40, 1, 0]))
        self.assertTrue(sealed(data))

    def test_shortcuts_round_trip(self):
        combos = [p for _, p in keys.SHORTCUT_PRESETS] + [((2, 0x0183),)]
        for combo in combos:
            data = encode_shortcut(combo).ljust(SHORTCUT_SIZE, b"\xff")
            self.assertEqual(decode_shortcut(data), combo)
        self.assertEqual(decode_shortcut(b"\xff" * 32), ())

    def test_macro_round_trip(self):
        events = tuple(MacroEvent(i % 2 == 0, 1, 4 + i // 2, 300 + i) for i in range(MAX_EVENTS))
        macro = Macro("Здравей", events, LOOP_HOLD)
        data = encode_macro(macro)
        self.assertLessEqual(len(data), MACRO_SIZE)
        self.assertEqual(decode_macro(data.ljust(MACRO_SIZE, b"\xff"), LOOP_HOLD), macro)

    def test_macro_name_is_cut_on_a_character(self):
        data = encode_macro(Macro("я" * 40, (MacroEvent(True, 1, 4),)))
        self.assertEqual(decode_macro(data).name, "я" * 15)

    def test_battery(self):
        self.assertEqual(battery_percent(4200, False), 100)
        self.assertEqual(battery_percent(3000, False), 0)
        self.assertEqual(battery_percent(3880, False), 50)


class Device(unittest.TestCase):
    def test_load_defaults(self):
        mouse, _ = make()
        s = mouse.settings()
        self.assertEqual(s.dpis, (800, 1200, 1600, 2400, 3200, 4800))
        self.assertEqual((s.stages, s.stage, s.debounce, s.perf_on, s.perf_time, s.long_range),
                         (6, 2, 8, True, 6, True))
        self.assertEqual(s.actions[12].label(), "Scroll left")

    def test_actions_survive_a_reload(self):
        mouse, sim = make()
        wanted = {
            2: Action(ACT_KEYS, 0, ((0, 1), (1, 6))), 3: media_action(0xE9),
            4: fire_action(50, 3), 5: Action(ACT_DRAG),
            12: Action(ACT_MACRO, macro=Macro("hi", (MacroEvent(True, 1, 11),
                                                     MacroEvent(False, 1, 11)), 3))}
        for slot, action in wanted.items():
            mouse.set_action(slot, action)
        fresh = Mouse(sim)
        fresh.identify()
        fresh.load()
        for slot, action in wanted.items():
            self.assertEqual(fresh.action(slot).label(), action.label())
        self.assertEqual(fresh.action(12).macro, wanted[12].macro)
        self.assertEqual(fresh.action(12).param, 12 << 8 | 3)

    def test_last_left_click_is_protected(self):
        mouse, sim = make()
        with self.assertRaises(MouseError):
            mouse.set_action(0, Action(ACT_NONE))
        self.assertEqual(sim.writes, [])
        mouse.set_action(1, Action(ACT_MOUSE, 0x0100))
        mouse.set_action(0, Action(ACT_MOUSE, 0x0200))

    def test_fewer_stages_moves_the_active_one(self):
        mouse, _ = make()
        mouse.set_stages(2)
        s = mouse.settings()
        self.assertEqual((s.stages, s.stage), (2, 1))

    def test_lost_packets_are_retried(self):
        mouse, sim = make()
        sim.drop = 3
        mouse.set_debounce(12)
        self.assertEqual(mouse.settings().debounce, 12)

    def test_asleep(self):
        mouse, sim = make()
        sim.awake = False
        with self.assertRaises(Asleep):
            mouse.set_debounce(12)
        self.assertEqual(sim.writes, [])

    def test_range_unsupported(self):
        mouse, _ = make(range_supported=False)
        self.assertIsNone(mouse.settings().long_range)

    def test_model_without_thumb_wheel(self):
        mouse, _ = make(model=4)
        self.assertNotIn(12, mouse.settings().actions)

    def test_dpi_button_notification(self):
        mouse, sim = make()
        packet = bytearray(16)
        packet[0], packet[5] = CMD_CHANGED, 1
        sim.queue.append(bytes(packet))
        self.assertEqual(mouse.poll(0.01), 1)
        self.assertEqual(mouse.poll(0.01), 0)

    def test_backup_round_trip(self):
        mouse, sim = make()
        mouse.set_dpi(0, 5000)
        mouse.set_action(3, Action(ACT_KEYS, 0, ((0, 1), (1, 25))))
        blob = mouse.export_bin()
        mouse.factory_reset()
        self.assertEqual(mouse.settings().dpis[0], 800)
        sim.writes.clear()
        mouse.import_bin(blob)
        self.assertEqual(mouse.settings().dpis[0], 5000)
        self.assertEqual(mouse.action(3).label(), "Paste (Ctrl + V)")
        self.assertLessEqual(len(sim.writes), 5)
        with self.assertRaises(MouseError):
            mouse.import_bin(blob[:-1])


if __name__ == "__main__":
    unittest.main()
