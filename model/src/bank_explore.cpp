// Filter-bank / decorrelation exploration harness (study model, not RTL).
//
// Re-runs the behavioural study's acquisition loop (rng::Run::execute for the
// count-DAC binary architectures A0..A2) with three things made pluggable:
//   --bank   how the delay line / counters form slow features
//   --adapt  how the DFE weights adapt (study LMS, adaptive Gram-Schmidt
//            decorrelation, normalised GS, Newton/RLS-style reference)
//   --plant  the disturbance law (the study's band law, or an exponential
//            memory law that is not aligned with any bank)
// The analogue model, noise, receiver, fault and health logic are the study's
// own classes, so `--bank disjoint --adapt lms --plant study` reproduces A2,
// `--bank none` reproduces A1 and `--adapt none` reproduces A0 exactly.
//
// Usage: rng_bank --config base.yaml [--set key=value ...] --bank B --adapt A
//                 --plant P --seeds a:b --rates r1,r2,... [--continuous]
//                 [--trace prefix]
// One JSON line per (seed, rate) on stdout.
#include "model.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <numeric>
#include <sstream>
#include <stdexcept>

using namespace rng;

namespace {
double entropy(double p) {
  return p <= 0 || p >= 1 ? 0 : -p * std::log2(p) - (1 - p) * std::log2(1 - p);
}

// ---------------------------------------------------------------- banks ----
// Slow features from the bipolar raw history. `bits[d-1]` is delay d.
struct Bank {
  std::string kind;
  std::vector<std::pair<int, int>> bands; // inclusive delay ranges
  std::vector<double> taus;               // leaky integrators
  std::vector<double> leaky;
  std::deque<int> bits;
  explicit Bank(const std::string &k) : kind(k) {
    auto dyadic = std::vector<std::pair<int, int>>{{3, 6}, {7, 14}, {15, 30}, {31, 62}};
    if (k == "none") {
    } else if (k == "disjoint" || k == "disjoint_own" || k == "haar") {
      bands = dyadic;
    } else if (k == "nested") {
      bands = {{3, 6}, {3, 14}, {3, 30}, {3, 62}};
    } else if (k == "uniform") {
      bands = {{3, 17}, {18, 32}, {33, 47}, {48, 62}};
    } else if (k == "dyadic8") {
      bands = {{3, 4}, {5, 6}, {7, 10}, {11, 14}, {15, 22}, {23, 30}, {31, 46}, {47, 62}};
    } else if (k == "leaky4") {
      taus = {4, 8, 16, 32};
    } else if (k == "leaky_long") {
      taus = {4, 16, 64, 256};
    } else
      throw std::invalid_argument("bank " + k);
    bits.assign(64, 1); // study reset: history all +1
    // Leaky integrators start at +1 too, matching the all-ones history.
    leaky.assign(taus.size(), 1.0);
  }
  int size() const { return int(bands.size() + taus.size()); }
  double band(int lo, int hi) const {
    double s = 0;
    for (int d = lo; d <= hi; ++d)
      s += bits[d - 1];
    return s / (hi - lo + 1);
  }
  // Features as seen at acquisition time (history before the new bit).
  std::vector<double> features() const {
    std::vector<double> f;
    for (auto [lo, hi] : bands)
      f.push_back(band(lo, hi));
    if (kind == "haar") { // adjacent differences + overall mean (same span)
      std::vector<double> d = {f[0] - f[1], f[1] - f[2], f[2] - f[3],
                               (4 * f[0] + 8 * f[1] + 16 * f[2] + 32 * f[3]) / 60};
      f = d;
    }
    // Leaky integrators are delayed by 2 so they, like the bands, exclude
    // the delay-1/2 bits that the fast path already uses.
    for (double v : leaky)
      f.push_back(v);
    return f;
  }
  void push(int s) {
    // leaky state update uses the bit leaving the fast window (delay 2 -> 3)
    for (size_t j = 0; j < taus.size(); ++j)
      leaky[j] += (bits[1] - leaky[j]) / taus[j];
    bits.push_front(s);
    bits.pop_back();
  }
};

// --------------------------------------------------------------- adapters --
struct Adapter {
  std::string kind;
  int n;
  double rate, lsb, range, mu = 1. / 256, lambda = 1 - 1. / 1024;
  std::vector<double> w, p;
  std::vector<std::vector<double>> c, P;
  bool saturation = false;
  Adapter(const std::string &k, int size, double r, const Config &cfg)
      : kind(k), n(size), rate(r), lsb(cfg.lsb), range(cfg.coef_range),
        w(size, 0), p(size, 1), c(size, std::vector<double>(size, 0)),
        P(size, std::vector<double>(size, 0)) {
    for (int i = 0; i < n; ++i)
      P[i][i] = 1 - lambda; // ~ (1-lambda) R^-1 with R ~ I
  }
  // Transformed input u = L f (identity unless decorrelating).
  std::vector<double> input(const std::vector<double> &f) const {
    if (kind != "gs" && kind != "gsn")
      return f;
    std::vector<double> u(n);
    for (int i = 0; i < n; ++i) {
      u[i] = f[i];
      for (int j = 0; j < i; ++j)
        u[i] -= c[i][j] * u[j];
    }
    return u;
  }
  double correction(const std::vector<double> &f) const {
    auto u = input(f);
    return std::inner_product(w.begin(), w.end(), u.begin(), 0.);
  }
  void set(int i, double v) {
    bool sat = false;
    w[i] = quantize(v, lsb, range, sat);
    saturation |= sat;
  }
  void update(const std::vector<double> &f, int bit) {
    if (kind == "none")
      return;
    double s = bit ? 1 : -1;
    if (kind == "lms") {
      for (int i = 0; i < n; ++i)
        set(i, w[i] + rate * s * f[i]);
      return;
    }
    if (kind == "gs" || kind == "gsn") {
      auto u = input(f);
      for (int i = 0; i < n; ++i)
        set(i, w[i] + rate * s * u[i] / (kind == "gsn" ? std::max(p[i], 1e-3) : 1.));
      for (int i = 0; i < n; ++i) {
        p[i] += mu * (u[i] * u[i] - p[i]);
        for (int j = 0; j < i; ++j)
          c[i][j] += mu * u[i] * u[j] / std::max(p[j], 1e-3);
      }
      return;
    }
    if (kind == "newton") { // w += rate * R^-1 f s, R tracked by EW-RLS
      std::vector<double> Pf(n, 0);
      for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j)
          Pf[i] += P[i][j] * f[j];
      double d = lambda + std::inner_product(f.begin(), f.end(), Pf.begin(), 0.);
      for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j)
          P[i][j] = (P[i][j] - Pf[i] * Pf[j] / d) / lambda;
      for (int i = 0; i < n; ++i) {
        double g = 0;
        for (int j = 0; j < n; ++j)
          g += P[i][j] * f[j];
        set(i, w[i] + rate * s * g / (1 - lambda));
      }
      return;
    }
    throw std::invalid_argument("adapt " + kind);
  }
};

