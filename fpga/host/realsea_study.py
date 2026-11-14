# realsea_study.py -- the limitations of the final report (Sec. 11) that the board can model, measured on the same link:
#   python realsea_study.py fading      deep (Rayleigh) fading of the received power at the platform's Doppler; LMS, NLMS,
#                                       LMS behind an AGC and RLS (L1); the board's receivers incl. G4 and NLMS (L2)
#   python realsea_study.py impulse     Bernoulli impulses (snapping shrimp); LMS, clipped-error LMS, blanking (L1); board (L2)
#   python realsea_study.py multipath   an arrival beyond the 16-tap filter; LMS of 16/32/64 taps, a DFE (L1); board (L2)
#   python realsea_study.py all
# 12 dB, primary channel, triangle at S (the platform's Doppler is nu = 1/(152 S)), N_T = 30 000, 10^6 tracking symbols,
# noise seeds 2000-2002.  Results: results/application/realsea_<study>.json; every L2 run is stored with its exact settings
# so that realsea_board.py can replay it on the board (bitstream v5) and compare every counter.
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

OUT = os.path.join(HERE, "results", "application")
SEEDS = (2000, 2001, 2002)
P_L1 = list(range(5, 13))
P_HW = list(range(6, 12))
G4 = dict(gear=2, p_min=6, p_max=11, g_K=16384)
STUDIES = {
    "fading":    dict(S=[None, 1000, 224, 112, 56, 28, 14, 5, 2, 1],
                      conds={"none": {}, "rayleigh": dict(fade=0.0)}),
    "impulse":   dict(S=[None, 1000, 112, 28, 5, 1],
                      conds={"none": {}, "1e-3_x32": dict(imp=(1e-3, 32.0)), "1e-2_x8": dict(imp=(1e-2, 8.0)),
                             "1e-2_x32": dict(imp=(1e-2, 32.0))}),
    "multipath": dict(S=[None, 1000, 112, 28, 5, 1],
                      conds={"none": {}, "d24_h0.3": dict(extra=(24, 0.3)), "d24_h0.5": dict(extra=(24, 0.5)),
                             "d40_h0.3": dict(extra=(40, 0.3))}),
}


def job(spec):
    import realsea_lib as Q
    study, cond, cd, S, seed, n = spec
    t0 = time.time()
    kw = Q.v5_kw(S, seed, **cd)
    bits, rq, dq, c = Q.signals(S, seed, kw, n)
    r = rq / 4096.0; d = dq / 4096.0; nt = Q.NT
    l1, l2 = [], []
    def add1(rx, par, res):                                       # a diverged run (step size too large) is stored as None
        ok = bool(np.isfinite(res[0]) and res[0] < 1e3)
        l1.append(dict(rx=rx, par=par, mse=float(res[0]) if ok else None, ber=float(res[1]) if ok else None))
    for p in P_L1:
        add1("LMS16", p, Q.lms(r, d, nt, 16, 2.0 ** -p, 0, 1e-3, 0.0))
    if study == "fading":
        P = float(np.mean(np.convolve(r[nt:nt + 200000] ** 2, np.ones(16), "valid")))
        ra = Q.agc(r, 8)
        for p in P_L1:
            add1("NLMS16", p, Q.lms(r, d, nt, 16, 2.0 ** -p * P, 1, 1e-3, 0.0))
            add1("AGC+LMS16", p, Q.lms(ra, d, nt, 16, 2.0 ** -p, 0, 1e-3, 0.0))
        for k in range(4, 13):
            add1("RLS16", k, Q.rls(r, d, nt, 16, 1.0 - 2.0 ** -k, 1e-2))
    if study == "impulse":
        rb = np.where(np.abs(r) > 3.0, 0.0, r)                    # blanking: samples beyond 3 (the clean signal stays below 2.1)
        for p in P_L1:
            add1("LMS16-clip", p, Q.lms(r, d, nt, 16, 2.0 ** -p, 0, 1e-3, 1.0))
            add1("LMS16-blank", p, Q.lms(rb, d, nt, 16, 2.0 ** -p, 0, 1e-3, 0.0))
    if study == "multipath":
        for p in P_L1:
            add1("LMS32", p, Q.lms(r, d, nt, 32, 2.0 ** -p, 0, 1e-3, 0.0))
            add1("LMS64", p, Q.lms(r, d, nt, 64, 2.0 ** -p, 0, 1e-3, 0.0))
            add1("DFE16+64", p, Q.dfe(r, d, nt, 16, 64, 2.0 ** -p))
    # L2: the board's receivers, bit-true
    hw = [(dict(), p, f"p{p}") for p in P_HW] + [(dict(G4), 8, "G4")]
    if study == "fading":
        hw += [(dict(nlms=1, nlms_k0=28), p, f"NLMS-p{p}") for p in P_HW] + [(dict(G4, nlms=1, nlms_k0=28), 8, "G4+NLMS")]
    for rx, p, tag in hw:
        o = Q.hw_run(S, seed, kw, n, p, rx)
        cnt = o["counters"]; m = cnt[0]
        l2.append(dict(tag=tag, p=p, rx=rx, counters=cnt, ber3=cnt[3] / m, mse3=cnt[5] / m / 2 ** 24, ber2=cnt[2] / m,
                       mse2=cnt[4] / m / 2 ** 24, residency=o["residency"], switches=o["switches"]))
    return dict(study=study, cond=cond, cond_args=cd, S=S, seed=seed, n_eval=n, L1=l1, L2=l2,
                v5={k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in kw.items() if k != "gtab"},
                gain_table=bool("gtab" in kw), seconds=round(time.time() - t0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("study", choices=list(STUDIES) + ["all"])
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--n-eval", type=int, default=1_000_000)
    a = ap.parse_args()
    import l2_ref as R, app_lib as A
    for sd in SEEDS:
        A.noise_cached(R.ff, 30000 + 4_200_000, sd)
    os.makedirs(OUT, exist_ok=True)
    for st in (list(STUDIES) if a.study == "all" else [a.study]):
        cfg = STUDIES[st]
        specs = [(st, cn, cd, S, sd, a.n_eval) for cn, cd in cfg["conds"].items() for S in cfg["S"] for sd in SEEDS]
        t0 = time.time()
        print(f"{st}: {len(specs)} signals, {a.workers} workers", flush=True)
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            res = list(ex.map(job, specs))
        path = os.path.join(OUT, f"realsea_{st}.json")
        json.dump(dict(level="L1 floating-point receivers and L2 bit-true board receivers on the bit-true v5 front end",
                       study=st, ebn0_db=12.0, n_t=30000, payload_seed=777, seeds=SEEDS, S=cfg["S"], conds=cfg["conds"],
                       runs=res, date=time.strftime("%Y-%m-%d %H:%M")), open(path, "w"), indent=0)
        print(f"{st}: done in {time.time() - t0:.0f} s -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
