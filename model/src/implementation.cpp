#include "implementation.h"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <random>
#include <sstream>
#include <stdexcept>

namespace rng::impl {
namespace {
// Floor division by 2^s (Verilog >>> on a signed value).
int64_t asr(int64_t v, int s) { return v >= 0 ? (v >> s) : -((-v + (int64_t(1) << s) - 1) >> s); }
int first_index(int k) { return k == 0 ? 2 : k == 1 ? 6 : k == 2 ? 14 : 30; }
int bipolar(bool b) { return b ? 1 : -1; }
bool hbit(uint64_t h, int i) { return (h >> i) & 1; }
std::string strip(std::string s) {
  auto a = s.find_first_not_of(" \t\r\n\"'");
  if (a == s.npos) return {};
  auto b = s.find_last_not_of(" \t\r\n\"'");
  return s.substr(a, b - a + 1);
}
std::vector<double> list(std::string v, size_t n, const std::string &key) {
  for (char &ch : v)
    if (ch == '[' || ch == ']' || ch == ',') ch = ' ';
  std::istringstream in(v);
  std::vector<double> out;
  double x;
  while (in >> x) out.push_back(x);
  if (out.size() != n) throw std::runtime_error(key + " requires " + std::to_string(n) + " values");
  return out;
}
double entropy(double p) {
  return p <= 0 || p >= 1 ? 0 : -p * std::log2(p) - (1 - p) * std::log2(1 - p);
}
} // namespace

// ------------------------------------------------------------- configuration
bool DigitalConfig::valid(std::string *why) const {
  auto bad = [&](const char *m) { if (why) *why = m; return false; };
  if (control >> 23) return bad("control high bits");
  if (generator() == 3) return bad("sc generator");
  if (out_select() == 3) return bad("output select");
  if (no_map() && out_select() != 0) return bad("no-map has no coarse bit");
  if (fast_step < 0 || fast_step > 255 || slow_step < 0 || slow_step > 255) return bad("step");
  if (window_log2 < 5 || window_log2 > 12) return bad("window");
  if (train_samples < 0 || train_samples > 65535) return bad("train");
  if (eval < 8 || eval > 65535 || settle < 1 || settle > 65535 || update < 1 ||
      update > 65535 || preset < 1 || preset > 65535) return bad("timing");
  for (auto s : seeds) if (s == 0) return bad("zero seed");
  if (tails > 0xffffff) return bad("tail word");
  for (int k = 0; k < 4; ++k) if (tail(k) == 0) return bad("tail code all off");
  if (calc_cycles < 0 || calc_cycles > 65535) return bad("calc cycles");
  if (coarse_limit < 0 || coarse_limit == 1 || coarse_limit > 127) return bad("coarse run limit");
  if (rct < 2 || rct > 127 || apt_max < 513 || apt_max > 1023) return bad("health cutoffs");
  if (monitor > 0x3fffff || probe_log2() < 2 || probe_delta() == 0 || probe_pairs_log2() < 1 ||
      probe_pairs_log2() > 10 || probe_lo() > probe_hi()) return bad("noise monitor");
  if (timer > 0x1f) return bad("fold one-shot word");
  if (agree > 0x7ff || agree_max() < 513) return bad("agreement test word");
  if (mu > 0x1fff) return bad("mu control word");
  if (ctrim > 0xffff || coarse_cal_log2() > 8 || coarse_trim_code() < -256 || coarse_trim_code() > 255)
    return bad("coarse trim word");
  if (peak > 0x7ffff || peak_code(0) == -128 || peak_code(1) == -128) return bad("peak trim word");
  if ((peak_calibrate() || mu_calibrate()) && (control & (1u << 12))) return bad("calibration with the no-map baseline");
  if (targets > 0xffffff || fold_cal_log2() > 8) return bad("calibration target word");
  if (peak_b1 > 0xffff || (peak_b1 & 0xff) == 0x80 || ((peak_b1 >> 8) & 0xff) == 0x80) return bad("peak trim word (bank 1)");
  for (int k = 0; k < 8; ++k)
    if (std::abs(weights[k]) > BOUND[k]) return bad("coefficient bound");
  return true;
}
std::array<uint32_t, DigitalConfig::WORDS> DigitalConfig::words() const {
  std::array<uint32_t, WORDS> w{};
  w[0] = control; w[1] = fast_step; w[2] = slow_step; w[3] = window_log2; w[4] = train_samples;
  for (int k = 0; k < 4; ++k) w[5 + k] = seeds[k];
  w[9] = eval; w[10] = settle; w[11] = update; w[12] = preset;
  w[13] = tails; w[14] = uint32_t(calc_cycles) | (uint32_t(coarse_limit) << 16);
  w[15] = uint32_t(rct) | (uint32_t(apt_max) << 7);
  for (int k = 0; k < 8; ++k) w[16 + k] = uint32_t(weights[k]) & 0xffff;
  w[24] = monitor; w[25] = timer; w[26] = agree; w[27] = mu; w[28] = ctrim;
  w[29] = peak; w[30] = targets; w[31] = peak_b1;
  return w;
}
DigitalConfig DigitalConfig::from_words(const std::array<uint32_t, WORDS> &w) {
  DigitalConfig c;
  c.control = w[0]; c.fast_step = int(w[1]); c.slow_step = int(w[2]);
  c.window_log2 = int(w[3]); c.train_samples = int(w[4]);
  for (int k = 0; k < 4; ++k) c.seeds[k] = uint16_t(w[5 + k]);
  c.eval = int(w[9]); c.settle = int(w[10]); c.update = int(w[11]); c.preset = int(w[12]);
  c.tails = w[13]; c.calc_cycles = int(w[14] & 0xffff); c.coarse_limit = int((w[14] >> 16) & 127);
  c.rct = int(w[15] & 127); c.apt_max = int((w[15] >> 7) & 1023);
  for (int k = 0; k < 8; ++k) c.weights[k] = int16_t(w[16 + k] & 0xffff);
  c.monitor = w[24]; c.timer = w[25]; c.agree = w[26]; c.mu = w[27]; c.ctrim = w[28];
  c.peak = w[29]; c.targets = w[30]; c.peak_b1 = w[31];
  return c;
}

// ------------------------------------------------------- digital_correction
void DigitalCorrection::reload(const DigitalConfig &c) {
  cfg = c;
  for (int k = 0; k < 8; ++k) weight[k] = c.weights[k];
  for (int k = 0; k < 4; ++k) {
    lfsr[k] = c.seeds[k];
    sums[k] = 4 << k; // reset history is Boolean one (bipolar +1), as rng::History
  }
  history = (uint64_t(1) << 62) - 1; samples = 0; fault = saturation = false; trim = 0;
  fast_features = 0; fast_saved = 0;
  acquisitions = accepted = 0; probe = probe_sign = false;
}

Prepared DigitalCorrection::compute(bool coarse) {
  Prepared p;
  if (fault) throw std::logic_error("compute after fault");
  const int mode = cfg.mode();
  {
    const bool learning = samples < uint32_t(cfg.train_samples) &&
                          ((mode != 0 && (cfg.control & 8)) || (mode >= 2 && (cfg.control & 16)));
    const bool warmed = samples >= uint32_t(mode >= 2 ? 62 : 2);
    const uint32_t mask = (1u << cfg.probe_log2()) - 1;
    probe = cfg.noise_monitor() && !learning && warmed && (acquisitions & mask) == mask;
    probe_sign = (acquisitions >> cfg.probe_log2()) & 1;
    p.probe = probe; p.probe_sign = probe_sign;
  }
  auto w = [&](int k) { return int64_t(weight[k]); };
  int64_t fast = w(0) + (hbit(history, 0) ? w(1) : -w(1)) + (hbit(history, 1) ? w(2) : -w(2)) +
                 (coarse ? w(3) : -w(3));
  fast_features = (uint32_t(coarse) << 3) | (uint32_t(hbit(history, 1)) << 2) |
                  (uint32_t(hbit(history, 0)) << 1) | 1u;
  fast_saved = int32_t(fast);
  int64_t combined;
  if (mode < 2) {
    combined = mode == 0 ? 0 : fast;
    p.cycles = 1; p.engine = 0;
  } else if (mode == 2) {
    combined = fast;
    for (int lane = 0; lane < 4; ++lane)
      combined += asr(int64_t(int32_t(w(4 + lane) * sums[lane])), 2 + lane);
    p.cycles = 5; p.engine = 4;
  } else {
    const int n = 1 << cfg.window_log2;
    int64_t acc = 0;
    // Buffered MUX chain: one clock per stage; the output is stage 15.
    auto mux_tick = [&](int k) {
      const uint32_t code = uint32_t(std::min<int64_t>(65535, 32768 + 2 * w(k + 4)));
      const uint16_t old = mux_pipe[k], s = lfsr[k];
      uint16_t now = 0;
      for (int i = 0; i < 16; ++i) {
        const bool u = (s >> (15 - i)) & 1;
        const bool in = i ? (old >> (i - 1)) & 1 : false;
        now |= uint16_t((u ? (code >> i) & 1 : in) << i);
      }
      mux_pipe[k] = now;
      return bool(now >> 15);
    };
    if (cfg.generator() == 2) // fill the 16-stage pipeline before counting
      for (int p = 0; p < 16; ++p)
        for (int k = 0; k < 4; ++k) { mux_tick(k); lfsr[k] = advance(lfsr[k]); }
    for (int tick = 0; tick < n; ++tick) {
      for (int k = 0; k < 4; ++k) {
        int64_t threshold = 32768 + 2 * w(k + 4);
        bool cb;
        if (cfg.generator() == 2) cb = mux_tick(k);
        else if (cfg.generator() == 1) {
          const uint32_t code = uint32_t(std::min<int64_t>(65535, threshold));
          bool chain = false;
          for (int i = 0; i < 16; ++i) if ((lfsr[k] >> i) & 1) chain = (code >> i) & 1;
          cb = chain;
        } else cb = int64_t(lfsr[k]) < threshold;
        int idx = first_index(k) + (tick & ((1 << (k + 2)) - 1));
        bool product = !(cb ^ hbit(history, idx));
        acc += product ? 1 : -1;
      }
      for (int k = 0; k < 4; ++k) lfsr[k] = advance(lfsr[k]);
    }
    combined = fast + asr(acc * 16384, cfg.window_log2);
    p.cycles = n + 1 + (cfg.generator() == 2 ? 16 : 0);
    p.engine = p.cycles - 1;
  }
  // Exact real-valued correction (no shift truncation, no stochastic error),
  // matching the study's ScResult::ideal. Not part of the RTL datapath.
  p.ideal = 0;
  if (mode >= 1) p.ideal = double(fast);
  if (mode >= 2)
    for (int lane = 0; lane < 4; ++lane)
      p.ideal += double(w(4 + lane)) * double(sums[lane]) / double(4 << lane);
  int64_t rounded = combined >= 0 ? (combined + 128) >> 8 : -((-combined + 128) >> 8);
  p.combined = int32_t(combined);
  const bool over = rounded > 200 || rounded < -200;
  if (over && !cfg.hold_on_saturation()) {
    p.fault = true;
    fault = saturation = true;
    trim = 0;
  } else {
    if (over) saturation = true;
    int code = int(std::clamp<int64_t>(rounded, -200, 200));
    if (probe) code = std::clamp(code + (probe_sign ? cfg.probe_delta() : -cfg.probe_delta()), -200, 200);
    trim = code;
  }
  p.code = trim;
  return p;
}

Captured DigitalCorrection::capture(bool raw) {
  Captured r;
  const int mode = cfg.mode();
  const bool fast_on = mode != 0 && (cfg.control & 8);
  const bool slow_on = mode >= 2 && (cfg.control & 16);
  const bool training = samples < uint32_t(cfg.train_samples);
  r.learning = training && (fast_on || slow_on);
  bool warmed = samples >= uint32_t(mode >= 2 ? 62 : 2);
  acquisitions = (acquisitions + 1) & 0xffff;
  if (probe) { // noise-monitor probe: no output, history, learning or sample count
    r.probe = true;
    return r;
  }
  r.eligible = !r.learning && warmed;
  r.trained = !r.learning;
  const bool coarse = (fast_features >> 3) & 1;
  r.out = cfg.out_select() == 1 ? coarse : cfg.out_select() == 2 ? (raw != coarse) : raw;
  const int bg = cfg.background_log2();
  const bool background = bg != 0 && !training && (accepted & ((1u << bg) - 1)) == 0;
  accepted = (accepted + 1) & 0xffff;
  std::array<int64_t, 8> learned{};
  for (int k = 0; k < 8; ++k) {
    if (k < 4) {
      bool feature = (fast_features >> k) & 1;
      learned[k] = int64_t(weight[k]) + (raw == feature ? cfg.fast_step : -cfg.fast_step);
    } else {
      // Rounded to nearest, ties away from zero (rtl round_shift).
      int64_t num = int64_t(cfg.slow_step) * sums[k - 4], len = int64_t(1) << (k - 2);
      int64_t v = num >= 0 ? (num + len / 2) / len : -((-num + len / 2) / len);
      if (cfg.slow_stochastic_round) {
        const int64_t mag = num >= 0 ? num : -num;
        int64_t m = mag / len;
        if (sr_uniform() * double(len) < double(mag % len)) ++m;
        v = num >= 0 ? m : -m;
      }
      learned[k] = (raw ? v : -v) + weight[k];
    }
  }
  if (samples != 0xffff) ++samples;
  // Rolling sums use the history before the new sample is shifted in.
  const int lo[4] = {1, 5, 13, 29}, hi[4] = {5, 13, 29, 61};
  for (int j = 0; j < 4; ++j)
    sums[j] += bipolar(hbit(history, lo[j])) - bipolar(hbit(history, hi[j]));
  history = ((history << 1) | uint64_t(raw)) & ((uint64_t(1) << 62) - 1);
  for (int k = 0; k < 8; ++k) {
    if (!((r.learning || background) && ((k < 4 && fast_on) || (k >= 4 && slow_on)))) continue;
    const int64_t bound = DigitalConfig::BOUND[k];
    const bool hold = cfg.hold_on_saturation();
    if (learned[k] > bound) { weight[k] = int32_t(bound); saturation = r.saturation = true; if (!hold) fault = true; }
    else if (learned[k] < -bound) { weight[k] = int32_t(-bound); saturation = r.saturation = true; if (!hold) fault = true; }
    else weight[k] = int32_t(learned[k]);
  }
  return r;
}

void RawHealth::sample(bool bit) {
  int run_next = (!seen || bit != previous) ? 1 : run_length + 1;
  int ones_next = ones + int(bit);
  int agree_next = agree + int(seen && bit == previous);
  previous = bit; seen = true;
  run_length = std::min(run_next, run_limit);
  if (run_next >= run_limit) fault = true;
  if (position == window - 1) {
    if (ones_next < min_ones || ones_next > max_ones) fault = true;
    if (agree_enable && (agree_next < window - max_agree || agree_next > max_agree)) fault = agree_fault = true;
    ones = 0; agree = 0; position = 0;
  } else { ones = ones_next; agree = agree_next; ++position; }
}

// ------------------------------------------------------------- disturbance
int32_t to_q8(double volts, double code_volts) {
  return int32_t(std::llround(volts / code_volts * 256.0));
}
DisturbanceQ8 DisturbanceQ8::from(const Config &p, double cv) {
  DisturbanceQ8 d;
  d.theta0 = to_q8(p.theta0, cv); d.theta1 = to_q8(p.theta1, cv);
  d.theta2 = to_q8(p.theta2, cv); d.thetaq = to_q8(p.thetaq, cv);
  for (int j = 0; j < 4; ++j) d.beta[j] = to_q8(p.beta[j], cv);
  return d;
}
int32_t DisturbanceQ8::deterministic(const History &h, bool q) const {
  int64_t v = theta0 + theta1 * h.at(1) + theta2 * h.at(2) + thetaq * (q ? 1 : -1);
  const int shift[4] = {2, 3, 4, 5};
  for (int j = 0; j < 4; ++j) v += asr(int64_t(beta[j]) * h.sums[j], shift[j]);
  return int32_t(v);
}

// ----------------------------------------------------------------- config IO
ImplConfig read_impl_config(const std::string &path) {
  ImplConfig c;
  std::ifstream in(path);
  if (!in) throw std::runtime_error("cannot read " + path);
  std::string line, physics;
  auto &d = c.digital;
  auto &a = c.analog;
  d.control = 0x23 | 0x18; // run, feedback, fast+slow adaptation; mode set below
  int mode = 1;
  bool production = true;
  while (std::getline(in, line)) {
    auto raw = line;
    line = line.substr(0, line.find('#'));
    if (strip(line).empty()) continue;
    auto colon = line.find(':');
    if (colon == line.npos) throw std::runtime_error("expected flat YAML: " + raw);
    auto k = strip(line.substr(0, colon)), v = strip(line.substr(colon + 1));
    auto num = [&] { return std::stod(v); };
    auto flag = [&] {
      if (v != "true" && v != "false") throw std::runtime_error(k + " expects boolean");
      return v == "true";
    };
    if (k == "mode") mode = int(num());
    else if (k == "adapt_fast") d.control = flag() ? d.control | 8 : d.control & ~8u;
    else if (k == "adapt_slow") d.control = flag() ? d.control | 16 : d.control & ~16u;
    else if (k == "production") production = flag();
    else if (k == "fast_step") d.fast_step = int(num());
    else if (k == "slow_step") d.slow_step = int(num());
    else if (k == "window_log2") d.window_log2 = int(num());
    else if (k == "train_samples") d.train_samples = int(num());
    else if (k == "eval_cycles") d.eval = int(num());
    else if (k == "settle_cycles") d.settle = int(num());
    else if (k == "update_cycles") d.update = int(num());
    else if (k == "preset_cycles") d.preset = int(num());
    else if (k == "lfsr_seeds") {
      auto s = list(v, 4, k);
      for (int j = 0; j < 4; ++j) d.seeds[j] = uint16_t(s[j]);
    } else if (k == "fast_weights" || k == "slow_weights") {
      auto s = list(v, 4, k);
      for (int j = 0; j < 4; ++j) d.weights[(k == "fast_weights" ? 0 : 4) + j] = int32_t(s[j]);
    } else if (k == "code_volts") a.code_volts = num();
    else if (k == "comparator_offset_codes") a.comparator_offset_codes = num();
    else if (k == "epsilon_codes_per_volt") a.epsilon_codes_per_volt = num();
    else if (k == "coarse_offset_v") a.coarse_offset_v = num();
    else if (k == "fold_uses_q") a.fold_uses_q = flag();
    else if (k == "slow_stochastic_round") d.slow_stochastic_round = flag();
    else if (k == "dac_fraction") a.dac_fraction = int(num());
    else if (k == "coarse_latch_clocks") a.coarse_latch_clocks = int(num());
    else if (k == "entropy_latch_clocks") a.entropy_latch_clocks = int(num());
    else if (k == "dac_lsb_codes") a.dac_lsb_codes = int(num());
    else if (k == "dac_segment_bits") a.dac_segment_bits = int(num());
    else if (k == "dac_mismatch_sigma") a.dac_mismatch_sigma = num();
    else if (k == "dac_mismatch_seed") a.dac_mismatch_seed = uint64_t(num());
    else if (k == "self_timed") d.control = flag() ? d.control | 0x200 : d.control & ~0x200u;
    else if (k == "sc_generator") d.control = (d.control & ~0x180u) | (uint32_t(num()) & 3) << 7;
    else if (k == "raw_memory_codes") a.raw_memory_codes = num();
    // Revision-8 registers (docs/AUDIT_2026-11.md).
    else if (k == "first_fold") {
      if (v != "default" && v != "balanced") throw std::runtime_error("first_fold: default | balanced");
      d.tails = (d.tails & 0x03ffffu) | (v == "balanced" ? 0x12u : (d.tails >> 12) & 63u) << 18;
    } else if (k == "tail_codes") d.tails = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "calc_cycles") d.calc_cycles = int(num());
    else if (k == "coarse_run_limit") d.coarse_limit = int(num());
    else if (k == "rct_cutoff") d.rct = int(num());
    else if (k == "apt_max_ones") d.apt_max = int(num());
    else if (k == "monitor_word") d.monitor = uint32_t(std::stoul(v, nullptr, 0));
    // Revision 9: fold one-shot (word 25).
    else if (k == "fold_timer") d.timer = flag() ? d.timer | 1u : d.timer & ~1u;
    else if (k == "timer_trim") d.timer = (d.timer & 0x11u) | (uint32_t(num()) & 7u) << 1;
    // Revision 10: comparator power gate (analogue only) and adjacent-agreement test (word 26).
    else if (k == "timer_power_gate") d.timer = flag() ? d.timer | 0x10u : d.timer & ~0x10u;
    else if (k == "agreement_test") d.agree = flag() ? d.agree | 0x400u : d.agree & ~0x400u;
    else if (k == "agreement_max") d.agree = (d.agree & 0x400u) | (uint32_t(num()) & 0x3ffu);
    // Revision 12: mu control (word 27, analogue only; the profile must match it).
    else if (k == "mu_word") d.mu = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "fold_fine") d.mu = (d.mu & ~31u) | (uint32_t(num()) & 31u);
    else if (k == "steer_code") d.mu = (d.mu & ~(31u << 5)) | (uint32_t(num()) & 31u) << 5;
    else if (k == "steer_enable") d.mu = flag() ? d.mu | 0x400u : d.mu & ~0x400u;
    else if (k == "bias_select") d.mu = flag() ? d.mu | 0x800u : d.mu & ~0x800u;
    else if (k == "ref_select") d.mu = flag() ? d.mu | 0x1000u : d.mu & ~0x1000u;
    // Revision 12: coarse-offset trim (word 28; analogue only, the profile must match it).
    else if (k == "ctrim_word") d.ctrim = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "peak_word") d.peak = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "targets_word") d.targets = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "peak_b1_word") d.peak_b1 = uint32_t(std::stoul(v, nullptr, 0));
    else if (k == "output_select") d.control = (d.control & ~0xc00u) | (uint32_t(num()) & 3) << 10;
    else if (k == "background_log2") d.control = (d.control & ~(15u << 19)) | (uint32_t(num()) & 15) << 19;
    else if (k == "no_map") d.control = flag() ? d.control | (1u << 12) : d.control & ~(1u << 12);
    else if (k == "slow_overlap") d.control = flag() ? d.control | (1u << 13) : d.control & ~(1u << 13);
    else if (k == "health_after_training") d.control = flag() ? d.control | (1u << 14) : d.control & ~(1u << 14);
    else if (k == "hold_on_saturation") d.control = flag() ? d.control | (1u << 16) : d.control & ~(1u << 16);
    else if (k == "auto_reinit") d.control = flag() ? d.control | (1u << 17) : d.control & ~(1u << 17);
    else if (k == "noise_monitor") d.control = flag() ? d.control | (1u << 18) : d.control & ~(1u << 18);
    else if (k == "map_offset") a.map_offset = num();
    else if (k == "map_slope") a.slope = num();
    else if (k == "map_curvature") a.curvature = num();
    else if (k == "map_raw_shift") a.raw_shift = num();
    else if (k == "map_share") a.share = num();
    else if (k == "state_range") a.range = num();
    else if (k == "preset_v") a.preset_v = num();
    else if (k == "calibration") a.source = v;
    else if (k == "quantized_disturbance") c.quantized_disturbance = flag();
    else if (k == "vectors") c.vectors = v;
    else physics += raw + "\n";
  }
  if (mode < 0 || mode > 3) throw std::runtime_error("mode must be 0..3");
  d.control = (d.control & ~0x60u) | (uint32_t(mode) << 5);
  d.control = production ? d.control | 4 : d.control & ~4u;
  c.physics = read_config_text(physics);
  std::string why;
  if (!d.valid(&why)) throw std::runtime_error("invalid digital configuration: " + why);
  if (a.code_volts <= 0 || a.share <= 0 || a.share > 1 || a.range <= 0)
    throw std::runtime_error("invalid analogue calibration");
  return c;
}

