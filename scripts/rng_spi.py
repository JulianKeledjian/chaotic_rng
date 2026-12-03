"""Transport-independent host helpers for the 64-clock RNG SPI protocol.

exchange(frame: bytes) -> bytes must perform exactly one 8-byte, mode-0,
MSB-first transfer under one CS assertion and satisfy clk/SCLK timing.
For example, supply a wrapper around a board's SPI driver. No hardware is
accessed merely by importing this module.
"""
from __future__ import annotations
import time

WORDS_USED = 32                       # configuration words 0..31 (revision 13: all used)
BOUNDS = (32512, 25600, 25600, 25600, 16384, 16384, 16384, 16384)  # Q8 coefficient bounds
# Tail-enable codes (word 13): {ta, tb}, each 3 bits {H, M, L}.
TAIL_AH_BL, TAIL_AM_BM = 0o41, 0o22
DEFAULT_TAILS = 0x8614a1              # revision-7 hardwired codes
RESET_TAILS = 0x4a14a1                # reset: balanced first fold (10 MHz macro)
RESET_TIMER = 0x9                     # word 25 reset: fold one-shot on, trim 4, power gate off
RESET_AGREEMENT = 0x280               # word 26 reset: agreement test off, max 640 of 1024
RESET_MU = 0x10                       # word 27 reset (rev 12): fine trim 16, no steering, resistor bias
RESET_CTRIM = 0                       # word 28 reset (rev 12): coarse-offset trim off
RESET_PEAK = 0x011C1C                 # word 29 reset (rev 13): peak trim on, +28 on both branches, no calibration
RESET_PEAK_B1 = 0x001C1C              # word 31 reset (rev 13): +28 / +28 for folds reading bank 1
RESET_TARGETS = 0x54EC1F              # word 30 reset (rev 13): peak 31 codes (50 mV), second fold -20 (mu 1.6), 16 decisions, skew 5
DAC_MV_PER_CODE = 1.6                 # trim-DAC scale at the coarse comparison, post-layout (results/rev13; schematic 0.625)


def frame(address: int, data: int = 0, write: bool = False) -> bytes:
    if not 0<=address<128 or not 0<=data<1<<24:
        raise ValueError("address/data outside 7/24-bit range")
    command=(int(write)<<31)|(address<<24)|data
    return command.to_bytes(4,"big")+bytes(4)


class RNG:
    def __init__(self, exchange):
        self.exchange=exchange

    def read(self, address: int) -> int:
        response=bytes(self.exchange(frame(address)))
        if len(response)!=8:
            raise ValueError("SPI transport must return all 8 bytes")
        return int.from_bytes(response[4:],"big") & 0xffffff

    def write(self, address: int, value: int):
        self.exchange(frame(address,value,True))

    def stage(self, word: int, value: int):
        if not 0<=word<WORDS_USED:
            raise ValueError("invalid configuration word")
        if self.read(2)&1:
            raise RuntimeError("configuration commit pending")
        self.write(0x10+word,value)

    def coefficient(self, index: int, q8: int):
        if not 0<=index<8 or not -BOUNDS[index]<=q8<=BOUNDS[index]:
            raise ValueError("coefficient outside supported Q8 range")
        self.stage(16+index,q8 & 65535)

    def monitor(self) -> dict:
        """Register 0x05: noise-alive and chaos monitors, precharge interlock,
        adjacent-agreement fault (bit 23, revision 10)."""
        value=self.read(5)
        difference=value & 0xfff
        return dict(noise_difference=difference-4096 if difference & 0x800 else difference,
                    escapes=(value>>12)&255, chaos_fault=bool(value>>20&1),
                    noise_fault=bool(value>>21&1), interlock_fault=bool(value>>22&1),
                    agree_fault=bool(value>>23&1))

    def commit(self, timeout: float = 1.0):
        before=self.read(2)
        if before&1:
            raise RuntimeError("configuration commit already pending")
        generation=(before>>2)&255
        self.write(2,1)
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            status=self.read(2)
            if status&2:
                raise ValueError("device rejected configuration")
            if ((status>>2)&255)!=generation and not status&1:
                return
            time.sleep(.001)
        raise TimeoutError("configuration did not reach an iteration boundary")


def tails(coarse: int = TAIL_AH_BL, entropy: int = TAIL_AM_BM, fold: int = TAIL_AH_BL,
          first_fold: int = TAIL_AH_BL) -> int:
    """Word 13. fold applies for q = 1 and is mirrored for q = 0. A balanced
    first fold (TAIL_AM_BM) starts the map at its peak, inside the attractor."""
    codes=(coarse,entropy,fold,first_fold)
    if any(not 0<c<64 for c in codes):
        raise ValueError("tail codes are 6-bit and must enable at least one tail")
    return sum(c<<(6*k) for k,c in enumerate(codes))


