// chan_front_syn.v -- integer front end: channel [1, a[n], h2] + noise, rounding to s16.12, desired symbol.  Synthesisable
// version of chan_front.v (09_P7-P8_RTL), same arithmetic (fxp_front.front_end_int, level L2):
//     r_hi = 65536*x[n] + 512*c[n]*x[n-1] + H2Q*x[n-2] + noise16          a = c/128 -> a*65536 = 512*c (exact)
//     noise16 = round( sigma_q * noise_int / 65536 )                       (ties up)
//     r_q = saturate16( round( r_hi / 16 ) )                               (s16.12, ties up)
//     d_q = 4096 * x[n-2]                                                  (Delta = 2, zero before the start)
// Differences: real widths (the sigma*noise product is 17 x 20 bits, one DSP48E1) and two clocks per symbol:
//     edge k (en):   latch bit and counter, sigma*noise product, shift the symbol history, d_q
//     edge k+1:      sum, round, saturate -> r_q; valid = 1 during the following clock
// v5 (real-sea effects; bit-exact model fpga/host/realsea_lib.front_end).  With all of them off this is the design above,
// bit for bit and clock for clock; with them on the timing is also unchanged:
//     sig  = 65536*x[n] + rest,  rest = 512*c*x[n-1] + H2Q*x[n-2] + 2*ex_h*x[n-ex_d]
//            (extra arrival: ex_d = 1..63, 0 = none; ex_h in units of 2^-15; x[n-ex_d] = 0 before the first symbol)
//     gain (g_en, g unsigned Q2.14):  r_hi = floor((g*sig + 8192) / 16384) + noise.  Since x[n] = +-1, g*sig = +-(g << 16)
//            + g*rest, and rest depends only on earlier symbols, the counter and the gain, which are stable for several clocks
//            before en: rest and g*rest are therefore formed in registers between symbols (one DSP48E1) and at en only the
//            +-(g << 16) is added.
//     impulses: a xorshift32 (s ^= s<<13; s ^= s>>17; s ^= s<<5; start imp_seed, 0 -> 1) steps once per symbol from the first
//            symbol; when the new state has s[23:0] < imp_thr, the noise of that symbol is noise16 << imp_sh.
// Level L3.  Responsible member: Aniket Mohapatra (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module chan_front_syn #(
    parameter H2Q = 6554
)(
    input  wire               clk,
    input  wire               rst,
    input  wire               en,          // one pulse per symbol
    input  wire               x_bit,       // transmitted bit of this symbol
    input  wire        [6:0]  c,           // channel counter of this symbol
    input  wire signed [19:0] noise,       // noise_int (units 2^-16), stable during en
    input  wire        [16:0] sigma_q,     // sigma * 65536
    // v5
    input  wire               g_en,        // apply the fading gain g
    input  wire        [15:0] g,           // gain of this symbol, Q2.14, stable for at least two clocks before en
    input  wire        [5:0]  ex_d,        // extra arrival delay (0 = none)
    input  wire signed [15:0] ex_h,        // extra arrival gain, units 2^-15
    input  wire        [23:0] imp_thr,     // impulse probability per symbol x 2^24 (0 = none)
    input  wire        [2:0]  imp_sh,      // impulse: noise16 << imp_sh
    input  wire        [31:0] imp_seed,
    output reg  signed [15:0] r_q,
    output reg  signed [15:0] d_q,
    output reg                valid
);
    reg signed [1:0]  x1, x2;              // x[n-1], x[n-2] (before this symbol is shifted in)
    reg               st1;
    (* use_dsp = "yes" *) reg signed [37:0] prod;
    (* use_dsp = "yes" *) reg signed [36:0] grest;     // g * rest, every clock
    reg signed [37:0] s_r;                 // signal part of the latched symbol, units 2^-16 (gain: units 2^-30, before rounding)
    reg               gl, hit_l;
    reg        [2:0]  sh_l;

    // symbol history for the extra arrival: hist[k] = x[n-1-k] (1 = +1), cnt = symbols since reset (saturating at 64)
    reg        [63:0] hist;
    reg        [6:0]  cnt;
    wire              xe_ok  = (ex_d != 6'd0) && (cnt >= {1'b0, ex_d});
    wire              xe_bit = hist[ex_d - 6'd1];

    // impulse generator
    reg        [31:0] is;
    wire       [31:0] ix1 = is ^ (is << 13);
    wire       [31:0] ix2 = ix1 ^ (ix1 >> 17);
    wire       [31:0] inx = ix2 ^ (ix2 << 5);

    // rest of the signal (everything but x[n]).  Its inputs (x[n-1], x[n-2], the history, c, the settings, g) change only
    // at a symbol (en) or a few clocks after it (the counter of the next symbol is ready 6 clocks after en), so it is
    // registered in three stages (extra arrival -> rest -> g*rest), ready by about 10 clocks after en, before the next en
    // (at least 16 clocks later).  At en, rest_r and grest hold the values of the coming symbol.
    wire signed [19:0] cx   = $signed({4'd0, c, 9'd0});                      // 512*c
    wire signed [19:0] eh2  = {{3{ex_h[15]}}, ex_h, 1'b0};                   // 2*ex_h
    reg  signed [19:0] xe_r, rest_r;
    reg         [15:0] g_r;
    wire signed [37:0] g16  = $signed({5'd0, g, 16'd0});                     // g << 16

    reg signed [37:0] n16, n16e, rhi, rr;
    always @(posedge clk) begin
        xe_r   <= xe_ok ? (xe_bit ? eh2 : -eh2) : 20'sd0;
        rest_r <= (x1 == 2'sd1 ? cx : (x1 == -2'sd1 ? -cx : 20'sd0))
                + (x2 == 2'sd1 ? H2Q : (x2 == -2'sd1 ? -H2Q : 20'sd0)) + xe_r;
        g_r    <= g;
        grest  <= rest_r * $signed({1'b0, g_r});
        if (rst) begin
            x1 <= 2'sd0; x2 <= 2'sd0; r_q <= 16'sd0; d_q <= 16'sd0; st1 <= 1'b0; valid <= 1'b0; gl <= 1'b0;
            hist <= 64'd0; cnt <= 7'd0; is <= (imp_seed == 32'd0) ? 32'd1 : imp_seed; hit_l <= 1'b0;
        end else begin
            st1   <= en;
            valid <= st1;
            if (en) begin
                if (g_en) s_r <= (x_bit ? g16 : -g16) + {{1{grest[36]}}, grest};
                else      s_r <= (x_bit ? 38'sd65536 : -38'sd65536) + {{18{rest_r[19]}}, rest_r};
                gl    <= g_en;
                sh_l  <= imp_sh;
                is    <= inx;
                hit_l <= (inx[23:0] < imp_thr);
                prod  <= $signed({1'b0, sigma_q}) * noise;
                d_q   <= (x2 == 2'sd1) ? 16'sd4096 : ((x2 == -2'sd1) ? -16'sd4096 : 16'sd0);
                x2    <= x1;
                x1    <= x_bit ? 2'sd1 : -2'sd1;
                hist  <= {hist[62:0], x_bit};
                if (cnt != 7'd64) cnt <= cnt + 7'd1;
            end
            if (st1) begin
                n16  = (prod + 38'sd32768) >>> 16;
                n16e = hit_l ? (n16 <<< sh_l) : n16;
                rhi  = (gl ? ((s_r + 38'sd8192) >>> 14) : s_r) + n16e;
                rr   = (rhi + 38'sd8) >>> 4;
                r_q <= (rr > 38'sd32767) ? 16'sh7fff : ((rr < -38'sd32768) ? 16'sh8000 : rr[15:0]);
            end
        end
    end
endmodule
