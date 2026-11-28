#pragma once
#include "model.h"
#include <systemc-ams>
#include <systemc>
namespace rng {
// DE commands are sampled at one TDF token per master tick. Completion is
// notified after processing, then consumed after a delta-cycle commit.
struct MacroAms : sca_tdf::sca_module {
  sca_tdf::sca_de::sca_in<int> phase{"phase"};
  sca_tdf::sca_de::sca_in<double> command{"command"};
  sca_tdf::sca_de::sca_out<bool> positive{"positive"}, negative{"negative"},
      resolved{"resolved"};
  sca_tdf::sca_out<double> state{"state"}, trim{"trim"};
  Analog &analog;
  sc_core::sc_event complete;
  MacroAms(sc_core::sc_module_name name, Analog &model)
      : sca_tdf::sca_module(name), analog(model) {}
  void set_attributes() override {
    set_timestep(analog.c.tick, sc_core::SC_SEC);
  }
  void processing() override {
    analog.tick(static_cast<Phase>(phase.read()), command.read());
    positive.write(analog.pos);
    negative.write(analog.neg);
    resolved.write(analog.resolved);
    state.write(analog.banks[analog.bank]);
    trim.write(analog.dac);
    complete.notify(sc_core::SC_ZERO_TIME);
  }
};
struct Controller : sc_core::sc_module {
  sc_core::sc_out<int> phase{"phase"};
  sc_core::sc_out<double> command{"command"};
  sc_core::sc_in<bool> positive{"positive"}, negative{"negative"},
      resolved{"resolved"};
  Run &run;
  MacroAms &macro;
  SC_HAS_PROCESS(Controller);
  Controller(sc_core::sc_module_name name, Run &model, MacroAms &ams)
      : sc_core::sc_module(name), run(model), macro(ams) {
    SC_THREAD(process);
  }
  void process() {
    run.execute([this](Phase p, double u) {
      phase.write(p);
      command.write(u);
      wait(macro.complete);
      wait(sc_core::SC_ZERO_TIME); // output commit before capture
      run.analog.pos = positive.read();
      run.analog.neg = negative.read();
      run.analog.resolved = resolved.read();
    });
    sc_core::sc_stop();
  }
};
void mixed_signal_run(Run &run);
} // namespace rng
