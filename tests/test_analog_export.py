"""Structural, portability and geometry checks for the analogue deliverables."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from analog_testbench import (COMPLEMENTS, control_points,
                              schedule, stimulus_value)
from build_analog_netlist import ROOT, TOPS, audit_library, build, expand_includes, logical_lines
from gf180_port import (LAYOUT_GRID, audit_dimensions, capacitor_geometry, number, port_library,
                        resistor_geometry, EXTERNAL_PINS)


class IncludeTests(unittest.TestCase):
    def test_shared_dependencies_emitted_once_and_relative_to_parent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sub").mkdir()
            (root / "shared.inc").write_text(".param supply=3.3\n")
            (root / "sub/a.spice").write_text('.include "../shared.inc"\n')
            (root / "b.spice").write_text('.include "shared.inc"\n.include "sub/a.spice"\n')
            text, dependencies = expand_includes([root / "b.spice"], root)
            self.assertEqual(text.count(".param supply"), 1)
            self.assertEqual(len(dependencies), 3)

    def test_missing_dependency_and_cycles_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "a.spice"
            source.write_text(".include absent.inc\n")
            with self.assertRaises(FileNotFoundError):
                expand_includes([source], root)
            source.write_text(".include a.spice\n")
            with self.assertRaisesRegex(ValueError, "cycle"):
                expand_includes([source], root)


class AuditTests(unittest.TestCase):
    def test_rejects_electrical_and_hierarchy_errors(self):
        bad = [
            ".subckt TOP A B\nX0 A B MISSING\n.ends TOP\n",
            ".subckt TOP A B\nX0 A CELL\n.ends TOP\n.subckt CELL A B\n.ends CELL\n",
            ".subckt TOP A B\n.ends WRONG\n",
            ".subckt TOP A B\n",
            ".subckt TOP A A\n.ends TOP\n",
            ".subckt TOP A B\nR0 A B 1k\nR0 A B 2k\n.ends TOP\n",
            ".subckt TOP A B\nX0 A B TOP\n.ends TOP\n",
            ".model N NMOS\n.subckt TOP D G S VSS\nM0 D G S FLOAT N W=1u L=.28u\n.ends TOP\n",
            ".model N NMOS\n.subckt TOP D G S VSS\nM0 D G S VSS UNKNOWN W=1u L=.28u\n.ends TOP\n",
            ".subckt TOP A B\nV0 A B 1\n.ends TOP\n",
            ".subckt TOP A B\nR0 A B 1k\n.ends TOP\n.end\n",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    audit_library(text)

    def test_generic_build_is_reproducible_and_detects_stale_export(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = build(output)
            self.assertEqual(build(output, check=True), manifest)
            for name, count in [(TOPS[0], 70), (TOPS[1], 70), (TOPS[2], 88), (TOPS[3], 88)]:
                self.assertEqual(len(manifest["entry_points"][name]), count)
            path = output / "chaotic_rng_analog.spice"
            path.write_text(path.read_text()+"* edited\n")
            with self.assertRaisesRegex(ValueError, "stale"):
                build(output, check=True)


class GeometryTests(unittest.TestCase):
    def test_expression_parser_rejects_code_and_evaluates_spice_units(self):
        self.assertAlmostEqual(number("{2*W}", {"W": 1e-6}), 2e-6)
        self.assertEqual(number("8Meg", {}), 8e6)
        for expression in ("abs(-1)", "__import__('os')", "[1,2]"):
            with self.assertRaises(ValueError):
                number(expression, {})

    def test_capacitor_nominal_value_and_geometry_bounds(self):
        for requested in (60e-15, 100e-15, 200e-15, 500e-15, 1e-12, 100e-12):
            count, side = capacitor_geometry(requested)
            actual = count*(1.99e-3*side*side+4*2.383e-10*side)
            self.assertTrue(5e-6 <= side <= 100e-6)
            self.assertAlmostEqual(side/LAYOUT_GRID, round(side/LAYOUT_GRID), places=6)
            # Snapping the side to the layout grid moves C by at most one half-grid step.
            step = count*(2*1.99e-3*side+4*2.383e-10)*LAYOUT_GRID/2
            self.assertLessEqual(abs(actual-requested), step*1.000001)
        with self.assertRaises(ValueError):
            capacitor_geometry(20e-15)

    def test_resistor_nominal_value_and_series_segmentation(self):
        for requested in (2000., 5000., 30000., 1.8e6, 8e6):
            count, width, length = resistor_geometry(requested)
            actual = count*(1000*(length-2*3.85e-11)+2*85.45e-6)/(width-2*.0148e-6)
            self.assertTrue(width >= 1e-6 and 1e-6 <= length <= 100e-6)
            self.assertAlmostEqual(length/LAYOUT_GRID, round(length/LAYOUT_GRID), places=6)
            step = count*1000*LAYOUT_GRID/2/(width-2*.0148e-6)  # half-grid change of length
            self.assertLessEqual(abs(actual-requested), step*1.000001)
        self.assertEqual(resistor_geometry(8e6)[0], 80)

    def test_pdk_export_uses_only_process_devices_and_preserves_ports(self):
        body, _ = expand_includes([ROOT / "spice/v4/v4_design.spice",
                                   ROOT / "spice/v5/v5_design.spice"], ROOT)
        original = audit_library(body)
        profile = json.loads((ROOT / "configs/gf180mcu.json").read_text())
        converted, sizing = port_library(body, profile)
        stubs = "".join(f".subckt {name} {' '.join(pins)}\n.ends {name}\n"
                        for name, pins in EXTERNAL_PINS.items())
        circuits = audit_library(converted+stubs)
        for top in TOPS:
            self.assertEqual(circuits[top].pins, original[top].pins)
        self.assertNotIn(".model", converted.lower())
        for circuit in circuits.values():
            self.assertTrue(all(device[0].startswith("X") for device in circuit.devices))
        self.assertIn("MULT={1024}", converted)
        self.assertNotIn("W={1024*", converted)
        self.assertIn("ppolyf_u_1k", sizing)
        self.assertIn("cap_mim_2f0_m4m5_noshield", sizing)
        sizes = audit_dimensions(converted, TOPS)
        self.assertGreater(sizes[TOPS[0]]["parallel_mos_units"], 1000)
        invalid = converted.replace("MULT={1024}", "MULT={0}")
        with self.assertRaises(ValueError):
            audit_dimensions(invalid, TOPS)
        invalid = converted.replace(".param LMIN=0.28u", ".param LMIN=0.13u")
        with self.assertRaises(ValueError):
            audit_dimensions(invalid, TOPS)


class SequencingTests(unittest.TestCase):
    def test_all_transition_intervals_obey_isolation(self):
        for sc_enabled in (False, True):
            signals = schedule(sc_enabled)
            names = set(signals) | set(COMPLEMENTS) | set(COMPLEMENTS.values())
            traces = {name: control_points(name, signals) for name in names}
            boundaries = sorted({t for trace in traces.values() for t, _ in trace} | {2000})
            times = boundaries + [(a+b)/2 for a, b in zip(boundaries, boundaries[1:])]
            for time in times:
                v = {name: stimulus_value(trace, time) for name, trace in traces.items()}
                for inverse, base in COMPLEMENTS.items():
                    self.assertAlmostEqual(v[inverse]+v[base], 1.)
                for a, b in (("PHI_L", "PHI_U"), ("H0", "H1"), ("W0", "W1"),
                             ("H0", "W0"), ("H1", "W1"), ("E_A", "E_H"),
                             ("R_A", "E_A"), ("R_A", "E_H")):
                    self.assertFalse(v[a] > .5 and v[b] > .5, (sc_enabled, time, a, b))
                if 850 < time < 1660:
                    for bit in range(4):
                        self.assertEqual(v[f"Z{bit}"], int(sc_enabled))


if __name__ == "__main__":
    unittest.main()
