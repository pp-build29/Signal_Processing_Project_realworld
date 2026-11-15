# seed_study.py -- the extension's conclusions over many seeds, measured on the Boolean Board (level L5, bitstream v5).
# The earlier extension studies used one noise seed (M2, M4) or 3-5 random seas (M3, harder seas).  Here every condition is
# repeated over independent seeds k: noise seed 3000 + k and, for the random seas, sea seed 1 + k (so both the noise and
# the sea realisation change).  The board equals the bit-true model in every run checked so far, so the runs are made on the
# board (0.2 s per 10^6 symbols) and a random 3 % of them are re-run on the model (L2) and compared counter for counter.
#   python seed_study.py gear     M2: gearbox G4 vs every fixed mu, 10/12/14 dB, S = static..1, 20 seeds
#   python seed_study.py sea      M3 + harder seas: proxy boundary nu* per channel (20 seeds) and G4 vs fixed mu (10 seeds)
#   python seed_study.py dd       M4: supervised / decision-directed with pilots every 16, 64 or none, 2..14 dB, 30 seeds
#   python seed_study.py level    NLMS vs LMS at an unknown received level (-20..+12 dB), 10 seeds
#   python seed_study.py summary  (re)compute the summaries from the saved results
# Options: --port COMx, --check-frac 0.03, --workers 16.   Results: results/application/seeds_<study>.json
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, random, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

RES = os.path.join(HERE, "results", "application")
NT, PAY_SEED, N = 30000, 777, 1_000_000
GAIN = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * 2 ** 14)))
G4 = dict(gear=2, g_K=16384, p_min=6, p_max=11)
S_GRID = [None, 1000, 224, 112, 56, 28, 14, 5, 2, 1]
S_LIST = [1000, 224, 112, 56, 28, 14, 5, 2, 1]
S_GEAR = [1000, 112, 28, 5, 1]
CH = {"tri": dict(kind="triangle"), "jakes": dict(kind="sos"), "harsh": dict(kind="sos", c_mid=97),
      "jumps": dict(kind="sos", jump_gap=20000), "harsh_jumps": dict(kind="sos", c_mid=97, jump_gap=20000)}
PILOTS = {"supervised": dict(), "K16": dict(dd=1, pilot_K=16, pilot_len=1), "K64": dict(dd=1, pilot_K=64, pilot_len=1),
          "none": dict(dd=1, pilot_K=1, pilot_len=0)}
LEVELS = [-20, -12, -6, 0, 6, 9, 12]


def whole_periods(S, n):
    return n if S is None else max(1, round(n / (152 * S))) * 152 * S


def n_sea(ch, S):
    if ch == "tri":
        return whole_periods(S, N)
    return max(N, int(20 * 152 * S)) if S >= 224 else N


def traj(ch, S, sea_seed):
    t = dict(CH[ch])
    if ch == "tri":
        t["S"] = S
    else:
        t["nu"] = 1.0 / (152 * S); t["seed"] = sea_seed
    return t


