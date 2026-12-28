"""An in-memory EM11 Pro, for --demo and the tests."""
from .protocol import (ADDR_COLOR, ADDR_DEBOUNCE, ADDR_DPI, ADDR_KEYS, ADDR_PERF_ON, ADDR_PERF_TIME,
                       ADDR_STAGE, ADDR_STAGES, CMD_BATTERY, CMD_GET_RANGE, CMD_IDENTIFY,
                       CMD_ONLINE, CMD_READ, CMD_RESET, CMD_SET_RANGE, CMD_VERSION, CMD_WRITE,
                       CMD_DONGLE_VERSION, FLASH_SIZE, REPORT_ID, encode_dpi, seal)
import time

DEFAULT_KEYS = {0: (1, 0x0100), 1: (1, 0x0200), 2: (1, 0x0400), 3: (1, 0x0800), 4: (1, 0x1000),
                5: (2, 0x0100), 12: (3, 0x0100), 13: (3, 0x0200)}


class SimulatedMouse:
    timeout = 0.01

    def __init__(self, model=6, drop=0, range_supported=True):
        self.model, self.drop, self.range_supported = model, drop, range_supported
        self.awake = True
        self.queue, self.writes = [], []
        self.reset()

    def reset(self):
        self.flash = bytearray(b"\xff" * FLASH_SIZE)
        self.long_range = True
        for addr, value in ((ADDR_STAGES, 6), (ADDR_STAGE, 2), (ADDR_DEBOUNCE, 8),
                            (ADDR_PERF_ON, 1), (ADDR_PERF_TIME, 6)):
            self.flash[addr:addr + 2] = seal([value])
        for i, dpi in enumerate((800, 1200, 1600, 2400, 3200, 4800)):
            self.flash[ADDR_DPI + i * 4:ADDR_DPI + i * 4 + 4] = encode_dpi(dpi)
        for i, rgb in enumerate(((255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 255, 0),
                                 (255, 128, 0), (255, 0, 255))):
            self.flash[ADDR_COLOR + i * 4:ADDR_COLOR + i * 4 + 4] = seal(rgb)
        for slot, (kind, param) in DEFAULT_KEYS.items():
            base = ADDR_KEYS + slot * 4
            self.flash[base:base + 4] = seal([kind, param >> 8, param & 0xFF])

    def write(self, p):
        assert len(p) == 16 and (sum(p) + REPORT_ID) & 0xFF == 0x55, "bad packet"
        if self.drop:
            self.drop -= 1
            return
        cmd, addr, n = p[0], p[2] << 8 | p[3], p[4]
        r = bytearray(p)
        if cmd == CMD_IDENTIFY:
            r[9:12] = bytes([123, self.model, 0])
        elif cmd == CMD_ONLINE:
            r[5] = int(self.awake)
        elif not self.awake:
            return
        elif cmd == CMD_READ:
            r[5:5 + n] = self.flash[addr:addr + n]
        elif cmd == CMD_WRITE:
            self.writes.append((addr, bytes(p[5:5 + n])))
            self.flash[addr:addr + n] = p[5:5 + n]
        elif cmd == CMD_BATTERY:
            r[5:11] = bytes([80, 0, 3990 >> 8, 3990 & 0xFF, 0, 0])
        elif cmd == CMD_RESET:
            self.reset()
        elif cmd in (CMD_VERSION, CMD_DONGLE_VERSION):
            r[5:7] = bytes([1, 0x12])
        elif cmd in (CMD_GET_RANGE, CMD_SET_RANGE) and self.range_supported:
            if cmd == CMD_SET_RANGE:
                self.long_range = bool(p[5])
            r[5] = int(self.long_range)
        else:
            r[1] = 1
        self.queue.append(bytes(r))

    def read(self, timeout):
        if self.queue:
            return self.queue.pop(0)
        time.sleep(timeout)
        return None

    def close(self):
        pass
