// rng_fold_sc: fold-timing architecture prototypes (include/fold_timing.h).
//   rng_fold_sc --config PROFILE --arch clocked|timer|lockstep|free [options] --out PREFIX
// Writes PREFIX.csv (one row per iteration) and PREFIX.json (counters, rate).
#include "fold_timing.h"
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>

namespace rng::impl::fold {
using namespace sc_core;

namespace {
// 200 fF, typical: pulse 2..12 ns (scripts/characterize_gf180.py, run_6hk9wpth)
const double T_TYP[6] = {2, 4, 6, 8, 10, 12};
const MapCoeff TYP[6] = {{0.0815816, 0.587835, 0.301238}, {0.0703788, 1.01305, 0.62263},
                         {0.0570816, 1.31347, 0.889244},  {0.0485387, 1.62395, 1.1795},
                         {0.0400745, 1.83575, 1.44005},   {0.0334377, 2.03944, 1.62067}};
// other corners at 2, 6, 8 ns (runs 3_bxygte ff, s6rsy2ci ss, yi99v5j0 fs, tyyudb3y sf)
const std::map<std::string, std::array<MapCoeff, 3>> CORNER = {
    {"typical", {TYP[0], TYP[2], TYP[3]}},
    {"ff", {MapCoeff{0.0784134, 0.57695, 0.312489}, {0.050184, 1.25588, 0.855671}, {0.0407598, 1.52233, 1.1018}}},
    {"ss", {MapCoeff{0.0845126, 0.579874, 0.293995}, {0.0641522, 1.33796, 0.90763}, {0.0561592, 1.66394, 1.21325}}},
    {"fs", {MapCoeff{0.0812258, 0.582502, 0.303523}, {0.0556474, 1.30361, 0.877969}, {0.0470618, 1.6144, 1.17299}}},
    {"sf", {MapCoeff{0.081988, 0.586102, 0.301178}, {0.0583996, 1.30576, 0.888077}, {0.0498247, 1.61003, 1.17056}}}};
const double T_CORNER[3] = {2, 6, 8};

double lerp(const double *xs, const double *ys, int n, double x, bool clamp) {
  if (clamp) x = std::clamp(x, xs[0], xs[n - 1]);
  int k = 0;
  while (k < n - 2 && x > xs[k + 1]) ++k;
  return ys[k] + (ys[k + 1] - ys[k]) * (x - xs[k]) / (xs[k + 1] - xs[k]);
}
double binary_entropy(double p) {
  return p <= 0 || p >= 1 ? 0 : -p * std::log2(p) - (1 - p) * std::log2(1 - p);
}
int round_q8(int32_t v) { return v >= 0 ? (v + 128) >> 8 : -((-v + 128) >> 8); }
} // namespace

FoldMap::FoldMap(const std::string &c) : corner(c) {
  auto it = CORNER.find(c);
  if (it == CORNER.end()) throw std::invalid_argument("corner: typical | ff | ss | fs | sf");
  const MapCoeff typ[3] = {TYP[0], TYP[2], TYP[3]};
  for (int k = 0; k < 3; ++k)
    ratio_[k] = {it->second[k].offset / typ[k].offset, it->second[k].slope / typ[k].slope,
                 it->second[k].curvature / typ[k].curvature};
}

MapCoeff FoldMap::at(double t) const {
  double o[6], s[6], q[6], ro[3], rs[3], rq[3];
  for (int k = 0; k < 6; ++k) { o[k] = TYP[k].offset; s[k] = TYP[k].slope; q[k] = TYP[k].curvature; }
  for (int k = 0; k < 3; ++k) { ro[k] = ratio_[k].offset; rs[k] = ratio_[k].slope; rq[k] = ratio_[k].curvature; }
  return {lerp(T_TYP, o, 6, t, false) * lerp(T_CORNER, ro, 3, t, true),
          lerp(T_TYP, s, 6, t, false) * lerp(T_CORNER, rs, 3, t, true),
          lerp(T_TYP, q, 6, t, false) * lerp(T_CORNER, rq, 3, t, true)};
}

double FoldMap::slope_ratio(double t) const {
  double rs[3];
  for (int k = 0; k < 3; ++k) rs[k] = ratio_[k].slope;
  return lerp(T_CORNER, rs, 3, t, true);
}

// --------------------------------------------------------------------- core --
Core::Decision Core::entropy(bool q, double applied) {
  const auto &a = c.analog;
  const double cv = a.code_volts;
  Decision d;
  d.drift_v = noise.drift();
  const int32_t det_q8 = dist.deterministic(hist, q) + to_q8(d.drift_v, cv);
  const double analog_codes = a.comparator_offset_codes + a.epsilon_codes_per_volt * x + a.raw_memory_codes * previous_raw;
  const double det_codes = (c.quantized_disturbance ? det_q8 / 256.0 : dist.deterministic(hist, q) / 256.0 + d.drift_v / cv) +
                           analog_codes - applied;
  auto ns = noise.sample(det_codes * cv);
  d.noise_v = ns.value;
  d.p = ns.p;
  d.h = binary_entropy(ns.p);
  d.minh = -std::log2(std::max(ns.p, 1 - ns.p));
  const double total = c.quantized_disturbance ? (det_q8 + to_q8(ns.value, cv)) / 256.0 + analog_codes - applied
                                               : det_codes + ns.value / cv;
  d.raw = total > 0;
  if (c.physics.noise == "off" && total == 0) d.raw = false;
  d.dv = total * cv;
  hist.push(d.raw ? 1 : -1);
  previous_raw = d.raw ? 1 : -1;
  return d;
}

void Core::fold(bool raw, double t_fold, double t_preset, Row &r) {
  const auto &a = c.analog;
  MapCoeff m{a.map_offset, a.slope, a.curvature};
  const double sh = share();
  if (!profile()) {
    r.t_eq = FoldMap::t_equivalent(t_fold, o.c_pf);
    m = map.at(r.t_eq);
  }
  const double drive = a.fold_uses_q ? (r.q ? x : -x) : std::abs(x);
  const bool balanced = first_fold && c.digital.tail(3) == 0x12;
  const double shift = a.raw_shift * (raw ? 1 : -1);
  double w = balanced ? m.offset + shift : m.offset - m.slope * drive - m.curvature * x * x + shift;
  if (!profile()) { // incomplete preset leaves part of the write bank's previous value
    const double tau = o.preset_r_kohm * o.c_pf; // kOhm * pF = ns
    r.preset_residual = (x_prev - a.preset_v) * std::exp(-t_preset / tau);
    w += r.preset_residual;
  }
  double next = sh * w + (1 - sh) * x;
  r.t_fold = t_fold; r.slope = m.slope; r.offset = m.offset; r.curvature = m.curvature; r.share = sh;
  r.first = first_fold;
  first_fold = false;
  if (!std::isfinite(next) || std::abs(next) > a.range) { // escape: re-INIT both banks
    r.escape = 1;
    next = sh * a.preset_v + (1 - sh) * x;
    first_fold = true;
  }
  r.xnext = next;
  x_prev = x;
  x = next;
}

// ------------------------------------------------------------------- system --
System::System(sc_module_name n, const ImplConfig &cfg, const Options &opt)
    : sc_module(n), c(cfg), o(opt), core(cfg, opt), digital(cfg.digital) {
  health.configure(c.digital.rct, c.digital.apt_max);
  health.configure_agreement(c.digital.agree_enable(), c.digital.agree_max());
  if (o.self_timed()) { SC_THREAD(analog_thread); SC_THREAD(digital_thread); }
  else SC_THREAD(clocked_thread);
}

void System::accept(size_t i, const Captured &cap, bool) {
  const auto &d = c.digital;
  if (!d.health_after_training() || cap.trained) health.sample(cap.out);
  Row &r = rows[i];
  r.eligible = cap.eligible;
  r.valid = cap.eligible && (d.control & 4) && !digital.fault && !health.fault;
  r.fault = digital.fault || health.fault;
  r.weights = digital.weight;
  if (digital.fault) halted = true;
}

void System::finish_row(Row &r) {
  if (!core.profile() && !core.map.in_table(r.t_eq)) ++out_of_table;
  if (r.escape) ++escapes;
}

// clocked / timer: rng_sequencer phase counts (ImplRun::iteration_cycles)
void System::clocked_thread() {
  const auto &d = c.digital;
  const auto &a = c.analog;
  const double T = o.clock_ns;
  cycle = uint64_t(d.preset); // INIT
  wait(sc_time(T * d.preset, SC_NS));
  for (uint64_t n = 0; n < uint64_t(c.physics.samples) && !halted; ++n) {
    rows.emplace_back();
    Row &r = rows.back();
    r.n = n; r.x = core.x; r.q = core.coarse();
    r.t_latch_c = core.latch_ns(core.x + a.coarse_offset_v);
    prepared = digital.compute(r.q);
    r.code = prepared.code;
    if (prepared.fault) { r.fault = 1; halted = true; break; }
    auto dec = core.entropy(r.q, applied_code(prepared));
    r.raw = dec.raw; r.p = dec.p; r.h = dec.h; r.minh = dec.minh; r.noise_v = dec.noise_v; r.drift_v = dec.drift_v;
    r.t_latch_e = core.latch_ns(dec.dv);
    accept(rows.size() - 1, digital.capture(dec.raw), dec.raw);
    // rails valid `latch` clocks into EVAL (profile: the calibrated co-simulation values)
    const int lc = core.profile() ? a.coarse_latch_clocks : int(std::ceil(r.t_latch_c / T));
    const int le = core.profile() ? a.entropy_latch_clocks : int(std::ceil(r.t_latch_e / T));
    if (!d.self_timed() && !core.profile() && (lc >= d.eval || le >= d.eval)) ++latch_late; // RTL: HALT
    const double window = d.update * T;
    double t = window;
    if (o.arch == "timer") {
      t = core.timer.pulse();
      if (t > window) { ++overruns; t = window; } // U_RELEASE disconnects the tails
    }
    core.fold(dec.raw, t, d.preset * T, r);
    finish_row(r);
    const int calc = std::max(prepared.cycles, d.calc_cycles);
    const int cycles = 11 + 2 * d.settle + d.eval_clocks(lc) + d.eval_clocks(le) + d.preset + d.update + calc;
    wait(sc_time(T * cycles, SC_NS));
    cycle += uint64_t(cycles);
    r.cycle = cycle;
    r.t_ns = sc_time_stamp().to_seconds() * 1e9;
  }
  done = true;
  sc_stop();
}

// self-timed analogue loop
void System::analog_thread() {
  const auto &a = c.analog;
  const bool lockstep = o.arch == "lockstep";
  const double tau = o.preset_r_kohm * o.c_pf;
  const double t_preset = o.preset_ns > 0 ? o.preset_ns : 10 * tau;
  auto ns = [](double t) { return sc_time(t, SC_NS); };
  auto now = [] { return sc_time_stamp().to_seconds() * 1e9; };
  wait(ns(t_preset)); // INIT
  for (uint64_t n = 0; n < uint64_t(c.physics.samples) && !halted; ++n) {
    rows.emplace_back();
    const size_t i = rows.size() - 1;
    rows[i].n = n; rows[i].x = core.x;
    wait(ns(o.settle_ns));                                   // C_ROUTE
    const bool q = core.coarse();
    rows[i].q = q;
    const double tc = core.latch_ns(core.x + a.coarse_offset_v);
    rows[i].t_latch_c = tc;
    if (tc >= o.latch_timeout_ns) ++latch_timeouts;
    wait(ns(tc + o.detect_ns));                              // C_EVAL, completion detected
    const double t_cap = now();
    double applied;
    if (lockstep) {
      queue.push_back({true, q, i, sc_time_stamp(), 0});
      wait(ack);                                             // CALC through the synchroniser
      if (halted) break;
      rows[i].code = prepared.code;
      applied = applied_code(prepared);
      rows[i].t_wait_digital = now() - t_cap;
      const double t_e = std::max(t_cap + o.settle_ns, now() + o.dac_settle_ns);
      wait(ns(t_e - now()));                                 // E_ROUTE/E_SETTLE, DAC settled
    } else {
      wait(ns(o.settle_ns));
      applied = trim_reg;
      rows[i].code = trim_reg;
    }
    auto dec = core.entropy(q, applied);
    Row &r = rows[i];
    r.raw = dec.raw; r.p = dec.p; r.h = dec.h; r.minh = dec.minh; r.noise_v = dec.noise_v; r.drift_v = dec.drift_v;
    r.t_latch_e = core.latch_ns(dec.dv);
    if (r.t_latch_e >= o.latch_timeout_ns) ++latch_timeouts;
    wait(ns(r.t_latch_e + o.detect_ns));                     // E_EVAL
    if (lockstep || int(queue.size()) < o.fifo_depth) queue.push_back({false, dec.raw, i, sc_time_stamp(), 0});
    else ++fifo_overflow;                                    // free: decision lost to the digital
    wait(ns(t_preset));                                      // PRESET write bank
    const double t = core.timer.pulse();
    wait(ns(t));                                             // fold one-shot
    core.fold(dec.raw, t, t_preset, rows[i]);
    finish_row(rows[i]);
    wait(ns(o.detect_ns));                                   // bank swap
    rows[i].t_ns = now();
  }
  for (int k = 0; k < 1000 && !queue.empty(); ++k) wait(ns(o.clock_ns)); // drain
  done = true;
  sc_stop();
}

// clock domain: 2-FF synchronised requests, one per clock, CALC as in the RTL
void System::digital_thread() {
  const auto &d = c.digital;
  int busy = 0;
  const int step = d.fast_step;
  while (true) {
    wait(clk.posedge_event());
    ++cycle;
    if (busy > 0) { if (--busy == 0) ack.notify(SC_ZERO_TIME); continue; }
    for (auto &r : queue) if (r.posted < sc_time_stamp()) ++r.edges;
    if (queue.empty() || queue.front().edges < o.sync_stages) continue;
    const Request q = queue.front();
    queue.pop_front();
    if (q.compute) {
      prepared = digital.compute(q.bit);
      if (prepared.fault) { rows[q.row].fault = 1; halted = true; ack.notify(SC_ZERO_TIME); continue; }
      busy = std::max(prepared.cycles, d.calc_cycles);
      if (busy == 0) ack.notify(SC_ZERO_TIME);
    } else if (o.arch == "lockstep") {
      accept(q.row, digital.capture(q.bit), q.bit);
    } else { // free: background offset tracker, w0 only
      if (d.mode() != 0) { // mode 0: no trim
        w0 = std::clamp(w0 + (q.bit ? step : -step), -DigitalConfig::BOUND[0], DigitalConfig::BOUND[0]);
        trim_reg = std::clamp(round_q8(w0), -200, 200);
      }
      const bool trained = ++free_samples > uint32_t(d.train_samples);
      if (trained) health.sample(q.bit);
      Row &r = rows[q.row];
      r.eligible = trained;
      r.valid = trained && (d.control & 4) && !health.fault;
      r.fault = health.fault;
      r.weights = {w0, 0, 0, 0, 0, 0, 0, 0};
    }
  }
}

void write_results(const System &s, const std::string &prefix) {
  std::ofstream o(prefix + ".csv");
  o << std::setprecision(17)
    << "n,cycle,t_ns,x,xnext,q,raw,code,eligible,valid,fault,escape,first,p,h,minh,noise_v,drift_v,"
       "t_fold,t_eq,slope,offset,curvature,share,preset_residual,t_latch_c,t_latch_e,t_wait_digital";
  for (int k = 0; k < 8; ++k) o << ",w" << k;
  o << '\n';
  for (const auto &r : s.rows) {
    o << r.n << ',' << r.cycle << ',' << r.t_ns << ',' << r.x << ',' << r.xnext
      << ',' << r.q << ',' << r.raw << ',' << r.code << ',' << r.eligible << ','
      << r.valid << ',' << r.fault << ',' << r.escape << ',' << r.first << ',' << r.p << ',' << r.h << ','
      << r.minh << ',' << r.noise_v << ',' << r.drift_v << ',' << r.t_fold << ',' << r.t_eq << ',' << r.slope
      << ',' << r.offset << ',' << r.curvature << ',' << r.share << ',' << r.preset_residual << ','
      << r.t_latch_c << ',' << r.t_latch_e << ',' << r.t_wait_digital;
    for (auto w : r.weights) o << ',' << w;
    o << '\n';
  }
  const double t_end = s.rows.empty() ? 0 : s.rows.back().t_ns;
  const auto &opt = s.o;
  std::ofstream j(prefix + ".json");
  j << std::setprecision(10) << "{\n\"arch\": \"" << opt.arch << "\",\n\"map\": \"" << opt.map
    << "\",\n\"corner\": \"" << opt.corner << "\",\n\"mode\": " << s.c.digital.mode()
    << ",\n\"scenario\": \"" << s.c.physics.scenario << "\",\n\"seed\": " << s.c.physics.seed
    << ",\n\"clock_ns\": " << opt.clock_ns << ",\n\"c_state_pf\": " << opt.c_pf
    << ",\n\"t_fold_nominal_ns\": " << opt.t_fold_ns << ",\n\"timer_factor\": " << s.core.timer.factor
    << ",\n\"iterations\": " << s.rows.size() << ",\n\"halted\": " << (s.halted ? "true" : "false")
    << ",\n\"escapes\": " << s.escapes << ",\n\"window_overruns\": " << s.overruns
    << ",\n\"latch_late\": " << s.latch_late << ",\n\"latch_timeouts\": " << s.latch_timeouts
    << ",\n\"fifo_overflow\": " << s.fifo_overflow << ",\n\"out_of_table\": " << s.out_of_table
    << ",\n\"health_fault\": " << (s.health.fault ? "true" : "false")
    << ",\n\"digital_fault\": " << (s.digital.fault ? "true" : "false")
    << ",\n\"t_end_ns\": " << t_end
    << ",\n\"rate_mbps\": " << (t_end > 0 ? 1e3 * double(s.rows.size()) / t_end : 0) << "\n}\n";
  if (!o || !j) throw std::runtime_error("result write failed");
}
} // namespace rng::impl::fold

