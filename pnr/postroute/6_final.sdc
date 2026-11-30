###############################################################################
# Created by write_sdc
###############################################################################
current_design chaotic_rng_macro
###############################################################################
# Timing Constraints
###############################################################################
create_clock -name clk -period 50.0000 [get_ports {clk}]
set_clock_uncertainty 1.0000 clk
set_propagated_clock [get_clocks {clk}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {coarse_bit_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {config_fault_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {control_fault_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {health_fault_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {raw_bit_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {raw_monitor_valid_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {raw_valid_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {spi_miso_o}]
set_output_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {spi_miso_oe_o}]
set_false_path\
    -from [list [get_ports {rst_n}]\
           [get_ports {spi_cs_n_i}]\
           [get_ports {spi_mosi_i}]\
           [get_ports {spi_sclk_i}]]
###############################################################################
# Environment
###############################################################################
set_load -pin_load 0.0500 [get_ports {BN}]
set_load -pin_load 0.0500 [get_ports {BP}]
set_load -pin_load 0.0500 [get_ports {BT}]
set_load -pin_load 0.0500 [get_ports {VBG}]
set_load -pin_load 0.0500 [get_ports {VCM}]
set_load -pin_load 0.0500 [get_ports {VREF_EXT}]
set_load -pin_load 0.0500 [get_ports {VRN}]
set_load -pin_load 0.0500 [get_ports {VRP}]
set_load -pin_load 0.0500 [get_ports {coarse_bit_o}]
set_load -pin_load 0.0500 [get_ports {config_fault_o}]
set_load -pin_load 0.0500 [get_ports {control_fault_o}]
set_load -pin_load 0.0500 [get_ports {health_fault_o}]
set_load -pin_load 0.0500 [get_ports {raw_bit_o}]
set_load -pin_load 0.0500 [get_ports {raw_monitor_valid_o}]
set_load -pin_load 0.0500 [get_ports {raw_valid_o}]
set_load -pin_load 0.0500 [get_ports {spi_miso_o}]
set_load -pin_load 0.0500 [get_ports {spi_miso_oe_o}]
###############################################################################
# Design Rules
###############################################################################
