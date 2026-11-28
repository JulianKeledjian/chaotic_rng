#include "mixed_signal.h"
namespace rng {
void mixed_signal_run(Run &run) {
  sc_core::sc_signal<int> phase;
  sc_core::sc_signal<double> command;
  sc_core::sc_signal<bool> positive, negative, resolved;
  sca_tdf::sca_signal<double> state, trim;
  MacroAms analog("strongarm_storage_dac", run.analog);
  Controller digital("phase_sequencer_capture_dfe", run, analog);
  analog.phase(phase);
  analog.command(command);
  analog.positive(positive);
  analog.negative(negative);
  analog.resolved(resolved);
  analog.state(state);
  analog.trim(trim);
  digital.phase(phase);
  digital.command(command);
  digital.positive(positive);
  digital.negative(negative);
  digital.resolved(resolved);
  sc_core::sc_start();
}
} // namespace rng
