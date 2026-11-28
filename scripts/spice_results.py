"""Strict readers and functional gates for the generic-model SPICE fixtures.

Tolerances here are regression limits, not PDK or entropy budgets. Quantities
without an established performance budget are reported as characterization.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path


@dataclass
class Trace:
    columns: dict[str, list[float]]

    @classmethod
    def read(cls, path: Path, required: tuple[str, ...] = ()) -> "Trace":
        lines = path.read_text().splitlines()
        if len(lines) < 2:
            raise ValueError(f"{path}: missing header or data")
        names = lines[0].lower().split()
        if len(names) < 2:
            raise ValueError(f"{path}: expected a scale and at least one vector")
        if len(names) != len(set(names)):
            raise ValueError(f"{path}: duplicate columns")
        columns: dict[str, list[float]] = {name: [] for name in names}
        for number, line in enumerate(lines[1:], 2):
            values = [float(x) for x in line.split()]
            if len(values) != len(names) or not all(map(math.isfinite, values)):
                raise ValueError(f"{path}:{number}: malformed or nonfinite row")
            for name, value in zip(names, values):
                columns[name].append(value)
        if missing := set(required) - columns.keys():
            raise ValueError(f"{path}: missing vectors {sorted(missing)}")
        if "time" in columns and any(
            b <= a for a, b in zip(columns["time"], columns["time"][1:])
        ):
            raise ValueError(f"{path}: time is not strictly increasing")
        return cls(columns)

    def __getitem__(self, name: str) -> list[float]:
        return self.columns[name.lower()]

    def at(self, name: str, time: float) -> float:
        times = self["time"]
        if not times[0] <= time <= times[-1]:
            raise ValueError(f"trace does not cover requested time {time}")
        index = min(range(len(times)), key=lambda i: abs(times[i] - time))
        if abs(times[index] - time) > 0.05 * max(time, 1e-12):
            raise ValueError(f"trace is too sparse at {time}")
        return self[name][index]

    def window(self, name: str, start: float, stop: float) -> list[float]:
        # Require complete coverage, including both ends of the window.
        self.at(name, start)
        self.at(name, stop)
        values = [v for t, v in zip(self["time"], self[name]) if start <= t <= stop]
        if len(values) < 2:
            raise ValueError("insufficient samples in measurement window")
        return values


class Checks:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.metrics: dict[str, float] = {}
        self.notes: list[str] = []

    def limit(self, name: str, value: float, low: float, high: float,
              unit: str = "") -> None:
        self.items.append(dict(name=name, value=value, minimum=low, maximum=high,
                               unit=unit, passed=math.isfinite(value) and low <= value <= high))

    def require(self, name: str, condition: bool) -> None:
        self.limit(name, int(condition), 1, 1)

    def result(self) -> dict:
        return dict(passed=bool(self.items) and all(x["passed"] for x in self.items),
                    checks=self.items, metrics=self.metrics, notes=self.notes)


def bias_checks(t: Trace) -> dict:
    c = Checks()
    for name, target in [("vrp", .95), ("vcm", .90), ("vrn", .85)]:
        v = t.at(f"v({name})", 20e-6)
        c.limit(f"{name}_endpoint", v, target - .001, target + .001, "V")
        late = t.window(f"v({name})", 19e-6, 20e-6)
        c.limit(f"{name}_late_ripple", max(late) - min(late), 0, 10e-6, "V")
    for name, low, high in [("bn", .45, .8), ("bp", 1., 1.35), ("bt", .45, .6)]:
        c.limit(f"{name}_endpoint", t.at(f"v({name})", 20e-6), low, high, "V")
        late = t.window(f"v({name})", 19e-6, 20e-6)
        c.limit(f"{name}_late_ripple", max(late) - min(late), 0, 10e-6, "V")
    return c.result()


def latch_checks(t: Trace) -> dict:
    c = Checks()
    for index, positive in [(1, True), (2, True), (3, False)]:
        for rail, high in [("p", positive), ("n", not positive)]:
            name = f"v(q{rail}{index})"
            c.limit(f"precharge_q{rail}{index}", t.at(name, .6e-9), -.01, .18, "V")
            c.limit(f"capture_q{rail}{index}", t.at(name, 4e-9),
                    1.62 if high else -.01, 1.81 if high else .18, "V")
            c.limit(f"reset_q{rail}{index}", t.at(name, 6e-9), -.01, .18, "V")
    c.limit("route_armed_before_evaluate", t.at("v(phi)", .9e-9), 1.62, 1.81, "V")
    c.limit("reset_active_when_armed", t.at("v(pcb)", .9e-9), -.01, .18, "V")
    c.require("tails_only_in_evaluate", all(
        tail <= .9 or (reset > .9 and route > .9)
        for tail, reset, route in zip(t["v(eah1)"], t["v(pcb)"], t["v(phi)"])))
    return c.result()


def pair_checks(t: Trace) -> dict:
    c = Checks()
    x = t["v(diff)"]
    currents = [
        [p - n for p, n in zip(t[f"i(vdp{j})"], t[f"i(vdn{j})"])]
        for j in (1, 2, 3)
    ]
    hl, lh, mm = currents
    c.require("input_sweep_coverage", len(x) == 49 and abs(x[0]+.12) < 1e-9
              and abs(x[-1]-.12) < 1e-9)
    if not c.result()["passed"]:
        return c.result()
    c.require("hl_transfer_monotonic", all(b > a for a, b in zip(hl, hl[1:])))
    c.require("hl_transfer_polarity", hl[0] < 0 < hl[-1])
    c.limit("swapped_strength_error", max(abs(a+b) for a, b in zip(hl, lh)), 0, 1e-10, "A")
    c.limit("odd_symmetry_error", max(abs(a+b) for a, b in zip(hl, reversed(hl))),
            0, 1e-10, "A")
    c.limit("mid_mid_residual", max(map(abs, mm)), 0, 1e-10, "A")
    gm = sum(v*i for v, i in zip(x, hl)) / sum(v*v for v in x)
    c.metrics["fitted_gm_difference_S"] = gm
    c.metrics["max_linearity_error_A"] = max(abs(i-gm*v) for v, i in zip(x, hl))
    c.notes.append("Clamped-drain transfer only; this does not establish CMFB stability.")
    return c.result()


def fold_checks(t: Trace) -> dict:
    c = Checks()
    p, n = t["v(wpp,wpn)"], t["v(wnp,wnn)"]
    c.limit("branch_symmetry_error", max(abs(a-b) for a, b in zip(p, n)), 0, 1e-6, "V")
    final = t.at("v(wpp,wpn)", 4e-9)
    c.limit("fold_reduces_preset", final, -.12, .099, "V")
    for name in ("wpp", "wpn", "wnp", "wnn"):
        window = t.window(f"v({name})", 1e-9, 4e-9)
        c.limit(f"{name}_minimum", min(window), .1, 1.7, "V")
        c.limit(f"{name}_maximum", max(window), .1, 1.7, "V")
    c.metrics["single_point_update_ratio"] = (.1-final)/.1
    c.metrics["destination_common_mode_V"] = (
        t.at("v(wpp)", 4e-9) + t.at("v(wpn)", 4e-9))/2
    c.notes.append("One +/-100 mV fixture proves branch symmetry only. The update ratio "
                   "is not a fitted map slope; the gain >1 and CMFB gates remain open.")
    return c.result()


def lane_checks(t: Trace) -> dict:
    c = Checks()
    c.require("both_boolean_products", len(t["v(z)"]) == 2
              and abs(t["v(z)"][0]) < 1e-9 and abs(t["v(z)"][1]-1.8) < 1e-9)
    p, n = t["i(vap)"], t["i(van)"]
    c.require("zero_product_sources_n_sinks_p", p[0] > 0 > n[0])
    c.require("one_product_sources_p_sinks_n", n[-1] > 0 > p[-1])
    c.limit("product_reversal_error", max(abs(p[0]-n[-1]), abs(n[0]-p[-1])), 0, 1e-10, "A")
    c.metrics["source_sink_mismatch_A"] = p[0]+n[0]
    c.notes.append("Source/sink mismatch is measured, not calibrated away.")
    return c.result()


def slow_trim_checks(t: Trace) -> dict:
    c = Checks()
    for name in ("ap", "an"):
        c.limit(f"{name}_reset", t.at(f"v({name})", .7e-9), .895, .905, "V")
        window = t.window(f"v({name})", 1e-9, 28e-9)
        c.limit(f"{name}_minimum", min(window), .2, 1.6, "V")
        c.limit(f"{name}_maximum", max(window), .2, 1.6, "V")
    for name, complement in [("ra", "rab"), ("ea", "eab"), ("eh", "ehb"),
                             *((f"z{j}", f"z{j}b") for j in range(4))]:
        c.limit(f"{name}_complement_error",
                max(abs(a+b-1.8) for a, b in zip(t[f"v({name})"], t[f"v({complement})"])),
                0, 1e-8, "V")
    c.require("reset_accumulate_hold_nonoverlap", all(
        sum(value > .9 for value in row) <= 1
        for row in zip(t["v(ra)"], t["v(ea)"], t["v(eh)"])))
    c.limit("positive_accumulated_product", t.at("v(ap,an)", 16.9e-9), .005, .2, "V")
    current = t.at("i(vslp)", 25e-9) - t.at("i(vsln)", 25e-9)
    c.limit("held_correction_polarity", current, -100e-6, -1e-9, "A")
    held = t.window("v(ap,an)", 19e-9, 25e-9)
    c.metrics["held_accumulator_drift_V"] = max(held)-min(held)
    diff = [p-n for p, n in zip(t.window("i(vslp)", 19e-9, 25e-9),
                                t.window("i(vsln)", 19e-9, 25e-9))]
    c.metrics["held_current_peak_to_peak_A"] = max(diff)-min(diff)
    c.notes.append("Low-current external-bias fixture. Held-gm settling and kickback "
                   "are characterization only; acquisition-aperture limits are not established.")
    return c.result()


def dac_checks(rows: list[tuple[int, float, float]],
               disabled: list[tuple[int, float, float]]) -> dict:
    c = Checks()
    rows = sorted(rows)
    c.require("all_401_codes", [r[0] for r in rows] == list(range(-200, 201)))
    c.require("disabled_endpoints_and_zero", sorted(r[0] for r in disabled) == [-200, 0, 200])
    if not rows or not disabled:
        return c.result()
    common = [p+n for _, p, n in rows]
    unit = sum(common)/len(common)/512
    c.limit("unit_current", unit, 1e-12, 1e-3, "A")
    if unit <= 0:
        return c.result()
    diff = [p-n for _, p, n in rows]
    steps = [b-a for a, b in zip(diff, diff[1:])]
    inl = [abs(d+2*code*unit)/(2*unit) for (code, _, _), d in zip(rows, diff)]
    dnl = [abs(step/(-2*unit)-1) for step in steps]
    c.require("strictly_monotonic", all(step < 0 for step in steps))
    c.limit("maximum_inl", max(inl), 0, .05, "LSB")
    c.limit("maximum_dnl", max(dnl, default=math.inf), 0, .05, "LSB")
    c.limit("common_mode_span", (max(common)-min(common))/(512*unit), 0, 1e-5)
    c.limit("disabled_latch_current", max(abs(v) for _, p, n in disabled for v in (p, n)),
            0, 1e-9, "A")
    c.metrics["unit_current_A"] = unit
    c.notes.append("Iunit is inferred from total current/512 at clamped LP=LN=0.9 V, "
                   "BT=0.55 V. These are functional linearity limits, not PDK performance.")
    return c.result()
