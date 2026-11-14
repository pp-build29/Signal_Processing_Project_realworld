# speed_rating.py -- application milestone M1: "the step size is a speed rating".
# A real link (carrier f_c, platform speed v, symbol rate R_s, propagation speed c) is mapped onto the board's variation rate S,
# every FPGA step size mu = 2^-p is rated against the measured tracking boundary S*_MSE, and the scenario is then run through
# the receivers -- on the bit-true model (L2, PC only) or on the Boolean Board (L5, --board, every counter checked against L2).
#
#   python speed_rating.py rate                          rating table for the presets (instant, no simulation)
#   python speed_rating.py rate --fc 12e3 --speed 1.5 --rs 2000 --medium water     your own scenario
#   python speed_rating.py rate --fd 0.5 --rs 2400       Doppler (spread) given directly
#   python speed_rating.py measure                       BER/MSE of R1/R2/R3 for every preset and mu (L2), JSON + figure
#   python speed_rating.py measure --board               the same runs on the board (L5), each checked against L2
#   python speed_rating.py audio --preset uw_drifter     a voice clip through the model at that preset for several mu (wav files)
#   python speed_rating.py plot [--report]               figure from the saved JSON (--report: final_report/figs/speedrating.pdf)
# Options: --ebn0 12|14|16 (the S* column used for the rating; default 12), --n-eval, --workers, --p 6 8 10, --port COMx
#
# Mapping (as in final_report/s_applications.tex): f_D = v f_c / c, nu = f_D / R_s, and one full period of the primary triangle
# trajectory (152 S symbols) is taken as one fading cycle, so S = 1 / (152 nu).  S* = S*_MSE of the L1 final sweep (primary
# channel, tab:sstar): the fastest grid rate at which R3's tracking loss is still below one half.  The triangle is a deterministic
# one-tap stand-in for random fading, so every rating is an order-of-magnitude statement, not a predicted speed.
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

OUT = os.path.join(HERE, "results", "application")
FIGS = os.path.join(HERE, "..", "..", "final_report", "figs")
BUILD = dict(B_MUL=12, B_ACC=16, RND=1)            # default bitstream top_boolean_m12_a16_r1 (the board build is read with --board)
C_LO, C_HI, N_T = 40, 116, 30000                  # primary channel, training length as in run_board.py
NOISE_SEED, PAY_SEED = 2000, 777                  # as in run_board.py sweep
PERIOD = 152                                      # symbols per counter step x steps per triangle period = 152 S
MEDIUM = {"water": 1500.0, "air": 343.0, "radio": 3e8}

# S*_MSE, primary channel (L1 final sweep, final_report/s4_results_p1p4.tex tab:sstar), by Eb/N0 and p (mu = 2^-p).
# mu = 2^-5 is left out: its tracking loss is undefined at 12-14 dB.
SSTAR = {12: {6: 14, 7: 20, 8: 28, 9: 56, 10: 112, 11: 160},
         14: {6: 14, 7: 20, 8: 28, 9: 56, 10: 112, 11: 224},
         16: {6: 10, 7: 20, 8: 28, 9: 56, 10: 112, 11: 224}}

# key, label, f_c (Hz), v (m/s), R_s (symbol/s), medium, f_D given directly (Hz) -- textbook operating points, not measurements
PRESETS = [
    ("uw_moored",   "Underwater: moored sensor swaying, 0.05 m/s",  12e3, 0.05,       2000,    "water", None),
    ("uw_drifter",  "Underwater: drifting buoy, 0.1 m/s",           12e3, 0.10,       2000,    "water", None),
    ("uw_diver",    "Underwater: diver, 0.5 m/s",                   12e3, 0.50,       2000,    "water", None),
    ("uw_auv",      "Underwater: autonomous vehicle (AUV), 1.5 m/s", 12e3, 1.50,      2000,    "water", None),
    ("hf_skywave",  "HF skywave modem, Doppler spread 0.5 Hz",      None, None,       2400,    "radio", 0.5),
    ("pedestrian",  "Cellular 900 MHz, pedestrian 5 km/h",          9e8,  5 / 3.6,    270.8e3, "radio", None),
    ("car_city",    "Vehicular 2 GHz, city 50 km/h",                2e9,  50 / 3.6,   1e6,     "radio", None),
    ("car_highway", "Vehicular 2 GHz, highway 120 km/h",            2e9,  120 / 3.6,  1e6,     "radio", None),
    ("rail_hsr",    "High-speed rail 900 MHz, 300 km/h",            9e8,  300 / 3.6,  270.8e3, "radio", None),
]
SHORT = {"uw_moored": "moored\nsensor", "uw_drifter": "drifting\nbuoy", "uw_diver": "diver", "uw_auv": "AUV",
         "hf_skywave": "HF\nskywave", "pedestrian": "pedes-\ntrian", "car_city": "car\ncity", "car_highway": "car\nhighway",
         "rail_hsr": "high-speed\nrail"}


