#pragma once
// Implementation twin: a bit-exact C++ port of the GF180 digital correction
// RTL (rtl/digital/digital_correction.sv, rng_sequencer.sv phase timing and
// rtl/v4/raw_health.sv) coupled to a calibrated abstraction of the
// CHAOTIC_RNG_ANALOG macro. Disturbances (bias law and noise) reuse the
// behavioural study's History and Noise classes, so a twin run with seed S
// sees exactly the same noise realization as study run A<k> with seed S.
#include "model.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace rng::impl {

// The configuration words of rng_config.sv (revision 13: all 32 used). Defaults equal the rng_config.sv reset bank (10 MHz clock,
// revision 9: 0.6 pF banks, fold one-shot on); revision-7 timing is set
// explicitly where needed.
struct DigitalConfig {
  static constexpr int WORDS = 32;
  uint32_t control = 0x42;   // bit0 run, 1 feedback, 2 production, 3/4 adapt, 6:5 mode,
                             // 8:7 mode-3 generator (0 LFSR comparator, 1 MUX chain,
                             // 2 pipelined MUX chain; 3 invalid), 9 self-timed evaluation,
                             // rev 8: 11:10 output (0 raw, 1 coarse q, 2 raw^q), 12 no-map,
                             // 13 slow-path overlap, 14 health after training, 15 interlock
                             // off, 16 hold on saturation, 17 auto re-INIT, 18 noise monitor,
                             // 22:19 background adaptation log2
  int fast_step = 23, slow_step = 23, window_log2 = 8, train_samples = 4096;
  std::array<uint16_t, 4> seeds = {0x1ace, 0xbeef, 0x5317, 0xcafe};
  int eval = 8, settle = 2, update = 1, preset = 4; // 10 MHz reset bank (rev 7: 256/64/3/100)
  uint32_t tails = 0x4a14a1;   // word 13: {first fold, fold(q=1), entropy, coarse} {ta,tb} codes;
                               // reset: balanced first fold (rev 7: 0x8614a1)
  int calc_cycles = 0;         // word 14 [15:0]: minimum CALC_WAIT clocks (0 = off)
  int coarse_limit = 0;        // word 14 [22:16]: equal coarse decisions that count an escape
  int rct = 64, apt_max = 768; // word 15: health cutoffs (APT minimum = 1024 - maximum)
  uint32_t monitor = 0x3d1898; // word 24: noise-alive probes (p, delta, q, lo, hi)
  uint32_t timer = 0x9;        // word 25 (rev 9): fold one-shot {[4] comparator power gate (rev 10),
                               // [3:1] trim, [0] enable}; analogue only (selects the profile)
  uint32_t agree = 0x280;      // word 26 (rev 10): adjacent-agreement test {[10] enable, [9:0] max}
  uint32_t mu = 0x10;          // word 27 (rev 12): mu control {[12] REF_SEL, [11] BIAS_SEL, [10] steering
                               // enable, [9:5] steering code, [4:0] fine fold trim}; analogue only (selects
                               // the profile, as word 25); reset = revision 11
  uint32_t ctrim = 0;          // word 28 (rev 12): coarse-offset trim {[15:12] log2 decisions per step,
                               // [11] auto-calibrate, [10] enable, [9:0] signed code}; analogue only
  uint32_t peak = 0x011C1C;    // word 29 (rev 13): peak trim {[18] auto mu, [17] auto peak, [16] enable,
                               // [15:8] code q=1, [7:0] code q=0}; analogue only (the profile's peak)
  uint32_t peak_b1 = 0x001C1C; // word 31 (rev 13): peak codes for folds reading bank 1 {[15:8] q=1, [7:0] q=0}
  uint32_t targets = 0x54EC1F; // word 30 (rev 13): calibration targets {[23:20] signed branch skew,
                               // [19:16] log2 decisions, [15:8] signed second-fold target,
                               // [7:0] peak target}; analogue only
  std::array<int32_t, 8> weights{}; // signed Q8 DAC codes
  // CONTROL bits 8:7, mode-3 coefficient-stream generator:
  //   1 unbuffered MUX chain c[i+1] = lfsr[i] ? code[i] : c[i];
  //   2 pipelined chain, a flip-flop after every MUX, stage i selected by LFSR
  //     bit 15-i (bit i would give every stage the same bit), +16 fill clocks.
  int generator() const { return int((control >> 7) & 3); }
  // CONTROL bit 9: C_EVAL/E_EVAL end when the synchronised rails are stable,
  // SELF_TIMED_EVAL clocks with a latch that resolves within the first clock.
  bool self_timed() const { return control & 0x200; }
  static constexpr int SELF_TIMED_EVAL = 4;
  // EVAL clocks for a latch whose rails become valid `latch` clocks into EVAL.
  int eval_clocks(int latch = 0) const { return self_timed() ? std::min(eval, SELF_TIMED_EVAL + latch) : eval; }
  int out_select() const { return int((control >> 10) & 3); }
  bool no_map() const { return control & (1u << 12); }
  bool overlap() const { return (control & (1u << 13)) && mode() >= 2; }
  bool health_after_training() const { return control & (1u << 14); }
  bool hold_on_saturation() const { return control & (1u << 16); }
  bool auto_reinit() const { return control & (1u << 17); }
  bool noise_monitor() const { return control & (1u << 18); }
  int background_log2() const { return int((control >> 19) & 15); }
  int probe_log2() const { return int(monitor & 15); }
  int probe_delta() const { return int((monitor >> 4) & 63); }
  int probe_pairs_log2() const { return int((monitor >> 10) & 15); }
  int probe_lo() const { return int((monitor >> 14) & 15); }
  int probe_hi() const { return int((monitor >> 18) & 15); }
  bool fold_timer() const { return timer & 1; }
  int timer_trim() const { return int((timer >> 1) & 7); }
  bool timer_power_gate() const { return timer & 0x10; }
  bool agree_enable() const { return agree & 0x400; }
  int fold_fine() const { return int(mu & 31); }
  int steer_code() const { return int((mu >> 5) & 31); }
  bool steer_enable() const { return mu & 0x400; }
  bool bias_select() const { return mu & 0x800; }
  bool ref_select() const { return mu & 0x1000; }
  bool coarse_trim_enable() const { return ctrim & 0x400; }
  bool coarse_calibrate() const { return ctrim & 0x800; }
  int coarse_cal_log2() const { return int((ctrim >> 12) & 15); }
  int coarse_trim_code() const { return int(int32_t(ctrim << 22) >> 22); }
  bool peak_calibrate() const { return peak & 0x20000; }
  bool mu_calibrate() const { return peak & 0x40000; }
  int peak_code(int q) const { return int(int8_t((peak >> (8 * q)) & 0xff)); }
  int fold_cal_log2() const { return int((targets >> 16) & 15); }
  int agree_max() const { return int(agree & 0x3ff); }
  int tail(int k) const { return int((tails >> (6 * k)) & 63); } // 0 coarse, 1 entropy, 2 fold, 3 first fold
  static constexpr int BOUND[8] = {32512, 25600, 25600, 25600, 16384, 16384, 16384, 16384};
  // Study-only (not a register, not in the RTL): stochastic rounding of the slow
  // learning increment, P(up) = remainder/length, as an LFSR-driven MUX chain on
  // the dropped bits would give. Modelled with an ideal random source.
  bool slow_stochastic_round = false;
  int mode() const { return (control & 2) ? int((control >> 5) & 3) : 0; }
  bool valid(std::string *why = nullptr) const;
  std::array<uint32_t, WORDS> words() const;
  static DigitalConfig from_words(const std::array<uint32_t, WORDS> &w);
};

