# hard_sea_study.py -- M3 follow-up: is the speed rating, and the gearbox's advantage, kept on channels HARDER than the
# Jakes-type fading of M3?  Level L2 (bit-true model of the m12_a16_r1 build); the new channels are L2-only options of
# app_ref.trajectory (the board's fading generator has a fixed centre and no jumps).
# Channels (primary channel range c = 40..116, 12 dB, nu = 1/(152 S)):
#   tri          triangle (mid-term, the rating)                  jakes        sum of sinusoids, centred (M3)
#   harsh        Jakes centred at c = 97 (harsh quarter): about half the time in the harsh quarter, vs 26 % for the triangle
#   jumps        Jakes + abrupt jumps of the counter (uniform +-19 steps = a quarter of the range, mean gap 20 000 symbols = 10 s
#                at 2 ksymbol/s), standing for a surface or obstacle path appearing or disappearing
#   harsh_jumps  both
# Part A (rating): proxy boundary nu* (rho~ = 0.5, as plot_app/theory_fading) at mu = 2^-6, 2^-8, 2^-10, 5 seeds.
# Part B (gearbox): G4 (perturb and observe, g_K = 16384, as M2) and the demo setting (g_K = 4096) vs every fixed mu
#   2^-6..2^-11 at S = 1000, 112, 28, 5, 1, 3 seeds.
#   python hard_sea_study.py [--workers N]   -> results/application/hard_sea_L2.json and a summary on screen
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

OUT = os.path.join(HERE, "results", "application")
NT, NOISE_SEED, PAY_SEED, EBN0, N = 30000, 2000, 777, 12.0, 1_000_000
S_LIST = [1000, 224, 112, 56, 28, 14, 5, 2, 1]
S_GEAR = [1000, 112, 28, 5, 1]
CH = {"tri": dict(kind="triangle"),
      "jakes": dict(kind="sos"),
      "harsh": dict(kind="sos", c_mid=97),
      "jumps": dict(kind="sos", jump_gap=20000),
      "harsh_jumps": dict(kind="sos", c_mid=97, jump_gap=20000)}
GEARS = {"G4": dict(gear=2, g_K=16384, p_min=6, p_max=11), "G4k": dict(gear=2, g_K=4096, p_min=6, p_max=11)}
SEEDS_A, SEEDS_B = (1, 2, 3, 4, 5), (1, 2, 3)


def n_eval(ch, S):
    if ch == "tri":
        return max(1, round(N / (152 * S))) * 152 * S
    return max(N, int(20 * 152 * S)) if S >= 224 else N


def traj(ch, S, seed):
    t = dict(CH[ch])
    if ch == "tri":
        t["S"] = S
    else:
        t["nu"] = 1.0 / (152 * S); t["seed"] = seed
    return t


def job(spec):
    import app_ref as X
    part, ch, S, seed, p, rx, tag = spec
    ne = n_eval(ch, S); ntot = NT + ne
    c = X.trajectory(**traj(ch, S, seed), ntot=ntot, nt=NT)
    o = X.chain_ext(ntot, NT, p, EBN0, NOISE_SEED, PAY_SEED, c, rx=rx)
    o.pop("p_trace", None)
    o["harsh_time"] = float(np.mean(c[NT:] >= 97))
    o["spec"] = dict(part=part, ch=ch, S=S, seed=seed, p=p, rx=rx, tag=tag, n_eval=ne)
    return o


def specs():
    out = []
    for ch in CH:
        for S in S_LIST:
            for p in (6, 8, 10):
                for sd in ((0,) if ch == "tri" else SEEDS_A):
                    out.append(("A", ch, S, sd, p, {}, f"fixed{p}"))
        for S in S_GEAR:
            for sd in ((0,) if ch == "tri" else SEEDS_B):
                for p in range(6, 12):
                    out.append(("B", ch, S, sd, p, {}, f"fixed{p}"))
                for g, rx in GEARS.items():
                    out.append(("B", ch, S, sd, 8, rx, g))
    return out


def nu_star(tab, p):
    js, jp = tab[(p, 1000)], tab[(10, 1)]
    if jp - js <= 0.1 * js:
        return None
    rho = [(tab[(p, S)] - js) / (jp - js) for S in S_LIST]
    nus = [1 / (152 * S) for S in S_LIST]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None


