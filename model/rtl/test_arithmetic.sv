module test_arithmetic;
 reg signed [15:0] w0,w1,w2,wq,v1,v2,v3,v4;
 reg s1,s2,q; reg signed [3:0] a1;reg signed [4:0] a2;reg signed [5:0] a3;reg signed [6:0] a4;
 wire signed [31:0] reference_trim,optimized_trim;
 binary_dfe #(.OPTIMIZED(0)) ref_model(w0,w1,w2,wq,v1,v2,v3,v4,s1,s2,q,a1,a2,a3,a4,reference_trim);
 binary_dfe #(.OPTIMIZED(1)) opt_model(w0,w1,w2,wq,v1,v2,v3,v4,s1,s2,q,a1,a2,a3,a4,optimized_trim);
 reg clk=0,rst=1,accept=1,raw=0;always #1 clk=~clk;
 wire signed [3:0] h1;wire signed [4:0] h2;wire signed [5:0] h3;wire signed [6:0] h4;
 rolling_history h(clk,rst,accept,raw,h1,h2,h3,h4);
 reg [62:0] golden_history;integer g1,g2,g3,g4;
 integer code,pattern,i,j,expected,seed=129,checks=0;
 task compare;
 begin
  #1;
  expected=(w0+(s1?w1:-w1)+(s2?w2:-w2)+(q?wq:-wq))*32+v1*a1*8+v2*a2*4+v3*a3*2+v4*a4;
  if(reference_trim!==expected || optimized_trim!==expected)$fatal(1,"signed width/golden mismatch %d %d %d",reference_trim,optimized_trim,expected);
  checks=checks+1;
 end
 endtask
 initial begin
   w0=0;w1=0;w2=0;wq=0;v1=0;v2=0;v3=0;v4=0;s1=0;s2=0;q=0;a1=4;a2=8;a3=16;a4=32;
   // Complete supported coefficient range, all fast polarities, all endpoint signs.
   for(code=-32768;code<=32767;code=code+1)for(pattern=0;pattern<16;pattern=pattern+1)begin
     w0=code;w1=code;w2=code;wq=code;v1=code;v2=code;v3=code;v4=code;
     s1=pattern&1;s2=(pattern>>1)&1;q=(pattern>>2)&1;
     a1=(pattern&8)?4:-4;a2=(pattern&8)?8:-8;a3=(pattern&8)?16:-16;a4=(pattern&8)?32:-32;compare;
   end
   for(i=0;i<20000;i=i+1)begin
     w0=$random(seed);w1=$random(seed);w2=$random(seed);wq=$random(seed);v1=$random(seed);v2=$random(seed);v3=$random(seed);v4=$random(seed);
     s1=$random(seed);s2=$random(seed);q=$random(seed);
     a1=($unsigned($random(seed))%9)-4;a2=($unsigned($random(seed))%17)-8;a3=($unsigned($random(seed))%33)-16;a4=($unsigned($random(seed))%65)-32;compare;
   end
   @(negedge clk);rst=1;@(negedge clk);rst=0;golden_history={63{1'b1}};
   for(i=0;i<20000;i=i+1)begin
     raw=$random(seed);accept=(i%7)!=0;
     @(posedge clk);#0.1;
     if(accept)golden_history={golden_history[61:0],raw};
     #0.1;g1=0;g2=0;g3=0;g4=0;
     for(j=2;j<=5;j=j+1)g1=g1+(golden_history[j]?1:-1);
     for(j=6;j<=13;j=j+1)g2=g2+(golden_history[j]?1:-1);
     for(j=14;j<=29;j=j+1)g3=g3+(golden_history[j]?1:-1);
     for(j=30;j<=61;j=j+1)g4=g4+(golden_history[j]?1:-1);
     @(negedge clk);if(h1!==g1||h2!==g2||h3!==g3||h4!==g4)$fatal(1,"rolling history golden mismatch");
   end
   $display("RTL: %0d complete-range and random golden arithmetic checks, 20000 history cycles passed",checks);$finish;
 end
endmodule
