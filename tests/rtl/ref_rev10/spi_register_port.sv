// SPI mode 0, MSB first, 64 clocks per CS assertion.
// First 32 bits: {write, address[6:0], data[23:0]}; next 32: {8'b0, readback}.
// Inputs are synchronised into clk. Each SCLK half-period and CS setup/hold
// must be >=4 clk periods. No logic is clocked by the external serial clock.
// A malformed frame sets a sticky fault; clear_i (an applied COMMIT) clears it.
`default_nettype none
module spi_register_port_r10 (
    input wire clk, rst_n, clear_i, sclk_i, cs_n_i, mosi_i,
    output wire miso_o, miso_oe_o,
    output logic write_o,
    output logic [6:0] address_o,
    output logic [23:0] data_o,
    input wire [23:0] readback_i,
    output logic frame_fault_o
);
    (* ASYNC_REG="TRUE" *) logic [1:0] sclk_sync, cs_sync, mosi_sync;
    logic sclk_prev, cs_prev;
    logic [6:0] count;
    logic [31:0] rx, tx;
    logic command_write;
    wire rise = sclk_sync[1] && !sclk_prev;
    wire fall = !sclk_sync[1] && sclk_prev;
    assign miso_o = tx[31];
    assign miso_oe_o = !cs_n_i && rst_n;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sclk_sync<=0; cs_sync<=3; mosi_sync<=0;
            sclk_prev<=0; cs_prev<=1; count<=0; rx<=0; tx<=0;
            command_write<=0; address_o<=0; data_o<=0;
            write_o<=0; frame_fault_o<=0;
        end else begin
            sclk_sync<={sclk_sync[0],sclk_i};
            cs_sync<={cs_sync[0],cs_n_i};
            mosi_sync<={mosi_sync[0],mosi_i};
            sclk_prev<=sclk_sync[1]; cs_prev<=cs_sync[1];
            write_o<=0;
            if (clear_i) frame_fault_o<=0;
            if (cs_sync[1]) begin
                if (!cs_prev) begin
                    if (count==64) write_o<=command_write;
                    else if (count!=0) frame_fault_o<=1;
                end
                count<=0;
            end else if (cs_prev) begin
                count<=0; rx<=0; tx<=0;
            end else begin
                if (rise) begin
                    if (count<64) begin
                        count<=count+1'b1;
                        if (count<32) rx<={rx[30:0],mosi_sync[1]};
                        if (count==31) begin
                            command_write<=rx[30];
                            address_o<=rx[29:23];
                            data_o<={rx[22:0],mosi_sync[1]};
                        end
                    end else begin frame_fault_o<=1; count<=65; end
                end
                if (fall && count==32) tx<={8'b0,readback_i};
                else if (fall && count>32) tx<={tx[30:0],1'b0};
            end
        end
    end
endmodule
`default_nettype wire