using namespace rng::impl;
using namespace rng::impl::fold;

int sc_main(int argc, char **argv) {
  try {
    std::string config, out = "fold";
    Options o;
    int mode = -1, eval = -1, settle = -1, preset = -1, update = -1, self_timed_eval = -1;
    long long seed = -1, samples = -1;
    for (int i = 1; i + 1 < argc; i += 2) {
      const std::string k = argv[i], v = argv[i + 1];
      auto num = [&] { return std::stod(v); };
      if (k == "--config") config = v;
      else if (k == "--out") out = v;
      else if (k == "--arch") o.arch = v;
      else if (k == "--map") o.map = v;
      else if (k == "--corner") o.corner = v;
      else if (k == "--mode") mode = std::stoi(v);
      else if (k == "--seed") seed = std::stoll(v);
      else if (k == "--samples") samples = std::stoll(v);
      else if (k == "--eval") eval = std::stoi(v);
      else if (k == "--settle") settle = std::stoi(v);
      else if (k == "--preset") preset = std::stoi(v);
      else if (k == "--update") update = std::stoi(v);
      else if (k == "--self-timed-eval") self_timed_eval = std::stoi(v);
      else if (k == "--clock-ns") o.clock_ns = num();
      else if (k == "--c-pf") o.c_pf = num();
      else if (k == "--t-fold-ns") o.t_fold_ns = num();
      else if (k == "--timer-error") o.timer_error = num();
      else if (k == "--timer-track") o.timer_track = num();
      else if (k == "--timer-jitter") o.timer_jitter = num();
      else if (k == "--timer-seed") o.timer_seed = std::stoull(v);
      else if (k == "--settle-ns") o.settle_ns = num();
      else if (k == "--dac-settle-ns") o.dac_settle_ns = num();
      else if (k == "--detect-ns") o.detect_ns = num();
      else if (k == "--preset-r-kohm") o.preset_r_kohm = num();
      else if (k == "--preset-ns") o.preset_ns = num();
      else if (k == "--latch-t0-ns") o.latch_t0_ns = num();
      else if (k == "--latch-tau-ns") o.latch_tau_ns = num();
      else if (k == "--latch-timeout-ns") o.latch_timeout_ns = num();
      else if (k == "--sync-stages") o.sync_stages = std::stoi(v);
      else if (k == "--fifo-depth") o.fifo_depth = std::stoi(v);
      else throw std::invalid_argument("unknown option " + k);
    }
    if (o.arch != "clocked" && o.arch != "timer" && o.arch != "lockstep" && o.arch != "free")
      throw std::invalid_argument("--arch clocked | timer | lockstep | free");
    if (o.map != "table" && o.map != "profile") throw std::invalid_argument("--map table | profile");
    if (o.map == "profile" && o.arch == "timer") throw std::invalid_argument("timer needs --map table");
    auto c = read_impl_config(config);
    auto &d = c.digital;
    if (mode >= 0) d.control = (d.control & ~0x60u) | (uint32_t(mode) << 5);
    if (seed >= 0) c.physics.seed = uint64_t(seed);
    if (samples > 0) c.physics.samples = int(samples);
    if (eval > 0) d.eval = eval;
    if (settle > 0) d.settle = settle;
    if (preset > 0) d.preset = preset;
    if (update > 0) d.update = update;
    if (self_timed_eval >= 0) d.control = self_timed_eval ? d.control | 0x200 : d.control & ~0x200u;
    c.physics.training = std::min(c.physics.training, c.physics.samples - 1);
    std::string why;
    if (!d.valid(&why)) throw std::invalid_argument("configuration: " + why);
    if (d.overlap() || d.no_map() || d.noise_monitor() || d.out_select() || d.coarse_limit || d.auto_reinit() ||
        c.analog.dac_lsb_codes != 1 || c.analog.dac_mismatch_sigma > 0 || c.analog.dac_fraction)
      throw std::invalid_argument("rng_fold_sc covers the reset-bank digital options only");
    sc_clock clk("clk", sc_time(o.clock_ns, SC_NS));
    System sys("system", c, o);
    sys.clk(clk);
    sc_start();
    write_results(sys, out);
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
