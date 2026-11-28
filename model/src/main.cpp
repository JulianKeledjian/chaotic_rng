#include "cli.h"
#include "mixed_signal.h"
#include <filesystem>
#include <unistd.h>
int sc_main(int argc, char **argv) {
  try {
    auto a = rng::args(argc, argv);
    if (!a.matrix.empty()) {
      std::string script =
          (std::filesystem::path(RNG_SOURCE_DIR) / "scripts/run_matrix.py")
              .string();
      std::string exe = std::filesystem::absolute(argv[0]).string();
      if (a.config_path.empty())
        execlp("python3", "python3", script.c_str(), "--binary", exe.c_str(),
               "--profile", a.matrix.c_str(), static_cast<char *>(nullptr));
      else
        execlp("python3", "python3", script.c_str(), "--binary", exe.c_str(),
               "--profile", a.matrix.c_str(), "--base-config",
               a.config_path.c_str(), static_cast<char *>(nullptr));
      throw std::runtime_error("cannot launch matrix");
    }
    rng::Run run(a.c, a.arch);
    rng::mixed_signal_run(run);
    rng::write_results(run, a.out, "SystemC 3.0.2 / SystemC-AMS 2.3.4 DE+TDF");
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
