// Closed-loop mixed-signal co-simulation top for ngspice d_cosim (Verilator).
//
// The implemented chaotic_rng_digital_top is configured over its real SPI
// port by a clocked master that replays config.hex, then runs against the
// transistor-level CHAOTIC_RNG_ANALOG macro in ngspice. Testbench-only logic
// computes the behavioural study's disturbance law (bias features plus a
// per-acquisition noise/drift sample shared with the C++ twin) as a signed
// Q8 DAC-code value; ngspice converts it to a differential LP->LN current
// during the entropy aperture. Nothing in this file is part of the design.
//
// Files (in the ngspice working directory):
//   config.hex  {addr[7:0], data[23:0]} SPI writes, terminated by ffffffff
//   params.hex  theta0 theta1 theta2 thetaq beta0..beta3 (signed Q8 codes)
//   noise.hex   one signed Q8 drift+noise sample per acquisition
//   Per-acquisition records are printed with $display ("ACQ ...") to the
//   simulator log; $fopen is avoided because Verilator's file table is not
//   usable inside the ngspice shim.
// Ports are <= 24 bits wide: the ngspice Verilator shim uses 32-bit masks.
`default_nettype none
module cosim_top (
    input wire clk, rst_n, latch_p, latch_n,
    output wire [22:0] gates_lo,
    output wire [22:0] gates_mid,
    output wire [20:0] gates_hi,
    output wire dist_en,
    output wire [19:0] dist_code
);
    // ---------------------------------------------------------------- DUT
    logic sclk, cs_n, mosi;
    wire miso, miso_oe, raw_bit, monitor, raw_valid, cf, hf, cfgf;
    wire [71:0] gates;
    wire [4:0] phase;
    wire [1:0] mode;
    wire signed [9:0] trim;
    wire [15:0] samples;
    chaotic_rng_digital_top dut(.clk(clk), .rst_n(rst_n), .spi_sclk_i(sclk),
        .spi_cs_n_i(cs_n), .spi_mosi_i(mosi), .spi_miso_o(miso), .spi_miso_oe_o(miso_oe),
        .latch_p_i(latch_p), .latch_n_i(latch_n), .analog_ctrl_o(gates),
        .raw_bit_o(raw_bit), .raw_monitor_valid_o(monitor), .raw_valid_o(raw_valid),
        .control_fault_o(cf), .health_fault_o(hf), .config_fault_o(cfgf),
        .phase_o(phase), .mode_o(mode), .trim_code_o(trim), .sample_count_o(samples));
    assign gates_lo = gates[22:0];
    assign gates_mid = gates[45:23];
    assign gates_hi = gates[66:46];

    // ------------------------------------------------------- SPI master
    localparam integer HALF = 6;     // clk periods per SCLK half period (>= 4)
    logic [31:0] rom [0:63];
    logic [63:0] frame;
    integer entry, bitn, wait_n;
    logic [2:0] st;
    logic configured;
    initial begin
        for (integer i = 0; i < 64; i = i + 1) rom[i] = 32'hffffffff;
        $readmemh("config.hex", rom);
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sclk <= 0; cs_n <= 1; mosi <= 0; st <= 0; entry <= 0; bitn <= 0;
            wait_n <= 16; configured <= 0; frame <= 0;
        end else if (wait_n != 0) wait_n <= wait_n - 1;
        else case (st)
            0: if (rom[entry] == 32'hffffffff) begin configured <= 1; st <= 6; end
               else begin
                   frame <= {1'b1, rom[entry][30:24], rom[entry][23:0], 32'b0};
                   cs_n <= 0; bitn <= 63; wait_n <= HALF; st <= 1;
               end
            1: begin mosi <= frame[bitn[5:0]]; sclk <= 0; wait_n <= HALF; st <= 2; end
            2: begin sclk <= 1; wait_n <= HALF; st <= 3; end
            3: begin
                   sclk <= 0;
                   if (bitn == 0) begin wait_n <= HALF; st <= 4; end
                   else begin bitn <= bitn - 1; st <= 1; end
               end
            4: begin cs_n <= 1; wait_n <= 2 * HALF; st <= 5; end
            5: begin entry <= entry + 1; st <= 0; end
            default: ;
        endcase
    end

    // --------------------------------------------- disturbance (study law)
    logic signed [31:0] params [0:7];
    logic signed [31:0] noise [0:65535];
    initial begin
        for (integer i = 0; i < 8; i = i + 1) params[i] = 0;
        for (integer i = 0; i < 65536; i = i + 1) noise[i] = 0;
        $readmemh("params.hex", params);
        $readmemh("noise.hex", noise);
    end
    // rng::History: 63 bipolar bits initialised to +1 (stored as 1), at(d)=hist[d-1].
    logic [62:0] hist;
    logic signed [7:0] sums [0:3];
    logic signed [31:0] dist_q8, value;
    logic [15:0] n;
    logic coarse_q;
    function automatic signed [31:0] pm(input logic b, input signed [31:0] w);
        pm = b ? w : -w;
    endfunction
    function automatic signed [31:0] floor_shift(input signed [31:0] v, input integer s);
        floor_shift = v >>> s;
    endfunction
    function automatic signed [7:0] bip(input logic b);
        bip = b ? 8'sd1 : -8'sd1;
    endfunction
    always_comb begin
        coarse_q = dut.sequencer.coarse_o;
        value = params[0] + pm(hist[0], params[1]) + pm(hist[1], params[2]) +
                pm(coarse_q, params[3]);
        for (integer j = 0; j < 4; j = j + 1)
            value = value + floor_shift(params[4 + j] * $signed({{24{sums[j][7]}}, sums[j]}), 2 + j);
        value = value + noise[n];
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hist <= {63{1'b1}}; n <= 0; dist_q8 <= 0;
            sums[0] <= 4; sums[1] <= 8; sums[2] <= 16; sums[3] <= 32;
        end else begin
            // Latch the disturbance for the whole entropy aperture (E_ROUTE..E_CAPTURE).
            if (phase == 5'd8) dist_q8 <= value;
            if (monitor) begin
                sums[0] <= sums[0] + bip(hist[1]) - bip(hist[5]);
                sums[1] <= sums[1] + bip(hist[5]) - bip(hist[13]);
                sums[2] <= sums[2] + bip(hist[13]) - bip(hist[29]);
                sums[3] <= sums[3] + bip(hist[29]) - bip(hist[61]);
                hist <= {hist[61:0], raw_bit};
                n <= n + 1'b1;
            end
        end
    end
    assign dist_code = dist_q8[19:0];
    // Same registered timing as the DAC enable (ET): phases E_ROUTE..E_CAPTURE.
    assign dist_en = (phase >= 5'd9 && phase <= 5'd12);

    // ---------------------------------------------------------- logging
    logic [63:0] cycle, c_eval_cycle;
    logic [4:0] last_phase;
    logic halted_logged;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cycle <= 0; c_eval_cycle <= 0; last_phase <= 0; halted_logged <= 0;
        end else begin
            cycle <= cycle + 1;
            last_phase <= phase;
            if (phase == 5'd4 && last_phase != 5'd4) c_eval_cycle <= cycle;
            if (phase == 5'd1 && last_phase != 5'd1) $display("START %0d", cycle);
            if (monitor) begin
                $display("ACQ %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %h %h",
                    n, cycle, c_eval_cycle, coarse_q, raw_bit, trim, dist_q8, samples,
                    raw_valid, cf, hf, cfgf, dut.correction.weights_o, dut.correction.seeds_o);
                $fflush;  // progress is visible in the log while ngspice runs
            end
            if (phase == 5'd20 && !halted_logged) begin
                $display("HALT %0d %0d %0d %0d %0d", n, cycle, cf, hf, trim);
                halted_logged <= 1;
            end
        end
    end
endmodule
`default_nettype wire
