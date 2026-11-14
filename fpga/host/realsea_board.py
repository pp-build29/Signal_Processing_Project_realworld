# realsea_board.py -- the real-sea studies on the Boolean Board (level L5, bitstream v5 top_boolean_m12_a16_r1_app3.bit):
# replays every L2 run of realsea_study.py (results/application/realsea_<study>.json) through 'V' + 'W' (v5 settings and
# gain table), 'Z', 'Y' and 'X', and checks every counter, and for gearbox runs the switch count and residency per mu,
# against the saved L2 values (same build, seeds, lengths and channel, so they must be identical).
#   python realsea_board.py [fading] [impulse] [multipath]      options: --port COMx, --limit N (first N runs per study)
# Results: results/application/realsea_<study>_L5.json.  Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
import protocol as P
from run_board import Board, find_port

RES = os.path.join(HERE, "results", "application")


def send(b, frame, pause=0.003):
    b.s.write(frame); b.s.flush(); time.sleep(pause)


def read_gear(b):
    b.s.reset_input_buffer(); b.s.write(b"G")
    return P.parse_gear(b.read_exact(P.GEAR_LEN, 2.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("studies", nargs="*", default=["fading", "impulse", "multipath"])
    ap.add_argument("--port")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    import l2_ref as R, realsea_lib as Q
    b = Board(a.port or find_port())
    ident = b.ident()
    print("board:", ident)
    if ident["version"] < 5:
        raise SystemExit("needs the version-5 bitstream (vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit)")
    build = {k: ident[k] for k in ("B_MUL", "B_ACC", "RND")}
    all_ok = True
    for study in a.studies:
        d = json.load(open(os.path.join(RES, f"realsea_{study}.json")))
        runs = [(sig, h) for sig in d["runs"] for h in sig["L2"]]
        if a.limit:
            runs = runs[: a.limit]
        out, nok, t0, last_tab = [], 0, time.time(), None
        for i, (sig, h) in enumerate(runs):
            S, seed = sig["S"], sig["seed"]
            kw = Q.v5_kw(S, seed, **sig["cond_args"])
            vf, wf = P.v_from(kw)
            key = (S, seed, json.dumps(sig["cond_args"], sort_keys=True))
            if wf and key != last_tab:                     # upload the gain table only when it changes (20 kB, ~0.2 s)
                send(b, wf, 0.05); last_tab = key
            send(b, vf)
            rx = dict(h["rx"])
            send(b, P.z_from(rx, None))
            send(b, P.ext_from_rx(rx, None))
            states = R.ff.lfsr_start_values(seed + 500000)
            nt, ne = Q.NT, sig["n_eval"]
            ne = Q.n_eval_for(S, ne)
            rep, dt = b.run(h["p"], S, 40, 116, R.ff.sigma_q_from_ebn0(d["ebn0_db"]), nt, nt + ne, d["payload_seed"], states)
            cnt = rep["counters"]
            same = cnt == h["counters"] and rep["done"] and rep["sym_idx"] == nt + ne
            row = dict(study=study, cond=sig["cond"], S=S, seed=seed, tag=h["tag"], board_L5=cnt, model_L2=h["counters"],
                       identical_counters=same, board_seconds=round(dt, 2))
            if rx.get("gear", 0) == 2:
                g = read_gear(b)
                gl2 = {int(k): v for k, v in h["residency"].items() if 5 <= int(k) <= 12}
                row["gear_L5"] = g
                row["identical_gear"] = g["switches"] == h["switches"] and g["residency"] == gl2
                same &= row["identical_gear"]
            row["identical"] = bool(same)
            out.append(row); nok += same
            if not same or (i + 1) % 50 == 0 or i + 1 == len(runs):
                print(f"{study}: {i + 1}/{len(runs)} runs, identical so far {nok}/{i + 1}"
                      + ("" if same else f"  <- DIFFERS: {sig['cond']} S={S} seed={seed} {h['tag']} board {cnt} L2 {h['counters']}"),
                      flush=True)
        send(b, P.v_frame()); send(b, P.z_frame()); send(b, P.ext_frame())          # everything off again
        ok = nok == len(runs); all_ok &= ok
        path = os.path.join(RES, f"realsea_{study}_L5.json")
        json.dump(dict(level="L5 measured on the Boolean Board (bitstream v5), every counter and the gearbox readout checked "
                             "against the saved L2 values", build=build, ident=ident, study=study, runs=out, all_identical=ok,
                       symbols=int(sum(x["board_L5"][0] for x in out)), date=time.strftime("%Y-%m-%d %H:%M")),
                  open(path, "w"), indent=0)
        print(f"{study}: {'ALL IDENTICAL' if ok else 'SOME DIFFER'} ({nok}/{len(runs)} runs, "
              f"{sum(x['board_L5'][0] for x in out):,} tracking symbols, {time.time() - t0:.0f} s) -> {path}", flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
