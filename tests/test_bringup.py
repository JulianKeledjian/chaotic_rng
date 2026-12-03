"""scripts/bringup.py against a register-level fake of the SPI map."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from bringup import Bringup, DEVICE_ID, PROFILES, RESET_WORDS, _probit  # noqa: E402


class FakeDevice:
    """Register map of docs/DIGITAL_SYSTEM.md (subset used by the bring-up)."""
    SIGMA = 6.0                          # comparator noise, DAC codes

    def __init__(self):
        self.shadow = [0] * 32
        for w, v in RESET_WORDS.items():
            self.shadow[w] = v
        self.active = list(self.shadow)
        self.generation = 0
        self.samples = 0

    def __call__(self, frame):
        assert len(frame) == 8
        cmd = int.from_bytes(frame[:4], "big")
        write, addr, data = cmd >> 31, cmd >> 24 & 0x7F, cmd & 0xFFFFFF
        value = self.read(addr)
        if write:
            self.write(addr, data)
        return bytes(4) + value.to_bytes(4, "big")

    def read(self, a):
        running = self.active[0] & 1
        if a == 0x00:
            return DEVICE_ID
        if a == 0x01:
            return running | ((self.active[0] >> 5 & 3) << 7) | (self.generation << 9)
        if a == 0x02:
            return self.generation << 2
        if a == 0x03:
            if running:
                self.samples = min(65535, self.samples + 1000)
            return self.samples
        if a == 0x05:
            q = self.active[24] >> 10 & 15
            d = self.active[24] >> 4 & 63
            f = math.erf(d / self.SIGMA / math.sqrt(2))           # 2*Phi(d/sigma) - 1
            return round(f * (1 << q)) & 0xFFF
        # revision 12/13: the start-up calibrations' results while running with them enabled
        if a == 0x06:
            return ((1 << 11) | (1 << 10) | (-3 & 0x3ff)) if running and self.active[28] >> 11 & 1 else 0
        if a == 0x07:
            cal = running and self.active[29] >> 17 & 1
            return ((1 << 17) | (1 << 16) | (25 << 8) | 31) if cal else (self.active[29] >> 16 & 1) << 17 | (self.active[29] & 0xffff)
        if a == 0x09:
            return ((19 << 8) | 27) if running and self.active[29] >> 17 & 1 else self.active[31] & 0xffff
        if a == 0x08:
            return ((1 << 9) | (1 << 8) | (4 << 5) | 14) if running and self.active[29] >> 18 & 1 else 0
        if 0x10 <= a < 0x30:
            return self.shadow[a - 0x10]
        if 0x30 <= a < 0x50:
            return self.active[a - 0x30]
        return 0

    def write(self, a, v):
        if 0x10 <= a < 0x10 + 32:                       # words 0..31 (revision 13)
            self.shadow[a - 0x10] = v
        elif a == 0x02 and v == 1:
            self.active = list(self.shadow)
            self.generation = (self.generation + 1) & 255
            self.samples = 0


class BringupTests(unittest.TestCase):
    def test_sequence(self):
        dev = FakeDevice()
        log = []
        b = Bringup(dev, log=log.append)
        assert b.identify()["passed"]
        assert b.register_test()["passed"]
        assert dev.shadow[3] == 8 and dev.shadow[5] == 0x1ACE          # restored
        r = b.run_profile("recommended")
        assert r["passed"]
        assert dev.active[0] == PROFILES["recommended"][0] and dev.active[26] == 0x680
        assert dev.active[0] & 1 and (dev.active[0] >> 5 & 3) == 2
        assert dev.active[29] >> 17 & 3 == 3 and dev.active[30] == 0x54EC1F and dev.active[28] >> 11 & 1
        c = b.calibration()
        assert c["passed"] and c["peak"]["code0"] == 31 and c["timer"]["fine"] == 14 and c["coarse"]["code"] == -3
        assert c["peak_bank1"] == dict(code0=27, code1=19)
        assert b.wait_trained(timeout=1.0, poll=0)["passed"]
        n = b.noise_sweep(settle=0)
        assert n["passed"] and abs(n["sigma_codes"] - FakeDevice.SIGMA) < 0.3
        assert len(log) == 6 + len(n["rows"])

    def test_profiles_are_valid_control_words(self):
        for name, words in PROFILES.items():
            c = words[0]
            assert c >> 23 == 0, name                    # bit 23 must be zero
            assert (c >> 7 & 3) != 3 and (c >> 10 & 3) != 3, name
        assert PROFILES["bypass"][0] >> 5 & 3 == 0

    def test_probit(self):
        for p, z in ((0.5, 0.0), (0.975, 1.959964), (0.01, -2.326348), (0.999, 3.090232)):
            assert abs(_probit(p) - z) < 1e-5


if __name__ == "__main__":
    unittest.main()