// Cycle-accurate transactions of digital_correction.sv. compute() is the
// CALC_START..finish_code sequence; capture() is one E_CAPTURE strobe.
struct Prepared {
  int32_t combined = 0; // Q8 before rounding
  double ideal = 0;     // Q8, exact real-valued sum(w*f): the study's "ideal" (observability only)
  int code = 0;         // applied DAC code (0 if fault; probes include +/-delta)
  bool fault = false;   // |code| > 200 without hold_on_saturation
  bool probe = false, probe_sign = false; // noise-monitor probe (+delta if probe_sign)
  int cycles = 0;       // CALC_WAIT cycles without overlap (1, 5 or 2^W+1[+16])
  int engine = 0;       // slow-engine steps (0, 4 or 2^W[+16])
};
struct Captured {
  bool eligible = false, learning = false, saturation = false, trained = false;
  bool probe = false, out = false; // out: CONTROL 11:10 output bit
};
class DigitalCorrection {
public:
  explicit DigitalCorrection(const DigitalConfig &c) { reload(c); }
  void reload(const DigitalConfig &c);
  Prepared compute(bool coarse);
  Captured capture(bool raw);
  // State readback (same packing as the RTL ports)
  std::array<int32_t, 8> weight{};
  std::array<uint16_t, 4> lfsr{};
  std::array<uint16_t, 4> mux_pipe{}; // generator-2 pipeline (bit i = stage i)
  uint64_t history = 0; // bit 0 newest, 62 bits
  std::array<int32_t, 4> sums{};
  uint32_t samples = 0;
  uint32_t acquisitions = 0, accepted = 0; // all / non-probe captures (16-bit, wrapping)
  bool probe = false, probe_sign = false;  // set by compute(), used by capture()
  bool fault = false, saturation = false;
  int trim = 0;
  uint32_t fast_features = 0;
  int32_t fast_saved = 0;
  DigitalConfig cfg;
  uint64_t sr_state = 0x9e3779b97f4a7c15ull; // slow_stochastic_round source (splitmix64)
  double sr_uniform() {
    uint64_t z = (sr_state += 0x9e3779b97f4a7c15ull);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull; z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return double((z ^ (z >> 31)) >> 11) * 0x1.0p-53;
  }
  static uint16_t advance(uint16_t s) {
    return uint16_t((s << 1) | (((s >> 15) ^ (s >> 13) ^ (s >> 12) ^ (s >> 10)) & 1));
  }
};

