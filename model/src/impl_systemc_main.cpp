// SystemC / SystemC-AMS implementation model driver.
//   rng_impl_sc --config FILE [--mode 0..3] [--seed N] [--samples N] --out PREFIX
// Writes PREFIX.csv with one row per captured acquisition (same column names
// as rng_impl where they exist) and PREFIX.json.
#include "impl_systemc.h"
#include <fstream>
#include <iomanip>
#include <iostream>

using namespace rng::impl;
using namespace rng::impl::sysc;

SC_MODULE(Recorder) {
  sc_in<bool> clk, monitor_valid, eligible, cfault, hfault, raw;
  sc_in<int> phase;
  Correction *dut = nullptr;
  MacroTdf *macro = nullptr;
  const ImplConfig *c = nullptr;
  uint64_t cycle = 0;
  struct Row { uint64_t cycle; int raw, eligible, valid, fault; std::array<int, 8> w; std::array<int, 4> l; int combined; };
  std::vector<Row> rows;
  bool halted = false;
  SC_CTOR(Recorder) { SC_METHOD(tick); sensitive << clk.pos(); dont_initialize(); }
  void tick() {
    ++cycle;
    if (monitor_valid.read()) {
      Row r{cycle, raw.read(), eligible.read(), 0, cfault.read() || hfault.read(), {}, {}, dut->combined_last};
      const auto &d = c->digital;
      // raw_valid_o of chaotic_rng_digital_top (health_fault is the registered alarm)
      r.valid = eligible.read() && (d.control & 4) && (d.control & 1) && !cfault.read() && !hfault.read();
      for (int k = 0; k < 8; ++k) r.w[k] = dut->weight[k];
      for (int k = 0; k < 4; ++k) r.l[k] = dut->lfsr[k];
      rows.push_back(r);
    }
    // stop after the last acquisition's fold/bank swap so xnext is complete
    if (int(rows.size()) >= c->physics.samples && phase.read() == U_RELEASE) sc_stop();
    if (phase.read() == HALT) { halted = true; sc_stop(); }
  }
};

int sc_main(int argc, char **argv) {
  try {
    std::string config, out = "impl_sc";
    int mode = -1;
    long long seed = -1, samples = -1;
    for (int i = 1; i + 1 < argc; i += 2) {
      std::string k = argv[i], v = argv[i + 1];
      if (k == "--config") config = v;
      else if (k == "--out") out = v;
      else if (k == "--mode") mode = std::stoi(v);
      else if (k == "--seed") seed = std::stoll(v);
      else if (k == "--samples") samples = std::stoll(v);
      else throw std::invalid_argument("unknown option " + k);
    }
    auto c = read_impl_config(config);
    if (mode >= 0) c.digital.control = (c.digital.control & ~0x60u) | (uint32_t(mode) << 5);
    if (seed >= 0) c.physics.seed = uint64_t(seed);
    if (samples > 0) c.physics.samples = int(samples);
    c.physics.training = std::min(c.physics.training, c.physics.samples - 1);
    if (auto u = unsupported(c.digital); !u.empty())
      throw std::invalid_argument("SystemC model does not implement revision-8 option " + u);

    sc_clock clk("clk", 2, SC_NS);
    sc_signal<bool> latch_p, latch_n, pending, cfault, start, capture, raw, coarse, trim_en,
        raw_o, mvalid, eligible, trained, hfault;
    sc_signal<int> phase, trim;
    sca_tdf::sca_signal<double> state;
    Sequencer seq("rng_sequencer", c.digital);
    Correction cor("digital_correction", c.digital);
    Health health("raw_health", c.digital);
    MacroTdf macro("chaotic_rng_analog", c);
    Recorder rec("recorder");
    seq.clk(clk); seq.latch_p(latch_p); seq.latch_n(latch_n); seq.pending(pending); seq.cfault(cfault);
    seq.phase(phase); seq.start(start); seq.capture(capture); seq.raw(raw); seq.coarse(coarse); seq.trim_en(trim_en);
    cor.clk(clk); cor.start(start); cor.capture(capture); cor.coarse_i(coarse); cor.raw_i(raw);
    cor.pending_o(pending); cor.fault_o(cfault); cor.raw_o(raw_o); cor.monitor_valid_o(mvalid);
    cor.eligible_o(eligible); cor.trained_o(trained); cor.trim_o(trim);
    health.clk(clk); health.valid(mvalid); health.bit(raw_o); health.trained(trained); health.fault_o(hfault);
    macro.phase(phase); macro.trim(trim); macro.trim_en(trim_en);
    macro.latch_p(latch_p); macro.latch_n(latch_n); macro.state(state);
    rec.clk(clk); rec.monitor_valid(mvalid); rec.eligible(eligible); rec.cfault(cfault); rec.hfault(hfault);
    rec.raw(raw_o); rec.phase(phase);
    rec.dut = &cor; rec.macro = &macro; rec.c = &c;
    sc_start();

    std::ofstream o(out + ".csv");
    o << std::setprecision(17) << "n,cycle,x,xnext,q,raw,code,combined,eligible,valid,fault,noise_v,drift_v,p,h,minh";
    for (int k = 0; k < 8; ++k) o << ",w" << k;
    for (int k = 0; k < 4; ++k) o << ",lfsr" << k;
    o << '\n';
    for (size_t n = 0; n < rec.rows.size(); ++n) {
      const auto &r = rec.rows[n];
      const auto &a = macro.acq.at(n);
      if (a.raw != r.raw) throw std::logic_error("captured raw differs from analogue decision");
      o << n << ',' << r.cycle << ',' << a.x << ',' << a.xnext << ',' << a.q << ',' << r.raw << ',' << a.code << ','
        << r.combined << ',' << r.eligible << ',' << r.valid << ',' << r.fault << ',' << a.noise_v << ',' << a.drift_v
        << ',' << a.p << ',' << a.h << ',' << a.minh;
      for (int w : r.w) o << ',' << w;
      for (int l : r.l) o << ',' << l;
      o << '\n';
    }
    std::ofstream j(out + ".json");
    j << "{\n\"architecture\": \"I" << c.digital.mode() << "\",\n\"scenario\": \"" << c.physics.scenario
      << "\",\n\"seed\": " << c.physics.seed << ",\n\"simulator\": \"SystemC 3.0.2 / SystemC-AMS 2.3.4 "
      << "(clocked RTL-structured digital + TDF calibrated macro)\",\n\"acquisitions\": " << rec.rows.size()
      << ",\n\"cycles\": " << rec.cycle << ",\n\"halted\": " << (rec.halted ? "true" : "false") << "\n}\n";
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
