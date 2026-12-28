import unittest

try:
    from em11 import tray
except (ImportError, ValueError) as e:
    raise unittest.SkipTest(f"no tray support: {e}")
from em11.protocol import CMD_BATTERY, REPORT_ID, seal


def reply(level, millivolts, status=0):
    return seal([REPORT_ID, CMD_BATTERY, status, 0, 0, 0, level, 0,
                 millivolts >> 8, millivolts & 0xFF, 0, 0, 0, 0, 0, 0])


class TrayTest(unittest.TestCase):
    def test_battery_reply(self):
        self.assertEqual(tray.decode(reply(64, 3900)), (64, False, 3900))
        self.assertIsNone(tray.decode(reply(64, 3900, status=1)))
        self.assertIsNone(tray.decode(reply(0, 0)))
        self.assertIsNone(tray.decode(reply(64, 3900)[:16] + b"\0"))

    def test_charging_shows_in_the_voltage(self):
        detector = tray.ChargeDetector()
        self.assertFalse(detector.update(0, 3800))
        self.assertTrue(detector.update(10, 3840))
        self.assertTrue(detector.update(30, 3842))
        self.assertTrue(detector.update(50, 3845))
        self.assertFalse(detector.update(60, 3800))


if __name__ == "__main__":
    unittest.main()
