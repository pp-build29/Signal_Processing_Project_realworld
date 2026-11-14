// mu_ctrl_syn.v -- application extension M2: step-size "gearbox" for R3, perturb-and-observe search (app_lib.py gear = 2).
// Level L3.  Bit-exact against app_lib.fxp_receivers_ext (gear = 2), checked by fpga/sim/run_app_chain_tests.py.
//
//   * during training (run = 0) p = p0 (the host's mu), unchanged;
//   * from the first tracking symbol on: B = sum of |eu| over a block of g_K symbols (eu = the error R3 actually adapts with,
//     so it also works decision-directed); at the end of a block, if B > B_previous the search direction reverses, then p moves
//     one step in the search direction, reversing at p_min / p_max (and staying if p_min = p_max);
//   * residency counters: number of tracking symbols spent at each p (read by the host / testbench), and the number of switches.
// Timing: 'upd' is the LMS valid pulse of a symbol (its update is in the accumulators); p changes on that edge and is used by
// the next symbol, which starts at least 6 clocks later (16 clocks per symbol, 10 used by the LMS).  No DSP slices.
// Responsible member: Pradeep Kumar (review, verification, viva)
// Written with AI assistance (Claude, Anthropic), project decision D-06.
module mu_ctrl_syn (
    input  wire               clk,
    input  wire               rst,          // synchronous (load): p = p0, block state cleared, counters cleared
    input  wire               upd,          // one pulse per finished symbol
    input  wire               run,          // the finished symbol is a tracking symbol (n >= N_T)
    input  wire signed [15:0] eu,           // error used for that symbol's update
    input  wire        [3:0]  p0,
    input  wire        [3:0]  p_min,
    input  wire        [3:0]  p_max,
    input  wire        [15:0] g_k,          // block length in symbols (>= 1)
    output reg         [3:0]  p,
    output reg         [31:0] switches,
    output wire        [16*32-1:0] residency // residency[32*q +: 32] = tracking symbols spent at p = q
);
    reg        [31:0] res [0:15];
    reg        [31:0] bsum;                 // |e| <= 2^15, block <= 2^16 symbols -> < 2^31
    reg signed [32:0] dif;                  // bprev - bsum (v5 timing: bnew > bprev  <=>  |e| > bprev - bsum)
    reg               have_prev;
    reg               dir_up;              // 1: next move p + 1 (smaller mu), 0: p - 1
    reg        [15:0] kc;

    genvar g;
    generate for (g = 0; g < 16; g = g + 1) begin : gres
        assign residency[32*g +: 32] = res[g];
    end endgenerate

    wire [15:0] ae = eu[15] ? -eu : eu;                  // |eu| (eu >= -32768: -(-32768) = 32768 fits in 16 unsigned bits)
    wire [31:0] bnew = bsum + {16'd0, ae};
    wire        blk_end = (kc + 16'd1 == g_k);
    // worse than the previous block -> reverse.  Same decision as (bnew > bprev), formed from the registered difference so that
    // the 32-bit addition is not in front of the step-size logic (timing of bitstream v5).
    wire        rev = have_prev && (dif[32] || (dif[31:16] == 16'd0 && {1'b0, ae} > {1'b0, dif[15:0]}));
    wire        d1 = rev ? ~dir_up : dir_up;             // direction after the comparison
    wire [4:0]  try1 = d1 ? {1'b0, p} + 5'd1 : {1'b0, p} - 5'd1;
    wire        ok1 = (try1 <= {1'b0, p_max}) && (try1 >= {1'b0, p_min}) && !(d1 == 1'b0 && p == 4'd0);
    wire [4:0]  try2 = d1 ? {1'b0, p} - 5'd1 : {1'b0, p} + 5'd1;      // opposite direction at a limit
    wire        ok2 = (try2 <= {1'b0, p_max}) && (try2 >= {1'b0, p_min}) && !(d1 == 1'b1 && p == 4'd0);
    wire [3:0]  pn = ok1 ? try1[3:0] : (ok2 ? try2[3:0] : p);
    wire        dn = ok1 ? d1 : ~d1;

    integer q;
    always @(posedge clk) begin
        if (rst) begin
            p <= p0; switches <= 32'd0; bsum <= 32'd0; dif <= 33'sd0; have_prev <= 1'b0; dir_up <= 1'b1; kc <= 16'd0;
            for (q = 0; q < 16; q = q + 1) res[q] <= 32'd0;
        end else if (upd && run) begin
            res[p] <= res[p] + 32'd1;
            if (blk_end) begin
                kc <= 16'd0; bsum <= 32'd0; dif <= {1'b0, bnew}; have_prev <= 1'b1;
                dir_up <= dn;
                if (pn != p) switches <= switches + 32'd1;
                p <= pn;
            end else begin
                kc <= kc + 16'd1;
                bsum <= bnew;
                dif <= dif - $signed({17'd0, ae});
            end
        end
    end
endmodule
