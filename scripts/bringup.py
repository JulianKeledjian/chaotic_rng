#!/usr/bin/env python3
"""First-silicon bring-up sequence for chaotic_rng_macro over SPI (docs/BRINGUP.md).

Transport-independent, like rng_spi.RNG: pass a function that performs one
8-byte, mode-0 SPI transfer under one CS assertion (SCLK <= clk/8). Each step
returns a dict for the bring-up log; none of them touches raw-bit capture,
which uses the raw_bit_o / raw_valid_o pins (scripts/assess_capture.py).

    from bringup import Bringup
    b = Bringup(exchange)
    b.identify(); b.register_test(); b.run_profile("recommended"); b.wait_trained()
    b.noise_sweep()
"""
from __future__ import annotations
import math
import time

from rng_spi import (RNG, RESET_TAILS, RESET_TIMER, RESET_AGREEMENT, RESET_MU, RESET_CTRIM, RESET_PEAK,
                     RESET_TARGETS, RESET_PEAK_B1, agreement_test, coarse_trim, fold_timer, mu_control,
                     noise_monitor, peak_trim, cal_targets, decode_peak_trim, decode_peak_trim_bank1,
                     decode_timer_trim)

DEVICE_ID = 0x43520D
RESET_WORDS = {0: 0x42, 1: 23, 2: 23, 3: 8, 4: 4096, 5: 0x1ACE, 6: 0xBEEF, 7: 0x5317, 8: 0xCAFE, 9: 8, 10: 2,
               11: 1, 12: 4, 13: RESET_TAILS, 14: 0, 15: 64 | (768 << 7), 24: 0x3D1898, 25: RESET_TIMER,
               26: RESET_AGREEMENT, 27: RESET_MU, 28: RESET_CTRIM,
               29: RESET_PEAK, 30: RESET_TARGETS, 31: RESET_PEAK_B1}

# CONTROL (word 0) bits, docs/DIGITAL_SYSTEM.md
RUN, FEEDBACK, PRODUCTION, FAST_ADAPT, SLOW_ADAPT = 1, 2, 4, 8, 16
HEALTH_AFTER_TRAINING, HOLD_SATURATION, REINIT_ESCAPE, NOISE_MONITOR = 1 << 14, 1 << 16, 1 << 17, 1 << 18


def control(mode=2, run=True, feedback=True, production=True, adapt=True, output=0, self_timed=False,
            health_after_training=True, hold=True, reinit=True, noise=True, background_k=4, generator=0):
    w = (RUN * run) | (FEEDBACK * feedback) | (PRODUCTION * production) | ((FAST_ADAPT | SLOW_ADAPT) * adapt)
    w |= (mode & 3) << 5 | (generator & 3) << 7 | int(self_timed) << 9 | (output & 3) << 10
    w |= HEALTH_AFTER_TRAINING * health_after_training | HOLD_SATURATION * hold | REINIT_ESCAPE * reinit
    w |= NOISE_MONITOR * noise | (background_k & 15) << 19
    return w


# Named configurations (word -> value). Unlisted words keep their reset value.
PROFILES = {
    # bypass baseline: no correction, raw comparator against the uncorrected map
    "bypass": {0: control(mode=0, adapt=False, background_k=0)},
    # the documented recommendation (AUDIT §12 items 1-4): mode 2, background
    # adaptation k = 4, hold on saturation, coarse escape monitor with re-INIT,
    # agreement test, comparator power gate; revision 13 (AUDIT §23): the coarse-offset,
    # peak and mu calibrations at every start (words 28-30)
    "recommended": {0: control(mode=2), 14: 64 << 16, 25: fold_timer(True, 4, True),
                    26: agreement_test(True, 640), 28: coarse_trim(), 29: peak_trim(calibrate_peak=True,
                    calibrate_mu=True), 30: cal_targets()},
    "mode1": {0: control(mode=1)},
    "mode3": {0: control(mode=3)},
}


