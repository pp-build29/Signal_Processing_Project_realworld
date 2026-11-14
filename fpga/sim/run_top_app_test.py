# run_top_app_test.py -- end-to-end simulation of top_boolean with the application extension over the UART model:
# 'I' (must report version 5), then per case 'V' (+ 'W' gain table, v5) + 'Z' (v4 settings) + 'Y' (extension settings) + 'X' (run)
# + 'G' (gearbox readout).  The report must
# equal the L2 counters of app_ref.chain_ext exactly, and the gearbox switches and residency must equal the model's.  Level L3.
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
# Usage (from fpga/sim):  python run_top_app_test.py
import os, subprocess, sys
import numpy as np
import l2_ref as R
import app_lib as A
import app_ref as X
import protocol as P
from run_top_test import SRC

LOG = os.path.join(R.HERE, "results", "top_app_test_log.txt")
GAIN = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * A.COS_ONE)))

# name, p, S (None = static), ebn0, noise seed, payload seed, NT, NSYM, receiver options,
# sum-of-sinusoids (nu, seed[, c_mid, jump_gap, jump_size]) or None
CASES = [
    ("gear_and_dd_S28",   8, 28,   12.0, 4101, 777, 1500, 9000, dict(gear=2, p_min=6, p_max=11, g_K=256, dd=1, pilot_K=16, pilot_len=1), None),
    ("sos_dd_mu2-6",      6, None, 10.0, 4102, 55,  1500, 6000, dict(dd=1, pilot_K=16, pilot_len=1), (1e-3, 9)),
    ("all_off_via_Y",     8, 5,    12.0, 4103, 9,   1500, 5000, {}, None),
    ("v4_harsh_jumps_nlms_gear", 7, None, 10.0, 4104, 66, 1500, 9000,
     dict(gear=2, p_min=6, p_max=11, g_K=256, nlms=1, nlms_k0=28), (5e-3, 13, 97, 300, 25)),
    ("v4_nlms_tri_k27",   8, 28,   12.0, 4105, 67,  1500, 6000, dict(nlms=1, nlms_k0=27), None),
    ("v4_back_to_off",    8, 5,    12.0, 4103, 9,   1500, 5000, {}, None),
    ("v5_gain_extra_imp_gear", 8, 28, 10.0, 4106, 68,  1500, 9000, dict(gear=2, p_min=6, p_max=11, g_K=256),
     None, dict(gain=(2e-3, 0.0, 4), extra=(30, 0.35), imp=(1e-2, 16.0))),
    ("v5_imp_only_sos",   8, None, 12.0, 4107, 69,  1500, 6000, {}, (1e-3, 9), dict(imp=(2e-2, 32.0))),
    ("v5_back_to_off",    8, 5,    12.0, 4103, 9,   1500, 5000, {}, None),
]


def main():
    d = os.path.join(R.HERE, "build", "top_app"); os.makedirs(d, exist_ok=True)
    groups, expect, total = [([ord("I")], 8)], [], 8
    from run_app_chain_tests import v5_settings
    for case in CASES:
        (name, p, S, eb, ns, ps, nt, nsym, rx, sos), v5 = case[:10], (case[10] if len(case) > 10 else None)
        v5kw, _ = v5_settings(v5, ns)
        vf, wf = P.v_from(v5kw)
        groups.append((list(vf) + list(wf), total))                         # no reply
        states = R.ff.lfsr_start_values(ns + 500000)
        sq = R.ff.sigma_q_from_ebn0(eb)
        sp = None
        if sos is not None:
            inc, ph0 = A.sos_params(sos[0], 8, sos[1]); sp = (inc, ph0, GAIN)
            tj = dict(nu=sos[0], seed=sos[1])
            if len(sos) > 2:
                tj.update(c_mid=sos[2], jump_gap=sos[3], jump_size=sos[4])
            c = X.trajectory("sos", nsym, nt, **tj)
        else:
            c = X.trajectory("triangle", nsym, nt, S=S)
        groups.append((list(P.z_from(rx, tj if sos is not None else None)), total))   # no reply
        groups.append((list(P.ext_from_rx(rx, sp)), total))                  # no reply
        total += P.REPORT_LEN
        groups.append((list(P.config_frame(p, S if sos is None else 1, 40, 116, S is None and sos is None, sq, nt, nsym, ps,
                                           states)), total))
        total += P.GEAR_LEN
        groups.append(([ord("G")], total))
        o = dict(X.OFF); o.update(rx)
        g = X.chain_ext(nsym, nt, p, eb, ns, ps, c, rx=o, v5=v5kw or None)
        expect.append((name, nsym, g, o))
    with open(os.path.join(d, "cmds.txt"), "w") as f:
        for (bs, w) in groups:
            f.write(f"{len(bs)} {w} " + " ".join(str(x) for x in bs) + "\n")
    vvp = os.path.join(d, "sim.vvp")
    r = subprocess.run(["iverilog", "-g2012", "-o", vvp, f'-Ptb_top.DIR="{d.replace(chr(92), "/")}"'] + SRC,
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("COMPILE ERROR", r.stderr[:2000]); return 1
    r = subprocess.run(["vvp", vvp], capture_output=True, text=True)
    errs = [ln for ln in r.stdout.splitlines() if "ERROR" in ln]
    rx = [int(x) for x in open(os.path.join(d, "rx.txt")).read().split()]
    lines, ok = [], not errs
    try:
        ident = P.parse_ident(rx[:8]); lines.append(f"identification: {ident}")
        ok &= ident["version"] == 5
        pos = 8
        for (name, nsym, g, o) in expect:
            rep = P.parse_report(rx[pos: pos + P.REPORT_LEN]); pos += P.REPORT_LEN
            gb = P.parse_gear(rx[pos: pos + P.GEAR_LEN]); pos += P.GEAR_LEN
            same = rep["counters"] == g["counters"] and rep["sym_idx"] == nsym and rep["done"] and rep["host"]
            if o["gear"] == 2:
                gsame = gb["switches"] == g["switches"] and gb["residency"] == {k: v for k, v in g["residency"].items() if 5 <= k <= 12}
            else:
                gsame = gb["switches"] == 0
            ok &= same and gsame
            lines.append(f"{name:18s} report identical to L2: {same} | gearbox readout identical: {gsame} | "
                         f"err R1/R2/R3 {rep['counters'][1]}/{rep['counters'][2]}/{rep['counters'][3]} (L2 {g['counters'][1:4]}) | "
                         f"G {gb} (L2 switches {g['switches']}, residency {g['residency']})")
    except (ValueError, IndexError) as e:
        ok = False; lines.append(f"decode error: {e}; received {len(rx)} bytes")
    if errs: lines.append("simulation errors: " + "; ".join(errs[:5]))
    lines.append("ALL PASS" if ok else "SOME FAIL")
    print("\n".join(lines))
    with open(LOG, "w") as fh:
        fh.write("# top_boolean with the application extension ('V', 'W', 'Z', 'Y', 'X', 'G') vs L2 app_ref.chain_ext, iverilog, level L3\n"
                 + "\n".join(lines) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
