// exp_core.v -- one experiment on the board: rx_chain_app + payload source + run control.
// Application branch: the chain is rx_chain_app with the extension inputs below (all 0 = the original rx_chain_syn).
//   start (pulse): load the noise seeds and the payload seed, clear the chain (training starts again from w = 0) and run.
//   The run stops after n_total symbols (n_total = 0: run until 'stop' or the next 'start').  done stays 1 until the next start.
//   The configuration inputs are used live (mu, S, sigma can change during a run; the seeds are read only at start).
//   Payload bits (symbols n >= N_T): pay_mode = 0 -> on-chip LFSR (payload_lfsr.v); pay_mode = 1 -> pay_bit from the PC
//   (payload_io.v).  In payload mode no symbol is started while its payload bit is missing or while 'hold' = 1 (output buffer
//   nearly full); the noise generator simply pauses, so the symbol sequence is the same as without pauses.
// Level L3.  Responsible member: Aniket Mohapatra (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module exp_core #(
    parameter B_MUL = 12,
    parameter B_ACC = 16,
    parameter RND   = 1
)(
    input  wire              clk,
    input  wire              rst,
    input  wire              start,
    input  wire              stop,
    input  wire              clr_cnt,
    input  wire [3:0]        p_in,
    input  wire [15:0]       S,
    input  wire [6:0]        c_lo,
    input  wire [6:0]        c_hi,
    input  wire              static_mode,
    input  wire [16:0]       sigma_q,
    input  wire [31:0]       n_t,
    input  wire [31:0]       n_total,
    input  wire [30:0]       pay_seed,
    input  wire [12*36-1:0]  seeds,
    input  wire              pay_mode,
    input  wire              pay_bit,
    input  wire              pay_avail,
    output wire              pay_take,      // one clock: the payload bit was used
    input  wire              hold,
    output reg               running,
    output reg               done,
    output wire              tracking,      // running and past the training part
    output wire              sym_done,
    output wire [31:0]       sym_idx,
    output wire [31:0]       n_eval, err1, err2, err3,
    output wire [63:0]       sse2, sse3,
    output wire [31:0]       stalls, updates,
    output wire              dec_valid, dec1, dec2, dec3,
    // application extension (host_if 'Y'); all off = original design
    input  wire              x_dd, x_gear, x_fade,
    input  wire [15:0]       x_pk, x_plen, x_gk, x_gain,
    input  wire [3:0]        x_pmin, x_pmax,
    input  wire [8*32-1:0]   x_inc, x_ph0,
    input  wire              z_nlms,
    input  wire [6:0]        z_mid,
    input  wire [23:0]       z_jthr,
    input  wire [5:0]        z_jsize,
    input  wire [31:0]       z_jseed,
    input  wire [5:0]        z_k0,
    // v5 (host_if 'V', 'W'); all off = v4
    input  wire              v_gen,
    input  wire [3:0]        v_ghs,
    input  wire [5:0]        v_exd,
    input  wire signed [15:0] v_exh,
    input  wire [23:0]       v_ithr,
    input  wire [2:0]        v_ish,
    input  wire [31:0]       v_iseed,
    input  wire              gw_we,
    input  wire [11:0]       gw_a,
    input  wire [15:0]       gw_d,
    output wire [3:0]        p_cur,
    output wire [31:0]       switches,
    output wire [16*32-1:0]  residency
);
    reg load;
    wire run, front_en, lfsr_bit;
    reg [31:0] started;                     // symbols that have entered the front end
    wire need_pay = pay_mode && (started >= n_t);
    wire run_en   = running && !(need_pay && !pay_avail) && !(pay_mode && hold);
    assign pay_take = front_en && need_pay;

    payload_lfsr u_pay (.clk(clk), .load(load), .seed(pay_seed), .en(front_en && run && !pay_mode), .bit_out(lfsr_bit));

    rx_chain_app #(.B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND)) u_chain (
        .clk(clk), .rst(rst), .load(load), .seeds(seeds), .run_en(run_en), .clr_cnt(clr_cnt),
        .bit_in(pay_mode ? pay_bit : lfsr_bit),
        .static_mode(static_mode), .c_lo(c_lo), .c_hi(c_hi), .S(S), .sigma_q(sigma_q), .p_in(p_in), .n_t(n_t),
        .sym_idx(sym_idx), .sym_done(sym_done), .front_en_o(front_en), .run(run),
        .o_r(), .o_d(), .o_ya(), .o_yf(), .o_ea(), .o_ef(),
        .n_eval(n_eval), .err1(err1), .err2(err2), .err3(err3), .sse2(sse2), .sse3(sse3), .stalls(stalls), .updates(updates),
        .dec_valid(dec_valid), .dec1(dec1), .dec2(dec2), .dec3(dec3),
        .dd_en(x_dd), .pilot_k(x_pk), .pilot_len(x_plen), .gear_en(x_gear), .p_min(x_pmin), .p_max(x_pmax), .g_k(x_gk),
        .fade_sel(x_fade), .sos_inc(x_inc), .sos_ph0(x_ph0), .sos_gain(x_gain),
        .sos_mid(z_mid), .jump_thr(z_jthr), .jump_size(z_jsize), .jump_seed(z_jseed), .nlms_en(z_nlms), .nlms_k0(z_k0),
        .g_en(v_gen), .g_hs(v_ghs), .g_we(gw_we), .g_wa(gw_a), .g_wd(gw_d), .ex_d(v_exd), .ex_h(v_exh),
        .imp_thr(v_ithr), .imp_sh(v_ish), .imp_seed(v_iseed),
        .p_cur(p_cur), .switches(switches), .residency(residency));

    assign tracking = running && run;

    // The last symbol finishes 14 clocks after its noise word; running falls on the clock after sym_done, before the next
    // noise word (at least 16 clocks) is complete, so no partial symbol is started.
    reg go;
    always @(posedge clk) begin
        load <= 1'b0;
        go   <= 1'b0;
        if (rst || load) started <= 32'd0;
        else if (front_en) started <= started + 32'd1;
        if (rst) begin
            running <= 1'b0; done <= 1'b0;
        end else if (start) begin
            load <= 1'b1; go <= 1'b1; running <= 1'b0; done <= 1'b0;
        end else if (go) begin
            running <= 1'b1;
        end else if (running && (stop || (sym_done && n_total != 0 && sym_idx == n_total))) begin
            running <= 1'b0; done <= 1'b1;
        end
    end
endmodule