def fold_timer(enable: bool = True, trim: int = 4, power_gate: bool = False) -> int:
    """Word 25: FOLD_TIMER enable and 3-bit ramp trim (revision 9). Enabled, the
    fold lasts the one-shot pulse (about 12.8 + 1.75 * trim ns at typical, see
    results/fold_timer); disabled, it lasts UPDATE clock periods.
    power_gate (revision 10): bias the one-shot comparator only while PHI_U is
    high (U_ROUTE..UPDATE), saving about 32 uA; off = always biased."""
    if not 0<=trim<=7:
        raise ValueError("fold one-shot trim is 3-bit")
    return int(bool(enable))|(trim<<1)|(int(bool(power_gate))<<4)


def agreement_test(enable: bool = True, max_agreements: int = 640) -> int:
    """Word 26 (revision 10): adjacent-agreement health test. Over each
    1024-bit window, the count of b[n] == b[n-1] must lie in
    [1024 - max, max]; 640 alarms near |lag-1 correlation| > 0.25. The alarm
    joins health_fault (monitor word bit 23)."""
    if not 513<=max_agreements<=1023:
        raise ValueError("max agreements must be 513..1023")
    return (int(bool(enable))<<10)|max_agreements


def mu_control(fine: int = 16, steer: int | None = None, bias: str = "resistor",
               reference: str = "bandgap") -> int:
    """Word 27 (revision 12): tent-map slope (mu) control, docs/PROGRAMMING_GUIDE.md.
    fine       0..31, fold one-shot fine trim: about 0.105 ns (0.53 % of the pulse) per code,
               16 = revision 11; higher = longer fold = larger mu. Use with the 3-bit trim
               of word 25 (about 1.75 ns per code) as the coarse range.
    steer      None = off (revision 11), else 0..31: fold-current steering, peak-neutral;
               16 adds one unit to the pair with the larger fold tail, 15 one to the other.
    bias       "resistor" (revision 11) or "reference": supply-independent bias currents.
    reference  "bandgap" (on-chip) or "external" (the VREF_EXT pin); used with bias="reference".
    Change bias/reference only while stopped (run = 0), and wait 20 us before running."""
    if not 0<=fine<=31 or (steer is not None and not 0<=steer<=31):
        raise ValueError("fine trim and steering code are 5-bit")
    if bias not in ("resistor","reference") or reference not in ("bandgap","external"):
        raise ValueError("bias: resistor | reference; reference: bandgap | external")
    return (fine|((steer or 0)<<5)|(int(steer is not None)<<10)|(int(bias=="reference")<<11)|
            (int(reference=="external")<<12))


def coarse_trim(code: int | None = None, calibrate: bool = True, decisions_log2: int = 4) -> int:
    """Word 28 (revision 12): offset trim of the coarse (fold-direction) comparison.
    calibrate=True: at every start the sequencer ties the comparator input to zero (CAL_Z),
    searches the trim-DAC code (successive approximation, 2^decisions_log2 decisions per
    bit, majority) and applies it to every coarse comparison; register 0x06 reads it back.
    calibrate=False with a code (-256..255): apply that code. coarse_trim(None, False) = off."""
    if not 0 <= decisions_log2 <= 8:
        raise ValueError("decisions_log2 is 0..8")
    if calibrate:
        return (1 << 11) | (decisions_log2 << 12)
    if code is None:
        return 0
    if not -256 <= code <= 255:
        raise ValueError("coarse trim code is -256..255")
    return (1 << 10) | (code & 0x3ff)


def peak_trim(code0: int | None = 28, code1: int | None = None, calibrate_peak: bool = False,
              calibrate_mu: bool = False) -> int:
    """Word 29 (revision 13): the per-branch peak (fold-offset) trim.
    code0 / code1: signed codes (-127..127) for the folds with q = 0 / q = 1 (code1 defaults to code0);
    a positive code lowers the map's peak (about 1.5 mV per code). None for code0 = trim off.
    calibrate_peak: at every start (after the word-28 calibration) the sequencer finds both codes
    itself (fold from a zero input with the branch forced, compared against word 30's peak target);
    calibrate_mu: it also sets the coarse and fine fold-timer trims (words 25 / 27) so that the
    second fold lands on word 30's second-fold target, i.e. mu ~ 1.6. Registers 0x07 / 0x08 read
    the live codes back (0x09: the codes for folds reading bank 1, word 31). peak_trim() = 0x011C1C."""
    if calibrate_peak or calibrate_mu:
        c0 = 0 if code0 is None else code0
        c1 = c0 if code1 is None else code1
        en = int(code0 is not None)
    elif code0 is None:
        return 0
    else:
        c0, c1, en = code0, code0 if code1 is None else code1, 1
    for c in (c0, c1):
        if not -127 <= c <= 127:
            raise ValueError("peak trim codes are -127..127")
    return (int(calibrate_mu) << 18) | (int(calibrate_peak) << 17) | (en << 16) | ((c1 & 0xff) << 8) | (c0 & 0xff)