# ------------------------------------------------------------------ the run lists
def specs(study):
    out = []
    if study == "gear":
        for k in range(20):
            for eb in (12.0, 10.0, 14.0):
                for S in S_GRID:
                    ne = whole_periods(S, N)
                    for p in range(6, 12):
                        out.append(dict(study=study, k=k, ebn0=eb, ch="tri", S=S, p=p, rx={}, tag=f"fixed{p}", n_eval=ne))
                    out.append(dict(study=study, k=k, ebn0=eb, ch="tri", S=S, p=8, rx=G4, tag="G4", n_eval=ne))
    elif study == "sea":
        for k in range(20):
            for ch in CH:
                for S in S_LIST:
                    for p in (6, 8, 10):
                        out.append(dict(study=study, part="A", k=k, ebn0=12.0, ch=ch, S=S, p=p, rx={}, tag=f"fixed{p}",
                                        n_eval=n_sea(ch, S)))
        for k in range(10):
            for ch in CH:
                for S in S_GEAR:
                    for p in range(6, 12):
                        if p in (6, 8, 10):
                            continue                                       # already in part A (same seeds)
                        out.append(dict(study=study, part="B", k=k, ebn0=12.0, ch=ch, S=S, p=p, rx={}, tag=f"fixed{p}",
                                        n_eval=n_sea(ch, S)))
                    out.append(dict(study=study, part="B", k=k, ebn0=12.0, ch=ch, S=S, p=8, rx=G4, tag="G4",
                                    n_eval=n_sea(ch, S)))
    elif study == "dd":
        for k in range(30):
            for eb in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0):
                for S in (None, 28, 5, 1):
                    for p in (8, 6):
                        for name, rx in PILOTS.items():
                            out.append(dict(study=study, k=k, ebn0=eb, ch="tri", S=S, p=p, rx=rx, tag=name,
                                            n_eval=whole_periods(S, N)))
    elif study == "level":
        for k in range(10):
            for g in LEVELS:
                for name, rx, ps in (("LMS", {}, (6, 7, 8)), ("NLMS", dict(nlms=1, nlms_k0=28), (5, 6, 7))):
                    for p in ps:
                        out.append(dict(study=study, k=k, level_db=g, ebn0=12.0, ch="tri", S=28, p=p, rx=rx, tag=name,
                                        n_eval=whole_periods(28, 300000)))
    for s in out:
        s["noise_seed"] = 3000 + s["k"]
        s["sea_seed"] = 1 + s["k"]
    return out


# ------------------------------------------------------------------ board and model
def level_v5(g_db):
    import app_lib as A
    g = int(min(65535, round(10 ** (g_db / 20) * 16384)))
    kw = dict(gtab=np.full(A.GTAB_N, g, np.int64), g_hs=8)
    return kw, 12.0 - 20 * np.log10(g / 16384)


def eff_ebn0(s):
    return level_v5(s["level_db"])[1] if s["study"] == "level" else s["ebn0"]


def model(s):
    """L2 counters of one run (bit-true model of the board)."""
    import app_ref as X
    ntot = NT + s["n_eval"]
    c = X.trajectory(**traj(s["ch"], s["S"], s["sea_seed"]), ntot=ntot, nt=NT)
    rx = dict(X.OFF); rx.update(s["rx"])
    v5 = level_v5(s["level_db"])[0] if s["study"] == "level" else None
    o = X.chain_ext(ntot, NT, s["p"], eff_ebn0(s), s["noise_seed"], PAY_SEED, c, rx=rx, v5=v5)
    return [int(x) for x in o["counters"]]


def run_board(study, sp, port):
    import protocol as P, l2_ref as R, app_lib as A
    from run_board import Board, find_port
    b = Board(port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
    if ident["version"] < 5:
        raise SystemExit("needs the version-5 bitstream (top_boolean_m12_a16_r1_app3.bit)")

    def send(f, pause=0.004):
        b.s.write(f); b.s.flush(); time.sleep(pause)
    send(P.v_frame())
    t0, last_level = time.time(), None
    for i, s in enumerate(sp):
        if study == "level" and s["level_db"] != last_level:
            vf, wf = P.v_from(level_v5(s["level_db"])[0]); send(wf, 0.05); send(vf); last_level = s["level_db"]
        tr = traj(s["ch"], s["S"], s["sea_seed"])
        sos = None
        if tr["kind"] == "sos":
            inc, ph0 = A.sos_params(tr["nu"], 8, tr["seed"]); sos = (inc, ph0, GAIN)
        send(P.ext_from_rx(s["rx"], sos))
        send(P.z_from(s["rx"], tr if tr["kind"] == "sos" else None))
        S_b = tr.get("S") if tr["kind"] == "triangle" else 1
        states = R.ff.lfsr_start_values(s["noise_seed"] + 500000)
        rep, dt = b.run(s["p"], S_b, 40, 116, R.ff.sigma_q_from_ebn0(eff_ebn0(s)), NT, NT + s["n_eval"], PAY_SEED, states)
        s["counters_L5"] = rep["counters"]; s["done"] = bool(rep["done"])
        if (i + 1) % 200 == 0 or i + 1 == len(sp):
            el = time.time() - t0
            print(f"{study}: {i + 1}/{len(sp)} runs on the board, {el:.0f} s, about {el / (i + 1) * (len(sp) - i - 1):.0f} s left",
                  flush=True)
    for f in (P.v_frame(), P.z_frame(), P.ext_frame()):
        send(f)
    b.s.close()                                                  # free the port before the (long) model check
    return ident


def check_subset(sp, frac, workers):
    random.seed(12345)
    idx = sorted(random.sample(range(len(sp)), max(1, int(round(frac * len(sp))))))
    print(f"model check: {len(idx)} random runs re-run on the bit-true model ({workers} workers)", flush=True)
    import l2_ref as R, app_lib as A                             # build each seed's noise cache once (workers would race)
    nmax = NT + max(sp[i]["n_eval"] for i in idx)
    for sd in sorted({sp[i]["noise_seed"] for i in idx}):
        A.noise_cached(R.ff, nmax, sd)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(model, [sp[i] for i in idx], chunksize=1))
    nok = 0
    for i, c in zip(idx, res):
        sp[i]["counters_L2"] = c; sp[i]["identical"] = (c == sp[i]["counters_L5"])
        nok += sp[i]["identical"]
        if not sp[i]["identical"]:
            print("  DIFFERS:", {k: sp[i][k] for k in ("study", "k", "ch", "S", "p", "tag")}, c, sp[i]["counters_L5"])
    print(f"model check: {nok}/{len(idx)} identical", flush=True)
    return dict(checked=len(idx), identical=nok)


