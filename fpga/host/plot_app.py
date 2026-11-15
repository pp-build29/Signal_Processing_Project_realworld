# plot_app.py -- report figure and tables of the application extension (all from results/application/*_L2.json):
#   final_report/figs/app_ext.pdf     (a) gearbox vs best fixed mu, (b) speed profile, (c) triangle vs random fading,
#                                     (d) decision-directed BER against pilot spacing
#   final_report/tab_speedrating.tex  M1 table (rating from S*, measured best mu, BER)
#   final_report/app_numbers.tex      macros with the numbers quoted in the text (so text and data cannot drift apart)
# Level L2 (bit-true model of the m12_a16_r1 build).  Responsible member: Gautam Garg (review, verification, viva)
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
BLUE3 = ["#86b6ef", "#2a78d6", "#184f95"]          # one hue, light -> dark (ordered: SNR or mu)
ORANGE, GRAY = "#eb6834", "#a3a29d"
plt.rcParams.update({"font.size": 8.5, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.titlesize": 9.5, "axes.titlecolor": INK, "legend.fontsize": 7.5})


def load(name):
    return json.load(open(os.path.join(RES, f"{name}_L2.json")))


def style(a):
    a.set_facecolor(SURF)
    for s in ("top", "right"):
        a.spines[s].set_visible(False)
    a.grid(True, which="major", color=GRID, linewidth=0.5)
    a.tick_params(labelsize=5.5, length=2)


def by(runs, key):
    t = collections.defaultdict(dict)
    for r in runs:
        k1, k2 = key(r["spec"])
        t[k1][k2] = r
    return t


NUM = {}


def gear_panel(a):
    d = load("gear")
    S_order = [1000, 224, 112, 56, 28, 14, 5, 2, 1]
    x = np.arange(len(S_order))
    worst = {}
    for j, eb in enumerate((10.0, 12.0, 14.0)):
        t = by([r for r in d["runs"] if r["spec"]["ebn0"] == eb], lambda s: (s["traj"]["S"], s["tag"]))
        for g, col, ls in (("G4", BLUE3[j], "-"), ("G1", ORANGE, "--")):
            if g == "G1" and eb != 12.0:
                continue
            y = [t[S][g]["mse"][1] / min(t[S][f"fixed{p}"]["mse"][1] for p in range(6, 12)) for S in S_order]
            a.plot(x, y, color=col, lw=1.4, ls=ls, marker="o", ms=2.8, zorder=3 if g == "G4" else 2)
            worst[(g, eb)] = (max(y), float(np.median(y)))
    a.axhline(1, color=INK2, lw=0.6)
    a.set_xticks(x); a.set_xticklabels([str(s) for s in S_order], rotation=0, fontsize=7.5)
    a.set_xlabel("variation rate $S$ (slow $\\rightarrow$ fast)")
    a.set_ylabel("R3 MSE / best fixed-$\\mu$ MSE")
    a.set_title("(a) gearbox vs best fixed $\\mu$", loc="left")
    a.legend(handles=[Line2D([], [], color=BLUE3[j], lw=1.4, marker="o", ms=2.8, label=f"G4 (P&O), {eb:g} dB")
                      for j, eb in enumerate((10.0, 12.0, 14.0))] +
                     [Line2D([], [], color=ORANGE, lw=1.4, ls="--", marker="o", ms=2.8, label="G1 (threshold), 12 dB")],
             frameon=False, loc="upper left", ncol=2)
    a.set_ylim(0.97, 1.45)
    NUM["GfourWorst"] = max(v[0] for k, v in worst.items() if k[0] == "G4")
    NUM["GfourMedian"] = float(np.median([v[1] for k, v in worst.items() if k[0] == "G4"]))
    NUM["GoneWorst"] = worst[("G1", 12.0)][0]
    t12 = by([r for r in d["runs"] if r["spec"]["ebn0"] == 12.0], lambda s: (s["traj"]["S"], s["tag"]))
    NUM["GoneBERSone"] = t12[1]["G1"]["ber"][2]; NUM["GfourBERSone"] = t12[1]["G4"]["ber"][2]
    NUM["BestBERSone"] = min(t12[1][f"fixed{p}"]["ber"][2] for p in range(6, 12))
    NUM["BestPSone"] = min(range(6, 12), key=lambda p: t12[1][f"fixed{p}"]["mse"][1])


def profile_panel(a_mse, a_p):
    d = load("profile")
    t = {r["spec"]["tag"]: r for r in d["runs"]}
    W = t["G4"]["win"]
    segs = d["profile"]
    bounds = np.cumsum([0] + [s[1] for s in segs[:-1]]) / 1e6
    for tag, col, ls in (("fixed6", GRAY, ":"), ("fixed10", GRAY, "--"), ("G4", BLUE3[1], "-")):
        y = np.array(t[tag]["win_mse"])
        k = 4                                                           # smooth over 4 windows (32768 symbols)
        ys = np.convolve(y, np.ones(k) / k, mode="valid")
        xs = (np.arange(len(ys)) + k / 2) * W / 1e6
        a_mse.plot(xs, ys, color=col, lw=1.1 if tag != "G4" else 1.4, ls=ls)
    for b in bounds[1:]:
        for a_ in (a_mse, a_p):
            a_.axvline(b, color=GRID, lw=0.8)
    for i, (S, n) in enumerate(segs):
        lo = bounds[i]; hi = bounds[i + 1] if i + 1 < len(bounds) else 1.5
        a_mse.text((lo + hi) / 2, 0.985, str(S), transform=a_mse.get_xaxis_transform(), ha="center", va="top",
                   fontsize=7.5, color=INK)
    a_mse.set_ylabel("R3 MSE")
    a_mse.set_title("(b) speed profile", loc="left")
    a_mse.set_ylim(top=a_mse.get_ylim()[1] * 1.12)
    # line styles are given in the caption (no room for a legend): G4 solid blue, fixed 2^-6 dotted, fixed 2^-10 dashed
    pt = np.array(t["G4"]["p_trace"]); K = t["G4"]["spec"]["rx"]["g_K"]
    a_p.step(np.arange(1, len(pt) + 1) * K / 1e6, pt, where="pre", color=BLUE3[1], lw=1.0)
    a_p.set_ylim(11.5, 5.5); a_p.set_yticks([6, 8, 10])
    a_p.set_yticklabels(["$2^{-6}$", "$2^{-8}$", "$2^{-10}$"])
    a_p.set_ylabel("$\\mu$ (G4)")
    a_p.set_xlabel("tracking symbols (millions)")
    a_mse.tick_params(labelbottom=False)
    for tag in ("fixed6", "fixed8", "fixed10", "G4", "G1"):
        NUM[f"Prof{tag.replace('6', 'Six').replace('8', 'Eight').replace('10', 'Ten').replace('G4', 'Gfour').replace('G1', 'Gone')}"] = t[tag]["mse"][1]


def rho_tilde(tab, p, S_list):
    """Proxy tracking loss: (J(S) - J(slowest S)) / (J_plateau - J(slowest S)), plateau = mu = 2^-10 at S = 1."""
    js = tab[(p, 1000)]; jp = tab[(10, 1)]
    if jp - js <= 0.1 * js:
        return None
    return [(tab[(p, S)] - js) / (jp - js) for S in S_list]


def nu_star(nus, rho):
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None


def fading_panel(a):
    d = load("fading")
    tri, sos = {}, collections.defaultdict(list)
    for r in d["runs"]:
        s = r["spec"]; S = int(s["tag"].split("_")[1][1:])
        (tri.__setitem__((s["p"], S), r["mse"][1]) if s["tag"].startswith("tri") else sos[(s["p"], S)].append(r["mse"][1]))
    sos = {k: float(np.mean(v)) for k, v in sos.items()}
    S_list = [1000, 224, 112, 56, 28, 14, 5, 2, 1]
    nus = [1 / (152 * S) for S in S_list]
    for j, p in enumerate((6, 8, 10)):
        for tab, ls, name in ((tri, "-", "tri"), (sos, "--", "sos")):
            rho = rho_tilde(tab, p, S_list)
            if rho is None:
                NUM[f"NuStar{name}{p}"] = None
                continue
            a.plot(nus, rho, color=BLUE3[j], lw=1.3, ls=ls, marker="o" if name == "tri" else "s", ms=2.6,
                   mfc=BLUE3[j] if name == "tri" else SURF)
            NUM[f"NuStar{name}{p}"] = nu_star(nus, rho)
    a.axhline(0.5, color=INK2, lw=0.6, ls=":")
    a.set_xscale("log")
    a.set_xlabel("normalised variation $\\nu=f_DT_s$")
    a.set_ylabel("proxy tracking loss $\\tilde\\rho$")
    a.set_title("(c) random fading", loc="left")
    hand = [Line2D([], [], color=BLUE3[j], lw=1.3, label=f"$\\mu=2^{{-{p}}}$") for j, p in enumerate((6, 8, 10))]
    hand += [Line2D([], [], color=INK2, lw=1.1, marker="o", ms=2.6, label="triangle, $\\nu=1/(152S)$"),
             Line2D([], [], color=INK2, lw=1.1, ls="--", marker="s", ms=2.6, mfc=SURF, label="sum of sinusoids")]
    a.legend(handles=hand, frameon=False, loc="upper left")
    NUM["SosBERratio"] = None
    br = [np.mean([r["ber"][2] for r in d["runs"] if r["spec"]["tag"].startswith("sos") and r["spec"]["p"] == 8
                   and int(r["spec"]["tag"].split("_")[1][1:]) == S]) /
          max(1e-9, next(r["ber"][2] for r in d["runs"] if r["spec"]["tag"] == f"tri_S{S}" and r["spec"]["p"] == 8))
          for S in S_list]
    NUM["SosBERratioMin"] = 1 / max(br); NUM["SosBERratioMax"] = 1 / min(br)


def dd_panel(a):
    d = load("dd")
    t = {(r["spec"]["ebn0"], r["spec"]["traj"]["S"], r["spec"]["p"], r["spec"]["tag"]): r["ber"][2] for r in d["runs"]}
    tags = ["K1_len1", "K4_len1", "K16_len1", "K64_len1", "K256_len1", "K1024_len1", "K1_len0"]
    lab = ["1", "4", "16", "64", "256", "1024", "none"]
    x = np.arange(len(tags))
    for j, eb in enumerate((6.0, 8.0, 12.0)):
        y = [t[(eb, 5, 6, k)] for k in tags]
        a.plot(x, y, color=BLUE3[j], lw=1.3, marker="o", ms=2.8)
    y = [t[(2.0, 5, 8, k)] for k in tags]
    a.plot(x, y, color=ORANGE, lw=1.3, ls="--", marker="o", ms=2.8)
    a.set_yscale("log")
    a.set_xticks(x); a.set_xticklabels(lab, rotation=0, fontsize=7.5)
    a.set_xlabel("pilot spacing $K_p$ (1 = supervised)")
    a.set_ylabel("R3 bit error rate")
    a.set_title("(d) decision-directed, $S=5$", loc="left")
    a.legend(handles=[Line2D([], [], color=BLUE3[j], lw=1.3, marker="o", ms=2.8, label=f"$\\mu=2^{{-6}}$, {eb:g} dB")
                      for j, eb in enumerate((6.0, 8.0, 12.0))] +
                     [Line2D([], [], color=ORANGE, lw=1.3, ls="--", marker="o", ms=2.8, label="$\\mu=2^{-8}$, 2 dB")],
             frameon=False, loc="lower right")
    worst8 = max(t[(eb, S, 8, "K1_len0")] / max(t[(eb, S, 8, "K1_len1")], 1e-9) for eb in (2.0, 4.0, 6.0, 8.0, 10.0)
                 for S in (None, 28, 5, 1) if t[(eb, S, 8, "K1_len1")] > 1e-4)
    worst16 = max(t[(eb, S, 6, "K16_len1")] / max(t[(eb, S, 6, "K1_len1")], 1e-9) for eb in (6.0, 8.0, 10.0, 12.0, 14.0)
                  for S in (28, 5, 1) if t[(eb, S, 6, "K1_len1")] > 1e-4)
    NUM["DDworstEight"] = worst8; NUM["DDworstSixKsixteen"] = worst16
    NUM["DDsixNoPilotTwelveSfive"] = t[(12.0, 5, 6, "K1_len0")]; NUM["DDsixSupTwelveSfive"] = t[(12.0, 5, 6, "K1_len1")]


def speed_table():
    d = json.load(open(os.path.join(RES, "speed_rating_L2_12dB.json")))
    rows = []
    for r in sorted(d["results"], key=lambda r: r["scenario"]["nu"]):
        sc = r["scenario"]
        best = min(r["runs"], key=lambda m: m["mse"][1])
        rec = r["recommended_p"]
        vmax6 = next(x for x in r["rating"] if x["p"] == 6)
        lim = (f"{vmax6['v_max']:.2g}\\,m/s" if sc["medium"] == "water" else f"{3.6 * vmax6['v_max']:.0f}\\,km/h") \
            if "v_max" in vmax6 else f"$f_D\\le${vmax6['fd_max']:.2g}\\,Hz"
        name = sc["label"].replace("Underwater: ", "UW: ").replace("autonomous vehicle (AUV)", "AUV")
        name = name.replace(" km/h", "\\,km/h").replace(" m/s", "\\,m/s").replace("Doppler spread", "spread")
        rows.append(f"{name} & {sc['nu']:.1e} & {sc['S_exact']:.3g} & "
                    + (f"$2^{{-{rec}}}$" if rec else "none") + f" & $2^{{-{best['p']}}}$ & "
                    + " / ".join(f"{m['ber'][2] * 1e4:.1f}" for m in sorted(r["runs"], key=lambda m: m["p"])) + f" & {lim}\\\\")
    rows = [x.replace("e-0", "e-").replace("e+0", "e") for x in rows]
    tex = ("% generated by fpga/host/plot_app.py from results/application/speed_rating_L2_12dB.json -- do not edit\n"
           "\\begin{tabular}{@{}>{\\color{blue}}l*{6}{>{\\color{blue}}c}@{}}\n\\toprule\nScenario & $\\nu$ & $S$ & rated $\\mu$ & best $\\mu$ & "
           "BER$\\times10^4$, $\\mu=2^{-6}/2^{-8}/2^{-10}$ & limit at $2^{-6}$\\\\\n\\midrule\n" + "\n".join(rows) +
           "\n\\bottomrule\n\\end{tabular}\n")
    open(os.path.join(REP, "tab_speedrating.tex"), "w").write(tex)


def numbers():
    def f(v, nd=2):
        return "n/a" if v is None else (f"{v:.{nd}f}" if abs(v) >= 0.01 else f"{v:.1e}")
    out = ["% generated by fpga/host/plot_app.py -- do not edit"]
    words = {"10": "Ten", "6": "Six", "8": "Eight"}                    # LaTeX command names cannot contain digits
    for k0, v in NUM.items():
        k = k0
        for dgt, w in words.items():
            k = k.replace(dgt, w)
        assert k.isalpha(), k
        if isinstance(v, (int, np.integer)):
            out.append(f"\\newcommand{{\\app{k}}}{{{int(v)}}}")
        elif k.startswith("NuStar"):
            if v is None:
                out.append(f"\\newcommand{{\\app{k}}}{{\\text{{n/a}}}}")
            else:                                                           # for use in math mode
                m, e = ("%.1e" % v).split("e")
                out.append(f"\\newcommand{{\\app{k}}}{{{m}\\times10^{{{int(e)}}}}}")
        elif k0.startswith("SosBERratio"):
            out.append(f"\\newcommand{{\\app{k}}}{{{'n/a' if v is None else f'{v:.0f}'}}}")
        elif "BER" in k and "ratio" not in k or k.startswith("DDsix"):
            out.append(f"\\newcommand{{\\app{k}}}{{{v * 1e4:.1f}}}")       # in units of 1e-4
        elif k.startswith("Prof"):
            out.append(f"\\newcommand{{\\app{k}}}{{{v * 1e3:.1f}}}")       # MSE x 1e-3
        else:
            out.append(f"\\newcommand{{\\app{k}}}{{{f(v)}}}")
    open(os.path.join(REP, "app_numbers.tex"), "w").write("\n".join(out) + "\n")


def main():
    fig = plt.figure(figsize=(7.0, 5.6), facecolor=SURF)            # 2 x 2 panels: readable at full text width
    gs = fig.add_gridspec(2, 2, hspace=0.42, wspace=0.28)
    a = fig.add_subplot(gs[0, 0]); style(a); gear_panel(a)
    gb = gs[0, 1].subgridspec(2, 1, height_ratios=[2.3, 1], hspace=0.08)
    b1 = fig.add_subplot(gb[0]); b2 = fig.add_subplot(gb[1], sharex=b1); style(b1); style(b2); profile_panel(b1, b2)
    c = fig.add_subplot(gs[1, 0]); style(c); fading_panel(c)
    dd = fig.add_subplot(gs[1, 1]); style(dd); dd_panel(dd)
    os.makedirs(os.path.join(REP, "figs"), exist_ok=True)
    fig.savefig(os.path.join(REP, "figs", "app_ext.pdf"), facecolor=SURF, bbox_inches="tight", pad_inches=0.02)
    fig.savefig(os.path.join(RES, "app_ext.png"), facecolor=SURF, bbox_inches="tight", pad_inches=0.02, dpi=220)
    speed_table()
    numbers()
    for k, v in NUM.items():
        print(f"{k:28s} {v}")
    print("written figs/app_ext.pdf, tab_speedrating.tex, app_numbers.tex")


if __name__ == "__main__":
    main()
