# theory_fading.py -- M3 from theory: the mid-term theory model (model_boundary.py: mean-weight lag recursion + first-order
# gradient noise weighted by the time spent in each channel state, no LMS simulation, no fitted constant) applied unchanged to
# the triangle and to the sum-of-sinusoids (Jakes) trajectories of app_study.py fading (same nu grid, seeds, lengths, 12 dB),
# and the proxy boundary nu* (rho~ = 0.5) of plot_app.py computed from the predicted MSE.  Compares the predicted triangle/random
# ratio of nu* with the measured one (results/application/fading_L2.json), and splits the reason into its parts:
#   * rate:        rms rate of change of the counter (random / triangle = sqrt(2) pi sigma_c / 152 = 0.37),
#   * sensitivity: the lag is driven by how fast the WIENER FILTER moves, |dw_o/dc| |dc/dn|, and |dw_o/dc| grows towards the
#                  harsh end of the channel range, where the triangle spends 1/3 of its time and the random channel almost none,
#   * normalisation: each trajectory's proxy is scaled by its own plateau (mu = 2^-10 at S = 1).
#   python theory_fading.py         -> results/application/theory_fading.json, log on screen
# Level: theory (deterministic computation), compared with L2.   Written with AI assistance (Claude, Anthropic), decision D-06.
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(HERE, "..", "sim")
sys.path.insert(0, SIM)
import l2_ref as R                                                # builds and puts the mid-term model code on the path
import app_lib as A
import numpy as np
cwd = os.getcwd(); os.chdir(R.MODEL)                             # model_boundary.py writes its own output folder on import
import model_boundary as MB
os.chdir(cwd)
from config import CFG, DA, sigma_from_ebn0
from exp_lib import Rp_const
from lms_lib import triangle_counter

OUT = os.path.join(HERE, "results", "application")
LO, HI, NT, EBN0, N = 40, 116, 30000, 12.0, 10 ** 6
S_LIST = [1000, 224, 112, 56, 28, 14, 5, 2, 1]
SEEDS = (1, 2, 3)


