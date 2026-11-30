"""Deterministic external digital stimulus for the complete analogue library.

Times are ns. Conservative microsecond-scale timing validates connectivity; it
does not represent the intended 250 ps master clock or an entropy experiment.
"""
from __future__ import annotations

from build_analog_netlist import BIASES, CONTROLS, LIBRARY_NAME

STOP_NS = 2000.
EDGE_NS = .02
COMPLEMENTS = {
    "PHI_L_B": "PHI_L", "PHI_U_B": "PHI_U", "ACT_U_B": "ACT_U", "ET_B": "ET",
    **{f"{signal}{bank}B": f"{signal}{bank}" for bank in (0, 1) for signal in "PHW"},
    "E_A_B": "E_A", "R_A_B": "R_A", "E_H_B": "E_H",
    **{f"Z{j}_B": f"Z{j}" for j in range(4)},
    # revision 12 (digital-system macro): bias and reference selects idle at their reset
    "BIAS_SEL_B": "BIAS_SEL", "REF_SEL_B": "REF_SEL", "CAL_Z_B": "CAL_Z",
}
CASES = {
    "tb_v4": ("SINGLE_LATCH_DFE_V4", False),
    "tb_v4_core": ("SINGLE_LATCH_DFE_V4_CORE", False),
    "tb_v5_disabled": ("SINGLE_LATCH_DFE_V5", False),
    "tb_v5_core_disabled": ("SINGLE_LATCH_DFE_V5_CORE", False),
    "tb_v5_sc": ("SINGLE_LATCH_DFE_V5", True),
    "tb_v5_core_sc": ("SINGLE_LATCH_DFE_V5_CORE", True),
}
EXTERNAL_BIASES = dict(BN=.65, BP=1.15, BT=.450410246, BSCN=.47, BSCP=1.328,
                      VRP=.95, VCM=.9, VRN=.85)


def schedule(sc_enabled: bool) -> dict[str, list[tuple[float, float]]]:
    signals = {
        "P0": [(0, 100), (1870, STOP_NS)], "P1": [(0, 1820)],
        "H0": [(0, 1850)], "H1": [(1860, STOP_NS)],
        "PHI_L": [(200, 710), (900, 1660)],
        "PC_B": [(210, 720), (940, 1670)],
        "E_AH": [(220, 700), (1840, 1842)], "E_BL": [(220, 700), (1840, 1842)],
        "E_AM": [(950, 1650)], "E_BM": [(950, 1650)],
        "ET": [(920, 1660)], "PHI_U": [(1800, 1843)], "W1": [(1800, 1843)],
        "ACT_U": [(1840, 1842)], "R_A": [(0, STOP_NS)],
        "TMR_F4": [(0, STOP_NS)],    # revision 12: fine fold trim at its reset code 16
    }
    # Offset-binary c=+200, applied only for the separate raw comparison.
    for bit in range(9):
        signals[("SN" if (456 >> bit) & 1 else "SP") + str(bit)] = signals["ET"]
    if sc_enabled:
        signals.update(R_A=[(0, 730), (1670, STOP_NS)],
                       E_A=[(740, 756)], E_H=[(850, 1660)])
        # Product codes are prepared under reset, then remain static throughout
        # guard, held correction and capture. No SNG edges during the aperture.
        for bit in range(4):
            signals[f"Z{bit}"] = [(0, STOP_NS)]
    return signals


def control_points(name: str, signals: dict[str, list[tuple[float, float]]]
                   ) -> list[tuple[float, float]]:
    base = COMPLEMENTS.get(name, name)
    points = [(0., 0.)]
    for start, stop in signals.get(base, []):
        if start == 0:
            points = [(0., 1.)]
        else:
            points.extend([(start, 0.), (start+EDGE_NS, 1.)])
        if stop < STOP_NS:
            points.extend([(stop, 1.), (stop+EDGE_NS, 0.)])
    if name in COMPLEMENTS:
        points = [(time, 1-value) for time, value in points]
    return points


def stimulus_value(points: list[tuple[float, float]], time: float) -> float:
    for (a, v), (b, w) in zip(points, points[1:]):
        if a <= time < b:
            return v+(w-v)*(time-a)/(b-a)
    return points[-1][1]