class Bringup:
    def __init__(self, exchange, log=print):
        self.rng = RNG(exchange)
        self.log = log

    def status(self):
        s = self.rng.read(1)
        return dict(run=bool(s & 1), controller_fault=bool(s >> 1 & 1), health_fault=bool(s >> 2 & 1),
                    config_fault=bool(s >> 3 & 1), saturation=bool(s >> 4 & 1), busy=bool(s >> 5 & 1),
                    commit_pending=bool(s >> 6 & 1), mode=s >> 7 & 3, generation=s >> 9 & 255)

    # ---------------------------------------------------------------- steps
    def identify(self):
        ident = self.rng.read(0)
        r = dict(step="identify", id=f"0x{ident:06X}", passed=ident == DEVICE_ID, status=self.status())
        r["passed"] &= not r["status"]["run"]          # stopped after reset
        self.log(r)
        return r

    def register_test(self):
        """Write/read patterns through the shadow bank, restore, check no faults."""
        errors = []
        for word, values in ((3, (5, 12, 8)), (5, (0x5555, 0xAAAA, 0x1ACE)), (24, (0x3D1898,))):
            for v in values:
                self.rng.stage(word, v)
                got = self.rng.read(0x10 + word)
                if got != v:
                    errors.append(dict(word=word, wrote=v, read=got))
        for word in (3, 5, 24):
            self.rng.stage(word, RESET_WORDS[word])
        st = self.status()
        r = dict(step="register_test", errors=errors, status=st,
                 passed=not errors and not st["config_fault"])
        self.log(r)
        return r

    def configure(self, words):
        for word, value in sorted(words.items()):
            self.rng.stage(word, value)
        self.rng.commit()
        active = {w: self.rng.read(0x30 + w) for w in words}
        st = self.status()
        r = dict(step="configure", words={w: f"0x{v:06X}" for w, v in words.items()},
                 active_matches=all(active[w] == v for w, v in words.items()), status=st)
        r["passed"] = r["active_matches"] and not st["config_fault"]
        self.log(r)
        return r

    def run_profile(self, name):
        words = dict(PROFILES[name])
        # every profile starts from the reset bank so profiles do not leak into each other
        full = {**{w: v for w, v in RESET_WORDS.items() if w not in words}, **words}
        return self.configure(full)

    def calibration(self):
        """Revision 13: the live results of the start-up calibrations (registers 0x06-0x09)."""
        c = self.rng.read(0x06)
        coarse = c & 0x3ff
        r = dict(step="calibration", coarse=dict(active=bool(c >> 11 & 1), calibrated=bool(c >> 10 & 1),
                                                 code=coarse - 1024 if coarse & 0x200 else coarse),
                 peak=decode_peak_trim(self.rng.read(0x07)), peak_bank1=decode_peak_trim_bank1(self.rng.read(0x09)),
                 timer=decode_timer_trim(self.rng.read(0x08)))
        r["passed"] = r["coarse"]["calibrated"] and r["peak"]["calibrated"] and r["timer"]["calibrated"]
        self.log(r)
        return r

    def wait_trained(self, timeout=10.0, poll=0.01):
        """Accepted-sample count reaches TRAIN_SAMPLES (word 4), with no faults."""
        target = self.rng.read(0x30 + 4)
        t0 = time.monotonic()
        count = 0
        while time.monotonic() - t0 < timeout:
            count = self.rng.read(3)
            st = self.status()
            if st["controller_fault"] or st["health_fault"]:
                break
            if count >= target:
                break
            time.sleep(poll)
        st = self.status()
        r = dict(step="wait_trained", samples=count, target=target, seconds=round(time.monotonic() - t0, 3),
                 status=st, monitors=self.rng.monitor(),
                 passed=count >= target and not (st["controller_fault"] or st["health_fault"]))
        self.log(r)
        return r

    def noise_sweep(self, deltas=(3, 6, 9, 12, 18, 27), pairs_log2=8, period_log2=4, settle=0.5):
        """Noise-alive monitor as a comparator-noise meter. A probe at +/-delta
        DAC codes gives ones(-delta) - ones(+delta) = 2*Phi(delta/sigma) - 1 of
        2^q pairs, so sigma (in DAC codes) = delta / Phi^-1((1 + f) / 2)."""
        rows = []
        base = self.rng.read(0x30 + 0)
        for d in deltas:
            self.configure({0: base | NOISE_MONITOR,
                            24: noise_monitor(period_log2=period_log2, delta=d, pairs_log2=pairs_log2, lo=0, hi=15)})
            time.sleep(settle)
            m = self.rng.monitor()
            f = m["noise_difference"] / (1 << pairs_log2)
            sigma = d / _probit((1 + f) / 2) if 0 < f < 1 else None
            rows.append(dict(delta=d, difference=m["noise_difference"], fraction=round(f, 4),
                             sigma_codes=round(sigma, 2) if sigma else None))
        sig = [r["sigma_codes"] for r in rows if r["sigma_codes"] and 0.2 < r["fraction"] < 0.95]
        r = dict(step="noise_sweep", rows=rows, sigma_codes=round(sum(sig) / len(sig), 2) if sig else None,
                 passed=bool(sig))
        self.log(r)
        return r


def _probit(p):
    """Inverse standard normal CDF (Acklam's rational approximation, |err| < 1.2e-9)."""
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_probit(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