# ---------------------------------------------------------------------------------------------------------------- rating
def scenario(key, label, fc, v, rs, medium, fd=None):
    c = MEDIUM[medium]
    fd = fd if fd is not None else v * fc / c
    nu = fd / rs
    s_exact = 1.0 / (PERIOD * nu)
    return dict(key=key, label=label, fc=fc, v=v, rs=rs, medium=medium, c=c, fd=fd, nu=nu, S_exact=s_exact,
                S=int(min(65535, max(1, round(s_exact)))), beyond_emulator=s_exact < 1.0)


def rate(sc, ebn0):
    """Rate every FPGA step size for this scenario. margin = S / S*: > 1 means the channel changes slower than the limit."""
    rows = []
    for p, sstar in SSTAR[ebn0].items():
        nu_star = 1.0 / (PERIOD * sstar)
        fd_max = nu_star * sc["rs"]
        row = dict(p=p, S_star=sstar, margin=sc["S_exact"] / sstar, tracks=sc["S_exact"] >= sstar, fd_max=fd_max)
        if sc["fc"] is not None:
            row["v_max"] = fd_max * sc["c"] / sc["fc"]           # m/s: speed at which this scenario reaches the limit
        rows.append(row)
    ok = [r["p"] for r in rows if r["tracks"]]
    rec = max(ok) if ok else None          # the smallest mu that still tracks: least gradient noise among the passing ones
    return rows, rec


def fmt_speed(v, medium):
    return f"{v:.3g} m/s" if medium in ("water", "air") else f"{3.6 * v:.3g} km/h"


def print_rating(sc, rows, rec, ebn0):
    print(f"\n{sc['label']}")
    print(f"  f_D = {sc['fd']:.3g} Hz, nu = f_D T_s = {sc['nu']:.3g} cycles/symbol -> S = 1/(152 nu) = {sc['S_exact']:.3g}"
          + ("   (faster than S = 1, the emulator's fastest setting)" if sc["beyond_emulator"] else f" (run at S = {sc['S']})"))
    for r in rows:
        lim = (f"rated up to {fmt_speed(r['v_max'], sc['medium'])}" if "v_max" in r else f"rated up to f_D = {r['fd_max']:.3g} Hz")
        mark = "tracks " if r["tracks"] else "LOSES  "
        print(f"    mu = 2^-{r['p']:<2}  S* = {r['S_star']:>3}  margin S/S* = {r['margin']:7.3g}  {mark} {lim}"
              + ("   <- recommended" if r["p"] == rec else ""))
    if rec is None:
        print(f"  -> beyond plain LMS at every FPGA step size ({ebn0:g} dB): needs faster adaptation, not a different mu")
    else:
        print(f"  -> use mu = 2^-{rec} (the smallest step size that still tracks at {ebn0:g} dB)")


# ------------------------------------------------------------------------------------------------------------- measuring
def n_eval_for(S, n_eval):
    per = PERIOD * S
    return max(1, round(n_eval / per)) * per        # whole triangle periods, as in run_board.py sweep


def model_job(args):
    """One L2 run (in a worker process). Returns the counters [n, e1, e2, e3, sse2, sse3, stalls, updates]."""
    p, S, ebn0, ne, build = args
    import l2_ref as R
    states = R.ff.lfsr_start_values(NOISE_SEED + 500000)
    sq = R.ff.sigma_q_from_ebn0(ebn0)
    t0 = time.time()
    _, _, cnt = R.chain(N_T + ne, N_T, build["B_ACC"], build["B_MUL"], build["RND"], p, S, C_LO, C_HI, sq, states,
                        R.payload_bits(ne, PAY_SEED))
    return cnt, time.time() - t0


def metrics(cnt):
    n, e1, e2, e3, s2, s3 = cnt[:6]
    return dict(n_eval=n, err=[e1, e2, e3], ber=[e1 / n, e2 / n, e3 / n], mse=[s2 / n / 2 ** 24, s3 / n / 2 ** 24])


