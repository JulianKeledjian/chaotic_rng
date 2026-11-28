#pragma once
#include "model.h"
#include <iostream>
namespace rng {
struct Args {
  Config c;
  int arch = 2;
  std::string out = "results/run", matrix, config_path;
};
inline Args args(int argc, char **argv) {
  Args a;
  std::string config;
  for (int i = 1; i < argc; ++i)
    if (std::string(argv[i]) == "--config" && i + 1 < argc)
      config = argv[++i];
  a.config_path = config;
  a.c = read_config(config);
  for (int i = 1; i < argc; ++i) {
    std::string key = argv[i];
    if (key == "--help") {
      std::cout << "--config FILE --arch A0..A9 --seed N --samples N "
                   "--training N --out PREFIX --matrix default|full\n";
      std::exit(0);
    }
    if (i + 1 >= argc)
      throw std::invalid_argument("missing option value");
    std::string val = argv[++i];
    if (key == "--config")
      continue;
    else if (key == "--arch")
      a.arch = arch_number(val);
    else if (key == "--seed")
      a.c.seed = std::stoull(val);
    else if (key == "--samples")
      a.c.samples = std::stoi(val);
    else if (key == "--training")
      a.c.training = std::stoi(val);
    else if (key == "--out")
      a.out = val;
    else if (key == "--matrix")
      a.matrix = val;
    else
      throw std::invalid_argument("unknown option " + key);
  }
  a.c.validate();
  return a;
}
} // namespace rng
