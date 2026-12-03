#pragma once
// SystemC / SystemC-AMS model of the implementation (digital revision 7 +
// CHAOTIC_RNG_ANALOG). Structure follows rtl/digital:
//   Sequencer   rng_sequencer.sv     21-phase FSM, programmable durations,
//                                    2-FF rail synchronisers and `good` check
//   Correction  digital_correction.sv  re-implemented clock by clock: one
//                                    shared-multiplier lane per clock (mode 2),
//                                    one stochastic tick per clock (mode 3)
//   Health      raw_health.sv
//   MacroTdf    CHAOTIC_RNG_ANALOG, TDF at the clock period, using the
//                                    calibrated GF180 abstraction (fold map,
//                                    comparator offset/epsilon, DAC code volts)
// Revision 9: word 25 (fold one-shot) is analogue-only and selects the
// calibration profile; the digital blocks are unchanged. Revision 12: word 27
// (mu control) likewise; steering is refused unless the first fold is balanced
// (the first fold is never steered, so its map would differ from the profile's).
// Revision 8: supports the w0 bound, hold on saturation, background
// adaptation, programmable/armed health, CALC_CYCLES and the balanced first
// fold. rng_impl_sc rejects the other revision-8 options (unsupported()).
// The digital blocks do not call rng::impl::DigitalCorrection; the physical
// environment (disturbance law, noise) reuses the study classes, exactly as
// the twin and the co-simulation do, so traces are comparable seed for seed.
#include "implementation.h"
#include <systemc-ams>
#include <systemc>
#include <cmath>

