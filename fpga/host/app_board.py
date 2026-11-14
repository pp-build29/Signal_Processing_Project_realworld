# app_board.py -- application extension on the Boolean Board (level L5): replays the L2 studies of app_study.py
# (results/application/{gear,fading,dd}_L2.json) on the board through 'Y' (extension settings) + 'X' (run) + 'G' (gearbox
# readout), and checks every counter, and for gearbox runs the switch count and the residency per mu, against the saved L2
# values (same build, seeds and lengths, so they must be identical).  Needs the version-3 bitstream
# (vivado/bitstreams/top_boolean_m12_a16_r1_app1.bit).
#   python app_board.py [gear] [fading] [dd]     (default: all three)      options: --port COMx, --limit N (first N runs per study)
#   python app_board.py hard_sea nlms            v4 bitstream: hard-sea channels (fading centre, jumps) and power-of-two NLMS,
#                                                 settings through 'Z' (results/application/{hard_sea,nlms}_L2.json)
# Not on the board: G1 (the rejected threshold gearbox, model only) and the speed profile (host mode keeps S fixed in a run).
# Results: results/application/<study>_L5.json.   Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
import protocol as P
from run_board import Board, find_port

RES = os.path.join(HERE, "results", "application")
GAIN = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * 2 ** 14)))


def set_ext(b, frame):
    b.s.write(frame)
    b.s.flush()
    time.sleep(0.005)                       # 76 bytes at 1 Mbaud take 0.8 ms; no reply


def read_gear(b):
    b.s.reset_input_buffer(); b.s.write(b"G")
    return P.parse_gear(b.read_exact(P.GEAR_LEN, 2.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("studies", nargs="*", default=["gear", "fading", "dd"])
    ap.add_argument("--port")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    import l2_ref as R, app_lib as A
    b = Board(a.port or find_port())
    ident = b.ident()
    print("board:", ident)
    if ident["version"] < 3:
        raise SystemExit("the loaded bitstream has no application extension (version < 3): program top_boolean_m12_a16_r1_app1.bit")
    build = {k: ident[k] for k in ("B_MUL", "B_ACC", "RND")}
    all_ok = True
    for study in a.studies:
        d = json.load(open(os.path.join(RES, f"{study}_L2.json")))
        runs = [r for r in d["runs"] if r["spec"]["rx"].get("gear", 0) != 1]           # G1 is model only
        v4 = study in ("hard_sea", "nlms")
        if v4 and ident["version"] < 4:
            raise SystemExit("hard_sea / nlms need the version-4 bitstream (top_boolean_m12_a16_r1_app2.bit)")
        if a.limit:
            runs = runs[: a.limit]
        states = R.ff.lfsr_start_values(d["noise_seed"] + 500000)
        out, nok, t0 = [], 0, time.time()
        for i, r in enumerate(runs):
            s = dict(r["spec"]); rx = dict(s["rx"])
            if "traj" not in s:                                                          # hard_sea_study.py run
                import hard_sea_study as H
                s["traj"] = H.traj(s["ch"], s["S"], s["seed"]); s["ebn0"] = d["ebn0_db"]
            tr = s["traj"]
            sos = None
            if tr["kind"] == "sos":
                inc, ph0 = A.sos_params(tr["nu"], 8, tr["seed"]); sos = (inc, ph0, GAIN)
            set_ext(b, P.ext_from_rx(rx, sos))
            if v4:
                set_ext(b, P.z_from(rx, tr if tr["kind"] == "sos" else None))
            S = tr.get("S") if tr["kind"] == "triangle" else 1
            nt, ne = d["n_t"], s["n_eval"]
            rep, dt = b.run(s["p"], S, 40, 116, R.ff.sigma_q_from_ebn0(s["ebn0"]), nt, nt + ne, d["payload_seed"], states)
            cnt = rep["counters"]
            same = cnt == r["counters"] and rep["done"] and rep["sym_idx"] == nt + ne
            row = dict(spec=s, board_L5=cnt, model_L2=r["counters"], identical_counters=same, board_seconds=round(dt, 2))
            if rx.get("gear", 0) == 2:
                g = read_gear(b)
                gl2 = {int(k): v for k, v in r["residency"].items() if 5 <= int(k) <= 12}
                row["gear_L5"] = g
                row["identical_gear"] = g["switches"] == r["switches"] and g["residency"] == gl2
                same &= row["identical_gear"]
            row["identical"] = bool(same)
            n = cnt[0]
            row.update(ber=[cnt[1] / n, cnt[2] / n, cnt[3] / n], mse=[cnt[4] / n / 2 ** 24, cnt[5] / n / 2 ** 24])
            out.append(row); nok += same
            if not same or (i + 1) % 25 == 0 or i + 1 == len(runs):
                print(f"{study}: {i + 1}/{len(runs)} runs, identical so far {nok}/{i + 1}"
                      + ("" if same else f"  <- DIFFERS: {s} board {cnt} L2 {r['counters']}"))
        set_ext(b, P.ext_frame())                                                        # extension off again
        if ident["version"] >= 5:
            set_ext(b, P.v_frame())
        if v4:
            set_ext(b, P.z_frame())
        ok = nok == len(runs); all_ok &= ok
        path = os.path.join(RES, f"{study}_L5.json")
        json.dump(dict(level="L5 measured on the Boolean Board (application-extension bitstream), every counter and the "
                             "gearbox readout checked against the saved L2 values", build=build, ident=ident, study=study,
                       n_t=d["n_t"], noise_seed=d["noise_seed"], payload_seed=d["payload_seed"], runs=out,
                       all_identical=ok, symbols=int(sum(x["board_L5"][0] for x in out)),
                       date=time.strftime("%Y-%m-%d %H:%M")), open(path, "w"), indent=0)
        print(f"{study}: {'ALL IDENTICAL' if ok else 'SOME DIFFER'} ({nok}/{len(runs)} runs, "
              f"{sum(x['board_L5'][0] for x in out):,} tracking symbols, {time.time() - t0:.0f} s) -> {path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
