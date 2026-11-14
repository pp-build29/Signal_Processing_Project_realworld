# app_study.py -- application extension studies on the L2 bit-true model (no board needed):
#   python app_study.py gear       M2: gearbox vs every fixed mu over the variation rate S (12 dB), plus 10 and 14 dB
#   python app_study.py profile    M2: speed profile (slow -> fast -> slower -> slow) with the gearbox and fixed mu
#   python app_study.py fading     M3: triangle at S vs sum-of-sinusoids fading at nu = 1/(152 S), mu = 2^-6, 2^-8, 2^-10
#   python app_study.py dd         M4: decision-directed adaptation vs pilot spacing K_p, Eb/N0 and S
#   python app_study.py all        everything above
# Options: --workers N, --n-eval N.  Results: results/application/<study>_L2.json (level L2: bit-true model of the
# m12_a16_r1 build; the extension is not on the board yet).  Figures: plot_app.py.
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

OUT = os.path.join(HERE, "results", "application")
NT, NOISE_SEED, PAY_SEED = 30000, 2000, 777
LEVEL = "L2 bit-true model of the m12_a16_r1 build (application extension, not yet on the board)"
# Gearbox settings studied: G1-G3 averaging 2^-g_kavg, decision every g_K symbols, thresholds P_ref (1 + 2^-g_hi / 2^-g_lo)
# G4 = perturb and observe (gear = 2, the design kept); G1-G3 = threshold rule on |e| (gear = 1), shown to fail beyond the limit.
GEARS = {"G4": dict(gear=2, g_K=16384, p_min=6, p_max=11),
         "G1": dict(gear=1, g_kavg=10, g_K=2048, g_hi=1, g_lo=3, p_min=6, p_max=11),
         "G2": dict(gear=1, g_kavg=12, g_K=4096, g_hi=2, g_lo=4, p_min=6, p_max=11),
         "G3": dict(gear=1, g_kavg=10, g_K=1024, g_hi=2, g_lo=3, p_min=6, p_max=11)}
S_GRID = [None, 1000, 224, 112, 56, 28, 14, 5, 2, 1]


def job(spec):
    import app_ref as X
    kind, p, eb, n_eval, traj, rx, tag = spec
    ntot = NT + n_eval
    c = X.trajectory(traj["kind"], ntot, NT, **{k: v for k, v in traj.items() if k != "kind"})
    t0 = time.time()
    o = X.chain_ext(ntot, NT, p, eb, NOISE_SEED, PAY_SEED, c, rx=rx, return_arrays=(kind == "profile"))
    if kind == "profile":                                    # windowed R3 MSE and BER (8192-symbol windows)
        bits, rq, dq, yA, yF, eA, eF = o.pop("arrays")
        W = 8192
        e = eA[NT:].astype(float) / 4096
        nwin = len(e) // W
        o["win_mse"] = (e[: nwin * W] ** 2).reshape(nwin, W).mean(axis=1).tolist()
        err = ((yA[NT:] >= 0).astype(int) != bits[NT - 2: ntot - 2]).astype(int)
        o["win_ber"] = err[: nwin * W].reshape(nwin, W).mean(axis=1).tolist()
        o["win"] = W
    o["seconds"] = round(time.time() - t0, 1)
    o["spec"] = dict(kind=kind, p=p, ebn0=eb, n_eval=n_eval, traj=traj, rx=rx, tag=tag)
    return o


def whole_periods(S, n):
    return n if S is None else max(1, round(n / (152 * S))) * 152 * S


def specs_gear(n):
    out = []
    for eb in (12.0, 10.0, 14.0):
        for S in S_GRID:
            ne = whole_periods(S, n)
            for p in range(6, 12):
                out.append(("gear", p, eb, ne, dict(kind="triangle", S=S), {}, f"fixed{p}"))
            for g, rx in GEARS.items():
                if eb != 12.0 and g not in ("G1", "G4"):
                    continue
                out.append(("gear", 8, eb, ne, dict(kind="triangle", S=S), rx, g))
    return out


PROFILE = [(1000, 300000), (28, 300000), (5, 300000), (56, 300000), (1000, 0)]   # (S, symbols): slow, fast, faster, slower, slow


def specs_profile(n):
    ne = 1_500_000
    traj = dict(kind="profile", segments=PROFILE)
    out = [("profile", p, 12.0, ne, traj, {}, f"fixed{p}") for p in (6, 8, 10)]
    out.append(("profile", 8, 12.0, ne, traj, GEARS["G4"], "G4"))
    out.append(("profile", 8, 12.0, ne, traj, GEARS["G1"], "G1"))
    return out


def specs_fading(n):
    out = []
    for S in [1000, 224, 112, 56, 28, 14, 5, 2, 1]:
        nu = 1.0 / (152 * S)
        for p in (6, 8, 10):
            out.append(("fading", p, 12.0, whole_periods(S, n), dict(kind="triangle", S=S), {}, f"tri_S{S}"))
            for seed in (1, 2, 3):
                ne = max(n, int(20 / nu)) if S >= 224 else n       # at least 20 fading cycles
                out.append(("fading", p, 12.0, ne, dict(kind="sos", nu=nu, seed=seed), {}, f"sos_S{S}_seed{seed}"))
    return out


def specs_dd(n):
    out = []
    pil = [(1, 1), (4, 1), (16, 1), (64, 1), (256, 1), (1024, 1), (1, 0)]           # (K_p, pilot_len); (1, 0) = no pilots
    for eb in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0):
        for S in (None, 28, 5, 1):
            for p in (8, 6):
                for (K, ln) in pil:
                    rx = dict(dd=1, pilot_K=K, pilot_len=ln)
                    out.append(("dd", p, eb, whole_periods(S, n), dict(kind="triangle", S=S), rx, f"K{K}_len{ln}"))
    return out


def run(name, specs, workers):
    os.makedirs(OUT, exist_ok=True)
    print(f"{name}: {len(specs)} runs, {workers} workers")
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(job, specs))
    print(f"{name}: done in {time.time() - t0:.0f} s")
    path = os.path.join(OUT, f"{name}_L2.json")
    json.dump(dict(level=LEVEL, study=name, n_t=NT, noise_seed=NOISE_SEED, payload_seed=PAY_SEED, channel=[40, 116],
                   gears=GEARS, profile=PROFILE if name == "profile" else None, runs=res,
                   date=time.strftime("%Y-%m-%d %H:%M")), open(path, "w"), indent=0)
    print("written", path)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("study", choices=["gear", "profile", "fading", "dd", "all"])
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--n-eval", type=int, default=1_000_000)
    a = ap.parse_args()
    import l2_ref as R, app_lib as A
    t0 = time.time()
    A.noise_cached(R.ff, NT + 4_200_000, NOISE_SEED)           # build the noise cache once, before the workers start
    print(f"noise cache ready ({time.time() - t0:.0f} s)")
    todo = ["gear", "profile", "fading", "dd"] if a.study == "all" else [a.study]
    for s in todo:
        run(s, globals()[f"specs_{s}"](a.n_eval), a.workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
