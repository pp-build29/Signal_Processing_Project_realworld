# nlms_level.py -- the worth of NLMS: robustness to the received signal level (final report, Sec. 10.8).
# The whole received signal (signal and noise) is scaled by a level G (-20 .. +12 dB) that the receiver does not know: the
# v5 gain table holds the constant G (Q2.14, all 4096 entries) and the noise generator is scaled by the same G (sigma_q of
# Eb/N0 = 12 dB - G), so the true SNR stays 12 dB.  LMS at a fixed mu and the board's power-of-two NLMS (nlms_k0 = 28),
# each tuned at 0 dB, on the triangle channel at S = 28, three noise seeds.
#   L2: app_ref.chain_ext (bit-true).  L5: the same runs on the Boolean Board (bitstream v5) via 'W', 'V', 'Z', 'Y', 'X';
#   every counter must equal L2.
#   python nlms_level.py [--no-board] [--port COMx]      -> results/application/nlms_level.json
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
import l2_ref as R
import app_lib as A
import app_ref as X


class Q:
    """The few run helpers this study needs (same conventions as the other board studies)."""
    NT, PAY_SEED = 30000, 777

    @staticmethod
    def n_eval_for(S, n):
        return n if S is None else max(1, round(n / (152 * S))) * 152 * S

    @staticmethod
    def hw_run(S, seed, kw, n_eval, p, rx=None, ebn0=12.0):
        """L2: app_ref.chain_ext (the board's receivers, bit-true) with the v5 front end."""
        ne = Q.n_eval_for(S, n_eval); ntot = Q.NT + ne
        c = R.triangle_counter(ntot, Q.NT, 40, 116, S)
        o = dict(X.OFF); o.update(rx or {})
        return X.chain_ext(ntot, Q.NT, p, ebn0, seed, Q.PAY_SEED, c, rx=o, v5=kw or None)

S, EBN0, N_EVAL, SEEDS = 28, 12.0, 300000, (2000, 2001, 2002)
LEVELS = [-20, -12, -6, 0, 6, 9, 12]
RX = {"LMS": dict(), "NLMS": dict(nlms=1, nlms_k0=28)}
P_SET = {"LMS": [6, 7, 8], "NLMS": [5, 6, 7]}
OUT = os.path.join(HERE, "results", "application", "nlms_level.json")


def level_kw(gdb):
    """v5 settings and the Eb/N0 whose noise sigma_q is the nominal one scaled by the level."""
    g = int(min(65535, round(10 ** (gdb / 20) * 16384)))
    kw = dict(gtab=np.full(A.GTAB_N, g, np.int64), g_hs=8)
    return kw, EBN0 - 20 * np.log10(g / 16384), g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-board", action="store_true"); ap.add_argument("--port")
    a = ap.parse_args()
    b = None
    if not a.no_board:
        import protocol as P
        from run_board import Board, find_port
        b = Board(a.port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
        if ident["version"] < 5:
            raise SystemExit("needs the version-5 bitstream (app3)")
    rows, nok, ntot = [], 0, 0
    for gdb in LEVELS:
        kw, ebn0_n, g = level_kw(gdb)
        sq = R.ff.sigma_q_from_ebn0(ebn0_n)
        if b:
            vf, wf = P.v_from(kw)
            b.s.write(wf); b.s.flush(); time.sleep(0.05); b.s.write(vf); b.s.flush(); time.sleep(0.003)
        for name, extra in RX.items():
            for p in P_SET[name]:
                for seed in SEEDS:
                    o = Q.hw_run(S, seed, kw, N_EVAL, p, extra, ebn0=ebn0_n)
                    cnt = [int(x) for x in o["counters"]]; m = cnt[0]
                    row = dict(level_db=gdb, g_q14=g, sigma_q=int(sq), rx=name, p=p, seed=seed, counters_L2=cnt,
                               ber3=cnt[3] / m, mse3=cnt[5] / m / 2 ** 24, ber2=cnt[2] / m, mse2=cnt[4] / m / 2 ** 24,
                               stall_frac=cnt[6] / max(1, cnt[7]))
                    if b:
                        rx = dict(extra)
                        b.s.write(P.z_from(rx, None)); b.s.write(P.ext_from_rx(rx, None)); b.s.flush(); time.sleep(0.003)
                        states = R.ff.lfsr_start_values(seed + 500000)
                        ne = Q.n_eval_for(S, N_EVAL)
                        rep, dt = b.run(p, S, 40, 116, sq, Q.NT, Q.NT + ne, Q.PAY_SEED, states)
                        row["counters_L5"] = rep["counters"]
                        row["identical"] = bool(rep["counters"] == cnt and rep["done"])
                        nok += row["identical"]; ntot += 1
                    rows.append(row)
                    print(f"{gdb:+3d} dB {name:4s} p={p} seed={seed}: BER {row['ber3']:.2e} MSE {row['mse3']:.4f} "
                          f"stalls {row['stall_frac']:.2f}" + (f"  board==L2 {row['identical']}" if b else ""), flush=True)
    if b:
        b.s.write(P.v_frame()); b.s.write(P.z_frame()); b.s.write(P.ext_frame()); b.s.flush()
    summ = {}
    for gdb in LEVELS:
        for name in RX:
            for p in P_SET[name]:
                rr = [r for r in rows if r["level_db"] == gdb and r["rx"] == name and r["p"] == p]
                summ[f"{gdb}|{name}|{p}"] = dict(ber=float(np.mean([r["ber3"] for r in rr])), mse=float(np.mean([r["mse3"] for r in rr])),
                                                 stall=float(np.mean([r["stall_frac"] for r in rr])))
    json.dump(dict(level="L2 bit-true" + (" and L5 board (bitstream v5), every counter compared" if b else ""),
                   S=S, ebn0_db=EBN0, n_eval=N_EVAL, seeds=SEEDS, levels_db=LEVELS, runs=rows, summary=summ,
                   board_runs=ntot, board_identical=nok, all_identical=(nok == ntot) if b else None,
                   date=time.strftime("%Y-%m-%d %H:%M")), open(OUT, "w"), indent=0)
    print(f"saved {OUT}" + (f"; board identical {nok}/{ntot}" if b else ""))


if __name__ == "__main__":
    main()
