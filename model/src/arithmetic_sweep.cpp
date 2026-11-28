#include "model.h"
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
using namespace rng;
int main(int argc, char **argv) {
  try {
    std::string out = argc > 1 ? argv[1] : "results/arithmetic";
    int seeds = argc > 2 ? std::stoi(argv[2]) : 5;
    std::filesystem::create_directories(out);
    std::ofstream p(out + "/products.csv"), mux(out + "/mux_codes.csv");
    p << std::setprecision(17)
      << "seed,arch,selector,stages,length,phase,alpha,feature,lane,ideal,"
         "quantized,measured,finite_error,quantization_error,total_error,"
         "latency\n";
    mux << std::setprecision(17)
        << "seed,stages,code,phase,samples,measured_probability,nominal_"
           "probability,selector_joint_all_one,selector_pair_covariance\n";
    for (int seed = 1; seed <= seeds; ++seed) {
      History h;
      std::mt19937 g(seed);
      for (int i = 0; i < 100; ++i)
        h.push(g() & 1 ? 1 : -1);
      auto f = h.features(true);
      for (int stages : {4, 6, 8, 10})
        for (int len : {16, 32, 64, 128, 256, 512, 1024, 4096})
          for (auto selector : {"iid", "independent", "shared", "offset",
                                "time", "locked", "raw"})
            for (int phase : {0, 17, 61})
              for (double alpha : {-1., -.5, -1. / (1 << stages), 0.,
                                   1. / (1 << stages), .5, 1.})
                for (int arch : {3, 4, 5, 6, 7, 8}) {
                  Config c;
                  c.seed = seed;
                  c.stages = stages;
                  c.stream = len;
                  c.selector = selector;
                  c.phase_offset = phase;
                  Features w{};
                  for (int j = 0; j < 8; ++j)
                    w[j] = alpha * c.scale;
                  Arithmetic a(c);
                  auto r = a.compute(arch, f, h, w, 0);
                  for (int j = arch == 4 ? 0 : 4; j < 8; ++j) {
                    double ideal = w[j] * f[j];
                    double aq =
                        arch == 8
                            ? 2. *
                                      std::min(double((1 << stages) - 1),
                                               std::round((alpha + 1) * .5 *
                                                          (1 << stages))) /
                                      (1 << stages) -
                                  1
                            : (2. * std::round((alpha + 1) * .5 * 65535) /
                                   65535 -
                               1);
                    if (arch == 8 && alpha == 1)
                      aq = 1;
                    double quantized = c.scale * aq * f[j];
                    p << seed << ',' << arch << ',' << selector << ',' << stages
                      << ',' << len << ',' << phase << ',' << alpha << ','
                      << f[j] << ',' << j << ',' << ideal << ',' << quantized
                      << ',' << r.terms[j] << ',' << r.terms[j] - quantized
                      << ',' << quantized - ideal << ',' << r.terms[j] - ideal
                      << ',' << r.ticks << '\n';
                  }
                }
      for (unsigned stages : {4, 6, 8, 10})
        for (unsigned code = 0; code < (1u << stages); ++code)
          for (int phase : {0, 17, 61}) {
            Lfsr l(16, seed);
            for (int i = 0; i < phase; ++i)
              l.next();
            MuxChain chain(stages);
            double ones = 0, joint = 0, u0 = 0, u1 = 0, prod = 0;
            int samples = 1024;
            for (int t = 0; t < samples + int(stages) - 1; ++t) {
              auto v = l.next();
              std::vector<bool> u(stages);
              bool all = true;
              for (unsigned j = 0; j < stages; ++j) {
                u[j] = (v >> j) & 1;
                all = all && u[j];
              }
              auto bit = chain.clock(code, u, t);
              if (bit.valid) {
                ones += bit.bit;
                joint += all;
                u0 += u[0];
                u1 += u[1];
                prod += u[0] && u[1];
              }
            }
            mux << seed << ',' << stages << ',' << code << ',' << phase << ','
                << samples << ',' << ones / samples << ','
                << double(code) / (1u << stages) << ',' << joint / samples
                << ',' << prod / samples - u0 * u1 / (samples * samples)
                << '\n';
          }
      std::cout << "arithmetic seed " << seed << " complete\n";
    }
    return 0;
  } catch (const std::exception &e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