std::string canonical(const ImplConfig &c) {
  std::ostringstream o;
  o << std::setprecision(17) << "# implementation twin\n";
  auto w = c.digital.words();
  o << "config_words: [";
  for (int i = 0; i < 25; ++i) o << (i ? ", " : "") << w[i];
  o << "]\nmode: " << c.digital.mode() << "\ncode_volts: " << c.analog.code_volts
    << "\ncomparator_offset_codes: " << c.analog.comparator_offset_codes
    << "\nepsilon_codes_per_volt: " << c.analog.epsilon_codes_per_volt
    << "\ncoarse_offset_v: " << c.analog.coarse_offset_v
    << (c.analog.fold_uses_q ? "\nfold_uses_q: 1" : "")
    << "\nraw_memory_codes: " << c.analog.raw_memory_codes
    << "\nmap_offset: " << c.analog.map_offset << "\nmap_slope: " << c.analog.slope
    << "\nmap_curvature: " << c.analog.curvature << "\nmap_raw_shift: " << c.analog.raw_shift
    << "\nmap_share: " << c.analog.share << "\nstate_range: " << c.analog.range
    << "\npreset_v: " << c.analog.preset_v
    << "\ncalibration: \"" << c.analog.source << "\"\nquantized_disturbance: "
    << (c.quantized_disturbance ? "true" : "false") << "\n";
  o << rng::canonical(c.physics);
  return o.str();
}

