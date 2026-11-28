// Implementation twin: bit-exact RTL arithmetic with a calibrated GF180 analogue
// abstraction. Usage:
//   rng_impl --config FILE [--mode 0..3] [--seed N] [--samples N] --out PREFIX
//   rng_impl --vectors FILE   (cross-check against scripts/digital_reference.py)
#include "implementation.h"
#include <iostream>
int main(int argc, char **argv) {
  try {
    std::string config, out = "results/impl", vectors, exported;
    int mode = -1;
    long long seed = -1, samples = -1;
    for (int i = 1; i < argc; ++i) {
      std::string k = argv[i];
      if (k == "--help") {
        std::cout << "--config FILE --mode 0..3 --seed N --samples N --out PREFIX [--export PREFIX] | --vectors FILE\n";
        return 0;
      }
      if (i + 1 >= argc) throw std::invalid_argument("missing value for " + k);
      std::string v = argv[++i];
      if (k == "--config") config = v;
      else if (k == "--out") out = v;
      else if (k == "--vectors") vectors = v;
      else if (k == "--export") exported = v;
      else if (k == "--mode") mode = std::stoi(v);
      else if (k == "--seed") seed = std::stoll(v);
      else if (k == "--samples") samples = std::stoll(v);
      else throw std::invalid_argument("unknown option " + k);
    }
    if (!vectors.empty()) {
      std::string report;
      int rc = rng::impl::check_vectors(vectors, report);
      std::cout << report << "\n";
      return rc;
    }
    auto c = rng::impl::read_impl_config(config);
    if (mode >= 0) c.digital.control = (c.digital.control & ~0x60u) | (uint32_t(mode) << 5);
    if (seed >= 0) c.physics.seed = uint64_t(seed);
    if (samples > 0) c.physics.samples = int(samples);
    c.physics.training = std::min(c.physics.training, c.physics.samples - 1);
    if (!exported.empty()) rng::impl::export_cosim(c, exported);
    rng::impl::ImplRun run(c);
    run.execute();
    rng::impl::write_impl_results(run, out);
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
