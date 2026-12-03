// Digital top for CHAOTIC_RNG_ANALOG (GF180 V4 physical source + segmented DAC).
// SPI uses clk-domain oversampling; see spi_register_port.sv for timing.
// Revision 8: coarse_bit_o (the chaotic symbol q of each accepted acquisition,
// strobed with raw_monitor_valid_o), noise-alive and chaos monitors, and
// synchronous (reload) clears of the health monitors and the SPI frame fault.
// Revision 10: adjacent-agreement health test (word 26, monitor bit 23) and
// the FOLD_TIMER comparator power gate (word 25 bit 4 -> analog_ctrl_o[71]).
// Revision 12: word 27 mu control -> analog_ctrl_o[90:72] (fine trim, steering,
// bias and reference select); ID 0x43520C. Word 28: coarse-offset trim and calibration
// (CAL_Z -> analog_ctrl_o[92:91]; register 0x06 reads the live coarse trim).
// Revision 13: words 29/30 peak trim and peak / mu calibration (PTP/PTN ->
// analog_ctrl_o[106:93]; registers 0x07/0x08); ID 0x43520D.
// rst_n is asynchronous; chip integration must supply a reset synchroniser
// (asynchronous assert, synchronous release).
`default_nettype none
module chaotic_rng_digital_top (
    input wire clk, rst_n,
    input wire spi_sclk_i, spi_cs_n_i, spi_mosi_i,
    output wire spi_miso_o, spi_miso_oe_o,
    input wire latch_p_i,latch_n_i,
    output wire [106:0] analog_ctrl_o,
    output wire raw_bit_o,raw_monitor_valid_o,raw_valid_o,coarse_bit_o,
    output wire control_fault_o,health_fault_o,config_fault_o,
    output wire [4:0] phase_o,
    output wire [1:0] mode_o,
    output wire signed [9:0] trim_code_o,
    output wire [15:0] sample_count_o
);
    wire write_en,frame_fault,safe,reload,commit_pending,start,capture,decision,quiet;
    wire [6:0] address;
    wire [23:0] write_data,readback,status,monitor;
    wire [767:0] cfg;
    wire [7:0] generation,escapes;
    wire [127:0] weights;
    wire [63:0] seeds;
    wire busy,pending,arithmetic_fault,saturation,eligible,trained,coarse,bank,reg_fault;
    wire probe_valid,probe_sign,probe_bit,noise_fault,chaos_fault,interlock_fault,stream_fault,agree_fault;
    wire signed [11:0] noise_diff;
    wire [11:0] ctrim;
    wire [17:0] ptrim;
    wire [15:0] ptrim1;
    wire [9:0] mucal;
    wire [1:0] out_select=cfg[11:10];
    assign mode_o=cfg[6:5];
    assign config_fault_o=reg_fault || frame_fault;
    assign status={7'b0,generation,mode_o,commit_pending,busy,saturation,
                   config_fault_o,health_fault_o,control_fault_o,cfg[0]};
    assign monitor={agree_fault,interlock_fault,noise_fault,chaos_fault,escapes,noise_diff};
    spi_register_port spi(.clk(clk),.rst_n(rst_n),.clear_i(reload),.sclk_i(spi_sclk_i),
        .cs_n_i(spi_cs_n_i),.mosi_i(spi_mosi_i),.miso_o(spi_miso_o),
        .miso_oe_o(spi_miso_oe_o),.write_o(write_en),.address_o(address),
        .data_o(write_data),.readback_i(readback),.frame_fault_o(frame_fault));
    rng_config registers(.clk(clk),.rst_n(rst_n),.write_i(write_en),
        .address_i(address),.data_i(write_data),.readback_o(readback),
        .safe_i(safe),.status_i(status),.samples_i({8'b0,sample_count_o}),
        .monitor_i(monitor),.ctrim_i(ctrim),.ptrim_i(ptrim),.ptrim1_i(ptrim1),.mucal_i(mucal),.weights_i(weights),.seeds_i(seeds),.trim_i(trim_code_o),
        .config_o(cfg),.pending_o(commit_pending),.reload_o(reload),
        .config_fault_o(reg_fault),.generation_o(generation));
    digital_correction correction(.clk(clk),.rst_n(rst_n),.reload_i(reload),
        .start_i(start),.capture_i(capture),.coarse_i(coarse),.raw_i(decision),
        .quiet_i(quiet),.config_i(cfg),.busy_o(busy),.pending_o(pending),
        .fault_o(arithmetic_fault),.saturation_o(saturation),.trim_o(trim_code_o),
        .raw_o(raw_bit_o),.coarse_o(coarse_bit_o),.monitor_valid_o(raw_monitor_valid_o),
        .eligible_o(eligible),.trained_o(trained),.probe_valid_o(probe_valid),
        .probe_sign_o(probe_sign),.probe_bit_o(probe_bit),
        .weights_o(weights),.seeds_o(seeds),.samples_o(sample_count_o),
        .history_o(),.sums_o());
    rng_sequencer sequencer(.clk(clk),.rst_n(rst_n),.reload_i(reload),
        .commit_pending_i(commit_pending),.config_i(cfg),
        .latch_p_i(latch_p_i),.latch_n_i(latch_n_i),
        .correction_pending_i(pending),.correction_fault_i(arithmetic_fault),
        .trim_i(trim_code_o),.gates_o(analog_ctrl_o),.safe_o(safe),
        .start_o(start),.capture_o(capture),.raw_o(decision),.quiet_o(quiet),
        .coarse_o(coarse),.bank_o(bank),.fault_o(control_fault_o),.phase_o(phase_o),
        .escapes_o(escapes),.chaos_fault_o(chaos_fault),.interlock_fault_o(interlock_fault),
        .ctrim_o(ctrim),.ptrim_o(ptrim),.ptrim1_o(ptrim1),.mucal_o(mucal));
    // CONTROL bit 14: health tests start once training is complete (start-up
    // test on the operating source); otherwise they see every captured bit.
    rng_health health(.clk(clk),.rst_n(rst_n),.clear_i(reload),
        .valid_i(raw_monitor_valid_o && (!cfg[14] || trained)),.bit_i(raw_bit_o),
        .run_limit_i(cfg[15*24 +: 7]),.max_ones_i(cfg[15*24+7 +: 10]),
        .agree_enable_i(cfg[26*24+10]),.max_agree_i(cfg[26*24 +: 10]),   // word 26 (rev 10)
        .fault_o(health_fault_o),.agree_fault_o(agree_fault));
    noise_monitor noise(.clk(clk),.rst_n(rst_n),.clear_i(reload),.enable_i(cfg[18]),
        .probe_valid_i(probe_valid),.probe_sign_i(probe_sign),.probe_bit_i(probe_bit),
        .config_i(cfg[24*24 +: 24]),.fault_o(noise_fault),.last_diff_o(noise_diff));
    // The chaos (coarse run) fault matters only when the output carries q.
    assign stream_fault=noise_fault || (chaos_fault && out_select!=2'd0);
    assign raw_valid_o=raw_monitor_valid_o && eligible && cfg[2] && cfg[0] &&
        !commit_pending && !reload && !control_fault_o && !health_fault_o &&
        !config_fault_o && !stream_fault;
endmodule
`default_nettype wire