// rtl/digital/rng_health.sv (rtl/v4/raw_health.sv with programmable cutoffs).
struct RawHealth {
  int run_limit = 64, window = 1024, min_ones = 256, max_ones = 768;
  bool agree_enable = false; int max_agree = 640;   // rev 10 adjacent-agreement test
  void configure(int rct, int apt_max) { run_limit = rct; max_ones = apt_max; min_ones = window - apt_max; }
  void configure_agreement(bool enable, int max) { agree_enable = enable; max_agree = max; }
  bool previous = false, seen = false, fault = false, agree_fault = false;
  int run_length = 0, position = 0, ones = 0, agree = 0;
  void reset() { const int r = run_limit, lo = min_ones, hi = max_ones, ma = max_agree; const bool ae = agree_enable;
                 *this = RawHealth{}; run_limit = r; min_ones = lo; max_ones = hi; max_agree = ma; agree_enable = ae; }
  void sample(bool bit);
};

// Calibrated analogue abstraction of CHAOTIC_RNG_ANALOG (units: volts, codes).
struct AnalogCalibration {
  std::string source = "assumed"; // or calibration JSON path
  double code_volts = 0.002;       // comparator-input volts per DAC code
  double comparator_offset_codes = 0, epsilon_codes_per_volt = 0;
  double coarse_offset_v = 0;
  // Physical fold polarity: the update tails follow the coarse decision q, so
  // the fold drive is (q ? x : -x), not |x|. Identical unless the coarse
  // comparator errs (coarse_offset_v). Off by default (calibrated behaviour).
  bool fold_uses_q = false;
  double raw_memory_codes = 0;   // threshold shift per previous raw (bipolar)
  // Effective one-iteration state map, seen at the next coarse comparison:
  //   w = map_offset - slope*|x| - curvature*x^2 + raw_shift*(2r-1)
  //   x[n+1] = share*w + (1-share)*x[n]
  double map_offset = 0.1, slope = 1.8, curvature = 0, raw_shift = 0, share = 1;
  double range = 0.6; // |x| beyond this is a physical escape fault
  // Study-only DAC application (not in the RTL or the macro):
  //   0 rounded code (implementation);
  //   1 full Q8 correction, combined/256: the limit of a stream-driven one-code
  //     dither unit averaged by the latch within the entropy aperture;
  //   2 per-acquisition stochastic rounding, floor + Bernoulli(fraction).
  int dac_fraction = 0;
  // Clocks after the tails enable before the latch rails are valid at the
  // synchronisers (coarse and entropy decisions). Only self-timed EVAL
  // (CONTROL bit 9) depends on them. GF180, typical: 3 and 6 (co-simulation).
  int coarse_latch_clocks = 0, entropy_latch_clocks = 0;
  // Study-only DAC non-idealities (the implementation DAC is ideal):
  //   dac_lsb_codes      the DAC resolves only multiples of k codes (coarser LSB,
  //                      same range; the arithmetic keeps 1-code resolution);
  //   dac_mismatch_sigma relative per-unit current sigma of the 9-bit binary DAC
  //                      (511 units + fixed, offset binary 256 + code); one sampled
  //                      instance per run, seeded by dac_mismatch_seed + physics seed.
  //   dac_segment_bits   top M bits thermometer-coded (2^M - 1 equal segments).
  //   With dac_lsb_codes = k (a power of two) the mismatch DAC has 9 - log2(k) bits
  //   of k-code units over the same +/-256-code span.
  int dac_lsb_codes = 1, dac_segment_bits = 0;
  double dac_mismatch_sigma = 0;
  uint64_t dac_mismatch_seed = 1;
  double preset_v = 0.0998; // INIT preset, VRP-VRN
};