// Exponential-memory plant: bit-driven threshold memory with time constants
// that do not coincide with any bank (the last one exceeds the delay line).
struct ExpPlant {
  std::array<double, 3> tau = {6, 60, 200}, gain = {.008, -.012, .010}, e{1, 1, 1};
  double value() const {
    double v = 0;
    for (int j = 0; j < 3; ++j)
      v += gain[j] * e[j];
    return v;
  }
  void push(int s) {
    for (int j = 0; j < 3; ++j)
      e[j] += (s - e[j]) / tau[j];
  }
};

struct Options {
  std::string base, bank = "disjoint", adapt = "lms", plant = "study", trace;
  std::vector<std::string> sets;
  int seed0 = 1, seed1 = 1, block = 256;
  std::vector<double> rates = {1};
  bool continuous = false;
};

std::string run_one(const Options &o, uint64_t seed, double rate_scale) {
  std::string text;
  {
    std::ifstream f(o.base);
    if (!f)
      throw std::runtime_error("cannot read " + o.base);
    std::stringstream ss;
    ss << f.rdbuf();
    text = ss.str();
  }
  for (auto &s : o.sets) {
    auto eq = s.find('=');
    text += "\n" + s.substr(0, eq) + ": " + s.substr(eq + 1);
  }
  text += "\nseed: " + std::to_string(seed) + "\n";
  Config c = read_config_text(text);
  c.validate();
  if (o.continuous) // adapt throughout; the second half is evaluated
    c.training = c.samples;

  History history; // plant + fast features (study convention)
  Bank bank(o.bank);
  ExpPlant exp_plant;
  Noise noise(c);
  Analog analog(c);
  Receiver coarse, raw;
  int nf = 4 + bank.size();
  Adapter dfe(o.adapt, nf, c.rate * rate_scale, c);
  int last_bit = -1, repetitions = 0;
  bool health_fault = false;
  std::vector<double> block_h;
  double bsum = 0;
  int bcount = 0;
  double test_h = 0, test_minh = 0;
  int test_n = 0, faults = 0;
  std::ofstream trace;
  if (!o.trace.empty()) {
    trace.open(o.trace + "_s" + std::to_string(seed) + ".csv");
    trace.precision(17);
    trace << "n,train,acquired,raw,p,h,correction\n";
  }
  auto steps = [&](Phase p, int k, double u = 0) {
    for (int i = 0; i < k; ++i)
      analog.tick(p, u);
  };
  for (uint64_t n = 0; n < uint64_t(c.samples); ++n) {
    bool train = n < uint64_t(c.training);
    steps(CoarseReset, 2);
    double x = analog.held;
    steps(CoarseEvaluate, c.resolve_ticks);
    bool coarse_ok = coarse.capture(analog.pos, analog.neg, analog.resolved, int(n));
    int q = coarse.value;
    Features sf = history.features(q);
    std::vector<double> f = {sf[0], sf[1], sf[2], sf[3]};
    if (o.bank == "disjoint") // use the study's own counters (exactness check)
      f.insert(f.end(), sf.begin() + 4, sf.end());
    else {
      auto b = bank.features();
      f.insert(f.end(), b.begin(), b.end());
    }
    steps(Disconnect, 1);
    steps(Fold, 8);
    steps(Idle, 1);
    steps(Swap, 1);
    double ideal = dfe.correction(f);
    bool clip = false;
    double u = quantize(ideal, c.lsb, c.dac_range, clip);
    steps(RawReset, 2, u);
    steps(Prepare, c.guard, u);
    double actual = analog.dac;
    double drift = noise.drift();
    double plant = o.plant == "study"
                       ? std::inner_product(c.beta.begin(), c.beta.end(), sf.begin() + 4, 0.)
                       : exp_plant.value();
    double deterministic = c.theta0 + c.theta1 * sf[1] + c.theta2 * sf[2] +
                           c.thetaq * sf[3] + plant + drift +
                           c.epsilon * (c.buffer_gain * analog.pair(x) + c.buffer_offset) -
                           actual;
    auto ns = noise.sample(deterministic);
    double h = entropy(ns.p), minh = -std::log2(std::max(ns.p, 1 - ns.p));
    analog.acquire(deterministic + ns.value);
    steps(RawEvaluate, c.resolve_ticks, u);
    steps(Capture, 1, u);
    double ripple = analog.aperture_max - analog.aperture_min;
    bool ok = raw.capture(analog.pos, analog.neg, analog.resolved, int(n));
    int rbit = -1;
    if (ok) {
      rbit = raw.value;
      repetitions = rbit == last_bit ? repetitions + 1 : 1;
      last_bit = rbit;
      if (repetitions >= c.health_run)
        health_fault = true;
    }
    bool timing = std::abs(actual - std::clamp(u, -c.dac_range, c.dac_range)) >
                      c.settle_tolerance ||
                  ripple > c.settle_tolerance;
    bool fault = !ok || !coarse_ok || analog.overrange || analog.branch_fault ||
                 clip || health_fault || timing;
    bool acquired = ok && !fault;
    faults += fault;
    if (acquired) {
      if (train)
        dfe.update(f, rbit);
      history.push(rbit ? 1 : -1);
      bank.push(rbit ? 1 : -1);
      exp_plant.push(rbit ? 1 : -1);
    }
    // The study counts entropy over all held-out attempts; with continuous
    // adaptation the second half is the evaluation window.
    bool test = o.continuous ? n >= uint64_t(c.samples / 2) : !train;
    if (test) {
      test_h += h;
      test_minh += minh;
      ++test_n;
    }
    bsum += h;
    if (++bcount == o.block) {
      block_h.push_back(bsum / bcount);
      bsum = 0;
      bcount = 0;
    }
    if (trace)
      trace << n << ',' << train << ',' << acquired << ',' << rbit << ',' << ns.p
            << ',' << h << ',' << actual << '\n';
  }
  std::ostringstream js;
  js.precision(8);
  js << "{\"bank\":\"" << o.bank << "\",\"adapt\":\"" << o.adapt << "\",\"plant\":\""
     << o.plant << "\",\"scenario\":\"" << c.scenario << "\",\"continuous\":" << o.continuous
     << ",\"seed\":" << seed << ",\"rate_scale\":" << rate_scale
     << ",\"test_h\":" << test_h / std::max(1, test_n)
     << ",\"test_minh\":" << test_minh / std::max(1, test_n) << ",\"faults\":" << faults
     << ",\"saturation\":" << dfe.saturation << ",\"block\":" << o.block << ",\"curve\":[";
  for (size_t i = 0; i < block_h.size(); ++i)
    js << (i ? "," : "") << block_h[i];
  js << "],\"weights\":[";
  for (int i = 0; i < nf; ++i)
    js << (i ? "," : "") << dfe.w[i];
  js << "]}";
  return js.str();
}
} // namespace

