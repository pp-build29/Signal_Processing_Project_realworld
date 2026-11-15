# theory_hard_sea.py -- the mid-term theory model (as theory_fading.py, unchanged) on the hard-sea channels of
# hard_sea_study.py: predicted proxy boundary nu* and its ratio to the triangle, compared with the L2 measurement.
#   python theory_hard_sea.py   -> results/application/theory_hard_sea.json
#   python theory_hard_sea.py --seeds20   the 20 seas of seed_study.py sea (sea seeds 1..20), compared with seeds_sea.json
#                                -> results/application/theory_hard_sea_seeds20.json
# Level: theory (deterministic computation), compared with L2.   Written with AI assistance (Claude, Anthropic), decision D-06.
import json, os, sys, time
import numpy as np
import theory_fading as T
from hard_sea_study import CH, SEEDS_A, S_LIST, NT, n_eval, traj, nu_star
import app_ref as X

OUT = T.OUT


def main():
    seeds20 = '--seeds20' in sys.argv
    seeds = tuple(range(1, 21)) if seeds20 else SEEDS_A
    t0 = time.time()
    s2 = T.sigma_from_ebn0(T.EBN0) ** 2
    gn1 = T.MB.gn_per_state(T.LO, T.HI, s2)
    w0 = T.Rp_const(T.LO, s2)[0]
    if seeds20:
        mr = json.load(open(os.path.join(OUT, "seeds_sea.json")))["summary"]["rating"]
        meas = {ch: {str(p): dict(ratio_to_tri=mr[ch][f"p{p}"]["ratio_to_tri"]) for p in (8, 10)} for ch in mr}
    else:
        meas = json.load(open(os.path.join(OUT, "hard_sea_L2.json")))["summary"]["rating"]
    res = {}
    for ch in CH:
        tab = {}
        for S in S_LIST:
            ne = n_eval(ch, S)
            cs = [X.trajectory(**traj(ch, S, sd), ntot=NT + ne, nt=NT) for sd in ((0,) if ch == "tri" else seeds)]
            for p in (6, 8, 10):
                tab[(p, S)] = float(np.mean([T.J_theory(c, ne, 2.0 ** -p, s2, w0, gn1) for c in cs]))
        res[ch] = {p: nu_star(tab, p) for p in (6, 8, 10)}
        print(f"{ch:12s} done ({time.time() - t0:.0f} s)")
    out = {}
    print("\nnu* ratio to the triangle: theory | measured (L2)")
    for ch in CH:
        out[ch] = {}
        for p in (8, 10):
            th = res[ch][p] / res["tri"][p] if res[ch][p] and res["tri"][p] else None
            me = meas[ch][str(p)]["ratio_to_tri"]
            out[ch][p] = dict(theory_nu_star=res[ch][p], theory_ratio=th, measured_ratio=me)
        print(f"  {ch:12s}" + "".join(
            f"  2^-{p}: {out[ch][p]['theory_ratio'] or float('nan'):.2f} | {out[ch][p]['measured_ratio'] or float('nan'):.2f}"
            for p in (8, 10)))
    json.dump(dict(level="theory model vs " + ("L5 board, 20 seas (seed_study.py)" if seeds20 else "L2"), result=out, seconds=round(time.time() - t0, 1)),
              open(os.path.join(OUT, "theory_hard_sea_seeds20.json" if seeds20 else "theory_hard_sea.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