def peak_trim_bank1(code0: int = 28, code1: int | None = None) -> int:
    """Word 31 (revision 13): manual peak codes for folds that read bank 1 (word 29's codes serve folds
    that read bank 0; the layout and the banks' mismatch make the fold offset depend on the bank read).
    Applied when word 29 bit 16 is set and its calibration bits are clear; the calibration finds all
    four codes itself. Register 0x09 reads the codes in use."""
    c1 = code0 if code1 is None else code1
    for c in (code0, c1):
        if not -127 <= c <= 127:
            raise ValueError("peak trim codes are -127..127")
    return ((c1 & 0xff) << 8) | (code0 & 0xff)


def cal_targets(peak_mV: float = 50.0, mu: float = 1.6, decisions_log2: int = 4,
                mv_per_code: float = DAC_MV_PER_CODE, skew: int = 5) -> int:
    """Word 30 (revision 13): targets of the automatic peak / mu calibration, in trim-DAC codes at the
    coarse comparison: [7:0] the peak, [15:8] the second fold from that peak; [19:16] log2 decisions
    per step. Codes are at the coarse comparison, about 1.6 mV each post-layout (0.625 on the
    schematic). On the extracted macro the calibration's second fold from a peak P compares at about
    P (0.95 - mu) (closed-loop post-layout calibration, results/rev13: -26 codes gave mu 1.78-1.80 at
    every corner), so for p peak codes the target is p (0.95 - mu) codes.
    [23:20] the signed branch skew (-8..7): the peak calibration aims q = 0 at the peak target
    - ceil(skew/2) and q = 1 at + floor(skew/2), moving the operating apex jump by about skew codes
    (1.6 mV each post-layout) and leaving the mean peak; 5 removes most of the layout's systematic
    -9 mV (results/rev13). cal_targets() = the reset value 0x54EC1F (50 mV, mu 1.60, skew 5)."""
    if not 0 <= decisions_log2 <= 8:
        raise ValueError("decisions_log2 is 0..8")
    if not -8 <= skew <= 7:
        raise ValueError("skew is -8..7")
    p = round(peak_mV / mv_per_code)
    t2 = round(peak_mV / mv_per_code * (0.95 - mu))
    if not 0 <= p <= 255 or not -128 <= t2 <= 127:
        raise ValueError("targets outside the word-30 fields")
    return ((skew & 0xf) << 20) | (decisions_log2 << 16) | ((t2 & 0xff) << 8) | p


def decode_peak_trim(reg07: int) -> dict:
    """Register 0x07 (revision 13): the live peak-trim codes."""
    s = lambda v: v - 256 if v & 0x80 else v
    return dict(active=bool(reg07 >> 17 & 1), calibrated=bool(reg07 >> 16 & 1),
                code0=s(reg07 & 0xff), code1=s(reg07 >> 8 & 0xff))


def decode_peak_trim_bank1(reg09: int) -> dict:
    """Register 0x09 (revision 13): the live peak codes for folds that read bank 1."""
    s = lambda v: v - 256 if v & 0x80 else v
    return dict(code0=s(reg09 & 0xff), code1=s(reg09 >> 8 & 0xff))


def decode_timer_trim(reg08: int) -> dict:
    """Register 0x08 (revision 13): the live fold-timer trims (from the mu calibration when it ran)."""
    return dict(applied=bool(reg08 >> 9 & 1), calibrated=bool(reg08 >> 8 & 1),
                coarse=reg08 >> 5 & 7, fine=reg08 & 31)


def noise_monitor(period_log2: int = 8, delta: int = 9, pairs_log2: int = 6,
                  lo: int = 4, hi: int = 15) -> int:
    """Word 24: probe every 2^period_log2 acquisitions with +/-delta codes; alarm
    unless ones(-delta) - ones(+delta) lies in [lo, hi]/16 of 2^pairs_log2."""
    if not (2<=period_log2<=15 and 1<=delta<=63 and 1<=pairs_log2<=10 and 0<=lo<=hi<=15):
        raise ValueError("noise monitor field outside its range")
    return period_log2|(delta<<4)|(pairs_log2<<10)|(lo<<14)|(hi<<18)
