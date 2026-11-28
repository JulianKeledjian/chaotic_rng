#pragma once
// Fold-timing architecture prototypes (docs/AUDIT_2026-11.md §9).
//
// Four ways to time one tent-map iteration of CHAOTIC_RNG_ANALOG:
//   clocked   today: rng_sequencer counts every phase in clocks; the fold
//             pulse is UPDATE clock periods into C_STATE;
//   timer     the same clocked sequencer, but the fold pulse length comes from
//             a local one-shot started at UPDATE (static error, replica
//             tracking, jitter); UPDATE is only the window it must fit in;
//   lockstep  fully self-timed analogue loop: completion-detected latches and
//             one-shot settle/preset/fold delays. The digital correction stays
//             in the loop through a request/acknowledge handshake that crosses
//             a 2-FF synchroniser into the clock domain;
//   free      the same self-timed loop, but it never waits for the digital:
//             the entropy comparator uses the trim register as it stands,
//             decisions reach the clock domain through a FIFO, and the trim is
//             a background offset tracker (w0 only, no decision feedback).
//
// Physics (disturbance law, noise realisation, comparator) and the digital
// arithmetic are the implementation twin's (implementation.h), drawn in the
// same order, so runs are comparable seed for seed with rng_impl. `clocked`
// with --map profile reproduces rng_impl exactly (tests/test_fold_timing.py).
//
// Fold map against pulse length: GF180 return-map fits (scripts/
// characterize_gf180.py), 200 fF banks driven by 2 ns-clock pulses of 2..12 ns
// at typical, and of 2/6/8 ns at ff/ss/fs/sf. A pulse t into C_STATE is
// referred to the 200 fF table by equal charge per farad, with the 1.49 ns
// edge loss fitted from the 10 MHz / 3.333 pF characterization (100 ns into
// 3.333 pF gives the slope of a 7.49 ns pulse into 200 fF).
#include "implementation.h"
#include <systemc>
#include <array>
#include <cmath>
#include <deque>
#include <random>
#include <string>
#include <vector>