// ------------------------------------------------------------ closed loop
ImplRun::ImplRun(const ImplConfig &cfg)
    : c(cfg), digital(cfg.digital), noise(cfg.physics) {
  // INIT presets both banks to VRP-VRN; routing shares charge with the
  // buffer inputs, which start at zero differential.
  x = c.analog.share * c.analog.preset_v;
  x_hs = x;
  // The calibration covers the revision-7 tail codes. A balanced (M/M) first
  // fold has zero differential drive: the first state is the decayed preset.
  const auto &d = c.digital;
  if (d.tail(0) != 0x21 || d.tail(1) != 0x12 || d.tail(2) != 0x21 || (d.tail(3) != 0x21 && d.tail(3) != 0x12))
    throw std::runtime_error("twin calibration covers the rev-7 tail codes and a balanced first fold only");
  if (c.analog.dac_mismatch_sigma > 0) {
    std::mt19937_64 g(c.analog.dac_mismatch_seed * 0x9e3779b97f4a7c15ull + c.physics.seed);
    std::normal_distribution<double> n(0, 1);
    const int k = c.analog.dac_lsb_codes;
    int nb = 9;
    for (int v = k; v > 1; v >>= 1) --nb;
    if ((1 << (9 - nb)) != k) throw std::runtime_error("dac_lsb_codes must be a power of two");
    const int seg = c.analog.dac_segment_bits, lb = nb - seg;
    if (seg < 0 || seg > nb) throw std::runtime_error("dac_segment_bits");
    auto unit = [&] { return 1 + c.analog.dac_mismatch_sigma * n(g); };
    std::vector<double> bit(lb, 0), segment((1 << seg) - 1, 0);
    for (int b = 0; b < lb; ++b) for (int u = 0; u < (1 << b); ++u) bit[b] += unit();
    for (auto &s : segment) for (int u = 0; u < (1 << lb); ++u) s += unit();
    const double fixed = unit();
    const int steps = 1 << nb;
    dac_table.resize(steps);
    for (int off = 0; off < steps; ++off) {
      double ln = 0, lp = fixed;
      for (int b = 0; b < lb; ++b) ((off >> b) & 1 ? ln : lp) += bit[b];
      const int top = off >> lb; // thermometer: segments [0, top) to LN
      for (int s = 0; s < int(segment.size()); ++s) (s < top ? ln : lp) += segment[s];
      dac_table[off] = k * (ln - lp) / 2; // ideal: k*(off - steps/2) codes
    }
  }
}