struct ImplConfig {
  DigitalConfig digital;
  AnalogCalibration analog;
  Config physics;          // scenario, noise law, theta/beta/drift, seed, samples
  int quantized_disturbance = 1; // Q8-code disturbance, identical to the co-sim wrapper
  std::string vectors;     // optional digital_reference.py vector file to check
};
ImplConfig read_impl_config(const std::string &path);
std::string canonical(const ImplConfig &c);

// Integer disturbance law shared with cosim/rtl/disturbance.sv (Q8 codes).
struct DisturbanceQ8 {
  int32_t theta0 = 0, theta1 = 0, theta2 = 0, thetaq = 0;
  std::array<int32_t, 4> beta{};
  static DisturbanceQ8 from(const Config &p, double code_volts);
  int32_t deterministic(const History &h, bool q) const;
};
int32_t to_q8(double volts, double code_volts);

struct ImplRow {
  uint64_t n = 0, cycle = 0;
  double x = 0, xnext = 0, noise_v = 0, drift_v = 0, p = .5, h = 1, minh = 1;
  int q = 0, raw = -1, code = 0, eligible = 0, valid = 0, fault = 0, train = 0;
  int out = -1, probe = 0; // output-stream bit (CONTROL 11:10); noise-monitor probe
  int32_t combined = 0, dist_q8 = 0, noise_q8 = 0;
  double det_codes = 0, ideal_q8 = 0;
  std::array<int32_t, 8> weights{};
  std::array<uint16_t, 4> lfsr{};
};

struct ImplRun {
  ImplConfig c;
  DigitalCorrection digital;
  RawHealth health;
  History physics_history; // disturbance-law features (study convention)
  Noise noise;
  double x = 0, x_prev = 0, x_hs = 0; // x_hs: buffer-input (HS) node, last bank read
  uint64_t cycle = 0;
  bool first_fold = true;            // next fold is the first after INIT
  int coarse_run = 0, escapes = 0;   // coarse run-length monitor
  bool coarse_seen = false, last_q = false, chaos_fault = false, reinit = false;
  int probe_count = 0, probe_plus = 0, probe_minus = 0, noise_last = 0;
  bool noise_fault = false;
  std::vector<double> dac_table; // applied codes indexed by DAC step (mismatch study)
  bool halted = false, escape = false;
  std::vector<ImplRow> rows;
  explicit ImplRun(const ImplConfig &cfg);
  int iteration_cycles(const Prepared &p) const;
  void execute();
};
void write_impl_results(const ImplRun &r, const std::string &prefix);
// Co-simulation stimulus: SPI register writes, Q8 disturbance parameters and
// the per-acquisition Q8 drift+noise stream (decision independent).
void export_cosim(const ImplConfig &c, const std::string &prefix);
int check_vectors(const std::string &path, std::string &report);

} // namespace rng::impl
