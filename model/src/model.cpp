#include "model.h"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <numeric>
#include <set>
#include <sstream>
#include <stdexcept>
namespace rng {
namespace {
double entropy(double p) {
  return p <= 0 || p >= 1 ? 0 : -p * std::log2(p) - (1 - p) * std::log2(1 - p);
}
std::string trim(std::string s) {
  auto a = s.find_first_not_of(" \t\r\n\"'");
  if (a == s.npos)
    return {};
  auto b = s.find_last_not_of(" \t\r\n\"'");
  return s.substr(a, b - a + 1);
}
double cdf(double x) { return .5 * std::erfc(-x / std::sqrt(2.)); }
} // namespace
void Config::validate() const {
  if (waveform_samples < 0 || waveform_samples > 256 || samples <= 0 ||
      training < 0 || training >= samples || tier < 0 || tier > 1 ||
      stream < 1 || stream > 4096 || stages < 1 || stages > 10 ||
      lfsr_bits < 2 || lfsr_bits > 16 || guard < 0 || resolve_ticks < 1 ||
      health_run < 2)
    throw std::invalid_argument("invalid integer configuration");
  if (cap <= 0 || tick <= 0 || sigma < 0 || std::abs(rho) >= 1 || scale <= 0 ||
      coef_range <= 0 || dac_range <= 0 || lsb <= 0 || dac_tau < 0 ||
      vlin < 0 || regen_tau <= 0 || range <= 0 || rail <= 0 || gain <= 0 ||
      rate < 0 || gh <= gl || gout < 0 || leakage < 0)
    throw std::invalid_argument("invalid physical configuration");
  if (pair_a_sigma < 0 || pair_b_sigma < 0 || regen_sigma < 0 ||
      buffer_sigma < 0 || dac_sigma < 0 || switch_sigma < 0 ||
      common_sigma < 0 || trim_impedance <= 0)
    throw std::invalid_argument("invalid noise channel parameter");
  if (std::set<std::string>{"off", "iid", "ar", "impulse", "drift"}.count(
          noise) == 0)
    throw std::invalid_argument("unknown noise mode");
  if (std::set<std::string>{"independent", "shared", "offset", "time", "raw",
                            "locked", "iid"}
          .count(selector) == 0)
    throw std::invalid_argument("unknown selector mode");
  if (sng != "threshold" && sng != "mux")
    throw std::invalid_argument("unknown SNG");
  if (dac != "count" && dac != "direct")
    throw std::invalid_argument("unknown DAC");
  if (std::set<std::string>{"none", "timeout", "rails", "stale", "stuck0",
                            "stuck1", "stall", "repeat", "drop", "misalign",
                            "bank", "saturation", "overflow", "unsettled"}
          .count(fault) == 0)
    throw std::invalid_argument("unknown fault");
  Lfsr check(lfsr_bits, 1, polynomial);
  (void)check;
}
Config read_config(const std::string &path) {
  if (path.empty())
    return Config{};
  std::ifstream in(path);
  if (!in)
    throw std::runtime_error("cannot read " + path);
  std::stringstream text;
  text << in.rdbuf();
  return read_config_text(text.str());
}
Config read_config_text(const std::string &text) {
  Config c;
  std::istringstream in(text);
  std::string line;
  int num = 0;
  while (std::getline(in, line)) {
    ++num;
    line = line.substr(0, line.find('#'));
    if (trim(line).empty())
      continue;
    auto colon = line.find(':');
    if (colon == line.npos)
      throw std::runtime_error("expected flat YAML at line " +
                               std::to_string(num));
    auto k = trim(line.substr(0, colon)), v = trim(line.substr(colon + 1));
#define S(field)                                                               \
  if (k == #field) {                                                           \
    c.field = v;                                                               \
    continue;                                                                  \
  }
#define I(field)                                                               \
  if (k == #field) {                                                           \
    c.field = std::stoi(v);                                                    \
    continue;                                                                  \
  }
#define D(field)                                                               \
  if (k == #field) {                                                           \
    c.field = std::stod(v);                                                    \
    continue;                                                                  \
  }
#define B(field)                                                               \
  if (k == #field) {                                                           \
    if (v != "true" && v != "false")                                           \
      throw std::runtime_error("expected boolean");                            \
    c.field = v == "true";                                                     \
    continue;                                                                  \
  }
    S(scenario)
    S(noise) S(selector) S(sng) S(fault) S(dac) I(waveform_samples) I(samples)
        I(training) I(tier) I(stream) I(stages) I(lfsr_bits) I(phase_offset) I(
            guard) I(resolve_ticks) I(health_run) D(tick) D(vref) D(gh) D(gl)
            D(cap) D(vlin) D(gout) D(leakage) D(injection) D(kickback) D(
                mismatch) D(epsilon) D(x0) D(range) D(sigma) D(rho) D(drift)
                D(theta0) D(theta1) D(theta2) D(thetaq) D(rate) D(coef_range) D(
                    dac_range) D(scale) D(lsb) D(dac_tau) D(settle_tolerance)
                    D(gain) D(regen_tau) D(rail) D(buffer_gain) D(buffer_offset)
                        D(pair_a_sigma) D(pair_b_sigma) D(regen_sigma)
                            D(buffer_sigma) D(dac_sigma) D(switch_sigma)
                                D(common_sigma) D(cmrr) D(trim_impedance)
                                    B(adaptation) B(freeze) B(nonlinear)
                                        B(debug) if (k == "seed" ||
                                                     k == "unrelated_seed" ||
                                                     k == "polynomial") {
      auto x = std::stoull(v, nullptr, 0);
      if (k == "seed")
        c.seed = x;
      else if (k == "unrelated_seed")
        c.unrelated_seed = x;
      else
        c.polynomial = static_cast<uint32_t>(x);
      continue;
    }
    if (k == "initial_weights" || k == "learning_rates" ||
        k == "feature_enable") {
      std::replace(v.begin(), v.end(), '[', ' ');
      std::replace(v.begin(), v.end(), ']', ' ');
      std::replace(v.begin(), v.end(), ',', ' ');
      std::istringstream a(v);
      for (int j = 0; j < 8; ++j) {
        double value;
        if (!(a >> value))
          throw std::runtime_error("feature arrays require 8 numeric values");
        if (k == "initial_weights")
          c.initial_weights[j] = value;
        else if (k == "learning_rates")
          c.learning_rates[j] = value;
        else
          c.feature_enable[j] = value != 0;
      }
      continue;
    }
    if (k == "beta") {
      std::replace(v.begin(), v.end(), '[', ' ');
      std::replace(v.begin(), v.end(), ']', ' ');
      std::replace(v.begin(), v.end(), ',', ' ');
      std::istringstream a(v);
      for (auto &b : c.beta)
        if (!(a >> b))
          throw std::runtime_error("beta requires 4 values");
      std::string extra;
      if (a >> extra)
        throw std::runtime_error("extra beta value");
      continue;
    }
    throw std::runtime_error("unknown configuration key: " + k);
#undef S
#undef I
#undef D
#undef B
  }
  c.validate();
  return c;
}
std::string canonical(const Config &c) {
  std::ostringstream o;
  o << std::setprecision(17);
#define C(f) o << #f << ": " << c.f << '\n';
  C(scenario)
      C(noise) C(selector) C(sng) C(fault) C(dac) C(waveform_samples) C(
          samples) C(training) C(tier) C(stream) C(stages) C(lfsr_bits)
          C(phase_offset) C(guard) C(resolve_ticks) C(health_run) C(seed) C(
              unrelated_seed) C(polynomial) C(tick) C(vref) C(gh) C(gl) C(cap)
              C(vlin) C(gout) C(leakage) C(injection) C(kickback) C(mismatch)
                  C(epsilon) C(x0) C(range) C(sigma) C(rho) C(drift) C(theta0)
                      C(theta1) C(theta2) C(thetaq) C(rate) C(coef_range)
                          C(dac_range) C(scale) C(lsb) C(dac_tau)
                              C(settle_tolerance) C(gain) C(regen_tau) C(rail)
                                  C(buffer_gain) C(buffer_offset)
                                      C(pair_a_sigma) C(pair_b_sigma)
                                          C(regen_sigma) C(buffer_sigma)
                                              C(dac_sigma) C(switch_sigma)
                                                  C(common_sigma) C(cmrr)
                                                      C(trim_impedance)
#undef C
                                                          o
      << std::boolalpha << "adaptation: " << c.adaptation
      << "\nfreeze: " << c.freeze << "\nnonlinear: " << c.nonlinear
      << "\ndebug: " << c.debug << "\nbeta: [";
  for (int j = 0; j < 4; ++j)
    o << (j ? ", " : "") << c.beta[j];
  o << "]\n";
  for (auto name : {"initial_weights", "learning_rates", "feature_enable"}) {
    o << name << ": [";
    for (int j = 0; j < 8; ++j)
      o << (j ? ", " : "")
        << (std::string(name) == "initial_weights" ? c.initial_weights[j]
            : std::string(name) == "learning_rates"
                ? c.learning_rates[j]
                : double(c.feature_enable[j]));
    o << "]\n";
  }
  return o.str();
}
History::History() : bits(63, 1) {
  for (int j = 0; j < 4; ++j)
    sums[j] = length[j];
}
int History::at(int delay) const {
  if (delay < 1 || delay > 63)
    throw std::out_of_range("history delay");
  return bits.at(delay - 1);
}
Features History::features(bool q) const {
  Features f{1., double(at(1)), double(at(2)), q ? 1. : -1.};
  for (int j = 0; j < 4; ++j)
    f[j + 4] = double(sums[j]) / length[j];
  return f;
}
void History::push(int s) {
  if (s != -1 && s != 1)
    throw std::invalid_argument("bipolar history");
  for (int j = 0; j < 4; ++j)
    sums[j] += at(lag[j] - 1) - at(lag[j] + length[j] - 1);
  bits.push_front(s);
  bits.pop_back();
}
Lfsr::Lfsr(unsigned b, uint32_t s, uint32_t p)
    : bits(b), mask(b < 32 ? (1u << b) - 1 : 0), state(s & mask), poly(p) {
  if (b < 2 || b > 16 || state == 0 || poly == 0 || (poly & ~mask) != 0)
    throw std::invalid_argument("invalid/zero LFSR state or polynomial");
}
uint32_t Lfsr::next() {
  state = (state >> 1) ^ ((state & 1) ? poly : 0);
  if (state == 0)
    throw std::runtime_error("LFSR lockup");
  return state;
}
bool Lfsr::bit() { return (next() & 1) != 0; }
uint64_t Lfsr::period() const {
  auto l = *this;
  for (uint64_t n = 1; n <= (1u << bits); ++n)
    if (l.next() == state)
      return n;
  return 0;
}
MuxChain::MuxChain(unsigned n) : stages(n), pipe(n) {
  if (n < 1 || n > 10)
    throw std::invalid_argument("MUX stages");
}
TaggedBit MuxChain::clock(uint32_t code, const std::vector<bool> &u,
                          uint64_t tag, bool valid) {
  if (u.size() != stages || code >= (1u << stages))
    throw std::invalid_argument("MUX input");
  auto old = pipe;
  for (unsigned i = 0; i < stages; ++i) {
    auto in = i ? old[i - 1] : TaggedBit{false, valid, tag};
    pipe[i] = {u[i] ? bool((code >> i) & 1) : in.bit, in.valid, in.tag};
  }
  return pipe.back();
}
bool MuxChain::golden(uint32_t code, const std::vector<bool> &u, bool y) {
  for (unsigned i = 0; i < u.size(); ++i)
    y = u[i] ? bool((code >> i) & 1) : y;
  return y;
}
bool multiply(bool a, bool b, bool bipolar) {
  return bipolar ? (a == b) : (a && b);
}
double quantize(double x, double lsb, double bound, bool &sat) {
  double y = std::round(x / lsb) * lsb;
  sat = sat || std::abs(y) > bound;
  return std::clamp(y, -bound, bound);
}
Arithmetic::Arithmetic(const Config &c)
    : cfg(c), lanes{Lfsr(c.lfsr_bits, 1, c.polynomial),
                    Lfsr(c.lfsr_bits, 2, c.polynomial),
                    Lfsr(c.lfsr_bits, 3, c.polynomial),
                    Lfsr(c.lfsr_bits, 4, c.polynomial),
                    Lfsr(c.lfsr_bits, 5, c.polynomial),
                    Lfsr(c.lfsr_bits, 6, c.polynomial),
                    Lfsr(c.lfsr_bits, 7, c.polynomial),
                    Lfsr(c.lfsr_bits, 8, c.polynomial)},
      shared(c.lfsr_bits, 1, c.polynomial) {
  for (int j = 0; j < 8; ++j) {
    lanes[j].state = uint32_t((c.seed * 131 + j * 997) % lanes[j].mask) + 1;
    for (int k = 0; k < j * std::max(0, c.phase_offset); ++k)
      lanes[j].next();
  }
  shared.state = uint32_t(c.seed % shared.mask) + 1;
}
ScResult Arithmetic::compute(int arch, const Features &f, const History &h,
                             const Features &w, uint64_t n) {
  ScResult r;
  r.ideal = std::inner_product(w.begin(), w.end(), f.begin(), 0.);
  if (arch <= 2) {
    r.value = r.quantized = r.ideal;
    return r;
  }
  bool mux = arch == 8 || cfg.sng == "mux";
  bool full = arch == 4;
  bool replay = arch == 5;
  int first = full ? 0 : 4;
  double fast = 0;
  for (int j = 0; j < first; ++j)
    fast += w[j] * f[j];
  r.value = r.quantized = fast;
  int windows = replay ? 32 : cfg.stream;
  std::vector<double> pulse(windows, fast);
  auto shared_start = shared;
  for (int j = first; j < 8; ++j) {
    double alpha = std::clamp(w[j] / cfg.scale, -1., 1.);
    unsigned max = (1u << cfg.stages) - 1;
    unsigned code = std::min(
        max, unsigned(std::round((alpha + 1) * .5 * (1u << cfg.stages))));
    unsigned threshold = unsigned(std::round((alpha + 1) * .5 * shared.mask));
    double alphaq =
        mux ? (alpha == 1 ? 1. : 2. * code / (1u << cfg.stages) - 1.)
            : (2. * threshold / shared.mask - 1.);
    r.quantized += cfg.scale * alphaq * f[j];
    int count = 0;
    int size = replay ? length[j - 4] : windows;
    MuxChain chain(cfg.stages);
    Lfsr local = cfg.selector == "shared" || cfg.selector == "locked"
                     ? shared_start
                     : lanes[j];
    if (cfg.selector == "offset")
      for (int k = 0; k < j * cfg.phase_offset; ++k)
        local.next();
    std::mt19937_64 control(cfg.seed * 65537 + n * 8191 + j);
    std::uniform_real_distribution<double> uniform(0, 1);
    int produced = 0;
    bool previous = false;
    for (int t = 0; produced < size; ++t) {
      uint32_t v = cfg.selector == "time" ? shared.next() : local.next();
      bool cb;
      if (cfg.selector == "iid")
        cb = uniform(control) < (alpha + 1) * .5;
      else if (mux) {
        std::vector<bool> u(cfg.stages);
        for (int i = 0; i < cfg.stages; ++i)
          u[i] = bool((v >> (i % cfg.lfsr_bits)) & 1);
        auto y = chain.clock(code, u, t);
        if (!y.valid)
          continue;
        cb = alpha == 1 ? true : (code == 0 ? false : y.bit);
      } else
        cb = v <= threshold;
      if (cfg.selector == "raw")
        cb = h.at(produced % 63 + 1) > 0;
      if (cfg.fault == "repeat")
        cb = previous;
      previous = cb;
      bool db;
      if (replay)
        db = h.at(lag[j - 4] + produced) > 0;
      else if (j < 4)
        db = f[j] > 0;
      else {
        uint32_t dv = local.next();
        db = double(dv - 1) / local.mask < (f[j] + 1) * .5;
        if (cfg.selector == "locked")
          db = cb;
      }
      int product = multiply(cb, db) ? 1 : -1;
      count += product;
      pulse[produced] += cfg.scale * product * (double(windows) / size);
      ++produced;
    }
    lanes[j] = local;
    r.terms[j] = cfg.scale * double(count) / size;
    r.errors[j] = r.terms[j] - w[j] * f[j];
    r.value += r.terms[j];
    r.state = local.state;
  }
  shared.next();
  r.pulses = std::move(pulse);
  r.ticks = windows + (mux ? cfg.stages - 1 : 0);
  if (cfg.selector == "time")
    r.ticks *= 8 - first;
  if (cfg.fault == "misalign")
    r.value = -r.value;
  return r;
}
Noise::Noise(const Config &cfg)
    : c(cfg), fresh(cfg.seed ^ 0x9e3779b97f4a7c15ULL),
      slow(cfg.seed ^ 0xd1b54a32d192ed03ULL) {
  for (unsigned i = 0; i < components.size(); ++i)
    components[i].seed(cfg.seed ^ (0x94d049bb133111ebULL * (i + 1)));
}
double Noise::drift() {
  if (c.noise == "off")
    return 0;
  drift_state = .999 * drift_state +
                std::sqrt(1 - .999 * .999) * c.drift * slow_normal(slow);
  return drift_state;
}
NoiseSample Noise::sample(double d) {
  NoiseSample r;
  std::array<double, 6> scales = {c.pair_a_sigma, c.pair_b_sigma,
                                  c.regen_sigma,  c.buffer_sigma,
                                  c.dac_sigma,    c.common_sigma * c.cmrr};
  double extra_var = 0, extra = 0;
  if (c.noise != "off" && c.tier == 1)
    for (unsigned i = 0; i < scales.size(); ++i) {
      extra_var += scales[i] * scales[i];
      extra += scales[i] * component_normal[i](components[i]);
    }
  if (c.noise == "off" || (c.sigma == 0 && extra_var == 0)) {
    r.p = d >= 0;
    return r;
  }
  double innovation = c.sigma;
  double mean = 0;
  if (c.noise == "ar") {
    mean = c.rho * state;
    innovation *= std::sqrt(1 - c.rho * c.rho);
  }
  double z = normal(fresh);
  if (c.noise == "impulse") {
    std::bernoulli_distribution b(.02);
    bool impulse = b(fresh);
    double base = c.sigma / std::sqrt(.98 + .02 * 100);
    double small = std::sqrt(base * base + extra_var),
           big = std::sqrt(base * base * 100 + extra_var);
    r.value = z * base * (impulse ? 10 : 1) + extra;
    r.p = .98 * cdf(d / small) + .02 * cdf(d / big);
    r.innovation = std::sqrt(c.sigma * c.sigma + extra_var);
  } else {
    r.value = mean + innovation * z + extra;
    r.innovation = std::sqrt(innovation * innovation + extra_var);
    r.p = cdf((d + mean) / r.innovation);
  }
  r.mean = mean;
  state = mean + innovation * z;
  return r;
}
Analog::Analog(const Config &cfg)
    : c(cfg), switches(cfg.seed ^ 0xa0761d6478bd642fULL),
      banks{cfg.x0, cfg.vref}, held(cfg.x0) {}
double Analog::pair(double x) const {
  return c.nonlinear && c.vlin > 0 ? c.vlin * std::tanh(x / c.vlin) : x;
}
double Analog::slope() const { return (c.gh - c.gl) * 8 * c.tick / c.cap; }
void Analog::acquire(double input) {
  raw_input = input;
  drive = input;
}
void Analog::tick(Phase p, double command) {
  ++ticks;
  double dt = c.tick;
  double target = std::clamp(command, -c.dac_range, c.dac_range);
  dac = c.tier == 0 || c.dac_tau == 0
            ? target
            : target + (dac - target) * std::exp(-dt / c.dac_tau);
  if (c.tier == 1 && c.leakage > 0)
    banks[bank] *= std::exp(-c.leakage * dt / c.cap);
  if (p == CoarseReset) {
    held = banks[bank];
    q = held >= 0;
    pos = neg = resolved = false;
    latch = 0;
  }
  if (p == CoarseEvaluate) {
    if (latch == 0)
      latch = c.gain * held;
    latch *= std::exp(dt / c.regen_tau);
    if (c.tier == 0 || std::abs(latch) >= c.rail) {
      pos = q;
      neg = !q;
      resolved = true;
    }
  }
  if (p == Disconnect) {
    banks[1 - bank] = c.vref;
    pos = neg = false;
    resolved = false;
  }
  if (p == Fold) {
    double input = c.fault == "bank" ? -held : held;
    double g = (c.gh - c.gl) * (q ? 1 : -1) * (1 + c.mismatch);
    branch_fault = branch_fault || (q != (input >= 0));
    double i = g * pair(input);
    double &y = banks[1 - bank];
    if (c.tier == 1 && c.gout > 0) {
      double steady = -i / c.gout;
      y = steady + (y - steady) * std::exp(-c.gout * dt / c.cap);
    } else
      y -= i * dt / c.cap;
  }
  if (p == Swap) {
    bank = 1 - bank;
    if (c.tier == 1)
      banks[bank] +=
          c.injection / c.cap - c.kickback * held +
          (c.noise == "off" ? 0 : c.switch_sigma * switch_noise(switches));
    overrange = overrange || std::abs(banks[bank]) > c.range;
  }
  if (p == RawReset) {
    pos = neg = resolved = timeout = false;
    latch = 0;
    evaluation_ticks = 0;
    aperture_min = aperture_max = dac;
  }
  if (p == RawEvaluate) {
    if (evaluation_ticks++ == 0)
      aperture_min = aperture_max = dac;
    aperture_min = std::min(aperture_min, dac);
    aperture_max = std::max(aperture_max, dac);
    if (latch == 0)
      latch = c.gain * raw_input;
    latch *= std::exp(dt / c.regen_tau);
    if (c.fault != "timeout" && std::abs(latch) >= c.rail) {
      resolved = true;
      pos = latch >= 0;
      neg = !pos;
    }
    if (c.fault == "rails") {
      resolved = true;
      pos = neg = true;
    }
  }
  if (p == Capture && !resolved)
    timeout = true;
}
bool Receiver::capture(bool p, bool m, bool resolved, int tag) {
  if (!resolved || p == m || tag <= last_tag)
    return false;
  value = p;
  last_tag = tag;
  return true;
}
Dfe::Dfe(const Config &cfg) : c(cfg) {
  for (int j = 0; j < 8; ++j) {
    rates[j] = c.learning_rates[j] >= 0 ? c.learning_rates[j] : c.rate;
    enabled[j] = c.feature_enable[j];
    write(j, c.initial_weights[j]);
  }
}
void Dfe::write(unsigned i, double v) {
  if (i >= 8)
    throw std::out_of_range("coefficient index");
  weights[i] = quantize(v, c.lsb, c.coef_range, saturation);
}
double Dfe::read(unsigned i) const { return weights.at(i); }
Features Dfe::active(int arch) const {
  Features w = weights;
  for (int j = 0; j < 8; ++j)
    if (!enabled[j] || arch == 0 || (arch == 1 && j >= 4))
      w[j] = 0;
  return w;
}
void Dfe::update(const Features &f, int bit, int arch) {
  if (!c.adaptation || c.freeze || arch == 0)
    return;
  for (int j = 0; j < (arch == 1 ? 4 : 8); ++j)
    if (enabled[j])
      write(j, weights[j] + rates[j] * (bit ? 1 : -1) * f[j]);
  ++updates;
}
Run::Run(const Config &cfg, int a)
    : c(cfg), arch(a), arithmetic(cfg), noise(cfg), analog(cfg), dfe(cfg) {
  c.validate();
  if (a < 0 || a > 9)
    throw std::invalid_argument("architecture");
}
void Run::reference() {
  execute([this](Phase p, double u) { analog.tick(p, u); });
}
void Run::execute(const std::function<void(Phase, double)> &step) {
  auto advance = [&](Phase p, double u) {
    step(p, u);
    if (n < uint64_t(c.waveform_samples))
      waveform.push_back({n, analog.ticks, int(p), analog.banks[analog.bank],
                          analog.dac, u, analog.latch, analog.pos, analog.neg,
                          analog.resolved});
  };
  auto steps = [&](Phase p, int k, double u = 0) {
    for (int i = 0; i < k; ++i)
      advance(p, u);
  };
  for (n = 0; n < uint64_t(c.samples); ++n) {
    Row r;
    r.n = n;
    r.train = n < uint64_t(c.training);
    steps(CoarseReset, 2);
    r.x = analog.held;
    steps(CoarseEvaluate, c.resolve_ticks);
    bool coarse_ok =
        coarse.capture(analog.pos, analog.neg, analog.resolved, int(n));
    r.q = coarse.value;
    auto f = history.features(r.q);
    auto w = dfe.active(arch);
    r.features = f;
    r.weights = w;
    steps(Disconnect, 1);
    steps(Fold, 8);
    steps(Idle, 1);
    steps(Swap, 1);
    r.xnext = analog.banks[analog.bank];
    auto a = arithmetic.compute(arch, f, history, w, n);
    bool clip = false;
    double u = quantize(a.value, c.lsb, c.dac_range, clip);
    if (c.fault == "saturation")
      u = c.dac_range * 2;
    r.command = u;
    r.ideal = a.ideal;
    r.quantized = a.quantized;
    r.selector = a.state;
    r.terms = a.terms;
    r.errors = a.errors;
    steps(RawReset, 2, u);
    if (c.dac == "direct" && arch >= 3) {
      for (double pulse : a.pulses)
        advance(Prepare, pulse);
      steps(Prepare, a.ticks - int(a.pulses.size()), u);
    } else
      steps(Prepare, a.ticks, u);
    steps(Prepare, c.fault == "unsettled" ? 0 : c.guard, u);
    r.actual = analog.dac;
    r.error = r.actual - r.ideal;
    r.drift = noise.drift();
    double deterministic =
        c.theta0 + c.theta1 * f[1] + c.theta2 * f[2] + c.thetaq * f[3] +
        std::inner_product(c.beta.begin(), c.beta.end(), f.begin() + 4, 0.) +
        r.drift +
        c.epsilon * (c.buffer_gain * analog.pair(r.x) + c.buffer_offset) -
        r.actual;
    auto ns = noise.sample(deterministic);
    r.drive = deterministic + ns.mean;
    r.noise = ns.value;
    r.p = ns.p;
    r.h = entropy(r.p);
    r.minh = -std::log2(std::max(r.p, 1 - r.p));
    analog.acquire(deterministic + ns.value);
    steps(RawEvaluate, c.resolve_ticks, u);
    steps(Capture, 1, u);
    r.ripple = analog.aperture_max - analog.aperture_min;
    int tag = c.fault == "stale" && n > 0 ? int(n - 1) : int(n);
    bool ok = raw.capture(analog.pos, analog.neg, analog.resolved, tag);
    if (ok) {
      r.raw = raw.value;
      if (c.fault == "stuck0")
        r.raw = 0;
      if (c.fault == "stuck1")
        r.raw = 1;
      repetitions = r.raw == last_bit ? repetitions + 1 : 1;
      last_bit = r.raw;
      if (repetitions >= c.health_run)
        health_fault = true;
    }
    bool timing =
        std::abs(r.actual - std::clamp(u, -c.dac_range, c.dac_range)) >
            c.settle_tolerance ||
        r.ripple > c.settle_tolerance;
    r.fault =
        (!ok || !coarse_ok || analog.overrange || analog.branch_fault || clip ||
         health_fault || timing || c.fault == "saturation" ||
         c.fault == "overflow" || c.fault == "stall" || c.fault == "drop" ||
         c.fault == "misalign" || c.fault == "repeat");
    r.acquired = ok && !r.fault;
    r.valid = r.acquired && c.noise != "off";
    if (r.acquired) {
      if (r.train)
        dfe.update(f, r.raw, arch);
      history.push(r.raw ? 1 : -1);
    }
    r.ticks = analog.ticks;
    rows.push_back(r);
  }
}
int arch_number(const std::string &s) {
  if (s.size() < 2 || s[0] != 'A')
    throw std::invalid_argument("architecture must be A0..A9");
  int a = std::stoi(s.substr(1));
  if (a < 0 || a > 9)
    throw std::invalid_argument("architecture must be A0..A9");
  return a;
}
void write_results(const Run &run, const std::string &prefix,
                   const std::string &simulator) {
  std::filesystem::create_directories(
      std::filesystem::path(prefix).parent_path());
  std::ofstream out(prefix + ".csv");
  out << std::setprecision(17)
      << "n,ticks,x,xnext,q,raw,acquired,valid,fault,train,command,actual,"
         "ideal,quantized,drive,noise,p,h,minh,ripple,error,drift,selector";
  for (int j = 0; j < 8; ++j)
    out << ",f" << j << ",w" << j << ",term" << j << ",term_error" << j;
  out << '\n';
  for (const auto &r : run.rows) {
    out << r.n << ',' << r.ticks << ',' << r.x << ',' << r.xnext << ',' << r.q
        << ',' << r.raw << ',' << r.acquired << ',' << r.valid << ',' << r.fault
        << ',' << r.train << ',' << r.command << ',' << r.actual << ','
        << r.ideal << ',' << r.quantized << ',' << r.drive << ',' << r.noise
        << ',' << r.p << ',' << r.h << ',' << r.minh << ',' << r.ripple << ','
        << r.error << ',' << r.drift << ',' << r.selector;
    for (int j = 0; j < 8; ++j)
      out << ',' << r.features[j] << ',' << r.weights[j] << ',' << r.terms[j]
          << ',' << r.errors[j];
    out << '\n';
  }
  if (!run.waveform.empty()) {
    std::ofstream wave(prefix + ".waveform.csv");
    wave << std::setprecision(17)
         << "n,ticks,phase,state,trim,command,latch,pos,neg,resolved\n";
    for (auto &t : run.waveform)
      wave << t.n << ',' << t.ticks << ',' << t.phase << ',' << t.state << ','
           << t.trim << ',' << t.command << ',' << t.latch << ',' << t.pos
           << ',' << t.neg << ',' << t.resolved << '\n';
  }
  auto config = canonical(run.c);
  uint64_t hash = 14695981039346656037ULL;
  for (unsigned char ch : config) {
    hash ^= ch;
    hash *= 1099511628211ULL;
  }
  std::ofstream cfg(prefix + ".yaml");
  cfg << config;
  std::ofstream meta(prefix + ".json");
  meta << "{\n\"architecture\": \"A" << run.arch << "\",\n\"scenario\": \""
       << run.c.scenario << "\",\n\"seed\": " << run.c.seed
       << ",\n\"tier\": " << run.c.tier << ",\n\"simulator\": \"" << simulator
       << "\",\n\"config_hash_fnv1a64\": \"" << std::hex << hash << std::dec
       << "\",\n\"git_revision\": \"unavailable (workspace has no Git "
          "metadata)\",\n\"assumptions\": true,\n\"credited_entropy\": "
          "null,\n\"uniform_min_entropy_bound\": "
          "null,\n\"coefficient_saturation\": "
       << (run.dfe.saturation ? "true" : "false")
       << ",\n\"updates\": " << run.dfe.updates
       << ",\n\"noise_channels\": {\"fresh_seed\": "
       << (run.c.seed ^ 0x9e3779b97f4a7c15ULL)
       << ", \"drift_seed\": " << (run.c.seed ^ 0xd1b54a32d192ed03ULL)
       << "}\n}\n";
  if (!out || !cfg || !meta)
    throw std::runtime_error("result write failed");
}
} // namespace rng