def summarise(runs):
    mean = lambda v: float(np.mean(v))
    A_, B_, ht = {}, {}, {}
    for r in runs:
        s = r["spec"]
        d = A_ if s["part"] == "A" else B_
        d.setdefault((s["ch"], s["tag"], s["S"]), []).append((r["mse"][1], r["ber"][2]))
        ht.setdefault(s["ch"], []).append(r["harsh_time"])
    out = dict(harsh_time={k: mean(v) for k, v in ht.items()}, rating={}, gear={})
    print("time in the harsh quarter (c >= 97):", ", ".join(f"{k} {v:.2f}" for k, v in out["harsh_time"].items()))
    print("\nA. proxy boundary nu* (rho~ = 0.5) and ratio to the triangle (> 1: easier than the rating, < 1: harder)")
    nut = {}
    for ch in CH:
        tab = {(int(t[5:]), S): mean([x[0] for x in v]) for (c, t, S), v in A_.items() if c == ch}
        row = {}
        for p in (6, 8, 10):
            ns = nu_star(tab, p)
            if ch == "tri":
                nut[p] = ns
            row[p] = dict(nu_star=ns, ratio_to_tri=(ns / nut[p]) if ns and nut.get(p) else None)
        row["mse_p8"] = {S: tab[(8, S)] for S in S_LIST}
        row["mse_p6"] = {S: tab[(6, S)] for S in S_LIST}
        out["rating"][ch] = row
        print(f"  {ch:12s}" + "".join(
            f"  2^-{p}: {row[p]['nu_star']:.2e} ({row[p]['ratio_to_tri']:.2f}x)" if row[p]["nu_star"] and row[p]["ratio_to_tri"]
            else (f"  2^-{p}: {row[p]['nu_star']:.2e}        " if row[p]["nu_star"] else f"  2^-{p}: undefined        ")
            for p in (6, 8, 10)))
    print("\n   R3 MSE at mu = 2^-8 (rows: channel, columns: S = " + " ".join(map(str, S_LIST)) + ")")
    for ch in CH:
        print(f"  {ch:12s}" + "".join(f"{out['rating'][ch]['mse_p8'][S]:9.4f}" for S in S_LIST))
    print("\nB. gearbox vs fixed mu: R3 MSE (mean over seeds); gear / best fixed, gear / fixed 2^-6 (standard modem); BER x 1e4")
    for ch in CH:
        out["gear"][ch] = {}
        for S in S_GEAR:
            fx = {p: mean([x[0] for x in B_[(ch, f"fixed{p}", S)]]) for p in range(6, 12)}
            fb = {p: mean([x[1] for x in B_[(ch, f"fixed{p}", S)]]) for p in range(6, 12)}
            best = min(fx, key=fx.get)
            g = {k: (mean([x[0] for x in B_[(ch, k, S)]]), mean([x[1] for x in B_[(ch, k, S)]])) for k in GEARS}
            out["gear"][ch][S] = dict(fixed_mse=fx, fixed_ber=fb, best_p=best,
                                      gear={k: dict(mse=v[0], ber=v[1], over_best=v[0] / fx[best], over_std=v[0] / fx[6])
                                            for k, v in g.items()})
            print(f"  {ch:12s} S={S:<5d} best fixed 2^-{best:<2d} MSE {fx[best]:.4f} BER {1e4 * fb[best]:7.2f} | 2^-6 MSE "
                  f"{fx[6]:.4f} BER {1e4 * fb[6]:7.2f} | " + "  ".join(
                      f"{k}: MSE {v[0]:.4f} ({v[0] / fx[best]:.2f}x best, {v[0] / fx[6]:.2f}x std) BER {1e4 * v[1]:6.2f}"
                      for k, v in g.items()))
    allg = [out["gear"][ch][S]["gear"]["G4"]["over_best"] for ch in CH for S in S_GEAR]
    allk = [out["gear"][ch][S]["gear"]["G4k"]["over_best"] for ch in CH for S in S_GEAR]
    out["gear_over_best_summary"] = dict(G4=dict(median=float(np.median(allg)), max=float(max(allg))),
                                         G4k=dict(median=float(np.median(allk)), max=float(max(allk))))
    print(f"\n  gear / best fixed over all channels and rates: G4 median {np.median(allg):.3f} max {max(allg):.3f}; "
          f"G4k median {np.median(allk):.3f} max {max(allk):.3f}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=min(16, os.cpu_count() or 1))
    ap.add_argument("--summary-only", action="store_true")
    a = ap.parse_args()
    path = os.path.join(OUT, "hard_sea_L2.json")
    if a.summary_only:
        d = json.load(open(path)); summarise(d["runs"]); return 0
    import l2_ref as R, app_lib as A
    t0 = time.time()
    A.noise_cached(R.ff, NT + 4_200_000, NOISE_SEED)
    sp = specs()
    print(f"{len(sp)} runs, {a.workers} workers")
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        runs = list(ex.map(job, sp, chunksize=4))
    print(f"done in {time.time() - t0:.0f} s")
    summ = summarise(runs)
    json.dump(dict(level="L2 bit-true model of the m12_a16_r1 build (hard-sea channels are L2-only)", ebn0_db=EBN0, n_t=NT,
                   noise_seed=NOISE_SEED, payload_seed=PAY_SEED, channels=CH, gears=GEARS, S_list=S_LIST, S_gear=S_GEAR,
                   summary=summ, runs=runs, date=time.strftime("%Y-%m-%d %H:%M")),
              open(path, "w"), indent=0, default=lambda x: x if not isinstance(x, np.generic) else x.item())
    print("written", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
