# realsea_plot.py -- report figure and numbers of the real-sea studies (results/application/realsea_<study>.json, and the
# board replays realsea_<study>_L5.json when present):
#   final_report/figs/realsea.pdf         (a) RLS vs LMS, no fading  (b) deep fading: LMS, NLMS, AGC + LMS, RLS, board
#                                         (c) impulses: BER of the receivers  (d) an arrival beyond the filter: LMS 16/32/64, DFE
#   results/application/realsea_numbers.json   every number quoted in the text
#   results/application/realsea_summary.txt
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import collections, json, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results", "application")
REP = os.path.join(HERE, "..", "..", "final_report")
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE3 = ["#86b6ef", "#2a78d6", "#184f95"]
ORANGE, GRAY, GREEN = "#eb6834", "#a3a29d", "#2e8b57"
plt.rcParams.update({"font.size": 6, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.titlesize": 6.5, "axes.titlecolor": INK, "legend.fontsize": 5.0})


def style(a):
    a.set_facecolor(SURF)
    for s in ("top", "right"):
        a.spines[s].set_visible(False)
    a.grid(True, which="major", color=GRID, linewidth=0.5)
    a.tick_params(labelsize=5.5, length=2)


def load(study):
    d = json.load(open(os.path.join(RES, f"realsea_{study}.json")))
    l1 = collections.defaultdict(list); l2 = collections.defaultdict(list)
    for r in d["runs"]:
        for x in r["L1"]:
            l1[(r["cond"], r["S"], x["rx"], x["par"])].append((x["mse"], x["ber"]))
        for x in r["L2"]:
            l2[(r["cond"], r["S"], x["tag"])].append((x["mse3"], x["ber3"]))
    def mean(v):
        if any(m is None for m, _ in v):
            return None                                   # unstable for at least one seed
        return float(np.mean([m for m, _ in v])), float(np.mean([b for _, b in v]))
    L1 = {k: mean(v) for k, v in l1.items()}
    L2 = {k: mean(v) for k, v in l2.items()}
    return d, L1, L2


def env1(L1, cond, S, rx):
    """Best setting of one L1 receiver: (par, mse, ber)."""
    c = [(k[3], v) for k, v in L1.items() if k[0] == cond and k[1] == S and k[2] == rx and v is not None]
    par, v = min(c, key=lambda t: t[1][0])
    return par, v[0], v[1]


def env2(L2, cond, S, prefix):
    """Best fixed step of the board's receiver (tags p6..p11 or NLMS-p6..): (tag, mse, ber)."""
    c = [(k[2], v) for k, v in L2.items() if k[0] == cond and k[1] == S and k[2].startswith(prefix) and v is not None
         and k[2][len(prefix):].isdigit()]
    tag, v = min(c, key=lambda t: t[1][0])
    return tag, v[0], v[1]


def nu(S):
    return 1 / (152 * S)


def nu_star(curve, plat):
    """Proxy boundary of an envelope curve {S: mse} (rho~ = 0.5; J_slow = curve at S = 1000)."""
    js = curve[1000]
    Ss = sorted([S for S in curve if S is not None], reverse=True)
    rho = [(curve[S] - js) / (plat - js) for S in Ss]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nu(Ss[i])) + f * (np.log(nu(Ss[i + 1])) - np.log(nu(Ss[i])))))
    return None


def board(study):
    p = os.path.join(RES, f"realsea_{study}_L5.json")
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    return dict(n=len(d["runs"]), ok=sum(r["identical"] for r in d["runs"]), symbols=d["symbols"], all=d["all_identical"])


