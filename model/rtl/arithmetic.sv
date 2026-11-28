// Signed Q5 arithmetic: coefficient codes are integer trim LSBs;
// output is trim LSB / 32. No general fast-feature multipliers.
module binary_dfe #(parameter OPTIMIZED=1)(
 input signed [15:0] w0,w1,w2,wq,v1,v2,v3,v4,
 input s1,s2,q,
 input signed [3:0] a1, input signed [4:0] a2,
 input signed [5:0] a3, input signed [6:0] a4,
 output signed [31:0] trim_q5
);
 localparam WIDTH=OPTIMIZED ? 25 : 32;
 wire signed [WIDTH-1:0] c0=w0,c1=w1,c2=w2,cq=wq;
 wire signed [WIDTH-1:0] b1=v1,b2=v2,b3=v3,b4=v4;
 wire signed [WIDTH-1:0] sum=((c0+(s1?c1:-c1)+(s2?c2:-c2)+(q?cq:-cq)) <<< 5)
                           + ((b1*a1) <<< 3)+((b2*a2) <<< 2)+((b3*a3) <<< 1)+(b4*a4);
 assign trim_q5=sum;
endmodule
module rolling_history(input clk,rst,accept,raw,
 output reg signed [3:0] a1,output reg signed [4:0] a2,
 output reg signed [5:0] a3,output reg signed [6:0] a4);
 reg [62:0] history;
 always @(posedge clk) begin
   if(rst)begin history<={63{1'b1}};a1<=4;a2<=8;a3<=16;a4<=32;end
   else if(accept)begin
     a1<=a1+(history[1]?1:-1)-(history[5]?1:-1);
     a2<=a2+(history[5]?1:-1)-(history[13]?1:-1);
     a3<=a3+(history[13]?1:-1)-(history[29]?1:-1);
     a4<=a4+(history[29]?1:-1)-(history[61]?1:-1);
     history<={history[61:0],raw};
   end
 end
endmodule
module mux_sng #(parameter N=4)(input clk,rst,in_valid,
 input [N-1:0] code,selector,input [31:0] tag,
 output bit_out,valid_out,output [31:0] tag_out);
 reg [N-1:0] bits,valid;reg [31:0] tags[0:N-1];integer i;
 always @(posedge clk)begin
   if(rst)begin bits<=0;valid<=0;for(i=0;i<N;i=i+1)tags[i]<=0;end
   else begin
     bits[0]<=selector[0]?code[0]:1'b0;valid[0]<=in_valid;tags[0]<=tag;
     for(i=1;i<N;i=i+1)begin bits[i]<=selector[i]?code[i]:bits[i-1];valid[i]<=valid[i-1];tags[i]<=tags[i-1];end
   end
 end
 assign bit_out=bits[N-1];assign valid_out=valid[N-1];assign tag_out=tags[N-1];
endmodule
module lfsr16(input clk,rst,input [15:0] seed,polynomial,output reg [15:0] state,output reg fault);
 always @(posedge clk)begin
   if(rst)begin state<=seed==0?16'b1:seed;fault<=seed==0;end
   else begin state<=(state>>1)^(state[0]?polynomial:16'b0);if(((state>>1)^(state[0]?polynomial:16'b0))==0)fault<=1;end
 end
endmodule
module saturated_update(input signed [15:0] coefficient,step,input raw,feature,
 output signed [15:0] result,output saturated);
 wire signed [16:0] c=coefficient,delta=step;
 wire signed [16:0] sum=c+((raw==feature)?delta:-delta);
 assign saturated=sum>32767 || sum< -32768;
 assign result=sum>32767?16'sh7fff:sum< -32768?16'sh8000:sum[15:0];
endmodule
module sc_multiplier(input coefficient_bit,data_bit,input bipolar,output product_bit);
 assign product_bit=bipolar ? ~(coefficient_bit^data_bit) : (coefficient_bit&data_bit);
endmodule
module sc_accumulator #(parameter N=32,parameter OPTIMIZED=1)(
 input clk,rst,in_valid,product_bit,out_ready,
 output in_ready,output reg out_valid,
 output signed [31:0] product_sum);
 localparam WIDTH=OPTIMIZED ? $clog2(N+1)+1 : 32;
 reg signed [WIDTH-1:0] sum;reg [$clog2(N+1)-1:0] used;
 wire signed [WIDTH-1:0] delta=product_bit?1:-1;
 assign in_ready=!out_valid;assign product_sum=sum;
 always @(posedge clk)begin
  if(rst)begin sum<=0;used<=0;out_valid<=0;end
  else if(out_valid && out_ready)begin out_valid<=0;sum<=0;used<=0;end
  else if(in_valid && in_ready)begin
   sum<=sum+delta;
   if(used==N-1)out_valid<=1;
   used<=used+1;
  end
 end
endmodule