def make_deck(name: str, pins: list[str], top: str, sc_enabled: bool,
              supply: float = 1.8, external_biases: dict | None = None,
              model_include: str | None = None) -> str:
    signals = schedule(sc_enabled)
    lines = [
        "* Generated whole-hierarchy analogue functional fixture.",
        f"* 0/{supply:g} V controls are externally generated; digital RTL is not included.",
        "* Starts from a DC operating point; no forced internal initial conditions.",
        "* Conservative timing; no nominal-throughput or entropy claim.",
        f".title {name}",
    ]
    if model_include:
        lines.append(f".include {model_include}")
    lines += [f".include {LIBRARY_NAME}", "VDD VDD 0 {VDD_NOM}"]
    biases = external_biases or EXTERNAL_BIASES
    for pin in pins:
        if pin in CONTROLS:
            values = control_points(pin, signals)
            lines.append(f"V{pin} {pin} 0 PWL(" +
                         " ".join(f"{time:.8g}n {value*supply:.8g}" for time, value in values) + ")")
        elif pin in BIASES and top.endswith("_CORE"):
            lines.append(f"V{pin} {pin} 0 {biases[pin]:.12g}")
        elif pin == "VREF_EXT":    # revision 12 input, unused at reset (REF_SEL = 0)
            lines.append("VVREF_EXT VREF_EXT 0 1.2")
    lines.append("XDUT")
    for start in range(0, len(pins), 12):
        lines.append("+ " + " ".join("0" if p == "VSS" else p for p in pins[start:start+12]))
    lines.append("+ " + top)
    outputs = [p for p in pins if p not in ("VSS", "VDD")]
    lines += [
        ".tran .5n 2000n 0 .5n", ".control", "set wr_singlescale",
        "set wr_vecnames", "set numdgt=15", "run",
        f"wrdata {name}.csv " + " ".join(f"v({p})" for p in outputs),
        "quit", ".endc", ".end", "",
    ]
    return "\n".join(lines)


def example_artifacts(entry_points: dict[str, list[str]], **kwargs) -> dict[str, str]:
    return {name+".spice": make_deck(name, entry_points[top], top, enabled, **kwargs)
            for name, (top, enabled) in CASES.items()}


def gf180_dac_deck(profile: dict, segmented: bool = False) -> str:
    """The behavioural sources below are digital stimulus, outside the DUT.

    segmented: SEGMENTED_TRIM_DAC (digital-system macro): bits 4:0 binary,
    offset[8:5] thermometer-coded onto SPT/SNT0..14 (segment j to LN when
    offset[8:5] > j)."""
    lines = [
        "* GF180 all-code DAC sweep; ideal sources model only external control/clamps.",
        ".include gf180_models.inc", f".include {LIBRARY_NAME}",
        "VDD VDD 0 {VDD_NOM}",
        "XBIAS VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4",
        "VLP VCM LP 0", "VLN VCM LN 0",
        "VCODE CODE 0 0", "VENABLE ENABLE 0 0",
        "BET ET 0 V={VDD_NOM*v(ENABLE)}",
        "BETB ETB 0 V={VDD_NOM*(1-v(ENABLE))}",
    ]
    for bit in range(5 if segmented else 9):
        expression = f"(floor((v(CODE)+256)/{2**bit})-2*floor((v(CODE)+256)/{2**(bit+1)}))"
        lines += [f"BSP{bit} SP{bit} 0 V={{v(ET)*(1-{expression})}}",
                  f"BSN{bit} SN{bit} 0 V={{v(ET)*{expression}}}"]
    if segmented:
        for j in range(15):
            expression = f"(floor((v(CODE)+256)/32) > {j} ? 1 : 0)"
            lines += [f"BSPT{j} SPT{j} 0 V={{v(ET)*(1-{expression})}}",
                      f"BSNT{j} SNT{j} 0 V={{v(ET)*{expression}}}"]
        sp = [f"SP{k}" for k in range(5)] + [f"SPT{j}" for j in range(15)]
        sn = [f"SN{k}" for k in range(5)] + [f"SNT{j}" for j in range(15)]
        dac = "SEGMENTED_TRIM_DAC"
    else:
        sp, sn, dac = [f"SP{k}" for k in range(9)], [f"SN{k}" for k in range(9)], "BINARY_TRIM_DAC"
    lines += ["XDAC LP LN VCM "+" ".join(sp),
              "+ "+" ".join(sn)+f" ET ETB BT VDD 0 {dac}",
              ".options reltol=1e-7 abstol=1e-16 vntol=1e-8",
              ".dc VCODE -200 200 1 VENABLE 0 1 1", ".control",
              "set wr_singlescale", "set wr_vecnames", "set numdgt=15", "run",
              "wrdata tb_dac_sweep.csv v(CODE) v(ENABLE) i(VLP) i(VLN)",
              "quit", ".endc", ".end", ""]
    return "\n".join(lines)