def main():
    N = {}; lines = []
    fig = plt.figure(figsize=(7.0, 2.3), facecolor=SURF)
    gs = fig.add_gridspec(1, 4, wspace=0.45, left=0.07, right=0.99, top=0.86, bottom=0.2)
    ax = [fig.add_subplot(gs[0, i]) for i in range(4)]
    for a in ax:
        style(a)

    # ---- fading study: (a) RLS vs LMS without fading, (b) deep fading
    d, L1, L2 = load("fading")
    Smov = [S for S in d["S"] if S is not None]
    plat = L1[("none", 1, "LMS16", 12)][0]
    curves = {}
    for cond in ("none", "rayleigh"):
        for rx in ("LMS16", "NLMS16", "AGC+LMS16", "RLS16"):
            curves[(cond, rx)] = {S: env1(L1, cond, S, rx)[1] for S in d["S"]}
        curves[(cond, "HW")] = {S: env2(L2, cond, S, "p")[1] for S in d["S"]}
        curves[(cond, "G4")] = {S: L2[(cond, S, "G4")][0] for S in d["S"]}
        curves[(cond, "G4+NLMS")] = {S: L2[(cond, S, "G4+NLMS")][0] for S in d["S"]}
    a = ax[0]
    for rx, col, ls, lab in (("LMS16", BLUE3[1], "-", "LMS (best $\\mu$)"), ("RLS16", ORANGE, "-", "RLS (best $\\lambda$)"),
                             ("HW", GRAY, ":", "board LMS (L2)")):
        c = curves[("none", rx)]
        a.plot([nu(S) for S in Smov], [c[S] for S in Smov], color=col, ls=ls, lw=1.3, marker="o", ms=2.4)
    a.set_xscale("log"); a.set_xlabel("$\\nu$ (cycles per symbol)"); a.set_ylabel("best MSE")
    a.set_title("(a) RLS against LMS, no fading", loc="left")
    a.legend(handles=[Line2D([], [], color=c, ls=l, lw=1.3, marker="o", ms=2.4, label=t) for c, l, t in
                      ((BLUE3[1], "-", "LMS (best $\\mu$)"), (ORANGE, "-", "RLS (best $\\lambda$)"), (GRAY, ":", "board LMS, bit-true"))],
             frameon=False, loc="upper left")
    for rx in ("LMS16", "RLS16"):
        N[f"nustar{rx[:3]}"] = nu_star(curves[("none", rx)], plat)
    N["rlsratio"] = N["nustarRLS"] / N["nustarLMS"] if N["nustarRLS"] and N["nustarLMS"] else None
    for S in (1000, 112, 28, 5, 1):
        N[f"rlsgainS{S}"] = curves[("none", "RLS16")][S] / curves[("none", "LMS16")][S]
    a = ax[1]
    for rx, col, ls, lab in (("LMS16", BLUE3[1], "-", "LMS"), ("NLMS16", BLUE3[2], "--", "NLMS"),
                             ("AGC+LMS16", GREEN, "-.", "AGC + LMS"), ("RLS16", ORANGE, "-", "RLS"),
                             ("G4", GRAY, ":", "board G4 (L2)"), ("G4+NLMS", INK2, ":", "board G4 + NLMS (L2)")):
        c = curves[("rayleigh", rx)]
        a.plot([nu(S) for S in Smov], [c[S] for S in Smov], color=col, ls=ls, lw=1.2, marker="o", ms=2.2, label=lab)
    c0 = curves[("none", "LMS16")]
    a.plot([nu(S) for S in Smov], [c0[S] for S in Smov], color=BLUE3[0], lw=0.9, label="LMS, no fading")
    a.set_xscale("log"); a.set_yscale("log"); a.set_xlabel("$\\nu$ (cycles per symbol)"); a.set_ylim(0.03, 20)
    a.set_title("(b) Rayleigh fading of the power", loc="left")
    a.legend(frameon=False, loc="upper left", ncol=2, fontsize=4.4, columnspacing=0.8)
    for S in (1000, 112, 28, 5):
        base = curves[("rayleigh", "LMS16")][S]
        N[f"fadeLMSoverNoneS{S}"] = base / curves[("none", "LMS16")][S]
        for rx in ("NLMS16", "AGC+LMS16", "RLS16"):
            N[f"fade{rx.replace('+', '').replace('16', '')}overLMSS{S}"] = curves[("rayleigh", rx)][S] / base
        N[f"fadeGfourNLMSoverGfourS{S}"] = curves[("rayleigh", "G4+NLMS")][S] / curves[("rayleigh", "G4")][S]
        N[f"fadeNLMSoverLMSnoneS{S}"] = curves[("none", "NLMS16")][S] / curves[("none", "LMS16")][S]
        N[f"fadeHWberS{S}"] = env2(L2, "rayleigh", S, "p")[2]
        N[f"noneHWberS{S}"] = env2(L2, "none", S, "p")[2]
        N[f"fadeGfourOverBestS{S}"] = curves[("rayleigh", "G4")][S] / curves[("rayleigh", "HW")][S]
        N[f"fadeHWoverLone{S}"] = curves[("rayleigh", "HW")][S] / base
    lines.append("fading: " + json.dumps({k: v for k, v in N.items() if k.startswith(("fade", "none", "nustar", "rls"))}, indent=0))

    # ---- impulses (c): BER at S = 28
    d, L1, L2 = load("impulse")
    conds = list(d["conds"])
    S0 = 28
    rows = [("board LMS (L2)", lambda c: env2(L2, c, S0, "p")[2], GRAY),
            ("board G4 (L2)", lambda c: L2[(c, S0, "G4")][1], INK2),
            ("LMS", lambda c: env1(L1, c, S0, "LMS16")[2], BLUE3[1]),
            ("clipped error", lambda c: env1(L1, c, S0, "LMS16-clip")[2], ORANGE),
            ("blanking", lambda c: env1(L1, c, S0, "LMS16-blank")[2], GREEN)]
    a = ax[2]
    w = 0.16
    for j, (lab, f, col) in enumerate(rows):
        a.bar(np.arange(len(conds)) + (j - 2) * w, [f(c) * 1e4 for c in conds], w * 0.9, color=col, label=lab)
    a.set_yscale("log"); a.set_xticks(range(len(conds)))
    a.set_xticklabels(["none" if c == "none" else c.replace("_x", "\n$\\times$") for c in conds], fontsize=5)
    a.set_ylabel("BER $\\times10^{4}$ ($S=28$)"); a.set_title("(c) impulses: rate, size", loc="left"); a.set_ylim(top=1e3)
    a.legend(frameon=False, loc="upper left")
    for c in conds:
        k = c.replace("-", "m").replace("_x", "x").replace(".", "")
        for lab, f, _ in rows:
            N[f"imp{k}{lab.split()[0].replace('(', '')[:5]}{'Gfour' if 'G4' in lab else ''}"] = f(c)
        N[f"imp{k}GfourOverBest"] = L2[(c, S0, "G4")][0] / env2(L2, c, S0, "p")[1]
        N[f"imp{k}bestp"] = int(env2(L2, c, S0, "p")[0][1:])
    lines.append("impulse: " + json.dumps({k: v for k, v in N.items() if k.startswith("imp")}, indent=0))

    # ---- multipath (d): BER envelope against nu for each receiver, arrival d24 h0.5
    d, L1, L2 = load("multipath")
    Smov = [S for S in d["S"] if S is not None]
    a = ax[3]
    cm = "d24_h0.5"
    for lab, f, col, ls in (("board LMS, 16 taps (L2)", lambda S: env2(L2, cm, S, "p")[2], GRAY, ":"),
                            ("LMS, 16 taps", lambda S: env1(L1, cm, S, "LMS16")[2], BLUE3[0], "-"),
                            ("LMS, 32 taps", lambda S: env1(L1, cm, S, "LMS32")[2], BLUE3[1], "-"),
                            ("LMS, 64 taps", lambda S: env1(L1, cm, S, "LMS64")[2], BLUE3[2], "-"),
                            ("DFE 16 + 64", lambda S: env1(L1, cm, S, "DFE16+64")[2], ORANGE, "-"),
                            ("LMS 16, no extra arrival", lambda S: env1(L1, "none", S, "LMS16")[2], GREEN, "--")):
        ys = [f(S) * 1e4 for S in Smov]
        a.plot([nu(S) for S in Smov], [y if y > 0 else np.nan for y in ys], color=col, ls=ls, lw=1.2, marker="o", ms=2.2,
               label=lab)
        z = [nu(S) for S, y in zip(Smov, ys) if y == 0]
        if z:                                              # no error at all in 3 x 10^6 symbols: drawn on the axis
            a.plot(z, [3e-3] * len(z), ls="none", marker="v", ms=3, color=col, clip_on=False)
    a.set_xscale("log"); a.set_yscale("log"); a.set_xlabel("$\\nu$ (cycles per symbol)"); a.set_ylabel("BER $\\times10^{4}$")
    a.set_ylim(3e-3, 3e7); a.set_yticks([1e-2, 1e-1, 1, 10, 100, 1000, 1e4])
    a.text(1.2e-5, 1e-2, "DFE: no errors ($\\blacktriangledown$ on the axis)", fontsize=4.6, color=ORANGE)
    a.set_title("(d) echo 24 late, gain 0.5", loc="left")
    a.legend(frameon=False, loc="upper left", ncol=1, fontsize=4.3)
    for c in d["conds"]:
        k = c.replace("_h", "h").replace(".", "")
        for S in (None, 1000, 28, 5):
            sk = "static" if S is None else f"S{S}"
            for rx in ("LMS16", "LMS32", "LMS64", "DFE16+64"):
                N[f"mp{k}{rx.replace('+', '').replace('16', 'a').replace('32', 'b').replace('64', 'c')}{sk}"] = env1(L1, c, S, rx)[2]
            N[f"mp{k}HW{sk}"] = env2(L2, c, S, "p")[2]
            N[f"mp{k}HWmse{sk}"] = env2(L2, c, S, "p")[1]
    lines.append("multipath: " + json.dumps({k: v for k, v in N.items() if k.startswith("mp")}, indent=0))

    fig.savefig(os.path.join(REP, "figs", "realsea.pdf"), facecolor=SURF)
    fig.savefig(os.path.join(RES, "realsea.png"), dpi=200, facecolor=SURF)

    for st in ("fading", "impulse", "multipath"):
        bd = board(st)
        if bd:
            N[f"board{st}n"] = bd["n"]; N[f"board{st}ok"] = bd["ok"]; N[f"board{st}sym"] = bd["symbols"]
    lines.append("board: " + json.dumps({k: v for k, v in N.items() if k.startswith("board")}))
    json.dump({k: v for k, v in N.items()}, open(os.path.join(RES, "realsea_numbers.json"), "w"), indent=0)
    open(os.path.join(RES, "realsea_summary.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