# ------------------------------------------------------------------ statistics
def boot(vals, fn, n=2000, seed=7):
    """Percentile 95 % bootstrap interval of fn over resampled seed indices (vals: list per seed)."""
    rng = np.random.default_rng(seed)
    m = len(vals)
    st = [fn([vals[j] for j in rng.integers(0, m, m)]) for _ in range(n)]
    st = [x for x in st if x is not None and np.isfinite(x)]
    if len(st) < 0.9 * n:
        return None
    return [float(np.percentile(st, 2.5)), float(np.percentile(st, 97.5))]


def wilson(x, n, z=1.96):
    if n == 0:
        return None
    p = x / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [float(max(0, c - h)), float(min(1, c + h))]


def mse(s):
    c = s["counters_L5"]; return c[5] / c[0] / 2 ** 24


def ber(s):
    c = s["counters_L5"]; return c[3] / c[0]


def summary_gear(sp):
    by = {}
    for s in sp:
        by.setdefault((s["ebn0"], s["S"], s["tag"]), {})[s["k"]] = s
    K = sorted({s["k"] for s in sp}); out = {}
    ratios, bers = [], []
    for eb in (12.0, 10.0, 14.0):
        for S in S_GRID:
            per_seed = [({f"fixed{p}": mse(by[(eb, S, f"fixed{p}")][k]) for p in range(6, 12)} | {"G4": mse(by[(eb, S, "G4")][k])},
                         {f"fixed{p}": ber(by[(eb, S, f"fixed{p}")][k]) for p in range(6, 12)} | {"G4": ber(by[(eb, S, "G4")][k])})
                        for k in K]

            def r_mse(v):
                m = {t: np.mean([x[0][t] for x in v]) for t in v[0][0]}
                return m["G4"] / min(m[f"fixed{p}"] for p in range(6, 12))

            def r_ber(v):
                m = {t: np.mean([x[1][t] for x in v]) for t in v[0][1]}
                best = min(range(6, 12), key=lambda p: np.mean([x[0][f"fixed{p}"] for x in v]))
                return m["G4"] / m[f"fixed{best}"] if m[f"fixed{best}"] > 0 else None
            rm, rb = r_mse(per_seed), r_ber(per_seed)
            out[f"{eb:g}dB_S{S}"] = dict(mse_ratio=float(rm), mse_ratio_ci=boot(per_seed, r_mse), ber_ratio=rb,
                                         ber_ratio_ci=boot(per_seed, r_ber), best_fixed_p=int(min(range(6, 12), key=lambda p: np.mean([x[0][f"fixed{p}"] for x in per_seed]))))
            ratios.append(rm)
            if eb == 12.0 and S is not None and rb is not None:
                bers.append((S, rb))
    out["overall"] = dict(seeds=len(K), mse_ratio_median=float(np.median(ratios)), mse_ratio_max=float(max(ratios)),
                          ber_ratio_12dB_moving={str(S): float(r) for S, r in bers})
    return out