def cmd_measure(a):
    scs = [scenario(*p) for p in PRESETS]
    ps = sorted(set(a.p))
    build, board = dict(BUILD), None
    if a.board:
        from run_board import Board, find_port
        board = Board(a.port or find_port())
        ident = board.ident()
        print("board:", ident)
        build = {k: ident[k] for k in ("B_MUL", "B_ACC", "RND")}
    jobs = [(sc["key"], p, sc["S"], n_eval_for(sc["S"], a.n_eval)) for sc in scs for p in ps]
    saved = os.path.join(OUT, f"speed_rating_L2_{a.ebn0:g}dB.json")
    l2 = None
    if board is not None and not a.recompute_l2 and os.path.isfile(saved):
        # reuse the saved L2 counters when they are for exactly these runs (same build, Eb/N0, seeds, lengths)
        d = json.load(open(saved))
        have = {(r["scenario"]["key"], m["p"], m["S"]): m for r in d["results"] for m in r["runs"]}
        same_cfg = (d["build"] == build and d["ebn0_db"] == a.ebn0 and d["noise_seed"] == NOISE_SEED and
                    d["payload_seed"] == PAY_SEED and d["n_t"] == N_T)
        if same_cfg and all((k, p, S) in have and have[(k, p, S)]["n_eval"] == ne for (k, p, S, ne) in jobs):
            l2 = [(have[(k, p, S)]["model_L2"], have[(k, p, S)]["model_seconds"]) for (k, p, S, ne) in jobs]
            print(f"L2 model counters reused from {saved} ({len(jobs)} runs; same build, seeds and lengths)")
    if l2 is None:
        print(f"L2 model: {len(jobs)} runs of about {a.n_eval:,} symbols, {a.workers} worker processes "
              f"(about {len(jobs) * a.n_eval / 18000 / a.workers / 60:.0f} min) ...")
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            l2 = list(ex.map(model_job, [(p, S, a.ebn0, ne, build) for (_, p, S, ne) in jobs]))
        print(f"model done in {time.time() - t0:.0f} s")
    res, ok_all = [], True
    for sc in scs:
        rows, rec = rate(sc, a.ebn0)
        meas = []
        for (key, p, S, ne), (cnt, dt) in zip(jobs, l2):
            if key != sc["key"]:
                continue
            m = dict(p=p, S=S, rated_tracks=SSTAR[a.ebn0][p] <= sc["S_exact"], model_L2=cnt, model_seconds=round(dt, 1))
            src = cnt
            if board is not None:
                sq = __import__("l2_ref").ff.sigma_q_from_ebn0(a.ebn0)
                states = __import__("l2_ref").ff.lfsr_start_values(NOISE_SEED + 500000)
                rep, bdt = board.run(p, S, C_LO, C_HI, sq, N_T, N_T + ne, PAY_SEED, states)
                m["board_L5"] = rep["counters"]
                m["identical"] = rep["counters"] == cnt and rep["sym_idx"] == N_T + ne and rep["done"]
                ok_all &= m["identical"]
                src = rep["counters"]
            m.update(metrics(src))
            meas.append(m)
        res.append(dict(scenario=sc, rating=rows, recommended_p=rec, runs=meas))
        print_rating(sc, rows, rec, a.ebn0)
        for m in meas:
            tag = "" if board is None else f"  | board (L5) == model (L2): {m['identical']}"
            print(f"      measured mu = 2^-{m['p']:<2} S = {m['S']:>5}: BER R1 {m['ber'][0]:.2e}  R2 {m['ber'][1]:.2e}  "
                  f"R3 {m['ber'][2]:.2e} ({m['err'][2]} err)  MSE R3 {m['mse'][1]:.4f}{tag}")
    level = ("L5 measured on the Boolean Board, every counter checked against the L2 bit-true model" if board is not None
             else "L2 bit-true model of the board build (board counters equal it count for count, run_board.py verify)")
    out = dict(level=level, build=build, ebn0_db=a.ebn0, channel=[C_LO, C_HI], n_t=N_T, noise_seed=NOISE_SEED,
               payload_seed=PAY_SEED, n_eval_target=a.n_eval, sstar_source="S*_MSE, L1 final sweep, primary channel (tab:sstar)",
               mapping="f_D = v f_c / c, nu = f_D / R_s, S = 1 / (152 nu); order of magnitude (deterministic triangle trajectory)",
               results=res, date=time.strftime("%Y-%m-%d %H:%M"))
    if board is not None:
        out["all_identical"] = ok_all
        print("ALL IDENTICAL" if ok_all else "SOME DIFFER")
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"speed_rating_{'L5' if board is not None else 'L2'}_{a.ebn0:g}dB.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)
    print("written", path)
    plot(path, report=False)
    return 0 if ok_all else 1


