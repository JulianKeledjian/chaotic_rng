#include "model.h"
#include <cmath>
#include <iostream>
#include <random>
#include <stdexcept>
using namespace rng;
int count = 0;
void check(bool b, const char *what) {
  ++count;
  if (!b)
    throw std::runtime_error(what);
}
void near(double a, double b, double tol, const char *what) {
  check(std::abs(a - b) <= tol, what);
}
void unit() {
  for (int a = 0; a < 2; ++a)
    for (int b = 0; b < 2; ++b) {
      check(multiply(a, b) == (a == b), "XNOR truth table");
      check(multiply(a, b, false) == (a && b), "AND truth table");
    }
  History h;
  std::mt19937 g(89);
  for (int t = 0; t < 10000; ++t) {
    h.push(t < 100 ? -1 : t < 200 ? 1 : (g() & 1 ? 1 : -1));
    for (int j = 0; j < 4; ++j) {
      int direct = 0;
      for (int k = lag[j]; k < lag[j] + length[j]; ++k)
        direct += h.at(k);
      check(direct == h.sums[j], "rolling disjoint lag window");
      check(std::abs(h.sums[j]) <= length[j], "signed sum endpoint");
    }
  }
  bool sat = false;
  near(quantize(100, .001, .02, sat), .02, 1e-12, "positive saturation");
  check(sat, "saturation indication");
  near(quantize(-100, .001, .02, sat), -.02, 1e-12, "negative saturation");
  check(Lfsr().period() == 65535, "16-bit maximal LFSR period");
  check(Lfsr(4, 1, 0xC).period() == 15, "4-bit maximal LFSR period");
  bool rejected = false;
  try {
    Lfsr bad(16, 0);
  } catch (...) {
    rejected = true;
  }
  check(rejected, "all-zero LFSR rejected");
  for (unsigned stages = 1; stages <= 4; ++stages)
    for (unsigned code = 0; code < (1u << stages); ++code) {
      int ones = 0;
      for (unsigned pattern = 0; pattern < (1u << stages); ++pattern) {
        std::vector<bool> u(stages);
        bool golden = false;
        for (unsigned j = 0; j < stages; ++j) {
          u[j] = (pattern >> j) & 1;
          golden = u[j] ? bool((code >> j) & 1) : golden;
        }
        check(golden == MuxChain::golden(code, u),
              "exhaustive MUX truth table");
        ones += golden;
      }
      near(double(ones) / (1u << stages), double(code) / (1u << stages), 1e-12,
           "independent MUX probability");
    }
  for (unsigned stages : {4, 6, 8, 10}) {
    MuxChain m(stages);
    std::vector<bool> u(stages, true);
    for (unsigned t = 0; t < 30; ++t) {
      auto b = m.clock(5, u, t);
      check(b.valid == (t >= stages - 1), "pipeline validity");
      if (b.valid)
        check(b.tag == t - stages + 1, "pipeline tag latency");
    }
  }
  // Every small deterministic selector trace, every coefficient, against
  // diagonal pipeline input histories (not marginal probability assumptions).
  for (unsigned code = 0; code < 16; ++code) {
    MuxChain m(4);
    std::vector<std::vector<bool>> trace;
    for (int t = 0; t < 40; ++t) {
      std::vector<bool> u(4);
      for (int j = 0; j < 4; ++j)
        u[j] = ((t * 7 + j * 3) >> j) & 1;
      trace.push_back(u);
      auto b = m.clock(code, u, t);
      if (b.valid) {
        bool y = false;
        for (int j = 0; j < 4; ++j)
          y = trace[t - 3 + j][j] ? bool((code >> j) & 1) : y;
        check(b.bit == y, "pipeline diagonal golden");
      }
    }
  }
  for (int hist = 0; hist < 16; ++hist)
    for (int coeff = 0; coeff < 16; ++coeff) {
      int sum = 0, golden = 0;
      for (int t = 0; t < 4; ++t) {
        bool a = (hist >> t) & 1, b = (coeff >> t) & 1;
        sum += multiply(a, b) ? 1 : -1;
        golden += (a ? 1 : -1) * (b ? 1 : -1);
      }
      check(sum == golden, "tiny exhaustive SC accumulation");
    }
  Config c;
  Dfe d(c);
  d.write(0, .001);
  near(d.read(0), .001, 1e-12, "debug register read/write");
  c.freeze = true;
  Dfe frozen(c);
  Features f{1, 1, -1, 1, 1, 1, 1, 1};
  frozen.update(f, 1, 2);
  check(frozen.updates == 0, "freeze stops updates");
  d.update(f, 1, 2);
  near(d.read(2), -c.rate, 1e-12, "captured features adaptation sign");
}
void protocol() {
  Receiver r;
  check(!r.capture(false, false, false, 0), "unresolved fails");
  check(!r.capture(true, true, true, 0), "invalid dual rail fails");
  check(r.capture(true, false, true, 0), "dual rail capture");
  check(!r.capture(false, true, true, 0), "stale capture fails");
  check(r.value, "decision register retains captured state");
  Config c;
  c.samples = 256;
  c.training = 128;
  Run a(c, 0), b(c, 2);
  a.reference();
  b.reference();
  for (int i = 0; i < c.samples; ++i) {
    near(a.rows[i].x, b.rows[i].x, 0, "trim independent of physical map");
    near(a.rows[i].xnext, c.vref - a.analog.slope() * std::abs(a.rows[i].x),
         1e-14, "physical pair integration map");
    check(a.rows[i].q == (a.rows[i].x >= 0), "coarse sign before fold");
  }
  check(b.dfe.updates <= 128, "training/test separation");
  c.freeze = true;
  Run f(c, 2);
  f.reference();
  check(f.dfe.updates == 0, "frozen simulation");
}
void regression() {
  Config c;
  c.samples = 512;
  c.training = 256;
  c.noise = "off";
  Run a(c, 2), b(c, 2);
  a.reference();
  c.unrelated_seed = 999;
  b.c = c;
  b.reference();
  for (int i = 0; i < c.samples; ++i) {
    check(a.rows[i].raw == b.rows[i].raw,
          "noise-off unrelated seed invariance");
    near(a.rows[i].h, 0, 0, "noise-off state entropy zero");
  }
  c.noise = "ar";
  c.rho = .99;
  Noise n(c);
  auto ns = n.sample(0);
  near(ns.innovation, c.sigma * std::sqrt(1 - c.rho * c.rho), 1e-15,
       "conditional AR innovation variance");
  c.noise = "iid";
  Noise x(c), y(c);
  for (int i = 0; i < 1000; ++i)
    near(x.sample(.001).value, y.sample(-.002).value, 0,
         "paired physical innovation");
  c.selector = "iid";
  Features w{}, f{};
  w[4] = .008;
  f[4] = .5;
  History hist;
  double sq16 = 0, sq1024 = 0;
  for (int seed = 1; seed <= 100; ++seed) {
    c.seed = seed;
    c.stream = 16;
    Arithmetic s(c);
    auto r = s.compute(3, f, hist, w, 0);
    sq16 += std::pow(r.value - r.ideal, 2);
    c.stream = 1024;
    Arithmetic l(c);
    r = l.compute(3, f, hist, w, 0);
    sq1024 += std::pow(r.value - r.ideal, 2);
  }
  check(sq1024 < sq16 * .2, "independent selector ensemble RMS convergence");
}
void stress() {
  for (auto fault : {"timeout", "rails", "stale", "stuck0", "stuck1", "stall",
                     "drop", "misalign", "bank", "saturation", "overflow"}) {
    Config c;
    c.samples = 128;
    c.training = 64;
    c.fault = fault;
    c.health_run = 8;
    Run r(c, 3);
    r.reference();
    int bad = 0;
    for (auto &row : r.rows)
      bad += row.fault;
    check(bad > 0, "fault detected");
    check(r.rows.back().valid == 0, "fault blocks production");
  }
  Config c;
  c.samples = 128;
  c.training = 64;
  c.x0 = .2;
  Run r(c, 0);
  r.reference();
  check(r.analog.overrange, "physical overrange, no clipping");
  c.x0 = .037;
  c.selector = "raw";
  Run reused(c, 3);
  reused.reference();
  check(reused.rows.size() == 128, "raw selector dependency stress supported");
}
int main(int argc, char **argv) {
  try {
    std::string suite = argc > 1 ? argv[1] : "unit";
    if (suite == "unit")
      unit();
    else if (suite == "protocol")
      protocol();
    else if (suite == "regression")
      regression();
    else if (suite == "stress")
      stress();
    else
      throw std::runtime_error("unknown suite");
    std::cout << suite << ": " << count << " checks passed\n";
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "FAIL: " << e.what() << '\n';
    return 1;
  }
}
