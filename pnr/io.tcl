# Analogue observation pins (and, revision 12, the VREF_EXT input and the VBG
# monitor) along the bottom edge, under the analogue macro;
# digital I/O along the right edge, away from the analogue macro.
set_io_pin_constraint -pin_names {BT BP BN VRP VRN VCM VBG VREF_EXT} -region bottom:40-460
set_io_pin_constraint -pin_names {clk rst_n spi_sclk_i spi_cs_n_i spi_mosi_i spi_miso_o spi_miso_oe_o raw_bit_o raw_valid_o raw_monitor_valid_o coarse_bit_o control_fault_o health_fault_o config_fault_o} -region right:*
