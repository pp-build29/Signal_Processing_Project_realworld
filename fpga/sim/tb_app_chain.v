// tb_app_chain.v -- testbench for rx_chain_app (application extension).  Same files as tb_chain_syn.v ({DIR}/seeds.hex,
// {DIR}/bits.hex -> {DIR}/out_chain.txt) plus {DIR}/sos.hex (8 phase increments, 8 start phases, gain; only with FADE = 1)
// and {DIR}/out_ext.txt: one line per symbol with the mu in use, and the residency/switch counters at the end.  Level L3.
// Responsible member: Pradeep Kumar (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
`timescale 1ns/1ps
module tb_app_chain;
    parameter NSYM   = 6000;
    parameter NT     = 1500;
    parameter B_MUL  = 12;
    parameter B_ACC  = 16;
    parameter P      = 8;
    parameter RND    = 1;
    parameter C_LO   = 40;
    parameter C_HI   = 116;
    parameter SVAL   = 20;
    parameter SIGQ   = 13100;
    parameter STATIC = 0;
    parameter DD     = 0;
    parameter PK     = 1;
    parameter PLEN   = 1;
    parameter GEAR   = 0;
    parameter PMIN   = 6;
    parameter PMAX   = 11;
    parameter GK     = 16384;
    parameter FADE   = 0;
    parameter MID    = 0;
    parameter JTHR   = 0;
    parameter JSIZE  = 0;
    parameter JSEED  = 1;
    parameter NLMS   = 0;
    parameter K0     = 28;
    parameter GEN    = 0;        // v5: gain table on ({DIR}/gtab.hex, 4096 entries, written through the table port before load)
    parameter GHS    = 0;
    parameter EXD    = 0;
    parameter EXH    = 0;
    parameter ITHR   = 0;
    parameter ISH    = 0;
    parameter ISEED  = 1;
    parameter DIR    = "vec";
    parameter LUT    = "../rtl/cos_lut.hex";

    reg clk = 0, rst = 1, load = 0;
    reg  [12*36-1:0] seeds;
    reg [35:0] seed_mem [0:11];
    reg [31:0] sos_mem [0:16];
    reg [255:0] inc, ph0;
    reg [15:0] gain;
    reg bits_mem [0:NSYM];
    reg [15:0] gtab_mem [0:4095];
    reg g_we = 0;
    reg [11:0] g_wa = 0;
    reg [15:0] g_wd = 0;
    wire [31:0] sym_idx, n_eval, err1, err2, err3, stalls, updates, switches;
    wire sym_done, front_en, run, dv, d1, d2, d3;
    wire signed [15:0] o_r, o_d, o_ya, o_yf, o_ea, o_ef;
    wire [63:0] sse2, sse3;
    wire [3:0] p_cur;
    wire [511:0] residency;
    wire bit_in = (sym_idx < NSYM) ? bits_mem[sym_idx] : 1'b0;

    rx_chain_app #(.B_MUL(B_MUL), .B_ACC(B_ACC), .RND(RND), .LUT_FILE(LUT)) dut (
        .clk(clk), .rst(rst), .load(load), .seeds(seeds), .run_en(1'b1), .clr_cnt(1'b0), .bit_in(bit_in),
        .static_mode(STATIC != 0), .c_lo(C_LO[6:0]), .c_hi(C_HI[6:0]), .S(SVAL[15:0]), .sigma_q(SIGQ[16:0]),
        .p_in(P[3:0]), .n_t(NT[31:0]),
        .sym_idx(sym_idx), .sym_done(sym_done), .front_en_o(front_en), .run(run),
        .o_r(o_r), .o_d(o_d), .o_ya(o_ya), .o_yf(o_yf), .o_ea(o_ea), .o_ef(o_ef),
        .n_eval(n_eval), .err1(err1), .err2(err2), .err3(err3), .sse2(sse2), .sse3(sse3), .stalls(stalls), .updates(updates),
        .dec_valid(dv), .dec1(d1), .dec2(d2), .dec3(d3),
        .dd_en(DD != 0), .pilot_k(PK[15:0]), .pilot_len(PLEN[15:0]), .gear_en(GEAR != 0), .p_min(PMIN[3:0]), .p_max(PMAX[3:0]),
        .g_k(GK[15:0]), .fade_sel(FADE != 0), .sos_inc(inc), .sos_ph0(ph0), .sos_gain(gain),
        .sos_mid(MID[6:0]), .jump_thr(JTHR[23:0]), .jump_size(JSIZE[5:0]), .jump_seed(JSEED[31:0]),
        .nlms_en(NLMS != 0), .nlms_k0(K0[5:0]),
        .g_en(GEN != 0), .g_hs(GHS[3:0]), .g_we(g_we), .g_wa(g_wa), .g_wd(g_wd), .ex_d(EXD[5:0]), .ex_h(EXH[15:0]),
        .imp_thr(ITHR[23:0]), .imp_sh(ISH[2:0]), .imp_seed(ISEED[31:0]),
        .p_cur(p_cur), .switches(switches), .residency(residency));
    always #5 clk = ~clk;

    integer fo, fe, i;
    reg [3:0] p_used;
    reg [6:0] c_used;
    always @(posedge clk) if (dut.u_rx.en) p_used <= p_cur;          // mu sampled by the LMS for this symbol
    always @(posedge clk) if (front_en) c_used <= dut.c;             // channel counter taken by the front end for this symbol
    always @(posedge clk) if (sym_done) begin
        $fdisplay(fo, "%0d %0d %0d %0d %0d %0d", o_r, o_d, o_ya, o_yf, o_ea, o_ef);
        $fdisplay(fe, "%0d %0d", p_used, c_used);
    end

    initial begin
        $readmemh({DIR, "/seeds.hex"}, seed_mem);
        $readmemh({DIR, "/bits.hex"}, bits_mem);
        for (i = 0; i < 12; i = i + 1) seeds[36*i +: 36] = seed_mem[i];
        inc = 0; ph0 = 0; gain = 0;
        if (FADE != 0) begin
            $readmemh({DIR, "/sos.hex"}, sos_mem);
            for (i = 0; i < 8; i = i + 1) begin inc[32*i +: 32] = sos_mem[i]; ph0[32*i +: 32] = sos_mem[8 + i]; end
            gain = sos_mem[16][15:0];
        end
        fo = $fopen({DIR, "/out_chain.txt"}, "w");
        fe = $fopen({DIR, "/out_ext.txt"}, "w");
        if (GEN != 0) begin                       // table writes while the chain is held in reset (the port ignores reset)
            $readmemh({DIR, "/gtab.hex"}, gtab_mem);
            for (i = 0; i < 4096; i = i + 1) begin
                @(posedge clk); g_we <= 1; g_wa <= i; g_wd <= gtab_mem[i];
            end
            @(posedge clk); g_we <= 0;
        end
        repeat (3) @(posedge clk);
        rst <= 0;
        @(posedge clk); load <= 1;
        @(posedge clk); load <= 0;
        wait (sym_idx == NSYM);
        repeat (5) @(posedge clk);
        $fdisplay(fo, "COUNTERS %0d %0d %0d %0d %0d %0d %0d %0d", n_eval, err1, err2, err3, sse2, sse3, stalls, updates);
        $fwrite(fe, "EXT %0d", switches);
        for (i = 0; i < 16; i = i + 1) $fwrite(fe, " %0d", residency[32*i +: 32]);
        $fdisplay(fe, "");
        $fclose(fo); $fclose(fe);
        $display("tb_app_chain done");
        $finish;
    end
endmodule