int ImplRun::iteration_cycles(const Prepared &p) const {
  const auto &d = c.digital;
  // CALC_WAIT: the slow engine runs inside it (default), or from E_CAPTURE+1
  // (overlap), pausing in the coarse aperture and the fold. A = engine steps
  // available before CALC_START; the engine also steps in CALC_START itself.
  int calc = p.cycles;
  if (d.overlap()) {
    const int available = d.no_map() ? d.preset + 4 : d.preset + d.settle + 7;
    // Revision 11 (pipelined engine and finish): the finished code is ready 4
    // non-quiet clocks after the engine's last step; the pipeline, like the
    // engine, holds in the quiet apertures, and every clock from CALC_START on
    // is non-quiet.
    calc = std::max(1, p.engine + 4 - available);
  }
  calc = std::max(calc, d.calc_cycles);
  const int entropy = d.eval_clocks(c.analog.entropy_latch_clocks);
  if (d.no_map()) return 8 + d.settle + entropy + d.preset + calc;
  return 11 + 2 * d.settle + d.eval_clocks(c.analog.coarse_latch_clocks) + entropy + d.preset +
         d.update + calc;
}

void ImplRun::execute() {
  const auto &a = c.analog;
  const auto &d = c.digital;
  const double cv = a.code_volts;
  const auto dist = DisturbanceQ8::from(c.physics, cv);
  const int mode = d.mode();
  health.configure(d.rct, d.apt_max);
  health.configure_agreement(d.agree_enable(), d.agree_max());
  cycle = d.preset; // INIT
  // rng_sequencer captures only when the synchronised rails are valid and stable
  // (2-FF synchroniser + previous-sample check): 3 clocks after they become
  // valid, `latch` clocks into EVAL. A latch slower than EVAL - 3 clocks, fixed
  // or self-timed (EVAL is then the timeout), halts the sequencer at the first
  // capture and no acquisition is recorded (as rng_impl_sc / the RTL).
  const int latch = d.no_map() ? a.entropy_latch_clocks : std::max(a.coarse_latch_clocks, a.entropy_latch_clocks);
  if (d.eval < 3 + latch) { halted = true; return; }
  int previous_raw = 0;
  for (uint64_t n = 0; n < uint64_t(c.physics.samples) && !halted; ++n) {
    ImplRow r;
    r.n = n;
    r.x = x;
    // No-map: no coarse comparison; the sequencer's coarse register keeps its
    // reload value (0).
    r.q = d.no_map() ? 0 : (x + a.coarse_offset_v) > 0;
    if (!d.no_map() && d.coarse_limit) { // rng_sequencer coarse run monitor, at C_CAPTURE
      const int next_run = (coarse_seen && bool(r.q) == last_q) ? coarse_run + 1 : 1;
      if (next_run >= d.coarse_limit) {
        chaos_fault = true; coarse_seen = false; coarse_run = 0;
        escapes = std::min(escapes + 1, 255);
        if (d.auto_reinit()) reinit = true;
      } else { coarse_seen = true; coarse_run = next_run; }
    }
    last_q = r.q;
    auto prepared = digital.compute(r.q);
    r.combined = prepared.combined;
    r.ideal_q8 = prepared.ideal;
    r.code = prepared.code;
    r.probe = prepared.probe;
    r.train = digital.samples < uint32_t(d.train_samples) &&
              ((mode != 0 && (d.control & 8)) || (mode >= 2 && (d.control & 16)));
    if (prepared.fault) {
      // Sequencer halts before the entropy aperture; the DAC is never enabled.
      r.fault = 1;
      halted = true;
      r.cycle = cycle;
      rows.push_back(r);
      break;
    }
    double applied = mode == 0 ? 0 : prepared.code;
    if (mode != 0 && a.dac_lsb_codes > 1) {
      const double k = a.dac_lsb_codes, v = prepared.combined / 256.0 / k;
      applied = k * (v >= 0 ? std::floor(v + .5) : -std::floor(-v + .5));
      applied = std::clamp(applied, -256.0, 255.0);
    }
    if (mode != 0 && !dac_table.empty())
      applied = dac_table[std::clamp(int(std::lround(applied)) / a.dac_lsb_codes + int(dac_table.size()) / 2,
                                     0, int(dac_table.size()) - 1)];
    if (mode != 0 && a.dac_fraction == 1) applied = prepared.combined / 256.0;
    if (mode != 0 && a.dac_fraction == 2) {
      const double lo = std::floor(prepared.combined / 256.0);
      applied = lo + (digital.sr_uniform() < prepared.combined / 256.0 - lo ? 1 : 0);
    }
    r.drift_v = noise.drift();
    int32_t det_q8 = dist.deterministic(physics_history, r.q) + to_q8(r.drift_v, cv);
    double analog_codes = a.comparator_offset_codes + a.epsilon_codes_per_volt * x +
                          a.raw_memory_codes * previous_raw;
    double det_codes = (c.quantized_disturbance ? det_q8 / 256.0
                                                : (dist.deterministic(physics_history, r.q) / 256.0 +
                                                   r.drift_v / cv)) +
                       analog_codes - applied;
    auto ns = noise.sample(det_codes * cv);
    r.noise_v = ns.value;
    r.noise_q8 = to_q8(ns.value, cv);
    r.dist_q8 = det_q8 + r.noise_q8;
    r.det_codes = det_codes;
    r.p = ns.p;
    r.h = entropy(ns.p);
    r.minh = -std::log2(std::max(ns.p, 1 - ns.p));
    double total = c.quantized_disturbance ? r.dist_q8 / 256.0 + analog_codes - applied
                                           : det_codes + ns.value / cv;
    bool raw = total > 0;
    if (c.physics.noise == "off" && total == 0) raw = false;
    r.raw = raw;
    auto cap = digital.capture(raw);
    if (cap.probe) { // noise_monitor.sv
      (prepared.probe_sign ? probe_plus : probe_minus) += int(raw);
      const int q = d.probe_pairs_log2();
      if (probe_count == (2 << q) - 1) {
        noise_last = probe_minus - probe_plus;
        if (noise_last < ((d.probe_lo() << q) >> 4) || noise_last > ((d.probe_hi() << q) >> 4))
          noise_fault = true;
        probe_count = probe_plus = probe_minus = 0;
      } else ++probe_count;
    } else {
      r.out = cap.out;
      if (!d.health_after_training() || cap.trained) health.sample(cap.out);
    }
    // The physical decision memory includes probe decisions.
    physics_history.push(raw ? 1 : -1);
    previous_raw = raw ? 1 : -1;
    r.eligible = cap.eligible;
    r.fault = digital.fault || health.fault;
    const bool stream_fault = noise_fault || (chaos_fault && d.out_select() != 0);
    r.valid = !cap.probe && cap.eligible && (d.control & 4) && !digital.fault && !health.fault && !stream_fault;
    if (digital.fault) halted = true;
    double next;
    if (d.no_map()) {
      // The next acquisition reads the other bank, freshly preset.
      next = a.share * a.preset_v + (1 - a.share) * x;
    } else {
      // Physical fold into the alternate bank, then charge sharing when it is routed.
      const double drive = a.fold_uses_q ? (r.q ? x : -x) : std::abs(x);
      const bool balanced = first_fold && d.tail(3) == 0x12;
      double w = balanced ? a.map_offset + a.raw_shift * (raw ? 1 : -1)
                          : a.map_offset - a.slope * drive - a.curvature * x * x +
                                a.raw_shift * (raw ? 1 : -1);
      next = a.share * w + (1 - a.share) * x;
    }
    first_fold = false;
    if (reinit) { // COMMIT -> INIT: both banks preset again
      next = a.share * a.preset_v + (1 - a.share) * x;
      cycle += uint64_t(d.preset);
      first_fold = true; reinit = false; coarse_seen = false; coarse_run = 0;
    }
    r.xnext = next;
    if (std::abs(next) > a.range) { escape = true; r.fault = 1; }
    r.weights = digital.weight;
    r.lfsr = digital.lfsr;
    cycle += uint64_t(iteration_cycles(prepared));
    r.cycle = cycle;
    rows.push_back(r);
    x_prev = x;
    x_hs = x;
    x = next;
  }
}

