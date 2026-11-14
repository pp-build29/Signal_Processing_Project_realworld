// rx_chain_app.v -- application extension of rx_chain_syn (same chain, plus M2 gearbox, M3 random fading, M4 decision-directed
// adaptation with pilots; each OFF when its enable is 0, and rx_chain_syn.v is this module with all of them off).
// Original header of rx_chain_syn.v:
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
// Level L3.  Responsible member: Aniket Mohapatra (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module rx_chain_app #(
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
    output reg  [31:0]       sym_idx,       // index of the symbol being processed / next symbol
    output reg               sym_done,      // one pulse when a symbol is finished
    output wire              front_en_o,    // one pulse when a new symbol enters the front end (payload bit consumed)
    output wire              run,           // sym_idx >= n_t (tracking part)
    output wire signed [15:0] o_r, o_d, o_ya, o_yf, o_ea, o_ef,
    output reg  [31:0]       n_eval, err1, err2, err3,
    output reg  [63:0]       sse2, sse3,
    output wire [31:0]       stalls, updates,
    // decisions of one tracking symbol (n >= N_T), valid together with dec_valid:
    //   dec1 = R1 decision of bit n, dec2 / dec3 = R2 / R3 decisions of bit n-2 (Delta = 2)
    output wire              dec_valid,
    output wire              dec1, dec2, dec3,
    // ---- application extension (all off = rx_chain_syn) ----
    input  wire              dd_en,         // M4: decision-directed adaptation after training, true symbol only in pilot slots
    input  wire [15:0]       pilot_k,       //     pilot period K_p (>= 1)
    input  wire [15:0]       pilot_len,     //     pilot symbols at the start of each period ((n - N_T) mod K_p < pilot_len)
    input  wire              gear_en,       // M2: mu chosen by mu_ctrl_syn (perturb and observe) after training
    input  wire [3:0]        p_min, p_max,
    input  wire [15:0]       g_k,           //     block length
    input  wire              fade_sel,      // M3: 1 = sum-of-sinusoids trajectory instead of the triangle
    input  wire [8*32-1:0]   sos_inc, sos_ph0,
    input  wire [15:0]       sos_gain,
    // ---- v4: hard-sea channels and NLMS (all 0 = v3) ----
    input  wire [6:0]        sos_mid,       //     centre of the fading (0 = middle of [c_lo, c_hi])
    input  wire [23:0]       jump_thr,      //     abrupt jumps: probability per symbol x 2^24 (0 = none)
    input  wire [5:0]        jump_size,
    input  wire [31:0]       jump_seed,
    input  wire              nlms_en,       //     power-of-two NLMS in R3
    input  wire [5:0]        nlms_k0,
    // ---- v5: real-sea effects in the front end (all 0 = v4; see chan_front_syn.v) ----
    input  wire              g_en,          //     fading gain from the gain table
    input  wire [3:0]        g_hs,          //     gain of symbol n = table[n < N_T ? 0 : ((n - N_T) >> g_hs) mod 4096]
    input  wire              g_we,          //     table write (from the host), any time between runs
    input  wire [11:0]       g_wa,
    input  wire [15:0]       g_wd,          //     Q2.14
    input  wire [5:0]        ex_d,          //     extra arrival delay (0 = none) and gain (units 2^-15)
    input  wire signed [15:0] ex_h,
    input  wire [23:0]       imp_thr,       //     impulses: probability per symbol x 2^24, noise << imp_sh, generator seed
    input  wire [2:0]        imp_sh,
    input  wire [31:0]       imp_seed,
    output wire [3:0]        p_cur,         // mu in use (2^-p_cur)
    output wire [31:0]       switches,
    output wire [16*32-1:0]  residency
);
    // ---- noise (teammates' lfsr_noise.v, synthesisable as written) ----
    wire signed [19:0] noise;
    wire               nvalid;
    lfsr_noise u_noise (.clk(clk), .rst(rst), .load(load), .seeds(seeds), .en(run_en), .noise(noise), .valid(nvalid));

    reg front_en;
    reg signed [19:0] noise_l;
    assign run = (sym_idx >= n_t);
    assign front_en_o = front_en;

    wire prbs_bit;
    prbs15 u_prbs (.clk(clk), .rst(rst | load), .en(front_en && !run), .bit_out(prbs_bit));
    wire x_bit = run ? bit_in : prbs_bit;

    wire [6:0] c_tri, c_sos;
    var_ctrl_syn u_var (.clk(clk), .rst(rst | load), .en(front_en), .run(run), .static_mode(static_mode),
                        .c_lo(c_lo), .c_hi(c_hi), .S(S), .c(c_tri));
    sos_fading_syn #(.LUT_FILE(LUT_FILE)) u_sos (.clk(clk), .rst(rst | load), .next(front_en), .adv({1'b0, sym_idx} + 33'd1 >= {1'b0, n_t}),
                        .inc(sos_inc), .ph0(sos_ph0), .gain(sos_gain), .c_lo(c_lo), .c_hi(c_hi),
                        .mid(sos_mid), .jthr(jump_thr), .jsize(jump_size), .jseed(jump_seed), .c(c_sos));
    wire [6:0] c = fade_sel ? c_sos : c_tri;

    // v5: gain table (block RAM, written by the host) and the index of the symbol that enters the front end next
    reg  [15:0] gtab [0:4095];
    reg  [15:0] g_rd;
    reg  [31:0] fen;                         // symbols that have entered the front end since load
    wire [31:0] fdt   = fen - n_t;
    wire [11:0] gaddr = (fen < n_t) ? 12'd0 : (fdt >> g_hs);
    always @(posedge clk) begin
        if (g_we) gtab[g_wa] <= g_wd;
        g_rd <= gtab[gaddr];
        if (rst | load) fen <= 32'd0;
        else if (front_en) fen <= fen + 32'd1;
    end

    wire signed [15:0] r_q, d_q;
    wire fvalid;
    chan_front_syn u_front (.clk(clk), .rst(rst | load), .en(front_en), .x_bit(x_bit), .c(c), .noise(noise_l),
                            .sigma_q(sigma_q), .g_en(g_en), .g(g_rd), .ex_d(ex_d), .ex_h(ex_h), .imp_thr(imp_thr),
                            .imp_sh(imp_sh), .imp_seed(imp_seed), .r_q(r_q), .d_q(d_q), .valid(fvalid));

    wire signed [15:0] ya, yf, ea, ef, eu;
    wire rx_valid, rx_busy;
    wire [3:0] p_gear;
    wire [3:0] p_eff = gear_en ? p_gear : p_in;
    assign p_cur = p_eff;

    // M4: pilot slots; pc = (n - N_T) mod K_p for the symbol being processed
    reg  [15:0] pc;
    wire dd_now = dd_en && run && (pc >= pilot_len);
    always @(posedge clk) begin
        if (rst | load) pc <= 16'd0;
        else if (rx_valid && run) pc <= (pc + 16'd1 >= pilot_k) ? 16'd0 : pc + 16'd1;
    end

    lms_rx_syn #(.L(16), .B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND)) u_rx (
        .clk(clk), .rst(rst | load), .en(fvalid), .r_in(r_q), .d_in(d_q), .p_in(p_eff),
        .freeze_now(sym_idx == n_t), .use_frozen(run), .dd_now(dd_now), .nlms_en(nlms_en), .nlms_k0(nlms_k0), .eu(eu),
        .ya(ya), .yf(yf), .ea(ea), .ef(ef), .valid(rx_valid), .busy(rx_busy), .stalls(stalls), .updates(updates));

    // M2: gearbox (the finished symbol is a tracking symbol when run = 1 at its valid pulse: sym_idx is still its index)
    mu_ctrl_syn u_mu (.clk(clk), .rst(rst | load), .upd(rx_valid), .run(run), .eu(eu), .p0(p_in), .p_min(p_min), .p_max(p_max),
                      .g_k(g_k), .p(p_gear), .switches(switches), .residency(residency));

    assign o_r = r_q; assign o_d = d_q; assign o_ya = ya; assign o_yf = yf; assign o_ea = ea; assign o_ef = ef;

    // squared errors (one DSP48E1 each), registered while the LMS finishes
    (* use_dsp = "yes" *) reg [31:0] pef, pea;
    always @(posedge clk) begin
        pef <= ef * ef;
        pea <= ea * ea;
    end

    // bit history for the decisions, and the R1 decision of this symbol
    reg hist1, hist2, cur0, cur2, r1_bit;
    always @(posedge clk) begin
        if (rst | load) begin
            hist1 <= 1'b0; hist2 <= 1'b0; cur0 <= 1'b0; cur2 <= 1'b0; r1_bit <= 1'b0;
        end else begin
            if (front_en) begin
                cur0  <= x_bit;
                cur2  <= hist2;
                hist2 <= hist1;
                hist1 <= x_bit;
            end
            if (fvalid) r1_bit <= (r_q >= 0);
        end
    end

    always @(posedge clk) begin
        front_en <= 1'b0; sym_done <= 1'b0;
        if (rst | load) begin
            sym_idx <= 32'd0; n_eval <= 32'd0; err1 <= 32'd0; err2 <= 32'd0; err3 <= 32'd0; sse2 <= 64'd0; sse3 <= 64'd0;
        end else begin
            if (nvalid) begin
                noise_l  <= noise;
                front_en <= 1'b1;
            end
            if (clr_cnt) begin
                n_eval <= 32'd0; err1 <= 32'd0; err2 <= 32'd0; err3 <= 32'd0; sse2 <= 64'd0; sse3 <= 64'd0;
            end else if (rx_valid && run) begin
                n_eval <= n_eval + 32'd1;
                if (r1_bit    != cur0) err1 <= err1 + 32'd1;
                if ((yf >= 0) != cur2) err2 <= err2 + 32'd1;
                if ((ya >= 0) != cur2) err3 <= err3 + 32'd1;
                sse2 <= sse2 + {32'd0, pef};
                sse3 <= sse3 + {32'd0, pea};
            end
            if (rx_valid) begin
                if (sym_idx != 32'hFFFF_FFFF) sym_idx <= sym_idx + 32'd1;   // saturate: a wrap after 2^32 symbols (~11.5 min of
                sym_done <= 1'b1;                                           // demo) would drop 'run' and silently retrain
            end
        end
    end

    assign dec_valid = rx_valid && run;
    assign dec1 = r1_bit;
    assign dec2 = (yf >= 0);
    assign dec3 = (ya >= 0);

    // synthesis translate_off
    always @(posedge clk) if (!rst && fvalid && rx_busy) $display("ERROR rx_chain_app: symbol overlap at %0t", $time);
    // synthesis translate_on
endmodule