# ------------------------------------------------------------------------------------------------------------------ audio
def cmd_audio(a):
    import run_payload as RP
    from scipy.io import wavfile
    sc = scenario(*next(p for p in PRESETS if p[0] == a.preset))
    rows, rec = rate(sc, a.ebn0)
    print_rating(sc, rows, rec, a.ebn0)
    if a.file:
        orig = RP.load_clip(a.file, a.max_seconds)
    else:
        fs, orig = wavfile.read(os.path.join(RP.P5, "audio", "p5", "original_8k.wav"))
        orig = orig[: int(a.max_seconds * 8000)]
    data = orig.tobytes()
    out = os.path.join(OUT, f"audio_{sc['key']}_{a.ebn0:g}dB")
    os.makedirs(out, exist_ok=True)
    wavfile.write(os.path.join(out, "original.wav"), 8000, orig)
    board, build = None, dict(BUILD)
    if a.board:
        from run_board import Board, find_port
        board = Board(a.port or find_port())
        build = board.ident()
    res = []
    for p in sorted(set(a.p)):
        t0 = time.time()
        (r1, r2, r3), cnt = RP.l2_decisions(data, build, p, sc["S"], a.ebn0, NOISE_SEED)
        row = dict(p=p, S=sc["S"], rated_tracks=SSTAR[a.ebn0][p] <= sc["S_exact"], model_L2=cnt)
        if board is not None:
            frame = RP.frame_for(len(data), p, sc["S"], a.ebn0, NOISE_SEED)
            b1, b2, b3, rep, _ = RP.stream(board, frame, data)
            row["identical"] = (b1, b2, b3) == (r1, r2, r3) and rep["counters"] == cnt
        recs = (r1, r2, r3)
        row["bit_errors"] = [RP.bit_errors(r, data) for r in recs]
        row["waveform_SNR_dB"] = [RP.snr_db(orig, r) for r in recs]
        for rx, r in zip(("R1", "R2", "R3"), recs):
            wavfile.write(os.path.join(out, f"mu2-{p}_{rx}.wav"), 8000, np.frombuffer(r, np.uint8))
        res.append(row)
        print(f"  mu = 2^-{p:<2} ({'rated to track' if row['rated_tracks'] else 'rated to lose'}): bit errors R1/R2/R3 = "
              + "/".join(map(str, row["bit_errors"])) + f" of {8 * len(data)}, waveform SNR R3 {row['waveform_SNR_dB'][2]:.1f} dB"
              + (f" | board == L2: {row['identical']}" if board is not None else "") + f"  ({time.time() - t0:.0f} s)")
    json.dump(dict(level="L5 board, checked vs L2" if board is not None else "L2 bit-true model", scenario=sc, ebn0_db=a.ebn0,
                   build={k: build[k] for k in ("B_MUL", "B_ACC", "RND")}, seconds=len(orig) / 8000, rows=res,
                   date=time.strftime("%Y-%m-%d %H:%M")),
              open(os.path.join(out, "metrics.json"), "w"), indent=1)
    print("written", out)
    return 0


# ------------------------------------------------------------------------------------------------------------------- plot
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
MU_COL = {6: "#86b6ef", 8: "#2a78d6", 10: "#184f95"}          # one hue, light -> dark with decreasing mu (an ordered quantity)
REF_COL = {"R1": "#a3a29d", "R2": "#52514e"}


