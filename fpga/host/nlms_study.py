# nlms_study.py -- optional extension of the mid-term (s7: "NLMS [nagumo1967, slock1993] ... remain optional extensions"),
# research question of the project spec (section 18): does NLMS extend the maximum channel variation rate that can be tracked
# enough to justify its additional FPGA hardware?
# Level L1 (floating-point receiver) on the exact received samples of the L2 front end (primary channel 40..116, triangle at S,
# 12 dB, the board's noise generator), 16 taps, Delta = 2, supervised, N_T = 30 000 static training, 10^6 tracking symbols.
#   LMS        w += mu e u
#   NLMS       w += mu~ e u / (eps + |u|^2)                      (Nagumo-Noda; eps = 1e-3)
#   NLMS-pow2  |u|^2 rounded to a power of two in the log domain, so the division is a shift (what an FPGA would build)
# Step sizes are matched on average: mu~ = mu * P, P = mean |u|^2 over the run, so mu = 2^-p is compared with the NLMS that
# takes the same mean step.  For each variant: tracking MSE against S and mu, the lower envelope over the step sizes (best
# achievable MSE at each rate), and the proxy boundary nu* (rho~ = 0.5, as M3).
#   python nlms_study.py   -> results/application/nlms_L1.json, summary on screen
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from numba import njit
import l2_ref as R
import app_lib as A

OUT = os.path.join(HERE, "results", "application")
NT, N, EBN0, L, DELTA = 30000, 1_000_000, 12.0, 16, 2
S_LIST = [None, 1000, 224, 112, 56, 28, 14, 5, 2, 1]
P_LIST = list(range(5, 13))
SEEDS = (2000, 2001, 2002)
VARIANTS = ("LMS", "NLMS", "NLMS-pow2")


@njit(cache=True)
def run(r, d, nt, mode, mu, eps):
    L = 16
    w = np.zeros(L)
    u = np.zeros(L)
    pw = 0.0
    sse = 0.0
    for n in range(len(r)):
        old = u[L - 1]
        for k in range(L - 1, 0, -1):
            u[k] = u[k - 1]
        u[0] = r[n]
        pw += r[n] * r[n] - old * old
        if pw < 0.0:
            pw = 0.0
        y = 0.0
        for k in range(L):
            y += w[k] * u[k]
        e = d[n] - y
        if n >= nt:
            sse += e * e
        if mode == 0:
            g = mu
        elif mode == 1:
            g = mu / (eps + pw)
        else:
            g = mu * 2.0 ** (-np.round(np.log2(pw + eps)))
        for k in range(L):
            w[k] += g * e * u[k]
    return sse / (len(r) - nt)


def signal(S, seed):
    ne = N if S is None else max(1, round(N / (152 * S))) * 152 * S
    ntot = NT + ne
    c = R.triangle_counter(ntot, NT, 40, 116, S)
    bits = R.lfsr_bits(ntot, R.CFG["prbs_nbits"], R.CFG["prbs_taps"], R.CFG["prbs_seed"])
    noise = A.noise_cached(R.ff, ntot, seed)
    rq, dq = R.ff.front_end_int(bits, c, noise, R.ff.sigma_q_from_ebn0(EBN0))
    return rq / 4096.0, dq / 4096.0


def nu_star(tab, p, plat_p):
    S_ = S_LIST[1:]
    js, jp = tab[(p, 1000)], tab[(plat_p, 1)]
    if jp - js <= 0.1 * js:
        return None
    rho = [(tab[(p, S)] - js) / (jp - js) for S in S_]
    nus = [1 / (152 * S) for S in S_]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None


def main():
    t0 = time.time()
    A.noise_cached(R.ff, NT + 4_200_000, SEEDS[0])
    mse = {v: {} for v in VARIANTS}
    P_used = []
    for S in S_LIST:
        acc = {v: {p: [] for p in P_LIST} for v in VARIANTS}
        for sd in SEEDS:
            r, d = signal(S, sd)
            # delay the desired symbol to the decision delay: d_q from the front end is already x[n-2] (Delta = 2)
            P = float(np.mean(np.convolve(r * r, np.ones(L), "valid")))
            P_used.append(P)
            for p in P_LIST:
                mu = 2.0 ** -p
                acc["LMS"][p].append(run(r, d, NT, 0, mu, 1e-3))
                acc["NLMS"][p].append(run(r, d, NT, 1, mu * P, 1e-3))
                acc["NLMS-pow2"][p].append(run(r, d, NT, 2, mu * P, 1e-3))
        for v in VARIANTS:
            for p in P_LIST:
                mse[v][(p, S)] = float(np.mean(acc[v][p]))
        print(f"S={S}: done ({time.time() - t0:.0f} s)")
    out = dict(level="L1 floating-point receivers on the L2 front-end samples", ebn0_db=EBN0, n_t=NT, n_eval=N, seeds=SEEDS,
               mean_input_power=dict(mean=float(np.mean(P_used)), min=float(min(P_used)), max=float(max(P_used))),
               mse={v: {f"{p}_{S}": m for (p, S), m in t.items()} for v, t in mse.items()}, envelope={}, nu_star={})
    print(f"\nmean |u|^2 = {np.mean(P_used):.2f} (range {min(P_used):.2f}-{max(P_used):.2f})")
    print("\nbest MSE over mu at each rate (step size in brackets); NLMS / LMS")
    for S in S_LIST:
        row = {}
        for v in VARIANTS:
            b = min(P_LIST, key=lambda p: mse[v][(p, S)])
            row[v] = (mse[v][(b, S)], b)
        out["envelope"][str(S)] = {v: dict(mse=m, p=b) for v, (m, b) in row.items()}
        print(f"  S={str(S):5s}" + "".join(f"  {v}: {m:.4f} (2^-{b})" for v, (m, b) in row.items())
              + f"   NLMS/LMS {row['NLMS'][0] / row['LMS'][0]:.3f}  pow2/LMS {row['NLMS-pow2'][0] / row['LMS'][0]:.3f}")
    print("\nproxy boundary nu* at matched mean step (plateau: smallest step at S = 1)")
    for v in VARIANTS:
        out["nu_star"][v] = {p: nu_star(mse[v], p, 12) for p in P_LIST}
    for p in P_LIST:
        a = [out["nu_star"][v][p] for v in VARIANTS]
        f = lambda x: "  undefined" if x is None else f"{x:11.2e}"
        rat = (f"   NLMS/LMS {a[1] / a[0]:.2f}  pow2/LMS {a[2] / a[0]:.2f}" if a[0] and a[1] and a[2] else "")
        print(f"  mu = 2^-{p:<2d}" + "".join(f"  {v}{f(x)}" for v, x in zip(VARIANTS, a)) + rat)
    path = os.path.join(OUT, "nlms_L1.json")
    json.dump(out, open(path, "w"), indent=1)
    print(f"-> {path} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