def nu_star(tab, p):
    js, jp = tab.get((p, 1000)), tab.get((10, 1))
    if js is None or jp is None or jp - js <= 0.1 * js:
        return None
    rho = [(tab[(p, S)] - js) / (jp - js) for S in S_LIST]
    nus = [1 / (152 * S) for S in S_LIST]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None


def summary_sea(sp):
    A = [s for s in sp if s["part"] == "A"]
    per = {}                                                     # per[ch][k] = {(p, S): mse}
    for s in A:
        per.setdefault(s["ch"], {}).setdefault(s["k"], {})[(s["p"], s["S"])] = mse(s)
    K = sorted(per["tri"])
    tabs = {ch: [per[ch][k] for k in K] for ch in CH}

    def mean_tab(v):
        return {key: float(np.mean([t[key] for t in v])) for key in v[0]}
    out = {"rating": {}, "gear": {}}
    rng = np.random.default_rng(11)
    for p in (8, 10):
        nut = nu_star(mean_tab(tabs["tri"]), p)
        for ch in CH:
            ns = nu_star(mean_tab(tabs[ch]), p)
            boots = []
            for _ in range(2000):
                a = nu_star(mean_tab([tabs[ch][j] for j in rng.integers(0, len(K), len(K))]), p)
                t = nu_star(mean_tab([tabs["tri"][j] for j in rng.integers(0, len(K), len(K))]), p)
                if a and t:
                    boots.append(a / t)
            out["rating"].setdefault(ch, {})[f"p{p}"] = dict(
                nu_star=ns, ratio_to_tri=(ns / nut) if ns and nut else None,
                ratio_ci=[float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))] if len(boots) > 1800 else None)
    B = {}
    for s in sp:
        if s["part"] == "B" or (s["tag"] in ("fixed6", "fixed8", "fixed10") and s["S"] in S_GEAR and s["k"] < 10):
            B.setdefault((s["ch"], s["S"], s["tag"]), {})[s["k"]] = mse(s)
    rat = []
    for ch in CH:
        for S in S_GEAR:
            ks = sorted(B[(ch, S, "G4")])
            fx = {p: np.mean([B[(ch, S, f"fixed{p}")][k] for k in ks]) for p in range(6, 12)}
            g = np.mean([B[(ch, S, "G4")][k] for k in ks])
            vals = [({p: B[(ch, S, f"fixed{p}")][k] for p in range(6, 12)}, B[(ch, S, "G4")][k]) for k in ks]
            r = g / min(fx.values())
            out["gear"][f"{ch}_S{S}"] = dict(over_best=float(r), over_best_ci=boot(
                vals, lambda v: np.mean([x[1] for x in v]) / min(np.mean([x[0][p] for x in v]) for p in range(6, 12))),
                over_fixed6=float(g / fx[6]))
            rat.append(r)
    out["gear_overall"] = dict(seeds=10, median=float(np.median(rat)), max=float(max(rat)))
    out["seeds_rating"] = len(K)
    return out


