`timescale 1ns/1ps
module test_sc;
 reg clk=0,rst=1,in_valid=0,coefficient_bit=0,data_bit=0,bipolar=1,out_ready=0;
 always #1 clk=~clk;
 wire product_bit,ready_ref,ready_opt,valid_ref,valid_opt;
 wire signed [31:0] sum_ref,sum_opt;
 sc_multiplier m(coefficient_bit,data_bit,bipolar,product_bit);
 sc_accumulator #(.N(4),.OPTIMIZED(0)) r(clk,rst,in_valid,product_bit,out_ready,ready_ref,valid_ref,sum_ref);
 sc_accumulator #(.N(4),.OPTIMIZED(1)) o(clk,rst,in_valid,product_bit,out_ready,ready_opt,valid_opt,sum_opt);
 integer code,history,i,expected,checks=0;
 initial begin
  for(code=0;code<16;code=code+1)for(history=0;history<16;history=history+1)begin
   rst=1;in_valid=0;@(negedge clk);rst=0;expected=0;
   for(i=0;i<4;i=i+1)begin
    coefficient_bit=(code>>i)&1;data_bit=(history>>i)&1;in_valid=1;
    expected=expected+(coefficient_bit==data_bit?1:-1);
    @(posedge clk);#0.1;
    if(valid_ref!==(i==3)||valid_opt!==(i==3))$fatal(1,"accumulator valid count");
    @(negedge clk);
   end
   if(sum_ref!==expected||sum_opt!==expected)$fatal(1,"SC product golden mismatch");
   in_valid=1;coefficient_bit=0;data_bit=1;
   repeat(3)begin @(posedge clk);#0.1;if(ready_ref||ready_opt||sum_ref!==expected||sum_opt!==expected)$fatal(1,"ready/backpressure result corruption");@(negedge clk);end
   out_ready=1;@(negedge clk);out_ready=0;in_valid=0;
   checks=checks+1;
  end
  bipolar=0;
  for(code=0;code<2;code=code+1)for(history=0;history<2;history=history+1)begin coefficient_bit=code;data_bit=history;#0.1;if(product_bit!==(coefficient_bit&data_bit))$fatal(1,"unipolar truth table");end
  $display("RTL: %0d tiny exhaustive SC blocks, count scaling, ready/valid backpressure passed",checks);$finish;
 end
endmodule