def plot(path, report=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    d = json.load(open(path))
    res = sorted(d["results"], key=lambda r: r["scenario"]["nu"])
    ps = sorted({m["p"] for r in res for m in r["runs"]})
    cols = {p: MU_COL.get(p, plt.cm.Blues(0.35 + 0.5 * k / max(1, len(ps) - 1))) for k, p in enumerate(ps)}
    x = np.arange(len(res))
    fig, ax = plt.subplots(1, 2, figsize=(7.0, 2.5), facecolor=SURF)
    for k, (a_, what) in enumerate(zip(ax, ("ber", "mse"))):
        a_.set_facecolor(SURF)
        if what == "ber":                                   # controls: frozen filter and no equaliser (do not depend on mu)
            for j, rx in ((0, "R1"), (1, "R2")):
                y = [r["runs"][0]["ber"][j] for r in res]
                a_.plot(x, y, color=REF_COL[rx], lw=1.2, ls=":" if rx == "R1" else "--", zorder=1)
        for p in ps:
            ys, filled = [], []
            for r in res:
                m = next(m for m in r["runs"] if m["p"] == p)
                if what == "ber":
                    ys.append(max(m["ber"][2], 0.5 / m["n_eval"]))
                else:
                    ys.append(m["mse"][1])
                filled.append(m["rated_tracks"])
            a_.plot(x, ys, color=cols[p], lw=1.5, zorder=2)
            for xi, yi, f in zip(x, ys, filled):
                a_.plot(xi, yi, "o", ms=4.5, mfc=cols[p] if f else SURF, mec=cols[p], mew=1.3, zorder=3)
        a_.set_yscale("log")
        a_.set_xticks(x)
        a_.set_xticklabels([SHORT.get(r["scenario"]["key"], r["scenario"]["key"]) for r in res], fontsize=5.2, color=INK)
        a_.tick_params(axis="y", labelsize=5.5, colors=INK2)
        a_.tick_params(axis="x", length=0)
        a_.grid(True, axis="y", which="major", color=GRID, linewidth=0.5)
        for s in ("top", "right", "left"):
            a_.spines[s].set_visible(False)
        a_.spines["bottom"].set_color(INK2)
        a_.set_ylabel("R3 bit error rate" if what == "ber" else "R3 mean-squared error", fontsize=6, color=INK2)
        a_.set_title(("(a) bit error rate" if what == "ber" else "(b) mean-squared error") + ", slow to fast channel",
                     fontsize=6.5, color=INK, pad=3, loc="left")
        uw = [i for i, r in enumerate(res) if r["scenario"]["medium"] == "water"]
    hand = [Line2D([], [], color=cols[p], lw=1.5, marker="o", ms=4, label=f"R3, $\\mu=2^{{-{p}}}$") for p in ps]
    hand += [Line2D([], [], color=REF_COL["R2"], lw=1.2, ls="--", label="R2 frozen"),
             Line2D([], [], color=REF_COL["R1"], lw=1.2, ls=":", label="R1 none"),
             Line2D([], [], ls="", marker="o", ms=4, mfc=SURF, mec=INK2, label="rated beyond $S^\\star$")]
    fig.legend(handles=hand, loc="lower center", ncol=len(hand), fontsize=5.5, frameon=False, bbox_to_anchor=(0.5, -0.06),
               labelcolor=INK)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    lvl = "L5" if "L5" in d["level"].split()[0] else "L2"
    out = os.path.join(FIGS, "speedrating.pdf") if report else os.path.splitext(path)[0] + ".png"
    fig.savefig(out, facecolor=SURF, bbox_inches="tight", pad_inches=0.02, dpi=200)
    print(f"figure ({lvl}, {d['ebn0_db']:g} dB) ->", out)


# ------------------------------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=["rate", "measure", "audio", "plot"])
    ap.add_argument("--ebn0", type=float, default=12.0, choices=[12.0, 14.0, 16.0])
    ap.add_argument("--p", type=int, nargs="+", default=[6, 8, 10])
    ap.add_argument("--n-eval", type=int, default=2_000_000)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--board", action="store_true")
    ap.add_argument("--recompute-l2", action="store_true", help="with --board: recompute the model instead of reusing the saved L2 JSON")
    ap.add_argument("--port")
    ap.add_argument("--fc", type=float); ap.add_argument("--speed", type=float, help="m/s")
    ap.add_argument("--rs", type=float); ap.add_argument("--fd", type=float)
    ap.add_argument("--medium", choices=list(MEDIUM), default="radio")
    ap.add_argument("--preset", default="uw_drifter", choices=[p[0] for p in PRESETS])
    ap.add_argument("--file"); ap.add_argument("--max-seconds", type=float, default=10.0)
    ap.add_argument("--json"); ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    a.ebn0 = int(a.ebn0)
    if a.cmd == "rate":
        if a.rs:
            if a.fd is None and (a.fc is None or a.speed is None):
                ap.error("give --fd, or --fc and --speed (with --medium)")
            scs = [scenario("custom", "Your scenario", a.fc, a.speed, a.rs, a.medium, a.fd)]
        else:
            scs = [scenario(*p) for p in PRESETS]
        print(f"Rating against S*_MSE (L1, primary channel, {a.ebn0} dB); order of magnitude only (triangle trajectory)")
        for sc in scs:
            print_rating(sc, *rate(sc, a.ebn0), a.ebn0)
        return 0
    if a.cmd == "measure":
        return cmd_measure(a)
    if a.cmd == "audio":
        return cmd_audio(a)
    plot(a.json or os.path.join(OUT, f"speed_rating_L2_{a.ebn0}dB.json"), report=a.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