def summary_dd(sp):
    by = {}
    for s in sp:
        by.setdefault((s["ebn0"], s["S"], s["p"], s["tag"]), {})[s["k"]] = ber(s)
    out = {}
    for (eb, S, p, tag), d in sorted(by.items(), key=lambda x: str(x[0])):
        sup = by[(eb, S, p, "supervised")]
        ks = sorted(d)
        lost = [d[k] > max(0.01, 10 * sup[k]) for k in ks]           # lost lock: 10 x the supervised BER and above 1 %
        out[f"{eb:g}dB_S{S}_mu{p}_{tag}"] = dict(ber_mean=float(np.mean([d[k] for k in ks])), ber_over_sup=(
            float(np.mean([d[k] for k in ks]) / np.mean([sup[k] for k in ks])) if np.mean([sup[k] for k in ks]) > 0 else None),
            lost=int(sum(lost)), n=len(ks), lost_ci=wilson(sum(lost), len(ks)))
    def agg(p, tag, ebs):
        L = [v for k, v in out.items() if k.endswith(f"_mu{p}_{tag}") and float(k.split("dB")[0]) in ebs]
        x = sum(v["lost"] for v in L); n = sum(v["n"] for v in L)
        worst = max((v["ber_over_sup"] or 0) for v in L if v["lost"] == 0) if any(v["lost"] == 0 for v in L) else None
        return dict(lost=x, n=n, lost_ci=wilson(x, n), worst_ber_over_sup_without_loss=worst)
    out["rule"] = {"mu8_none_2to14dB": agg(8, "none", (2, 4, 6, 8, 10, 12, 14)),
                   "mu6_none_2to14dB": agg(6, "none", (2, 4, 6, 8, 10, 12, 14)),
                   "mu6_K64_6to14dB": agg(6, "K64", (6, 8, 10, 12, 14)),
                   "mu6_K16_6to14dB": agg(6, "K16", (6, 8, 10, 12, 14)),
                   "mu6_K16_2to4dB": agg(6, "K16", (2, 4))}
    return out


def summary_level(sp):
    by = {}
    for s in sp:
        by.setdefault((s["level_db"], s["tag"], s["p"]), []).append((ber(s), mse(s)))
    out = {}
    for (g, tag, p), v in sorted(by.items()):
        b = [x[0] for x in v]
        out[f"{g}|{tag}|{p}"] = dict(ber_mean=float(np.mean(b)), ber_min=float(min(b)), ber_max=float(max(b)),
                                     mse_mean=float(np.mean([x[1] for x in v])), seeds=len(v))
    return out


SUMMARY = dict(gear=summary_gear, sea=summary_sea, dd=summary_dd, level=summary_level)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("study", choices=["gear", "sea", "dd", "level", "summary"])
    ap.add_argument("--port"); ap.add_argument("--check-frac", type=float, default=0.03)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))   # 16 ran out of memory
    ap.add_argument("--resume", action="store_true", help="reuse saved board runs (e.g. after a power cut); only re-check")
    a = ap.parse_args()
    todo = ["gear", "sea", "dd", "level"] if a.study == "summary" else [a.study]
    for study in todo:
        path = os.path.join(RES, f"seeds_{study}.json")
        if a.study == "summary":
            if not os.path.exists(path):
                continue
            d = json.load(open(path)); sp = d["runs"]
        elif a.resume and os.path.exists(path) and all("counters_L5" in s for s in json.load(open(path))["runs"]):
            d = json.load(open(path)); sp = d["runs"]                # board runs already saved: only the model check
            print(f"{study}: resuming with {len(sp)} saved board runs", flush=True)
            d["model_check"] = check_subset(sp, a.check_frac, a.workers)
        else:
            sp = specs(study)
            print(f"{study}: {len(sp)} runs", flush=True)
            t0 = time.time()
            ident = run_board(study, sp, a.port)
            d = dict(level="L5 measured on the Boolean Board (bitstream v5); a random subset re-run on the L2 model",
                     ident=ident, study=study, n_t=NT, payload_seed=PAY_SEED,
                     seeds="k = 0.. : noise seed 3000 + k, sea seed 1 + k", board_seconds=round(time.time() - t0),
                     symbols=int(sum(s["counters_L5"][0] for s in sp)), runs=sp, date=time.strftime("%Y-%m-%d %H:%M"))
            json.dump(d, open(path, "w"), indent=0, default=lambda x: x.item() if isinstance(x, np.generic) else str(x))
            d["model_check"] = check_subset(sp, a.check_frac, a.workers)
        d["summary"] = SUMMARY[study](sp)
        json.dump(d, open(path, "w"), indent=0, default=lambda x: x.item() if isinstance(x, np.generic) else str(x))
        print(json.dumps(d["summary"] if study != "dd" else d["summary"]["rule"], indent=1, default=str)[:6000])
        print("written", path, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
