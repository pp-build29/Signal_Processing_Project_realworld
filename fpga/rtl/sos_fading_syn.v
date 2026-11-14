// sos_fading_syn.v -- application extension M3: sum-of-sinusoids (Jakes-type) trajectory of the channel counter c, in place
// of the triangle of var_ctrl_syn.v (selected in rx_chain_syn by fade_sel).  Level L3.
// Bit-exact against app_lib.sos_counter / _sos (checked by fpga/sim/run_app_chain_tests.py):
//   x   = sum over k = 0..7 of COS[ph_k >> 22]            (1024-entry cosine table, s1.14, file cos_lut.hex)
//   vf  = 8 c_mid + floor((x * gain + 2^16) / 2^17)       (units of 1/8 counter step)
//   cur = round(vf / 8) when |vf - 8 cur| >= 5, else unchanged (hysteresis: no +-1 flicker at rounding boundaries);
//         the first value after load is taken without hysteresis
//   c   = cur limited to [c_lo, c_hi]
//   the phases advance by inc_k (mod 2^32) after every symbol n >= N_T - 1 (static during training, as the triangle).
// v4 (hard-sea extension; mid = 0 and jthr = 0 give the v3 design exactly):
//   c_mid = mid when mid != 0, else (c_lo + c_hi) / 2;
//   jumps: a xorshift32 generator (x ^= x << 13; x ^= x >> 17; x ^= x << 5; start jseed, 0 -> 1; an XOR network, one clock)
//   steps together with the phases; after a step,
//   if r[23:0] < jthr (r = new state) the offset becomes ((r[31:24] * (2 jsize + 1)) >> 8) - jsize; c = cur + offset, limited.
// Timing: c is the value of the CURRENT symbol (as in var_ctrl_syn); 'next' (the front-end enable of a symbol) starts the
// 6-clock computation of the following symbol's value (table, sum, gain, rounding, hysteresis, limit: one step per clock
// so that every stage meets 100 MHz), which is ready long before the next symbol (16 clocks).
// Responsible member: Pradeep Kumar (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module sos_fading_syn #(
    parameter LUT_FILE = "../rtl/cos_lut.hex"
)(
    input  wire              clk,
    input  wire              rst,          // synchronous (load): phases = ph0, value of symbol 0 computed
    input  wire              next,         // one pulse when a symbol enters the front end (its c has been used)
    input  wire              adv,          // with next: advance the phases (this symbol is n >= N_T - 1)
    input  wire [8*32-1:0]   inc,
    input  wire [8*32-1:0]   ph0,
    input  wire [15:0]       gain,
    input  wire [6:0]        c_lo,
    input  wire [6:0]        c_hi,
    input  wire [6:0]        mid,          // v4: centre of the fading (0 = middle of the range)
    input  wire [23:0]       jthr,         // v4: jump probability per symbol x 2^24 (0 = no jumps)
    input  wire [5:0]        jsize,        // v4: jump size, offset uniform in [-jsize, jsize]
    input  wire [31:0]       jseed,        // v4: jump LFSR start state
    output reg  [6:0]        c
);
    reg signed [15:0] lut [0:1023];
    initial $readmemh(LUT_FILE, lut);

    reg        [31:0] ph [0:7];
    reg signed [15:0] rv [0:7];
    reg signed [18:0] xs;
    reg signed [35:0] prod;
    reg        [5:0]  stg;
    reg signed [23:0] vf_r;
    reg               first;
    reg signed [15:0] cur;

    wire [7:0]  c_mid = (mid != 7'd0) ? {1'b0, mid} : (({1'b0, c_lo} + {1'b0, c_hi}) >> 1);
    reg  [31:0] js;
    reg  signed [7:0] off;
    wire [31:0] jx1 = js ^ (js << 13);
    wire [31:0] jx2 = jx1 ^ (jx1 >> 17);
    wire [31:0] jn  = jx2 ^ (jx2 << 5);
    wire [14:0] jm = jn[31:24] * ({jsize, 1'b1});                      // r * (2 jsize + 1), < 2^15
    wire signed [7:0] jv = $signed({1'b0, jm[14:8]}) - $signed({2'b00, jsize});
    wire signed [16:0] cv = $signed({cur[15], cur}) + $signed({{9{off[7]}}, off});
    wire signed [35:0] t   = prod + 36'sd65536;
    wire signed [23:0] vf  = $signed({13'd0, c_mid, 3'd0}) + $signed(t >>> 17);
    wire signed [23:0] nv  = (vf_r + 24'sd4) >>> 3;
    wire signed [23:0] dvf = vf_r - ($signed({{8{cur[15]}}, cur}) <<< 3);

    integer k;
    reg signed [18:0] acc;
    always @(posedge clk) begin
        if (rst) begin
            for (k = 0; k < 8; k = k + 1) ph[k] <= ph0[32*k +: 32];
            stg <= 6'b000001;                  // compute the value of symbol 0 from ph0
            first <= 1'b1;
            js <= (jseed == 32'd0) ? 32'd1 : jseed;
            off <= 8'sd0;
        end else begin
            stg <= {stg[4:0], 1'b0};
            if (next) begin
                if (adv) begin
                    for (k = 0; k < 8; k = k + 1) ph[k] <= ph[k] + inc[32*k +: 32];
                    js <= jn;
                    if (jn[23:0] < jthr) off <= jv;
                end
                stg <= {stg[4:0], 1'b1};
            end
            // stage 1: table reads
            if (stg[0]) for (k = 0; k < 8; k = k + 1) rv[k] <= lut[ph[k][31:22]];
            // stage 2: sum
            if (stg[1]) begin
                acc = 0;
                for (k = 0; k < 8; k = k + 1) acc = acc + rv[k];
                xs <= acc;
            end
            // stage 3: gain (one DSP48E1)
            if (stg[2]) prod <= xs * $signed({1'b0, gain});
            // stage 4: rounding offset and scaling to 1/8 steps
            if (stg[3]) vf_r <= vf;
            // stage 5: hysteresis
            if (stg[4]) begin
                if (first || dvf >= 24'sd5 || dvf <= -24'sd5) cur <= nv[15:0];
                first <= 1'b0;
            end
            // stage 6: limit to [c_lo, c_hi]
            if (stg[5]) c <= (cv < $signed({10'd0, c_lo})) ? c_lo : ((cv > $signed({10'd0, c_hi})) ? c_hi : cv[6:0]);
        end
    end
endmodule
