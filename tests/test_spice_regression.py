"""Failure-path checks for the simulation gate; no ngspice installation needed."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from generate_trim_dac_sweep import deck
from run_ngspice_regression import simulate
from spice_results import Trace, dac_checks, latch_checks, slow_trim_checks


class TraceTests(unittest.TestCase):
    def test_rejects_missing_truncated_and_nonfinite_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.csv"
            for text in ("", "time v(a)\n", "time v(a)\n0\n",
                         "time v(a)\n0 nan\n", "time v(a)\n0 inf\n",
                         "time time\n0 0\n", "time v(a)\n1 0\n0 1\n",
                         "time v(a)\n0 0\n0 1\n"):
                with self.subTest(text=text):
                    path.write_text(text)
                    with self.assertRaises(ValueError):
                        Trace.read(path)
            path.write_text("time v(a)\n0 0\n1 1\n")
            with self.assertRaises(ValueError):
                Trace.read(path, ("v(missing)",))
            with self.assertRaises(ValueError):
                Trace.read(path).at("v(a)", 2)


class ProcessTests(unittest.TestCase):
    def run_fake(self, body, *, stale=False, timeout=2):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "logs").mkdir()
            output = work / "data.csv"
            executable = work / "fake_ngspice"
            executable.write_text(f"#!{sys.executable}\n" + body)
            executable.chmod(0o755)
            if stale:
                output.write_text("time v(a)\n0 1\n")
            return simulate(str(executable), work, work / "deck.spice", output, timeout)

    def test_zero_exit_without_output_cannot_use_stale_trace(self):
        with self.assertRaisesRegex(ValueError, "missing simulation output"):
            self.run_fake("pass\n", stale=True)

    def test_error_diagnostic_fails_even_with_zero_exit_and_valid_trace(self):
        with self.assertRaisesRegex(RuntimeError, "ngspice failure"):
            self.run_fake("from pathlib import Path\n"
                          "Path('data.csv').write_text('time v(a)\\n0 1\\n')\n"
                          "print('Error: no such vector missing')\n")

    def test_nonzero_exit_fails_even_with_valid_trace(self):
        with self.assertRaises(RuntimeError):
            self.run_fake("from pathlib import Path\n"
                          "Path('data.csv').write_text('time v(a)\\n0 1\\n')\n"
                          "raise SystemExit(1)\n")

    def test_hung_simulator_times_out(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_fake("import time\ntime.sleep(2)\n", timeout=.05)


class DacTests(unittest.TestCase):
    def setUp(self):
        self.unit = 1e-6
        self.points = [(code, (256-code)*self.unit, (256+code)*self.unit)
                       for code in range(-200, 201)]
        self.disabled = [(code, 0., 0.) for code in (-200, 0, 200)]

    def test_exact_contract_and_disabled_currents_pass(self):
        self.assertTrue(dac_checks(self.points, self.disabled)["passed"])

    def test_reversed_major_carry_step_fails(self):
        points = self.points.copy()
        code, p, n = points[200]
        points[200] = (code, p+4*self.unit, n-4*self.unit)
        result = dac_checks(points, self.disabled)
        self.assertFalse(result["passed"])
        monotonic = next(x for x in result["checks"] if x["name"] == "strictly_monotonic")
        self.assertFalse(monotonic["passed"])

    def test_missing_codes_and_enabled_leakage_fail(self):
        self.assertFalse(dac_checks(self.points[:-1], self.disabled)["passed"])
        self.assertFalse(dac_checks(self.points, self.disabled[:-1])["passed"])
        self.assertFalse(dac_checks(self.points, [(0, 1e-6, 0.)])["passed"])

    def test_generator_obeys_permitted_code_range_and_disabled_decode(self):
        for invalid in (-201, 201):
            with self.assertRaises(ValueError):
                deck(invalid)
        for code in (-200, 0, 200):
            text = deck(code, enabled=False)
            for bit in range(9):
                self.assertIn(f"VSP{bit} SP{bit} 0 0\n", text)
                self.assertIn(f"VSN{bit} SN{bit} 0 0\n", text)
            self.assertIn("VETB ETB 0 {VDD_NOM}", text)


class ProtocolTests(unittest.TestCase):
    def test_invalid_dual_rail_cannot_pass(self):
        times = [.6e-9, .9e-9, 4e-9, 6e-9]
        columns = {"time": times, "v(phi)": [0, 1.8, 1.8, 0],
                   "v(pcb)": [0, 0, 1.8, 0], "v(eah1)": [0, 0, 1.8, 0]}
        for index, positive in [(1, True), (2, True), (3, False)]:
            columns[f"v(qp{index})"] = [0, 0, 1.8 if positive else 0, 0]
            columns[f"v(qn{index})"] = [0, 0, 0 if positive else 1.8, 0]
        self.assertTrue(latch_checks(Trace(columns))["passed"])
        columns["v(qn1)"][2] = 1.8
        self.assertFalse(latch_checks(Trace(columns))["passed"])

    def test_overlap_and_bad_complement_fail_even_with_good_accumulator(self):
        times = [.7e-9, 1e-9, 16.9e-9, 19e-9, 22e-9, 25e-9, 28e-9]
        columns = {"time": times, "v(ap)": [.9]+[.915]*6,
                   "v(an)": [.9]+[.885]*6, "v(ap,an)": [0]+[.03]*6,
                   "i(vslp)": [-1e-6]*7, "i(vsln)": [1e-6]*7,
                   "v(ra)": [1.8, 0, 0, 0, 0, 0, 0],
                   "v(ea)": [0, 1.8, 1.8, 0, 0, 0, 0],
                   "v(eh)": [0, 0, 0, 1.8, 1.8, 1.8, 0]}
        for name in ("ra", "ea", "eh"):
            columns[f"v({name}b)"] = [1.8-v for v in columns[f"v({name})"]]
        for bit in range(4):
            columns[f"v(z{bit})"] = [1.8]*7
            columns[f"v(z{bit}b)"] = [0]*7
        self.assertTrue(slow_trim_checks(Trace(columns))["passed"])
        columns["v(ea)"][4], columns["v(eab)"][4] = 1.8, 0
        self.assertFalse(slow_trim_checks(Trace(columns))["passed"])
        columns["v(ea)"][4], columns["v(eab)"][4] = 0, 1.8
        columns["v(z0b)"][4] = 1.8
        self.assertFalse(slow_trim_checks(Trace(columns))["passed"])


if __name__ == "__main__":
    unittest.main()
