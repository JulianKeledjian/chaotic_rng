#pragma once
#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <random>
#include <string>
#include <vector>
namespace rng {
constexpr std::array<int, 4> lag = {3, 7, 15, 31}, length = {4, 8, 16, 32};
using Features = std::array<double, 8>;
struct Config {
  std::string scenario = "nominal", noise = "iid", selector = "independent",
              sng = "threshold", fault = "none", dac = "count";
  int waveform_samples = 0;
  int samples = 4096, training = 2048, tier = 1, stream = 128, stages = 8,
      lfsr_bits = 16, phase_offset = 17, guard = 32, resolve_ticks = 8,
      health_run = 64;
  uint64_t seed = 1, unrelated_seed = 0;
  uint32_t polynomial = 0xB400;
  double tick = 250e-12, vref = .1, gh = 220e-6, gl = 40e-6, cap = 200e-15,
         vlin = 0, gout = 0, leakage = 0, injection = 0, kickback = 0,
         mismatch = 0, epsilon = .01;
  double x0 = .037, range = .12, sigma = .003, rho = 0, drift = .0002,
         theta0 = .001, theta1 = .002, theta2 = -.001, thetaq = .001;
  Features initial_weights{}, learning_rates = {-1, -1, -1, -1, -1, -1, -1, -1};
  std::array<bool, 8> feature_enable = {true, true, true, true,
                                        true, true, true, true};
  std::array<double, 4> beta = {.0005, .0004, .0003, .0002};
  double rate = .00003, coef_range = .02, dac_range = .08, scale = .02,
         lsb = .000001, dac_tau = 1e-9, settle_tolerance = .0001, gain = 20,
         regen_tau = .08e-9, rail = .5;
  double buffer_gain = 1, buffer_offset = 0, pair_a_sigma = 0, pair_b_sigma = 0,
         regen_sigma = 0, buffer_sigma = 0, dac_sigma = 0, switch_sigma = 0,
         common_sigma = 0, cmrr = 0, trim_impedance = 1000;
  bool adaptation = true, freeze = false, nonlinear = false, debug = true;
  void validate() const;
};
Config read_config(const std::string &path);
Config read_config_text(const std::string &text);
std::string canonical(const Config &c);
struct History {
  std::deque<int> bits;
  std::array<int, 4> sums{};
  History();
  int at(int delay) const;
  Features features(bool coarse) const;
  void push(int bipolar);
};
struct Lfsr {
  unsigned bits;
  uint32_t mask, state, poly;
  Lfsr(unsigned width = 16, uint32_t seed = 1, uint32_t polynomial = 0xB400);
  uint32_t next();
  bool bit();
  uint64_t period() const;
};
struct TaggedBit {
  bool bit = false, valid = false;
  uint64_t tag = 0;
};
struct MuxChain {
  unsigned stages;
  std::vector<TaggedBit> pipe;
  explicit MuxChain(unsigned n);
  TaggedBit clock(uint32_t code, const std::vector<bool> &selectors,
                  uint64_t tag, bool valid = true);
  static bool golden(uint32_t code, const std::vector<bool> &selectors,
                     bool initial = false);
};
bool multiply(bool a, bool b, bool bipolar = true);
double quantize(double x, double lsb, double bound, bool &saturated);
struct ScResult {
  double ideal = 0, quantized = 0, value = 0;
  int ticks = 0;
  std::vector<double> pulses;
  std::array<double, 8> terms{}, errors{};
  uint32_t state = 0;
};
class Arithmetic {
  Config cfg;
  std::array<Lfsr, 8> lanes;
  Lfsr shared;

public:
  explicit Arithmetic(const Config &c);
  ScResult compute(int arch, const Features &f, const History &h,
                   const Features &w, uint64_t n);
};
struct NoiseSample {
  double value = 0, mean = 0, innovation = 0, p = 0;
};
class Noise {
  Config c;
  std::mt19937_64 fresh, slow;
  std::normal_distribution<double> normal{0, 1}, slow_normal{0, 1};
  std::array<std::normal_distribution<double>, 6> component_normal;
  std::array<std::mt19937_64, 6> components;
  double state = 0, drift_state = 0;

public:
  explicit Noise(const Config &cfg);
  NoiseSample sample(double deterministic);
  double drift();
};
enum Phase {
  Idle,
  CoarseReset,
  CoarseEvaluate,
  Fold,
  Disconnect,
  Swap,
  RawReset,
  Prepare,
  RawEvaluate,
  Capture
};
struct Analog {
  Config c;
  std::mt19937_64 switches;
  std::normal_distribution<double> switch_noise{0, 1};
  std::array<double, 2> banks;
  int bank = 0;
  double held = 0, dac = 0, drive = 0, latch = 0, raw_input = 0,
         common_mode = .5;
  int evaluation_ticks = 0;
  bool q = false, pos = false, neg = false, resolved = false, timeout = false,
       branch_fault = false, overrange = false;
  uint64_t ticks = 0;
  double aperture_min = 0, aperture_max = 0;
  explicit Analog(const Config &cfg);
  double pair(double x) const;
  double slope() const;
  void tick(Phase phase, double command);
  void acquire(double input);
};
struct Receiver {
  int last_tag = -1;
  bool value = false;
  bool capture(bool positive, bool negative, bool resolved, int tag);
};
struct Dfe {
  Config c;
  Features weights{}, rates{};
  std::array<bool, 8> enabled{};
  bool saturation = false;
  unsigned updates = 0;
  explicit Dfe(const Config &cfg);
  void write(unsigned i, double value);
  double read(unsigned i) const;
  void update(const Features &captured, int bit, int arch);
  Features active(int arch) const;
};
struct Row {
  uint64_t n = 0, ticks = 0;
  double x = 0, xnext = 0, command = 0, actual = 0, ideal = 0, quantized = 0,
         drive = 0, noise = 0, p = 0, h = 0, minh = 0, ripple = 0, error = 0,
         drift = 0;
  int q = 0, raw = -1, acquired = 0, valid = 0, fault = 0, train = 0;
  uint32_t selector = 0;
  Features features{}, weights{};
  std::array<double, 8> terms{}, errors{};
};
struct Transient {
  uint64_t n, ticks;
  int phase;
  double state, trim, command, latch;
  bool pos, neg, resolved;
};
struct Run {
  Config c;
  int arch;
  History history;
  Arithmetic arithmetic;
  Noise noise;
  Analog analog;
  Dfe dfe;
  Receiver coarse, raw;
  uint64_t n = 0;
  int last_bit = -1, repetitions = 0;
  bool health_fault = false;
  std::vector<Row> rows;
  std::vector<Transient> waveform;
  Run(const Config &cfg, int a);
  void execute(const std::function<void(Phase, double)> &step);
  void reference();
};
void write_results(const Run &r, const std::string &prefix,
                   const std::string &simulator);
int arch_number(const std::string &name);
} // namespace rng