void write_impl_results(const ImplRun &run, const std::string &prefix) {
  std::filesystem::path p(prefix);
  if (p.has_parent_path()) std::filesystem::create_directories(p.parent_path());
  std::ofstream out(prefix + ".csv");
  out << std::setprecision(17)
      << "n,cycle,x,xnext,q,raw,code,combined,eligible,valid,fault,train,dist_q8,noise_q8,"
         "det_codes,noise_v,drift_v,p,h,minh";
  for (int k = 0; k < 8; ++k) out << ",w" << k;
  for (int k = 0; k < 4; ++k) out << ",lfsr" << k;
  out << ",ideal_q8,out,probe\n";
  for (auto &r : run.rows) {
    out << r.n << ',' << r.cycle << ',' << r.x << ',' << r.xnext << ',' << r.q << ',' << r.raw
        << ',' << r.code << ',' << r.combined << ',' << r.eligible << ',' << r.valid << ','
        << r.fault << ',' << r.train << ',' << r.dist_q8 << ',' << r.noise_q8 << ','
        << r.det_codes << ',' << r.noise_v << ',' << r.drift_v << ',' << r.p << ',' << r.h
        << ',' << r.minh;
    for (auto w : r.weights) out << ',' << w;
    for (auto s : r.lfsr) out << ',' << s;
    out << ',' << r.ideal_q8 << ',' << r.out << ',' << r.probe << '\n';
  }
  std::ofstream cfg(prefix + ".yaml");
  cfg << canonical(run.c);
  std::ofstream meta(prefix + ".json");
  meta << "{\n\"architecture\": \"I" << run.c.digital.mode() << "\",\n\"scenario\": \""
       << run.c.physics.scenario << "\",\n\"seed\": " << run.c.physics.seed
       << ",\n\"simulator\": \"implementation twin (bit-exact RTL arithmetic, calibrated analogue)\""
       << ",\n\"halted\": " << (run.halted ? "true" : "false")
       << ",\n\"escape\": " << (run.escape ? "true" : "false")
       << ",\n\"health_fault\": " << (run.health.fault ? "true" : "false")
       << ",\n\"saturation\": " << (run.digital.saturation ? "true" : "false")
       << ",\n\"escapes\": " << run.escapes
       << ",\n\"chaos_fault\": " << (run.chaos_fault ? "true" : "false")
       << ",\n\"noise_fault\": " << (run.noise_fault ? "true" : "false")
       << ",\n\"agreement_fault\": " << (run.health.agree_fault ? "true" : "false")
       << ",\n\"noise_last_difference\": " << run.noise_last
       << ",\n\"cycles\": " << run.cycle << ",\n\"credited_entropy\": null\n}\n";
  if (!out || !cfg || !meta) throw std::runtime_error("result write failed");
}

