# 20 MHz system clock (revision 11, pipelined; revision 10 closed at 10 MHz).
# SPI and reset are asynchronous (oversampled / synchronised in RTL); the
# analogue macro is a timing-free black box (LATCH_P/N enter two-flop
# synchronisers; the controls are registered, static between phases).
create_clock -name clk -period 47 [get_ports clk]   ;# PnR only: over-constrained 3 ns (sign-off at 50 ns)
set_clock_uncertainty 1.0 [get_clocks clk]
set_false_path -from [get_ports {rst_n spi_sclk_i spi_cs_n_i spi_mosi_i}]
set_output_delay 10 -clock clk [get_ports {spi_miso_o spi_miso_oe_o raw_bit_o raw_valid_o raw_monitor_valid_o coarse_bit_o control_fault_o health_fault_o config_fault_o}]
set_load 0.05 [all_outputs]
