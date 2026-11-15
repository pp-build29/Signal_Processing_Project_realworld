# verify_extra.py -- further verification on the Boolean Board (level L5, bitstream v5), beyond the board-vs-model checks:
#   python verify_extra.py snr       INDEPENDENT of our code: R1's measured BER on the static channel against the closed-form
#                                    BPSK-with-ISI error rate, for Gaussian noise and for the exact bounded noise the
#                                    generator makes (sum of 12 uniform words = Irwin-Hall(12), unit variance, |n| <= 6 sigma).
#                                    Taps [1, a, h2] with a = 512*40/65536 = 0.3125, h2 = 6554/65536; sigma = sqrt(1/(2 Eb/N0)).
#   python verify_extra.py random    differential test: 500 randomly drawn configurations (channel, rate, step size, SNR,
#                                    gearbox, NLMS, decision-directed with pilots, received level, seeds, length) on the
#                                    board; every counter of every run compared with the bit-true model.
#   python verify_extra.py image     public-domain pictures (NASA, from scikit-image) through the board as payloads, every
#                                    decoded byte compared with the model; a picture grid per image.
# Results: results/verify/<test>.json (+ PNG).  Options: --port COMx, --workers 8.
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, random, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

OUT = os.path.join(HERE, "results", "verify")
NT, PAY_SEED = 30000, 777


