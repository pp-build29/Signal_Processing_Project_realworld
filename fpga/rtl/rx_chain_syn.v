// rx_chain_syn.v -- complete transmit-channel-receive chain (no UART), synthesisable version of rx_chain.v (09_P7-P8_RTL):
// PRBS training, payload bit, variation controller, 12-LFSR noise, integer front end, R1 direct detector, R2 frozen LMS,
// R3 adaptive LMS, error and squared-error counters.  Same symbol rule and counter definitions as rx_chain.v:
//   one symbol per noise sample (every 16 clocks while run_en = 1); counters run for symbols n >= N_T;
//   R1: (r_q >= 0) against the bit of the same symbol;  R2, R3: (y >= 0) against the bit two symbols earlier (Delta = 2);
//   sse2, sse3 = sum of e^2 in units of 2^-24.
// Differences from rx_chain.v: lms_rx_syn / chan_front_syn / var_ctrl_syn; mu (p_in) and N_T are inputs; run_en gates the
// noise generator (symbols stop at a symbol boundary when run_en falls after sym_done); clr_cnt clears only the counters.
// Timing of one symbol (clock edges after the noise word is complete): noise latched -> front end (2) -> LMS (10) -> counters;
// 14 of the 16 clocks, so a symbol is finished before the next noise word arrives.
// Application branch: this module is now a wrapper of rx_chain_app.v with every extension off (dd_en = gear_en =
// fade_sel = 0), so the original regressions also check that the extended chain is unchanged when its features are off.
// Level L3.  Responsible member: Aniket Mohapatra (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module rx_chain_syn #(
    parameter B_MUL = 12,
    parameter B_ACC = 16,
    parameter RND   = 1,
    parameter LUT_FILE = "../rtl/cos_lut.hex"
)(
    input  wire              clk,
    input  wire              rst,
    input  wire              load,          // load the noise LFSR start values and clear the state and counters of the chain
    input  wire [12*36-1:0]  seeds,
    input  wire              run_en,        // 1: produce symbols
    input  wire              clr_cnt,       // clear the error / MSE counters only
    input  wire              bit_in,        // payload bit for symbol sym_idx (used for sym_idx >= n_t)
    input  wire              static_mode,
    input  wire [6:0]        c_lo,
    input  wire [6:0]        c_hi,
    input  wire [15:0]       S,
    input  wire [16:0]       sigma_q,
    input  wire [3:0]        p_in,          // mu = 2^-p_in
    input  wire [31:0]       n_t,           // training length N_T
    output wire [31:0]       sym_idx,       // index of the symbol being processed / next symbol
    output wire              sym_done,      // one pulse when a symbol is finished
    output wire              front_en_o,    // one pulse when a new symbol enters the front end (payload bit consumed)
    output wire              run,           // sym_idx >= n_t (tracking part)
    output wire signed [15:0] o_r, o_d, o_ya, o_yf, o_ea, o_ef,
    output wire [31:0]       n_eval, err1, err2, err3,
    output wire [63:0]       sse2, sse3,
    output wire [31:0]       stalls, updates,
    // decisions of one tracking symbol (n >= N_T), valid together with dec_valid:
    //   dec1 = R1 decision of bit n, dec2 / dec3 = R2 / R3 decisions of bit n-2 (Delta = 2)
    output wire              dec_valid,
    output wire              dec1, dec2, dec3
);
    rx_chain_app #(.B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND), .LUT_FILE(LUT_FILE)) u_app (
        .clk(clk), .rst(rst), .load(load), .seeds(seeds), .run_en(run_en), .clr_cnt(clr_cnt), .bit_in(bit_in),
        .static_mode(static_mode), .c_lo(c_lo), .c_hi(c_hi), .S(S), .sigma_q(sigma_q), .p_in(p_in), .n_t(n_t),
        .sym_idx(sym_idx), .sym_done(sym_done), .front_en_o(front_en_o), .run(run),
        .o_r(o_r), .o_d(o_d), .o_ya(o_ya), .o_yf(o_yf), .o_ea(o_ea), .o_ef(o_ef),
        .n_eval(n_eval), .err1(err1), .err2(err2), .err3(err3), .sse2(sse2), .sse3(sse3), .stalls(stalls), .updates(updates),
        .dec_valid(dec_valid), .dec1(dec1), .dec2(dec2), .dec3(dec3),
        .dd_en(1'b0), .pilot_k(16'd1), .pilot_len(16'd1), .gear_en(1'b0), .p_min(4'd6), .p_max(4'd11), .g_k(16'd16384),
        .fade_sel(1'b0), .sos_inc(256'd0), .sos_ph0(256'd0), .sos_gain(16'd0), .sos_mid(7'd0), .jump_thr(24'd0), .jump_size(6'd0), .jump_seed(32'd1),
        .nlms_en(1'b0), .nlms_k0(6'd28),
        .g_en(1'b0), .g_hs(4'd0), .g_we(1'b0), .g_wa(12'd0), .g_wd(16'd0), .ex_d(6'd0), .ex_h(16'sd0),
        .imp_thr(24'd0), .imp_sh(3'd0), .imp_seed(32'd1),
        .p_cur(), .switches(), .residency());
endmodule