namespace rng::impl::fold {

struct MapCoeff { double offset = 0, slope = 0, curvature = 0; };

class FoldMap {
public:
  static constexpr double C_REF_PF = 0.2, C_PAR_PF = 0.019404, T_LOSS_NS = 1.49;
  explicit FoldMap(const std::string &corner);
  static double share(double c_pf) { return c_pf / (c_pf + C_PAR_PF); }
  // 200 fF-equivalent pulse length of a pulse t_ns into c_pf
  static double t_equivalent(double t_ns, double c_pf) { return T_LOSS_NS + (t_ns - T_LOSS_NS) * C_REF_PF / c_pf; }
  MapCoeff at(double t_eq) const;          // corner coefficients (extrapolated outside 2..12 ns)
  double slope_ratio(double t_eq) const;   // corner / typical slope
  bool in_table(double t_eq) const { return t_eq >= 2 && t_eq <= 12; }
  std::string corner;
private:
  std::array<MapCoeff, 3> ratio_{};        // corner / typical at 2, 6, 8 ns
};

struct Options {
  std::string arch = "clocked", map = "table", corner = "typical";
  double clock_ns = 100, c_pf = 3.333;
  // timer: nominal pulse, static error (fraction), replica tracking exponent
  // (0 free-running, 1 slope-corner fully cancelled), per-pulse jitter (fraction)
  double t_fold_ns = 7.49, timer_error = 0, timer_track = 0, timer_jitter = 0;
  // self-timed analogue delays (assumptions, see §9)
  double settle_ns = 50, dac_settle_ns = 10, detect_ns = 1, preset_r_kohm = 12, preset_ns = 0; // 0: 10 tau
  // latch resolution t = max(min, t0 + tau ln(vref/|dv|)): STRONGARM_AP in SPICE
  // (scripts/study_latch_timing.py, typical; entropy path referred to M-pair volts,
  // 1 code = 0.306 mV = 26.3 nA): t0 1.52-1.65 ns at 1 V, tau 48 ps (37-63 ps over
  // corners). Output buffers and completion detection are in detect_ns. A watchdog
  // forces at timeout.
  double latch_t0_ns = 1.6, latch_tau_ns = .048, latch_vref = 1.0, latch_min_ns = 1.5, latch_timeout_ns = 100;
  int sync_stages = 2, fifo_depth = 4;
  uint64_t timer_seed = 7;
  bool self_timed() const { return arch == "lockstep" || arch == "free"; }
};

// One-shot fold timer. Static factor fixed per die (error, replica tracking of
// the fold's gm/C corner), jitter per pulse.
struct Timer {
  double nominal = 0, factor = 1, jitter = 0;
  std::mt19937_64 g;
  std::normal_distribution<double> n{0, 1};
  Timer(const Options &o, const FoldMap &m)
      : nominal(o.t_fold_ns), jitter(o.timer_jitter), g(o.timer_seed) {
    factor = (1 + o.timer_error) *
             std::pow(m.slope_ratio(FoldMap::t_equivalent(o.t_fold_ns, o.c_pf)), -o.timer_track);
  }
  double pulse() { return nominal * factor * (1 + (jitter > 0 ? jitter * n(g) : 0)); }
};

struct Row {
  uint64_t n = 0, cycle = 0;
  double t_ns = 0, x = 0, xnext = 0, p = .5, h = 1, minh = 1, noise_v = 0, drift_v = 0;
  double t_fold = 0, t_eq = 0, t_latch_c = 0, t_latch_e = 0, slope = 0, offset = 0, curvature = 0, share = 1;
  double preset_residual = 0, t_wait_digital = 0;
  int q = 0, raw = 0, code = 0, eligible = 0, valid = 0, fault = 0, escape = 0, first = 0;
  std::array<int32_t, 8> weights{};
};

// The calibrated macro: state banks, comparators, fold. Same draw order as
// ImplRun::execute().
struct Core {
  const ImplConfig &c;
  const Options &o;
  FoldMap map;
  Timer timer;
  DisturbanceQ8 dist;
  History hist;
  Noise noise;
  double x = 0, x_prev = 0;   // read bank; the other bank's last value
  int previous_raw = 0;
  bool first_fold = true;
  Core(const ImplConfig &cfg, const Options &opt)
      : c(cfg), o(opt), map(opt.corner), timer(opt, map),
        dist(DisturbanceQ8::from(cfg.physics, cfg.analog.code_volts)), noise(cfg.physics) {
    x = share() * c.analog.preset_v;
    x_prev = c.analog.preset_v;
  }
  bool profile() const { return o.map == "profile"; }
  double share() const { return profile() ? c.analog.share : FoldMap::share(o.c_pf); }
  double latch_ns(double dv) const {
    const double t = o.latch_t0_ns + o.latch_tau_ns * std::log(o.latch_vref / std::max(std::abs(dv), 1e-30));
    return std::clamp(t, o.latch_min_ns, o.latch_timeout_ns);
  }
  bool coarse() const { return (x + c.analog.coarse_offset_v) > 0; }
  struct Decision { bool raw = false; double p = .5, h = 1, minh = 1, noise_v = 0, drift_v = 0, dv = 0; };
  Decision entropy(bool q, double applied);
  // preset the write bank for t_preset, fold for t_fold, swap banks
  void fold(bool raw, double t_fold, double t_preset, Row &r);
};

// ------------------------------------------------------------------ system --
SC_MODULE(System) {
  sc_core::sc_in<bool> clk;
  const ImplConfig &c;
  const Options &o;
  Core core;
  DigitalCorrection digital;
  RawHealth health;
  std::vector<Row> rows;
  // counters
  int escapes = 0, overruns = 0, latch_late = 0, latch_timeouts = 0, fifo_overflow = 0, out_of_table = 0;
  bool halted = false, done = false;
  uint64_t cycle = 0;
  // self-timed: requests into the clock domain
  struct Request { bool compute = false; bool bit = false; size_t row = 0; sc_core::sc_time posted; int edges = 0; };
  std::deque<Request> queue;
  sc_core::sc_event ack;
  Prepared prepared;
  int32_t w0 = 0; int trim_reg = 0; uint32_t free_samples = 0; // free: offset tracker
  SC_HAS_PROCESS(System);
  System(sc_core::sc_module_name n, const ImplConfig &cfg, const Options &opt);
  void clocked_thread();
  void analog_thread();
  void digital_thread();
  double applied_code(const Prepared &p) const { return c.digital.mode() == 0 ? 0 : p.code; }
  void accept(size_t row, const Captured &cap, bool raw); // health, valid (clock domain)
  void finish_row(Row &r);
};

void write_results(const System &s, const std::string &prefix);
} // namespace rng::impl::fold
