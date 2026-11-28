// Engineering alarms only; NOT an SP 800-90B validation or entropy estimator.
// Run length and 1024-bit nonoverlapping-window proportion. Raw data only.
// Alarm latches; raw monitoring continues. Both alternating and deterministic
// chaotic data can pass, so a source-specific noise diagnostic is still required.
`default_nettype none
module raw_health #(
    parameter integer RUN_LIMIT=64,
    parameter integer WINDOW=1024,
    parameter integer MIN_ONES=256,
    parameter integer MAX_ONES=768
)(
    input wire clk,rst_n,valid_i,bit_i,
    output logic fault_o
);
    logic previous,seen;
    integer unsigned run_length,position,ones;
    integer unsigned run_next,ones_next;
    always_comb begin
        run_next=(!seen || bit_i!=previous)?1:run_length+1;
        ones_next=ones+(bit_i?1:0);
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            previous<=0;seen<=0;run_length<=0;position<=0;ones<=0;fault_o<=0;
        end else if(valid_i) begin
            previous<=bit_i;seen<=1;
            run_length<=(run_next>RUN_LIMIT)?RUN_LIMIT:run_next;
            if(run_next>=RUN_LIMIT) fault_o<=1;
            if(position==WINDOW-1) begin
                if(ones_next<MIN_ONES || ones_next>MAX_ONES) fault_o<=1;
                ones<=0;position<=0;
            end else begin ones<=ones_next;position<=position+1;end
        end
    end
endmodule
`default_nettype wire