namespace rng::impl::sysc {
using namespace sc_core;

enum Ph { IDLE, INIT, GUARD, C_ROUTE, C_EVAL, C_CAPTURE, C_RELEASE, CALC_START, CALC_WAIT,
          E_ROUTE, E_SETTLE, E_EVAL, E_CAPTURE, E_RELEASE, PRESET, U_ROUTE, U_GUARD, UPDATE,
          U_RELEASE, COMMIT, HALT };

// ------------------------------------------------------------- sequencer --
SC_MODULE(Sequencer) {
  sc_in<bool> clk, latch_p, latch_n, pending, cfault;
  sc_out<int> phase;
  sc_out<bool> start, capture, raw, coarse, trim_en;
  sc_signal<int> ph{"ph", IDLE};
  sc_signal<bool> p1{"p1"}, n1{"n1"}, pprev{"pprev"}, nprev{"nprev"}, coarse_r{"coarse_r"};
  sc_signal<bool> p0{"p0"}, n0{"n0"};
  int ticks = 0;
  const DigitalConfig &cfg;
  SC_HAS_PROCESS(Sequencer);
  Sequencer(sc_module_name n, const DigitalConfig &c) : sc_module(n), cfg(c) {
    SC_METHOD(clocked); sensitive << clk.pos(); dont_initialize();
    SC_METHOD(comb); sensitive << ph << p1 << n1 << pprev << nprev << pending << cfault << coarse_r;
  }
  bool good() const { return (p1.read() ^ n1.read()) && p1.read() == pprev.read() && n1.read() == nprev.read(); }
  int duration(int p) const {
    switch (p) {
      case INIT: case PRESET: return cfg.preset;
      case C_ROUTE: case E_SETTLE: return cfg.settle;
      case C_EVAL: case E_EVAL: return cfg.eval;
      case UPDATE: return cfg.update;
      default: return 1;
    }
  }
  void clocked() {
    const int p = ph.read();
    const bool run = cfg.control & 1;
    int next = p;
    if (p == IDLE) { if (run) next = INIT; }
    else if (p == HALT) next = HALT;
    else if (cfault.read()) next = HALT;
    else if (p == CALC_WAIT) {
      if (pending.read() && (cfg.calc_cycles == 0 || ticks >= cfg.calc_cycles - 1)) next = E_ROUTE;
    }
    else if (p == C_CAPTURE && !good()) next = HALT;
    else if (p == E_CAPTURE && (!good() || !pending.read())) next = HALT;
    else if (p == COMMIT) next = run ? GUARD : IDLE;
    else if (cfg.self_timed() && (p == C_EVAL || p == E_EVAL) && good()) next = p + 1;  // CONTROL bit 9
    else if (ticks >= duration(p) - 1) next = p + 1;
    if (p == C_CAPTURE && good()) coarse_r.write(p1.read());
    ticks = next != p ? 0 : std::min(ticks + 1, 0xffff);
    ph.write(next);
    p0.write(latch_p.read()); n0.write(latch_n.read());
    p1.write(p0.read()); n1.write(n0.read());
    pprev.write(p1.read()); nprev.write(n1.read());
  }
  void comb() {
    const int p = ph.read();
    phase.write(p);
    start.write(p == CALC_START && !cfault.read());
    capture.write(p == E_CAPTURE && good() && pending.read() && !cfault.read());
    raw.write(p1.read());
    coarse.write(coarse_r.read());
    const bool enable = (cfg.control & 2) && ((cfg.control >> 5) & 3);
    trim_en.write(enable && p >= E_ROUTE && p <= E_CAPTURE);
  }
};

// ------------------------------------------------------------ correction --
SC_MODULE(Correction) {
  sc_in<bool> clk, start, capture, coarse_i, raw_i;
  sc_out<bool> pending_o, fault_o, raw_o, monitor_valid_o, eligible_o, trained_o;
  sc_out<int> trim_o;
  const DigitalConfig &cfg;
  // registers
  int16_t weight[8]{}; uint16_t lfsr[4]{}, pipe[4]{}; uint64_t history = 0; int sums[4]{};
  unsigned fast_features = 0, tick = 0, lane = 0, samples = 0, fill = 0, accepted = 0;
  int32_t fast_saved = 0, slow_acc = 0, combined_last = 0;
  bool busy = false, pending = false, fault = false, saturation = false;
  SC_HAS_PROCESS(Correction);
  Correction(sc_module_name n, const DigitalConfig &c) : sc_module(n), cfg(c) {
    for (int k = 0; k < 8; ++k) weight[k] = int16_t(c.weights[k]);
    for (int k = 0; k < 4; ++k) { lfsr[k] = c.seeds[k]; sums[k] = 4 << k; }
    history = (uint64_t(1) << 62) - 1; // reload: Boolean ones
    SC_METHOD(clocked); sensitive << clk.pos(); dont_initialize();
  }
  int mode() const { return (cfg.control & 2) ? int((cfg.control >> 5) & 3) : 0; }
  bool h(int i) const { return (history >> i) & 1; }
  static int32_t sra(int64_t v, int s) { return int32_t(v >> s); } // arithmetic (floor)
  static uint16_t advance(uint16_t s) {
    return uint16_t((s << 1) | (((s >> 15) ^ (s >> 13) ^ (s >> 12) ^ (s >> 10)) & 1));
  }
  void clocked() {
    const int m = mode();
    const bool st = start.read(), cap = capture.read(), coarse = coarse_i.read(), raw = raw_i.read();
    // ---- combinational block of digital_correction.sv (current register values)
    const bool training = samples < unsigned(cfg.train_samples);
    const bool learning = training && ((m != 0 && (cfg.control & 8)) || (m >= 2 && (cfg.control & 16)));
    const int bg = cfg.background_log2();
    const bool background = bg != 0 && !training && (accepted & ((1u << bg) - 1)) == 0;
    const bool warmed = samples >= unsigned(m >= 2 ? 62 : 2);
    const unsigned window = 1u << cfg.window_log2;
    int32_t fast_sum = weight[0] + (h(0) ? weight[1] : -weight[1]) + (h(1) ? weight[2] : -weight[2]) +
                       (coarse ? weight[3] : -weight[3]);
    int32_t binary_product = sra(int64_t(weight[4 + lane]) * sums[lane], 2 + int(lane));
    int32_t sc_delta = 0;
    uint16_t pipe_next[4]{};
    static const int first[4] = {2, 6, 14, 30};
    const int gen = cfg.generator();
    for (int k = 0; k < 4; ++k) {
      unsigned threshold = unsigned(32768 + 2 * int(weight[k + 4])) & 0x1ffff;
      bool cb = unsigned(lfsr[k]) < threshold;
      if (gen == 1) { // MUX chain c[i+1] = lfsr[i] ? code[i] : c[i]
        bool chain = false;
        for (int i = 0; i < 16; ++i) if ((lfsr[k] >> i) & 1) chain = (threshold >> i) & 1;
        cb = ((threshold >> 16) & 1) || chain;
      }
      // Pipelined chain: stage i = lfsr[15-i] ? code[i] : stage i-1 of the previous clock.
      const unsigned code = (threshold >> 16) ? 0xffffu : threshold;
      for (int i = 0; i < 16; ++i) {
        const bool in = i ? (pipe[k] >> (i - 1)) & 1 : false;
        pipe_next[k] |= uint16_t(((lfsr[k] >> (15 - i)) & 1 ? (code >> i) & 1 : in) << i);
      }
      if (gen == 2) cb = pipe_next[k] >> 15;
      int idx = first[k] + int(tick & ((1u << (k + 2)) - 1));
      sc_delta += (!(cb ^ h(idx))) ? 1 : -1;
    }
    int32_t combined = m == 3 ? fast_saved + sra(int64_t(slow_acc + sc_delta) * 16384, cfg.window_log2)
                              : fast_saved + slow_acc + binary_product;
    if (m < 2) combined = m == 0 ? 0 : fast_sum;
    int32_t rounded = combined >= 0 ? (combined + 128) >> 8 : -((-combined + 128) >> 8);
    int32_t learned[8];
    for (int k = 0; k < 8; ++k) {
      if (k < 4) learned[k] = weight[k] + ((raw == bool((fast_features >> k) & 1)) ? cfg.fast_step : -cfg.fast_step);
      else {
        int32_t v = cfg.slow_step * sums[k - 4], s = k - 2, mag = std::abs(v);
        mag = (mag + (1 << (s - 1))) >> s;
        learned[k] = (raw ? 1 : -1) * (v < 0 ? -mag : mag) + weight[k];
      }
    }
    auto finish = [&] {
      busy = false; pending = true; combined_last = combined;
      const bool over = rounded > 200 || rounded < -200;
      if (over && !cfg.hold_on_saturation()) { trim_o.write(0); fault = saturation = true; pending = false; }
      else { if (over) saturation = true; trim_o.write(std::clamp(rounded, -200, 200)); }
    };
    // ---- sequential block
    monitor_valid_o.write(false); eligible_o.write(false);
    if (!fault) {
      if ((st && (busy || pending || cap)) || (cap && (!pending || busy))) fault = true;
      else if (st) {
        fast_features = (unsigned(coarse) << 3) | (unsigned(h(1)) << 2) | (unsigned(h(0)) << 1) | 1u;
        fast_saved = fast_sum; slow_acc = 0; tick = 0; lane = 0;
        fill = (m == 3 && gen == 2) ? 16 : 0;
        if (m < 2) finish(); else busy = true;
      } else if (busy) {
        if (m == 2) { slow_acc += binary_product; if (lane == 3) finish(); else ++lane; }
        else {
          for (int k = 0; k < 4; ++k) pipe[k] = pipe_next[k];
          for (auto &s : lfsr) s = advance(s);
          if (fill) --fill;
          else {
            slow_acc += sc_delta;
            if (tick == window - 1) finish(); else ++tick;
          }
        }
      } else if (cap) {
        pending = false; raw_o.write(raw); monitor_valid_o.write(true);
        eligible_o.write(!learning && warmed);
        trained_o.write(!learning);
        ++accepted;
        if (samples != 0xffff) ++samples;
        auto b = [&](int i) { return h(i) ? 1 : -1; };
        int s0 = sums[0] + b(1) - b(5), s1 = sums[1] + b(5) - b(13), s2 = sums[2] + b(13) - b(29),
            s3 = sums[3] + b(29) - b(61);
        sums[0] = s0; sums[1] = s1; sums[2] = s2; sums[3] = s3;
        history = ((history << 1) | uint64_t(raw)) & ((uint64_t(1) << 62) - 1);
        for (int k = 0; k < 8; ++k) {
          if (!((learning || background) &&
                ((k < 4 && m != 0 && (cfg.control & 8)) || (k >= 4 && m >= 2 && (cfg.control & 16)))))
            continue;
          const int bound = DigitalConfig::BOUND[k];
          const bool hold = cfg.hold_on_saturation();
          if (learned[k] > bound) { weight[k] = int16_t(bound); saturation = true; if (!hold) fault = true; }
          else if (learned[k] < -bound) { weight[k] = int16_t(-bound); saturation = true; if (!hold) fault = true; }
          else weight[k] = int16_t(learned[k]);
        }
      }
    }
    pending_o.write(pending); fault_o.write(fault);
  }
};

// ---------------------------------------------------------------- health --
SC_MODULE(Health) {
  sc_in<bool> clk, valid, bit, trained;
  sc_out<bool> fault_o;
  RawHealth state;
  const DigitalConfig &cfg;
  SC_HAS_PROCESS(Health);
  Health(sc_module_name n, const DigitalConfig &c) : sc_module(n), cfg(c) {
    state.configure(c.rct, c.apt_max);
    state.configure_agreement(c.agree_enable(), c.agree_max());
    SC_METHOD(clocked); sensitive << clk.pos(); dont_initialize();
  }
  void clocked() {
    if (valid.read() && (!cfg.health_after_training() || trained.read())) state.sample(bit.read());
    fault_o.write(state.fault);
  }
};

// Revision-8 options this model does not implement (rng_impl_sc refuses them).
inline std::string unsupported(const DigitalConfig &d) {
  if (d.overlap()) return "slow_overlap";
  if (d.no_map()) return "no_map";
  if (d.noise_monitor()) return "noise_monitor";
  if (d.out_select()) return "output_select";
  if (d.coarse_limit || d.auto_reinit()) return "coarse_run_limit/auto_reinit";
  if (d.tail(0) != 0x21 || d.tail(1) != 0x12 || d.tail(2) != 0x21 || (d.tail(3) != 0x21 && d.tail(3) != 0x12))
    return "tail codes";
  if (d.steer_enable() && d.tail(3) != 0x12) return "steering with an unbalanced first fold";
  if (d.coarse_trim_enable() || d.coarse_calibrate()) return "coarse-offset trim/calibration (word 28)";
  if (d.peak_calibrate() || d.mu_calibrate()) return "peak / mu calibration (word 29)";
  return "";
}

// ------------------------------------------------------- analogue (TDF) --
struct Acq { double x = 0, xnext = 0, p = .5, h = 1, minh = 1, noise_v = 0, drift_v = 0; int q = 0, raw = 0, code = 0; };

struct MacroTdf : sca_tdf::sca_module {
  sca_tdf::sca_de::sca_in<int> phase{"phase"}, trim{"trim"};
  sca_tdf::sca_de::sca_in<bool> trim_en{"trim_en"};
  sca_tdf::sca_de::sca_out<bool> latch_p{"latch_p"}, latch_n{"latch_n"};
  sca_tdf::sca_out<double> state{"state"};
  const ImplConfig &c;
  DisturbanceQ8 dist;
  History physics;
  Noise noise;
  double x, next = 0;
  int last = IDLE, q = 0, raw = 0, previous_raw = 0, in_phase = 0;
  bool first_fold = true; // INIT precedes the first fold
  std::vector<Acq> acq;
  MacroTdf(sc_core::sc_module_name n, const ImplConfig &cfg)
      : sca_tdf::sca_module(n), c(cfg), dist(DisturbanceQ8::from(cfg.physics, cfg.analog.code_volts)),
        noise(cfg.physics), x(cfg.analog.share * cfg.analog.preset_v) {}
  void set_attributes() override { set_timestep(2.0, sc_core::SC_NS); }
  void processing() override {
    const auto &a = c.analog;
    const int p = phase.read();
    in_phase = p != last ? 0 : in_phase + 1;  // TDF step = one clock
    if (p != last) {
      if (p == C_EVAL) { q = (x + a.coarse_offset_v) > 0; acq.push_back({}); acq.back().x = x; acq.back().q = q; }
      if (p == E_EVAL) { // entropy decision with the held DAC code
        const double cv = a.code_volts;
        const int applied = trim_en.read() ? trim.read() : 0;
        auto &r = acq.back();
        r.code = applied;
        r.drift_v = noise.drift();
        int32_t det_q8 = dist.deterministic(physics, q) + to_q8(r.drift_v, cv);
        double analog_codes = a.comparator_offset_codes + a.epsilon_codes_per_volt * x + a.raw_memory_codes * previous_raw;
        double det_codes = (c.quantized_disturbance ? det_q8 / 256.0 : dist.deterministic(physics, q) / 256.0 + r.drift_v / cv)
                           + analog_codes - applied;
        auto ns = noise.sample(det_codes * cv);
        r.noise_v = ns.value; r.p = ns.p;
        r.h = ns.p <= 0 || ns.p >= 1 ? 0 : -ns.p * std::log2(ns.p) - (1 - ns.p) * std::log2(1 - ns.p);
        r.minh = -std::log2(std::max(ns.p, 1 - ns.p));
        double total = c.quantized_disturbance ? (det_q8 + to_q8(ns.value, cv)) / 256.0 + analog_codes - applied
                                               : det_codes + ns.value / cv;
        raw = total > 0;
        if (c.physics.noise == "off" && total == 0) raw = 0;
        r.raw = raw;
        physics.push(raw ? 1 : -1);
        previous_raw = raw ? 1 : -1;
      }
      if (p == UPDATE) { // fold into the alternate bank
        const double drive = a.fold_uses_q ? (q ? x : -x) : std::abs(x);
        const bool balanced = first_fold && c.digital.tail(3) == 0x12; // M/M: no differential drive
        first_fold = false;
        double w = balanced ? a.map_offset + a.raw_shift * (raw ? 1 : -1)
                            : a.map_offset - a.slope * drive - a.curvature * x * x + a.raw_shift * (raw ? 1 : -1);
        next = a.share * w + (1 - a.share) * x;
        acq.back().xnext = next;
      }
      if (p == U_RELEASE) x = next; // bank swap
      last = p;
    }
    // rails become valid coarse/entropy_latch_clocks into EVAL (latch resolution)
    const bool c_rails = (p == C_EVAL && in_phase >= a.coarse_latch_clocks) || p == C_CAPTURE;
    const bool e_rails = (p == E_EVAL && in_phase >= a.entropy_latch_clocks) || p == E_CAPTURE;
    latch_p.write((c_rails && q) || (e_rails && raw));
    latch_n.write((c_rails && !q) || (e_rails && !raw));
    state.write(x);
  }
};
} // namespace rng::impl::sysc
