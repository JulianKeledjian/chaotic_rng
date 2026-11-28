#include "cli.h"
#include "model.h"
int main(int argc, char **argv) {
  try {
    auto a = rng::args(argc, argv);
    rng::Run run(a.c, a.arch);
    run.reference();
    rng::write_results(run, a.out, "portable C++17");
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "error: " << e.what() << '\n';
    return 1;
  }
}