def whole_periods(S, n):                                          # as app_study.whole_periods
    per = 152 * S
    return max(per, (n // per) * per) if per <= n else per


def traj(kind, S, seed=None):
    nu = 1.0 / (152 * S)
    if kind == "tri":
        ne = whole_periods(S, N)
        return triangle_counter(NT + ne, NT, LO, HI, S), ne
    ne = max(N, int(20 / nu)) if S >= 224 else N
    return A.sos_counter(NT + ne, NT, LO, HI, nu, seed), ne


def J_theory(c, ne, mu, s2, w0, gn1):
    a = c * DA
    Jl = MB.lag_excess(a, NT, NT + ne, mu, s2, w0, MB.L, MB.DELTA)
    occ = np.bincount(c[NT:] - LO, minlength=HI - LO + 1) / ne
    gnbar = float(sum(occ[i] * gn1[LO + i] for i in range(HI - LO + 1)))
    return Jl + mu * gnbar


def rho_tilde(tab, p):
    js = tab[(p, 1000)]; jp = tab[(10, 1)]
    if jp - js <= 0.1 * js:
        return None
    return [(tab[(p, S)] - js) / (jp - js) for S in S_LIST]


def nu_star(rho):
    nus = [1 / (152 * S) for S in S_LIST]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None


def main():
    t0 = time.time()
    s2 = sigma_from_ebn0(EBN0) ** 2
    gn1 = MB.gn_per_state(LO, HI, s2)
    w0 = Rp_const(LO, s2)[0]
    # theory MSE for every (kind, p, S), random fading averaged over the three seeds as in the measurement
    th = {"tri": {}, "sos": {}}
    for S in S_LIST:
        ct, net = traj("tri", S)
        cs = [traj("sos", S, sd) for sd in SEEDS]
        for p in (6, 8, 10):
            mu = 2.0 ** -p
            th["tri"][(p, S)] = J_theory(ct, net, mu, s2, w0, gn1)
            th["sos"][(p, S)] = float(np.mean([J_theory(c, ne, mu, s2, w0, gn1) for c, ne in cs]))
    # measured (L2) MSE of the same runs
    d = json.load(open(os.path.join(OUT, "fading_L2.json")))
    me = {"tri": {}, "sos": {}}
    acc = {}
    for r in d["runs"]:
        s = r["spec"]; S = int(s["tag"].split("_")[1][1:]); k = "tri" if s["tag"].startswith("tri") else "sos"
        acc.setdefault((k, s["p"], S), []).append(r["mse"][1])
    for (k, p, S), v in acc.items():
        me[k][(p, S)] = float(np.mean(v))
    res = {}
    print("proxy boundary nu* (rho~ = 0.5), 12 dB, primary channel:   theory model | measured (L2)")
    for p in (6, 8, 10):
        row = {}
        for src, tab in (("theory", th), ("measured", me)):
            rt, rs = rho_tilde(tab["tri"], p), rho_tilde(tab["sos"], p)
            nt_, ns_ = (nu_star(rt) if rt else None), (nu_star(rs) if rs else None)
            row[src] = dict(nu_star_triangle=nt_, nu_star_random=ns_, ratio=(ns_ / nt_) if nt_ and ns_ else None,
                            rho_triangle=rt, rho_random=rs)
        res[f"2^-{p}"] = row
        f = lambda x: "undefined" if x is None else f"{x:.2e}"
        g = lambda x: "  -  " if x is None else f"{x:.2f}x"
        print(f"  mu=2^-{p:<2d}  triangle {f(row['theory']['nu_star_triangle'])} random {f(row['theory']['nu_star_random'])} "
              f"ratio {g(row['theory']['ratio'])} | triangle {f(row['measured']['nu_star_triangle'])} random "
              f"{f(row['measured']['nu_star_random'])} ratio {g(row['measured']['ratio'])}")
    # MSE agreement (theory / measured) over all points
    rat = [th[k][key] / me[k][key] for k in ("tri", "sos") for key in th[k] if key in me[k]]
    print(f"MSE theory / measured over {len(rat)} points: median {np.median(rat):.3f}, 10-90 % "
          f"{np.percentile(rat, 10):.3f}-{np.percentile(rat, 90):.3f}")
    # decomposition: rate, sensitivity-weighted rate, plateau
    cs = np.arange(LO, HI + 1)
    wo = np.array([Rp_const(int(c), s2)[0] for c in cs])
    dw = np.linalg.norm(np.gradient(wo, axis=0), axis=1)          # |dw_o/dc| per counter step
    S = 28; nu = 1 / (152 * S)
    ct, _ = traj("tri", S); ct = ct[NT:].astype(float)
    sos_runs = [traj("sos", S, sd)[0][NT:] for sd in SEEDS]
    W = 152 * S // 8                                              # rate measured over 1/8 of a triangle period
    def win_rate(c):
        c = c.astype(float); k = len(c) // W
        return (c[W:k * W] - c[:k * W - W])[::W] / W, c[:k * W - W:W]
    rt, ct_at = win_rate(ct)
    rr = [win_rate(c) for c in sos_runs]
    rs = np.concatenate([x[0] for x in rr]); cs_at = np.concatenate([x[1] for x in rr])
    rms = lambda v: float(np.sqrt(np.mean(v ** 2)))
    sens = lambda c: dw[np.clip(np.round(c).astype(int) - LO, 0, HI - LO)]
    rate_ratio = rms(rs) / rms(rt)
    wrate_ratio = rms(rs * sens(cs_at)) / rms(rt * sens(ct_at))
    plat = {k: th[k][(10, 1)] - th[k][(10, 1000)] for k in ("tri", "sos")}
    occ_h = {"tri": float(np.mean(ct >= 97)), "sos": float(np.mean(np.concatenate(sos_runs) >= 97))}
    dec = dict(rms_rate_ratio=rate_ratio, filter_speed_ratio=wrate_ratio,
               plateau_excess_ratio=plat["sos"] / plat["tri"], time_in_harsh_quarter=occ_h,
               dw_dc_harsh_over_mild=float(dw[-10:].mean() / dw[:10].mean()))
    print(f"at S = {S}: rms rate of change, random / triangle {rate_ratio:.2f}; rms speed of the Wiener filter "
          f"(|dw_o/dc| x rate) {wrate_ratio:.2f}; plateau excess random / triangle {dec['plateau_excess_ratio']:.2f}; "
          f"time in the harsh quarter (c >= 97): triangle {occ_h['tri']:.2f}, random {occ_h['sos']:.3f}; "
          f"|dw_o/dc| harsh / mild end {dec['dw_dc_harsh_over_mild']:.1f}")
    json.dump(dict(level="theory model (model_boundary.py, unchanged) vs L2 measurement", ebn0_db=EBN0, S_list=S_LIST,
                   seeds=SEEDS, boundary=res, mse_theory_over_measured=dict(median=float(np.median(rat)),
                   p10=float(np.percentile(rat, 10)), p90=float(np.percentile(rat, 90)), n=len(rat)),
                   decomposition_at_S28=dec, seconds=round(time.time() - t0, 1)),
              open(os.path.join(OUT, "theory_fading.json"), "w"), indent=1, default=float)
    print(f"-> {os.path.join(OUT, 'theory_fading.json')} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