int main(int argc, char **argv) {
  try {
    Options o;
    for (int i = 1; i < argc; ++i) {
      std::string a = argv[i];
      auto next = [&]() -> std::string {
        if (i + 1 >= argc)
          throw std::invalid_argument("missing value for " + a);
        return argv[++i];
      };
      if (a == "--config") o.base = next();
      else if (a == "--set") o.sets.push_back(next());
      else if (a == "--bank") o.bank = next();
      else if (a == "--adapt") o.adapt = next();
      else if (a == "--plant") o.plant = next();
      else if (a == "--trace") o.trace = next();
      else if (a == "--block") o.block = std::stoi(next());
      else if (a == "--continuous") o.continuous = true;
      else if (a == "--seeds") {
        auto s = next();
        auto colon = s.find(':');
        o.seed0 = std::stoi(s.substr(0, colon));
        o.seed1 = colon == std::string::npos ? o.seed0 : std::stoi(s.substr(colon + 1));
      } else if (a == "--rates") {
        o.rates.clear();
        std::stringstream ss(next());
        std::string t;
        while (std::getline(ss, t, ','))
          o.rates.push_back(std::stod(t));
      } else
        throw std::invalid_argument("unknown argument " + a);
    }
    if (o.plant != "study" && o.plant != "exp")
      throw std::invalid_argument("plant");
    for (int s = o.seed0; s <= o.seed1; ++s)
      for (double r : o.rates)
        std::cout << run_one(o, uint64_t(s), r) << '\n';
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
