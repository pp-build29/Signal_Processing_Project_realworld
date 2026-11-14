// top_boolean.v -- top level for the Real Digital Boolean Board (XC7S50), 100 MHz.
// Three ways to run the experiment on the same hardware (exp_core):
//   * host mode: the PC sends a complete configuration over the USB-UART (host_if.v) and receives all counters at the end
//     of the run; used for the L5 measurements, which are compared with the L2 model count for count;
//   * payload mode (host mode with the payload flag): the payload bits come from the PC (audio, image, live microphone),
//     and the delay-aligned decisions of R1, R2, R3 go back to the PC (payload_io.v); one receiver can be played on the
//     board's audio output (8 kHz PWM, both channels);
//   * demo mode (after power-up and after BTN0): configuration from the switches, training (N_T = 30000) and then continuous
//     tracking; error counts of the receivers per window of 2^20 tracking symbols (about 0.17 s) on the displays.
// Switches (demo mode):
//   SW[2:0]  variation rate S: 0 static, 1: 5000, 2: 1000, 3: 224, 4: 112, 5: 28, 6: 5, 7: 1
//   SW[5:3]  mu = 2^-p, p = 5 + SW[5:3] (value 7 gives p = 11 as well)
//   SW[7:6]  noise: Eb/N0 = 8, 10, 12, 14 dB
//   SW[8]    channel: 0 primary (c 40..116, a = 0.31..0.91), 1 control (c 26..77, a = 0.20..0.60)  -- a change retrains
//   SW[12]   1: channel held static at its maximum a (primary a = 0.906, control a = 0.60); overrides SW[2:0]; a change retrains
//   SW[9]    display 1 shows R1 instead of R2
//   SW[11:10] receiver on the audio output in payload mode with playback: 0 R3, 1 R2, 2 R1, 3 R3
// Displays: display 1 = R2 (or R1) errors per window, display 0 = R3 errors per window (errors per 2^20 bits ~ BER in ppm;
//           in payload mode per 2^16 bits, about 1 s of live audio).
// Buttons:  BTN0 retrain with the switch settings (and leave host mode); BTN1 clear the counters; BTN3 reset.
// LEDs: LED[11:0] = SW[11:0]; LED12 payload mode; LED13 host mode; LED14 tracking; LED15 training; RGB0 red = audio playing.
// RGB0: blue = training, green = tracking.   RGB1 (R3 errors per window): green < 100, yellow 100..999, red >= 1000.
// Level L3 (L4/L5 after implementation).  Responsible member: Bhavyam Shankar (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module top_boolean #(
    parameter B_MUL        = 12,
    parameter B_ACC        = 16,
    parameter RND          = 1,
    parameter CLKS_PER_BIT = 100,       // 1 Mbaud at 100 MHz
    parameter DEB_N        = 20,        // button debounce, 2^DEB_N clocks
    parameter WIN_LOG2     = 20,        // demo window, 2^WIN_LOG2 tracking symbols
    parameter PAY_WIN_LOG2 = 16,        // window in payload mode
    parameter TICK         = 12500,     // audio sample period in clocks (8 kHz)
    parameter PAY_TX_AW    = 10,        // decision-word buffer, 2^PAY_TX_AW words
    parameter PLAY_PREBUF  = 2048,      // audio samples buffered before playback starts
    parameter DEMO_NT      = 30000
)(
    input  wire        clk,
    input  wire [15:0] sw,
    input  wire [3:0]  btn,
    output wire [15:0] led,
    output wire [2:0]  RGB0,
    output wire [2:0]  RGB1,
    output wire [3:0]  D0_AN,
    output wire [7:0]  D0_SEG,
    output wire [3:0]  D1_AN,
    output wire [7:0]  D1_SEG,
    input  wire        UART_rxd,       // into the FPGA
    output wire        UART_txd,       // out of the FPGA
    output wire        left_audio_out,
    output wire        right_audio_out
);
    // ---- reset: power-on and BTN3 ----
    wire b0, b0_rise, b1_rise, b3;
    debounce #(.N(DEB_N)) u_b0 (.clk(clk), .in(btn[0]), .out(b0),  .rise(b0_rise));
    debounce #(.N(DEB_N)) u_b1 (.clk(clk), .in(btn[1]), .out(),    .rise(b1_rise));
    debounce #(.N(DEB_N)) u_b3 (.clk(clk), .in(btn[3]), .out(b3),  .rise());
    reg [7:0] por = 8'd0;
    reg       rst = 1'b1;
    always @(posedge clk) begin
        if (b3) por <= 8'd0;
        else if (!por[7]) por <= por + 8'd1;
        rst <= !por[7];
    end

    // ---- switches (two-flop synchroniser) ----
    reg [15:0] sw_s1, sw_s;
    always @(posedge clk) begin sw_s1 <= sw; sw_s <= sw_s1; end

    // ---- demo configuration ----
    reg [15:0] d_S;
    reg        d_static;
    always @(*) begin
        d_static = sw_s[12];                                      // SW12: channel held static at its maximum a (c = c_hi)
        case (sw_s[2:0])
            3'd0: begin d_S = 16'd1; d_static = 1'b1; end
            3'd1: d_S = 16'd5000;
            3'd2: d_S = 16'd1000;
            3'd3: d_S = 16'd224;
            3'd4: d_S = 16'd112;
            3'd5: d_S = 16'd28;
            3'd6: d_S = 16'd5;
            default: d_S = 16'd1;
        endcase
    end
    wire [3:0]  d_p    = (sw_s[5:3] == 3'd7) ? 4'd11 : 4'd5 + {1'b0, sw_s[5:3]};
    reg  [16:0] d_sig;
    always @(*) case (sw_s[7:6])                                  // fxp_front.sigma_q_from_ebn0
        2'd0: d_sig = 17'd18449;                                  //  8 dB
        2'd1: d_sig = 17'd14654;                                  // 10 dB
        2'd2: d_sig = 17'd11640;                                  // 12 dB
        default: d_sig = 17'd9246;                                // 14 dB
    endcase
    wire [6:0] d_chi = sw_s[8] ? 7'd77 : 7'd116;
    wire [6:0] d_clo = sw_s[12] ? d_chi : (sw_s[8] ? 7'd26 : 7'd40);   // static mode holds c = c_lo, so SW12 sets c_lo = c_hi
    // noise start values: fxp_front.lfsr_start_values(2000 + 500000) (final seed 2000)
    localparam [12*36-1:0] DEMO_SEEDS = {36'h49c47ad49, 36'h0b970298d, 36'h0263e9a52, 36'h01cc69cd3, 36'h003f4e20c, 36'h001fe8487,
                                         36'h00001f639, 36'h0001a9271, 36'h000080b96, 36'h000026a95, 36'h000012032, 36'h000008e85};

    // ---- host interface ----
    wire [3:0]  h_p;   wire [15:0] h_S;  wire [6:0] h_clo, h_chi;  wire h_static;  wire [16:0] h_sig;
    wire [31:0] h_nt, h_ntot;  wire [30:0] h_pay;  wire [12*36-1:0] h_seeds;
    wire h_start, h_stop, host_mode, pay_mode, play_en, pay_valid, word_rd, word_empty;
    wire [7:0]  pay_byte;  wire [27:0] word;
    wire [12:0] pay_count;                                    // payload buffer fill (4096 bytes)
    wire        pay_full = (pay_count == 13'd4096);
    wire running, done, tracking, sym_done;
    wire [31:0] sym_idx, n_eval, err1, err2, err3, stalls, updates;
    wire [63:0] sse2, sse3;
    // application extension settings ('Y'); used only in host mode, so the switch demo is unchanged
    wire x_dd, x_gear, x_fade;  wire [15:0] x_pk, x_plen, x_gk, x_gain;  wire [3:0] x_pmin, x_pmax;  wire [255:0] x_inc, x_ph0;
    wire [3:0] p_cur;  wire [31:0] g_switches;  wire [511:0] residency;
    wire z_nlms, z_word4;  wire [6:0] z_mid;  wire [23:0] z_jthr;  wire [5:0] z_jsize, z_k0;  wire [31:0] z_jseed;
    wire v_gen, gw_we;  wire [3:0] v_ghs;  wire [5:0] v_exd;  wire signed [15:0] v_exh;  wire [23:0] v_ithr;  wire [2:0] v_ish;
    wire [31:0] v_iseed;  wire [11:0] gw_a;  wire [15:0] gw_d;
    host_if #(.CLKS_PER_BIT(CLKS_PER_BIT), .B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND)) u_host (
        .clk(clk), .rst(rst), .rxd(UART_rxd), .txd(UART_txd),
        .p_in(h_p), .S(h_S), .c_lo(h_clo), .c_hi(h_chi), .static_mode(h_static), .sigma_q(h_sig), .n_t(h_nt), .n_total(h_ntot),
        .pay_seed(h_pay), .seeds(h_seeds), .start(h_start), .stop(h_stop), .host_mode(host_mode), .clear_host(b0_rise),
        .pay_mode(pay_mode), .play_en(play_en), .pay_byte(pay_byte), .pay_valid(pay_valid),
        .word_rd(word_rd), .word(word), .word_empty(word_empty),
        .running(running), .done(done), .tracking(tracking), .sym_idx(sym_idx), .n_eval(n_eval), .err1(err1), .err2(err2),
        .err3(err3), .sse2(sse2), .sse3(sse3), .stalls(stalls), .updates(updates), .pay_drop(pay_valid && pay_full),
        .x_dd(x_dd), .x_gear(x_gear), .x_fade(x_fade), .x_pk(x_pk), .x_plen(x_plen), .x_gk(x_gk), .x_gain(x_gain),
        .x_pmin(x_pmin), .x_pmax(x_pmax), .x_inc(x_inc), .x_ph0(x_ph0),
        .p_cur(p_cur), .switches(g_switches), .residency(residency),
        .z_nlms(z_nlms), .z_word4(z_word4), .z_mid(z_mid), .z_jthr(z_jthr), .z_jsize(z_jsize), .z_jseed(z_jseed), .z_k0(z_k0),
        .v_gen(v_gen), .v_ghs(v_ghs), .v_exd(v_exd), .v_exh(v_exh), .v_ithr(v_ithr), .v_ish(v_ish), .v_iseed(v_iseed),
        .gw_we(gw_we), .gw_a(gw_a), .gw_d(gw_d));

    // ---- demo start: after reset, BTN0, or a change of the channel switch ----
    reg rst_d = 1'b1;  reg [1:0] ch_d = 2'b00;
    always @(posedge clk) begin rst_d <= rst; ch_d <= {sw_s[12], sw_s[8]}; end
    wire d_start = !host_mode && ((rst_d && !rst) || (ch_d != {sw_s[12], sw_s[8]})) || b0_rise;

    // ---- payload transport and audio output ----
    wire pay_bit, pay_avail, pay_take, hold, dec_valid, dec1, dec2, dec3, audio, playing;
    payload_io #(.TICK(TICK), .TX_AW(PAY_TX_AW), .PREBUF(PLAY_PREBUF)) u_pay (.clk(clk), .clear(rst | h_start), .in_byte(pay_byte), .in_valid(pay_valid), .in_count(pay_count),
        .bit_avail(pay_avail), .bit_out(pay_bit), .bit_take(pay_take), .dec_valid(dec_valid & pay_mode), .d1(dec1), .d2(dec2), .d3(dec3), .p_now(p_cur),
        .hold(hold), .tx_rd(word_rd), .tx_word(word), .tx_empty(word_empty), .play_en(play_en), .play_sel(sw_s[11:10]),
        .pwm(audio), .playing(playing));
    assign left_audio_out  = audio;
    assign right_audio_out = audio;

    // ---- experiment ----
    exp_core #(.B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND)) u_exp (
        .clk(clk), .rst(rst), .start(h_start | d_start), .stop(h_stop), .clr_cnt(b1_rise),
        .p_in(host_mode ? h_p : d_p), .S(host_mode ? h_S : d_S), .c_lo(host_mode ? h_clo : d_clo), .c_hi(host_mode ? h_chi : d_chi),
        .static_mode(host_mode ? h_static : d_static), .sigma_q(host_mode ? h_sig : d_sig),
        .n_t(host_mode ? h_nt : DEMO_NT), .n_total(host_mode ? h_ntot : 32'd0),
        .pay_seed(host_mode ? h_pay : 31'd12345), .seeds(host_mode ? h_seeds : DEMO_SEEDS),
        .pay_mode(pay_mode), .pay_bit(pay_bit), .pay_avail(pay_avail), .pay_take(pay_take), .hold(hold),
        .running(running), .done(done), .tracking(tracking), .sym_done(sym_done), .sym_idx(sym_idx),
        .n_eval(n_eval), .err1(err1), .err2(err2), .err3(err3), .sse2(sse2), .sse3(sse3), .stalls(stalls), .updates(updates),
        .dec_valid(dec_valid), .dec1(dec1), .dec2(dec2), .dec3(dec3),
        .x_dd(host_mode & x_dd), .x_gear(host_mode & x_gear), .x_fade(host_mode & x_fade), .x_pk(x_pk), .x_plen(x_plen),
        .x_gk(x_gk), .x_gain(x_gain), .x_pmin(x_pmin), .x_pmax(x_pmax), .x_inc(x_inc), .x_ph0(x_ph0),
        .z_nlms(host_mode & z_nlms), .z_mid(z_mid), .z_jthr(host_mode ? z_jthr : 24'd0), .z_jsize(z_jsize), .z_jseed(z_jseed),
        .z_k0(z_k0),
        .v_gen(host_mode & v_gen), .v_ghs(v_ghs), .v_exd(host_mode ? v_exd : 6'd0), .v_exh(v_exh),
        .v_ithr(host_mode ? v_ithr : 24'd0), .v_ish(v_ish), .v_iseed(v_iseed), .gw_we(gw_we), .gw_a(gw_a), .gw_d(gw_d),
        .p_cur(p_cur), .switches(g_switches), .residency(residency));

    // ---- error counts per window (demo display) ----
    reg [31:0] p1, p2, p3;
    reg [13:0] w1, w2, w3;
    always @(posedge clk) begin
        if (rst || b1_rise || !tracking) begin
            p1 <= err1; p2 <= err2; p3 <= err3;
        end else if (sym_done && (pay_mode ? n_eval[PAY_WIN_LOG2-1:0] == 0 : n_eval[WIN_LOG2-1:0] == 0)) begin
            w1 <= (err1 - p1 > 9999) ? 14'd9999 : err1 - p1;
            w2 <= (err2 - p2 > 9999) ? 14'd9999 : err2 - p2;
            w3 <= (err3 - p3 > 9999) ? 14'd9999 : err3 - p3;
            p1 <= err1; p2 <= err2; p3 <= err3;
        end
    end

    sevenseg2 u_seg (.clk(clk), .val0(w3), .val1(sw_s[9] ? w1 : w2), .an0(D0_AN), .seg0(D0_SEG), .an1(D1_AN), .seg1(D1_SEG));

    // ---- LEDs (RGB dimmed to 1/16 duty) ----
    reg [3:0] pwm = 4'd0;
    always @(posedge clk) pwm <= pwm + 4'd1;
    wire dim = (pwm == 4'd0);
    wire training = running && !tracking;
    assign led  = {training, tracking, host_mode, pay_mode, sw_s[11:0]};
    assign RGB0 = {training & dim, tracking & dim, playing & dim};                // {B, G, R}
    wire r3_hi  = (w3 >= 14'd1000), r3_mid = (w3 >= 14'd100);
    assign RGB1 = {1'b0, tracking & !r3_hi & dim, tracking & r3_mid & dim};       // green / yellow (R+G) / red
endmodule