void export_cosim(const ImplConfig &c, const std::string &prefix) {
  std::filesystem::path p(prefix);
  if (p.has_parent_path()) std::filesystem::create_directories(p.parent_path());
  const double cv = c.analog.code_volts;
  auto hex32 = [](std::ostream &o, int64_t v) {
    o << std::hex << std::setw(8) << std::setfill('0') << (uint32_t(int32_t(v))) << std::dec << '\n';
  };
  {
    // Only registers that differ from the RTL reset bank are written; control last.
    std::ofstream o(prefix + ".config.hex");
    auto words = c.digital.words();
    auto reset = DigitalConfig{}.words();
    for (int i = 1; i < 25; ++i) {
      if (words[i] != reset[i]) hex32(o, (int64_t(0x10 + i) << 24) | words[i]);
    }
    hex32(o, (int64_t(0x10) << 24) | words[0]);
    hex32(o, (int64_t(0x02) << 24) | 1);
    hex32(o, int64_t(0xffffffff));
  }
  {
    std::ofstream o(prefix + ".params.hex");
    auto d = DisturbanceQ8::from(c.physics, cv);
    for (int64_t v : {int64_t(d.theta0), int64_t(d.theta1), int64_t(d.theta2), int64_t(d.thetaq),
                      int64_t(d.beta[0]), int64_t(d.beta[1]), int64_t(d.beta[2]), int64_t(d.beta[3])})
      hex32(o, v);
  }
  {
    // noise.hex drives the co-simulation (drift + noise); noise_only.hex is
    // the random part alone, used to reconstruct the model-state probability.
    std::ofstream o(prefix + ".noise.hex"), r(prefix + ".noise_only.hex");
    Noise noise(c.physics);
    for (int n = 0; n < c.physics.samples; ++n) {
      double drift = noise.drift();
      auto ns = noise.sample(0);
      hex32(o, int64_t(to_q8(drift, cv)) + to_q8(ns.value, cv));
      hex32(r, int64_t(to_q8(ns.value, cv)));
    }
  }
}