def open_board(port):
    import protocol as P
    from run_board import Board, find_port
    b = Board(port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
    if ident["version"] < 5:
        raise SystemExit("needs the version-5 bitstream (top_boolean_m12_a16_r1_app3.bit)")
    for f in (P.v_frame(), P.z_frame(), P.ext_frame()):
        b.s.write(f)
    b.s.flush(); time.sleep(0.05)
    return b, ident


def wilson(x, n, z=1.96):
    p = x / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [float(max(0, c - h)), float(c + h)]


# ------------------------------------------------------------------ independent SNR / noise check
def predicted_ber(ebn0_db):
    from scipy.stats import norm, irwinhall
    a, h2 = 512 * 40 / 65536, 6554 / 65536
    sig = np.sqrt(1 / (2 * 10 ** (ebn0_db / 10)))
    eyes = [1 + s1 * a + s2 * h2 for s1 in (1, -1) for s2 in (1, -1)]
    gauss = float(np.mean([norm.sf(e / sig) for e in eyes]))
    ih = irwinhall(12)                                     # mean 6, variance 1
    bounded = float(np.mean([ih.sf(6 + e / sig) for e in eyes]))
    return gauss, bounded


def test_snr(a):
    import l2_ref as R
    b, ident = open_board(a.port)
    rows = []
    for eb in (4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0):
        n_eval = 20_000_000
        tot_e = tot_n = 0
        for k in range(5):
            st = R.ff.lfsr_start_values(4000 + k + 500000)
            rep, dt = b.run(8, None, 40, 116, R.ff.sigma_q_from_ebn0(eb), NT, NT + n_eval, PAY_SEED, st)
            tot_e += rep["counters"][1]; tot_n += rep["counters"][0]
        g, bd = predicted_ber(eb)
        ci = wilson(tot_e, tot_n)
        rows.append(dict(ebn0_db=eb, errors=int(tot_e), bits=int(tot_n), ber=tot_e / tot_n, ber_ci95=ci,
                         predicted_gaussian=g, predicted_bounded_noise=bd,
                         bounded_in_ci=bool(ci[0] <= bd <= ci[1]), gaussian_in_ci=bool(ci[0] <= g <= ci[1])))
        print(f"{eb:4.1f} dB: R1 BER {tot_e / tot_n:.3e} [{ci[0]:.3e}, {ci[1]:.3e}]  closed form: bounded noise {bd:.3e} "
              f"({'inside' if rows[-1]['bounded_in_ci'] else 'OUTSIDE'})  Gaussian {g:.3e} "
              f"({'inside' if rows[-1]['gaussian_in_ci'] else 'outside'})", flush=True)
    b.s.close()
    return dict(level="L5 board vs a closed-form prediction (independent of the project's code)", ident=ident,
                channel="static, taps [1, 0.3125, 0.1000061]", noise="sum of 12 uniform 16-bit words: Irwin-Hall(12)",
                seeds="noise seeds 4000..4004, 2e7 symbols each", rows=rows)


# ------------------------------------------------------------------ randomised differential test
def random_specs(n, seed=20261115):
    rng = random.Random(seed)
    S_ALL = [None, 5000, 1000, 224, 112, 56, 28, 14, 5, 2, 1]
    out = []
    for i in range(n):
        ch = rng.choice(["tri", "tri", "jakes", "harsh", "jumps", "harsh_jumps"])
        S = rng.choice(S_ALL if ch == "tri" else S_ALL[1:])
        kind = rng.choice(["fixed", "fixed", "G4", "G4", "nlms", "G4+nlms", "dd", "level"])
        p = rng.randint(5, 11) if kind not in ("G4", "G4+nlms") else 8
        rx, lvl = {}, None
        if kind in ("G4", "G4+nlms"):
            rx = dict(gear=2, g_K=rng.choice([4096, 16384]), p_min=6, p_max=11)
        if kind in ("nlms", "G4+nlms"):
            rx.update(nlms=1, nlms_k0=28)
        if kind == "dd":
            K, ln = rng.choice([(1, 1), (4, 1), (16, 1), (64, 1), (1, 0)])
            rx = dict(dd=1, pilot_K=K, pilot_len=ln)
        if kind == "level":
            lvl = rng.choice([-6, -3, 0, 3, 6, 9, 12]); ch = "tri"
            if rng.random() < 0.5:
                rx = dict(nlms=1, nlms_k0=28)
            S = rng.choice([None, 1000, 28, 5])
        out.append(dict(study="random", k=i, kind=kind, ch=ch, S=S, p=p, rx=rx, level_db=lvl,
                        ebn0=float(rng.choice([4, 6, 8, 10, 12, 14, 16])), n_eval=rng.choice([200_000, 500_000, 1_000_000]),
                        noise_seed=rng.randint(5000, 9999), sea_seed=rng.randint(1, 10_000)))
    return out


def eff_ebn0(s):
    import seed_study as Q
    return Q.level_v5(s["level_db"])[1] if s.get("level_db") is not None else s["ebn0"]


def model(s):
    import seed_study as Q, app_ref as X
    ntot = NT + s["n_eval"]
    c = X.trajectory(**Q.traj(s["ch"], s["S"], s["sea_seed"]), ntot=ntot, nt=NT)
    rx = dict(X.OFF); rx.update(s["rx"])
    v5 = Q.level_v5(s["level_db"])[0] if s.get("level_db") is not None else None
    o = X.chain_ext(ntot, NT, s["p"], eff_ebn0(s), s["noise_seed"], PAY_SEED, c, rx=rx, v5=v5)
    return [int(x) for x in o["counters"]]


def model_group(specs):
    return [model(s) for s in specs]


def test_random(a):
    import protocol as P, l2_ref as R, app_lib as A, seed_study as Q
    sp = random_specs(500)
    b, ident = open_board(a.port)

    def send(f, pause=0.004):
        b.s.write(f); b.s.flush(); time.sleep(pause)
    last, t0 = "none", time.time()
    for i, s in enumerate(sp):
        if s["level_db"] != last:
            if s["level_db"] is None:
                send(P.v_frame())
            else:
                vf, wf = P.v_from(Q.level_v5(s["level_db"])[0]); send(wf, 0.05); send(vf)
            last = s["level_db"]
        tr = Q.traj(s["ch"], s["S"], s["sea_seed"]); sos = None
        if tr["kind"] == "sos":
            inc, ph0 = A.sos_params(tr["nu"], 8, tr["seed"]); sos = (inc, ph0, Q.GAIN)
        send(P.ext_from_rx(s["rx"], sos)); send(P.z_from(s["rx"], tr if tr["kind"] == "sos" else None))
        S_b = tr.get("S") if tr["kind"] == "triangle" else 1
        rep, dt = b.run(s["p"], S_b, 40, 116, R.ff.sigma_q_from_ebn0(eff_ebn0(s)), NT, NT + s["n_eval"], PAY_SEED,
                        R.ff.lfsr_start_values(s["noise_seed"] + 500000))
        s["counters_L5"] = rep["counters"]
        if (i + 1) % 100 == 0:
            print(f"random: {i + 1}/{len(sp)} on the board, {time.time() - t0:.0f} s", flush=True)
    for f in (P.v_frame(), P.z_frame(), P.ext_frame()):
        send(f)
    b.s.close()
    print(f"random: model runs ({a.workers} workers)", flush=True)
    groups = {}                                         # one worker per noise seed: it builds that seed's noise cache
    for i, s in enumerate(sp):                          # itself, and no two workers ever write the same cache file
        groups.setdefault(s["noise_seed"], []).append(i)
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        out = list(ex.map(model_group, [[sp[i] for i in g] for g in groups.values()], chunksize=1))
    res = [None] * len(sp)
    for g, r in zip(groups.values(), out):
        for i, c in zip(g, r):
            res[i] = c
    nok = 0
    for s, c in zip(sp, res):
        s["counters_L2"] = c; s["identical"] = c == s["counters_L5"]; nok += s["identical"]
        if not s["identical"]:
            print("  DIFFERS:", {k: s[k] for k in ("kind", "ch", "S", "p", "rx", "level_db", "ebn0")}, c, s["counters_L5"])
    by = {}
    for s in sp:
        by.setdefault(s["kind"], [0, 0]); by[s["kind"]][0] += 1; by[s["kind"]][1] += s["identical"]
    print(f"random: {nok}/{len(sp)} identical; by kind: " + ", ".join(f"{k} {v[1]}/{v[0]}" for k, v in sorted(by.items())), flush=True)
    return dict(level="L5 board vs L2 model, randomised configurations", ident=ident, runs=sp, identical=nok, total=len(sp),
                by_kind={k: dict(runs=v[0], identical=v[1]) for k, v in by.items()},
                symbols=int(sum(s["counters_L5"][0] for s in sp)))


# ------------------------------------------------------------------ public-domain images
def test_image(a):
    import run_payload as RP
    from skimage import data, color, transform
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    imgs = {"astronaut": ("NASA astronaut Eileen Collins (public domain, scikit-image data.astronaut)", data.astronaut()),
            "hubble": ("Hubble eXtreme Deep Field (NASA, public domain, scikit-image data.hubble_deep_field)", data.hubble_deep_field())}
    scen = [("10 dB, static", 8, None, 10.0), ("10 dB, S = 1000", 8, 1000, 10.0), ("10 dB, S = 28", 8, 28, 10.0),
            ("10 dB, S = 1", 8, 1, 10.0), ("10 dB, S = 1, mu = 2^-5", 5, 1, 10.0)]
    b, ident = open_board(a.port)
    out = {}
    for name, (label, im) in imgs.items():
        g = color.rgb2gray(im) if im.ndim == 3 else im
        g = transform.resize(g, (144, 256), anti_aliasing=True)
        pix = np.clip(np.round(255 * g), 0, 255).astype(np.uint8)
        data_b = pix.tobytes()
        fig, ax = plt.subplots(len(scen), 4, figsize=(11, 2.0 * len(scen)))
        rows = []
        for i, (lab, p, S, eb) in enumerate(scen):
            r1, r2, r3, rep, dt = RP.stream(b, RP.frame_for(len(data_b), p, S, eb, 700001), data_b)
            (m1, m2, m3), cnt = RP.l2_decisions(data_b, ident, p, S, eb, 700001)
            same = (r1, r2, r3) == (m1, m2, m3) and cnt == rep["counters"]
            e = [RP.bit_errors(x, data_b) for x in (r1, r2, r3)]
            rows.append(dict(scenario=lab, mu=f"2^-{p}", S=S, ebn0_db=eb, bit_errors=e, bits=8 * len(data_b), identical_to_L2=bool(same)))
            print(f"{name} {lab:24s}: bit errors R1/R2/R3 = {e[0]}/{e[1]}/{e[2]} of {8 * len(data_b)} | board == model {same}", flush=True)
            for j, (t, x) in enumerate((("original", data_b), ("R1", r1), ("R2", r2), ("R3", r3))):
                ax[i, j].imshow(np.frombuffer(x, np.uint8).reshape(pix.shape), cmap="gray", vmin=0, vmax=255)
                ax[i, j].set_xticks([]); ax[i, j].set_yticks([])
                if i == 0:
                    ax[i, j].set_title(t)
            ax[i, 0].set_ylabel(lab, fontsize=8)
        fig.suptitle(f"{label} through the FPGA (every byte equal to the bit-true model: {all(r['identical_to_L2'] for r in rows)})",
                     fontsize=9)
        fig.tight_layout(); os.makedirs(OUT, exist_ok=True)
        fig.savefig(os.path.join(OUT, f"image_{name}.png"), dpi=110); plt.close(fig)
        out[name] = dict(source=label, size=list(pix.shape), rows=rows)
    for f in (__import__("protocol").ext_frame(),):
        b.s.write(f)
    b.s.close()
    return dict(level="L5 board, every decoded byte compared with L2", ident=ident, images=out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("test", choices=["snr", "random", "image"])
    ap.add_argument("--port"); ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    res = dict(snr=test_snr, random=test_random, image=test_image)[a.test](a)
    res.update(seconds=round(time.time() - t0), date=time.strftime("%Y-%m-%d %H:%M"))
    path = os.path.join(OUT, f"{a.test}.json")
    json.dump(res, open(path, "w"), indent=0, default=lambda x: x.item() if isinstance(x, np.generic) else str(x))
    print("written", path, flush=True)


if __name__ == "__main__":
    main()