// ---------------------------------------------------- vector cross-check
int check_vectors(const std::string &path, std::string &report) {
  std::ifstream in(path);
  if (!in) throw std::runtime_error("cannot read vectors " + path);
  std::string line;
  DigitalConfig cfg;
  DigitalCorrection dut(cfg);
  int count = 0;
  auto hex = [](const std::string &s) {
    std::vector<uint8_t> nib;
    for (char ch : s) nib.push_back(uint8_t(std::stoi(std::string(1, ch), nullptr, 16)));
    return nib; // most significant nibble first
  };
  auto field = [&](const std::vector<uint8_t> &nib, int lsb, int width) {
    uint64_t v = 0;
    for (int b = width - 1; b >= 0; --b) {
      int bit = lsb + b, n = int(nib.size()) - 1 - bit / 4;
      int value = n >= 0 ? (nib[n] >> (bit % 4)) & 1 : 0;
      v = (v << 1) | uint64_t(value);
    }
    return v;
  };
  auto fail = [&](const std::string &m) {
    report = "vector " + std::to_string(count) + ": " + m;
    return 1;
  };
  while (std::getline(in, line)) {
    std::istringstream s(line);
    int op;
    if (!(s >> op)) continue;
    if (op == 0) {
      std::string h;
      s >> h;
      auto nib = hex(h);
      std::array<uint32_t, DigitalConfig::WORDS> w{};
      for (int i = 0; i < DigitalConfig::WORDS; ++i) w[i] = uint32_t(field(nib, 24 * i, 24));
      cfg = DigitalConfig::from_words(w);
      dut.reload(cfg);
    } else if (op == 1) {
      int coarse, raw, code, fault, capture_fault, eligible, samples, out, probe, sat;
      std::string wh, sh, hh, uh;
      s >> coarse >> raw >> code >> fault >> capture_fault >> eligible >> wh >> sh >> hh >> uh >> samples
        >> out >> probe >> sat;
      if (!s) return fail("malformed vector line");
      auto prepared = dut.compute(coarse);
      if (prepared.fault != bool(fault)) return fail("prepare fault");
      auto sn = hex(sh);
      for (int k = 0; k < 4; ++k)
        if (dut.lfsr[k] != field(sn, 16 * k, 16)) return fail("LFSR");
      if (!fault) {
        if (prepared.code != code) return fail("code " + std::to_string(prepared.code) + " != " + std::to_string(code));
        if (prepared.probe != bool(probe)) return fail("probe");
        auto cap = dut.capture(raw);
        if (cap.probe != bool(probe)) return fail("probe capture");
        if (!probe && cap.out != bool(out)) return fail("output bit");
        if (cap.eligible != bool(eligible)) return fail("eligible");
        if (dut.fault != bool(capture_fault)) return fail("learning fault");
        if (dut.saturation != bool(sat)) return fail("saturation");
        auto wn = hex(wh), hn = hex(hh), un = hex(uh);
        for (int k = 0; k < 8; ++k)
          if ((uint32_t(dut.weight[k]) & 0xffff) != field(wn, 16 * k, 16)) return fail("weight " + std::to_string(k));
        if (dut.history != field(hn, 0, 62)) return fail("history");
        for (int j = 0; j < 4; ++j)
          if ((uint32_t(dut.sums[j]) & 0x7f) != field(un, 7 * j, 7)) return fail("sum");
        if (dut.samples != uint32_t(samples)) return fail("samples");
      }
      ++count;
    } // opcodes 2/3 are RTL protocol checks without an arithmetic twin
  }
  report = "PASS implementation twin: " + std::to_string(count) + " reference vectors";
  return 0;
}

} // namespace rng::impl
