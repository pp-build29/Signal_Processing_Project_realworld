# live_sea.py -- live audio through an underwater link on the Boolean Board, with the step size worked out in real time
# (level L5, version-4 bitstream top_boolean_m12_a16_r1_app2.bit).
#
# Your voice (microphone, or a clip / test tone paced in real time) is sent bit by bit through the board's random sea (M3
# sum-of-sinusoids fading at the Doppler of a moving sender) and received by
#     R1 "no echo correction", R2 "trained once, then frozen", R3 "smart modem": LMS whose step size mu = 2^-p the board's
#     gearbox (M2, perturb and observe) chooses by itself while you speak.
# With the 'Z' word4 setting the board returns, with every decoded byte, the step size it used, so the screen shows the
# board's own choice of mu as it happens (no model in the loop).  Change the sender's speed with the arrow keys: the board
# starts a new run for the new sea (it retrains, as a real modem would after a link change) and you watch mu settle again.
#
#   python live_sea.py                         microphone, start as a diver (0.5 m/s), moderate sea, play the smart modem
#   python live_sea.py --file demo_clips/armstrong_small_step.ogg     a clip instead of the microphone (paced in real time)
#   python live_sea.py --check results/live_sea/<run>                 re-run a saved live session through the bit-true model
#   python live_sea.py --mic "OnePlus Buds" --out "Speakers (Realtek" --speed 0 --sea rough --harsh --plan    viva: scripted changes
# Keys: up / down = faster / slower sender; left / right = quieter / noisier sea (new run); 0 = hear the original, 1 = no correction, 2 = frozen, 3 = smart; q = stop.
# Options: --harsh (fading at the harsh end of the channel with abrupt jumps, v4), --sea glassy|still|calm|moderate|rough|stormy, --speed <index>, --seconds, --mic <name part>, --out <name part>, --gain, --port,
#          --nlms (power-of-two NLMS inside the smart modem), --gk <block length> (gearbox, default 4096), --slow (platforms 0.002..0.12 m/s), --no-play.
# Saved in results/live_sea/<date_time>/: per run the sent bytes, the three received streams and the step size per byte
# (session.npz), session.json, screen.png; --check compares every byte and every step size with the L2 model.
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, queue, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

FC, C_WATER, RS = 12e3, 1500.0, 2000.0
RATED = 0.12
PLATFORMS = [("Sensor on a mooring line", 0.05), ("Drifting buoy", 0.10), ("Diver gliding", 0.30), ("Diver swimming", 0.50),
             ("Underwater drone", 1.50), ("Drone at top speed", 2.50)]
SLOW_PLATFORMS = [("Seabed node, barely moving", 0.002), ("Moored sensor, slow sway", 0.005), ("Moored sensor, swaying", 0.01),
                  ("Drifting float", 0.02), ("Mooring line in a current", 0.05), ("At the rated speed", 0.12)]
#   --slow: 0.02x to 1x the rated speed, where the smart modem can still follow the sea (the speed-dependent region)
SEA = {"glassy": 30.0, "still": 20.0, "calm": 14.0, "moderate": 12.0, "rough": 10.0, "stormy": 8.0}   # glassy/still: quiet water,
#   where the gearbox's best step size is large near the rated speed (0.1 m/s: mu = 2^-6..2^-7 about 80 % of the time at 30 dB)
P0, P_MIN, P_MAX, G_K, N_T = 8, 6, 11, 4096, 30000
SOS_SEED0, NOISE_SEED0 = 300, 7000
REACT = {6: "very quick", 7: "quick", 8: "medium", 9: "steady", 10: "calm", 11: "very calm"}
OUT = os.path.join(HERE, "results", "live_sea")
FS = 8000


def nu_of(v):
    return v * FC / C_WATER / RS


HARSH = dict(c_mid=97, jump_gap=20000, jump_size=19)        # --harsh: fading at the harsh end with abrupt jumps (v4)


def model_run(seg, v, run_idx, ebn0, nlms, harsh=False):
    """Bit-true model of one live run: R1/R2/R3 bytes and the step size of the symbol that completed each byte."""
    import app_ref as X, app_lib as A
    nb = len(seg); nt = N_T; ntot = nt + 8 * (nb + 1)
    c = X.trajectory("sos", ntot, nt, nu=nu_of(v), seed=SOS_SEED0 + run_idx, **(HARSH if harsh else {}))
    rx = dict(gear=2, p_min=P_MIN, p_max=P_MAX, g_K=G_K)
    if nlms:
        rx.update(nlms=1, nlms_k0=28)
    o = X.chain_ext(ntot, nt, P0, ebn0, NOISE_SEED0 + run_idx, 0, c, rx=rx, return_arrays=True,
                    payload=np.unpackbits(np.frombuffer(bytes(seg) + b"\0", np.uint8)).astype(np.int64))
    bits, rq, dq, yA, yF, eA, eF = o["arrays"]
    pk = lambda v: np.packbits((v >= 0).astype(np.uint8)).tobytes()
    r1 = pk(rq[nt:nt + 8 * nb]); r2 = pk(yF[nt + 2:nt + 2 + 8 * nb]); r3 = pk(yA[nt + 2:nt + 2 + 8 * nb])
    pt = np.array(o["p_trace"], np.int64)
    t = 8 * np.arange(nb) + 9                                    # tracking symbol that completes byte j (payload_io.v)
    blk = t // G_K
    p = np.where(blk == 0, P0, pt[np.clip(blk - 1, 0, max(0, len(pt) - 1))] if len(pt) else P0)
    return r1, r2, r3, p.astype(np.uint8).tobytes(), o["counters"]


def check(path):
    d = json.load(open(os.path.join(path, "session.json")))
    global G_K
    G_K = d.get("g_K", 4096)                                    # sessions before --gk used 4096
    z = np.load(os.path.join(path, "session.npz"))
    ok_all, lines = True, []
    for k, r in enumerate(d["runs"]):
        seg = z[f"sent{k}"].tobytes()
        if not seg:                                            # speed changed again before any byte was sent
            lines.append(f"run {k}: {r['platform']}: no bytes (skipped)"); continue
        m1, m2, m3, mp, cnt = model_run(seg, r["speed"], r["run_idx"], r.get("ebn0_db", d["ebn0_db"]), d["nlms"], d.get("harsh", False))
        b = [z[f"{x}{k}"].tobytes() for x in ("r1_", "r2_", "r3_", "p_")]
        same = [b[0] == m1, b[1] == m2, b[2] == m3, b[3] == mp, r["counters_L5"] == cnt]
        ok = all(same); ok_all &= ok
        lines.append(f"run {k}: {r['platform']} ({r['speed']} m/s), {len(seg)} bytes ({len(seg) / FS:.1f} s): R1/R2/R3 bytes "
                     f"{same[0]}/{same[1]}/{same[2]}, step size per byte {same[3]}, counters {same[4]} -> "
                     f"{'IDENTICAL' if ok else 'DIFFERS'}")
    lines.append("ALL IDENTICAL to the L2 model" if ok_all else "SOME DIFFER")
    print("\n".join(lines))
    json.dump(dict(level="L5 live session vs L2 bit-true model", lines=lines, all_identical=bool(ok_all)),
              open(os.path.join(path, "l2_check.json"), "w"), indent=1)
    return 0 if ok_all else 1


class Session:
    """Board side: one payload run per sea; audio from the source thread goes to the queue of the current run."""

    def __init__(self, b, a):
        self.b, self.a = b, a
        self.seas = list(SEA)                # quiet -> noisy; left/right keys move along it
        self.sea_idx = self.want_sea = self.seas.index(a.sea)
        self.lock = threading.Lock()
        self.speed_idx = a.speed
        self.want_idx = a.speed
        self.q = None
        self.runs = []                       # dict per run: platform, speed, sent, r1, r2, r3, p, t0 (session time)
        self.t_start = time.time()
        self.stop = threading.Event()
        self.error = None

    def feed(self, u8):
        with self.lock:
            if self.q is not None and self.runs:
                self.runs[-1]["sent"] += u8
                self.q.put(u8)

    def worker(self):
        import protocol as P, run_payload as RP, app_lib as A
        b, a = self.b, self.a
        try:
            k = 0
            while not self.stop.is_set():
                name, v = PLATFORMS[self.want_idx]
                self.speed_idx = self.want_idx
                self.sea_idx = self.want_sea
                sea = self.seas[self.sea_idx]; ebn0 = SEA[sea]
                inc, ph0 = A.sos_params(nu_of(v), 8, SOS_SEED0 + k)
                b.s.write(P.ext_frame(gear=1, fade=1, p_min=P_MIN, p_max=P_MAX, g_K=G_K, gain=A.SOS_GAIN, inc=inc, ph0=ph0))
                zf = P.z_from(dict(nlms=int(a.nlms)), dict(HARSH, seed=SOS_SEED0 + k) if a.harsh else None, word4=1)
                b.s.write(zf)
                if getattr(a, "version", 4) >= 5:                    # v5 real-sea settings off for the live demo
                    b.s.write(P.v_frame())
                b.s.flush(); time.sleep(0.01)
                frame = RP.frame_for(0, P0, 1, ebn0, NOISE_SEED0 + k, play=False, n_total=0)
                run = dict(platform=name, speed=v, sea=sea, ebn0_db=ebn0, run_idx=k, sent=bytearray(), r1=bytearray(), r2=bytearray(),
                           r3=bytearray(), p=bytearray(), t0=time.time() - self.t_start)
                q = queue.Queue()
                with self.lock:
                    self.runs.append(run); self.q = q

                def on_words(out, w0, w1, run=run):
                    seg = bytes(out[4 * w0: 4 * w1])
                    run["r1"] += seg[0::4]; run["r2"] += seg[1::4]; run["r3"] += seg[2::4]; run["p"] += seg[3::4]

                def ender(q=q, k=k):
                    while not self.stop.is_set() and self.want_idx == self.speed_idx and self.want_sea == self.sea_idx:
                        time.sleep(0.05)
                    with self.lock:
                        self.q = None
                    q.put(None)
                threading.Thread(target=ender, daemon=True).start()
                r1, r2, r3, rep, dt, pw = RP.stream(b, frame, b"", source=q, on_words=on_words, wlen=4)
                n = len(run["sent"])
                run.update(r1=bytearray(r1[:n]), r2=bytearray(r2[:n]), r3=bytearray(r3[:n]), p=bytearray(pw[:n]),
                           counters_L5=rep["counters"])
                k += 1
                time.sleep(0.3)
        except Exception as e:                                   # shown on screen and printed
            self.error = repr(e)
            self.stop.set()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", help="saved session folder: compare with the bit-true model (no board)")
    ap.add_argument("--file", help="audio clip instead of the microphone (paced in real time)")
    ap.add_argument("--sea", default="moderate", choices=list(SEA))
    ap.add_argument("--speed", type=int, default=None, help="start platform index 0..5 (default 3 = diver swimming; 0 with --slow)")
    ap.add_argument("--auto-sea", action="store_true", help="with --auto: step the sea one level noisier every N s instead of the speed")
    ap.add_argument("--slow", action="store_true", help="slow platforms, 0.002..0.12 m/s (0.02x..1x the rated speed)")
    ap.add_argument("--seconds", type=float, default=600.0)
    ap.add_argument("--mic", default=None); ap.add_argument("--out", default=None)
    ap.add_argument("--gain", type=float, default=4.0, help="microphone gain")
    ap.add_argument("--port"); ap.add_argument("--nlms", action="store_true")
    ap.add_argument("--gk", type=int, default=4096, help="gearbox block length in symbols (4096: quick, 16384: steadier mu)")
    ap.add_argument("--no-play", action="store_true")
    ap.add_argument("--harsh", action="store_true", help="harsh sea: fading at the harsh end with abrupt jumps (v4)")
    ap.add_argument("--auto", type=float, default=0.0, help="test: change the speed up every N seconds and stop after the last")
    ap.add_argument("--plan", action="store_true", help="viva schedule: R1 at 20 s, R3 at 35 s, diver at 50 s, glassy sea at "
                                                        "80 s, stormy at 110 s, stop at 135 s; every change marked on the graphs")
    a = ap.parse_args()
    global G_K, PLATFORMS
    G_K = a.gk
    if a.slow:
        PLATFORMS = SLOW_PLATFORMS
    if a.speed is None:
        a.speed = 0 if a.slow else 3
    if a.check:
        return check(a.check)

    import matplotlib
    matplotlib.use("TkAgg")
    import matplotlib.pyplot as plt
    import sounddevice as sd
    import run_payload as RP
    from run_board import Board, find_port
    b = Board(a.port or find_port())
    ident = b.ident()
    if ident["version"] < 4:
        raise SystemExit("needs the version-4 bitstream (vivado/bitstreams/top_boolean_m12_a16_r1_app2.bit)")
    print("board:", ident)
    a.version = ident["version"]
    S = Session(b, a)
    hear = {"src": "r3"}

    # ---- audio in ----
    if a.file:
        clip = RP.load_clip(a.file, 3600).astype(np.uint8)

        def src_paced():
            n, t0 = 0, time.time()
            while not S.stop.is_set():
                i = (n * 400) % (len(clip) - 400)
                S.feed(clip[i:i + 400].tobytes()); n += 1
                time.sleep(max(0.0, t0 + n * 400 / FS - time.time()))
        threading.Thread(target=src_paced, daemon=True).start()
        mic = None
    else:
        mic_dev = RP.pick_device(sd, a.mic, "in") if a.mic else None

        def mic_cb(indata, frames, t, status):
            x = np.frombuffer(bytes(indata), np.int16)
            S.feed((np.clip(np.round(x.astype(np.float64) * a.gain / 256) + 128, 0, 255)).astype(np.uint8).tobytes())
        mic = sd.RawInputStream(samplerate=FS, channels=1, dtype="int16", callback=mic_cb, blocksize=400, device=mic_dev)
        mic.start()

    # ---- audio out (PC): what has come back from the board, about 0.5 s behind ----
    pos = {"run": 0, "i": 0}

    def out_cb(outdata, frames, t, status):
        out = bytearray()
        with S.lock:
            runs = S.runs
            while len(out) < frames and pos["run"] < len(runs):
                r = runs[pos["run"]]
                src = r["sent"] if hear["src"] == "orig" else r[hear["src"]]
                have = min(len(r["r3"]), len(src))
                take = min(frames - len(out), max(0, have - pos["i"]))
                out += bytes(src[pos["i"]:pos["i"] + take]); pos["i"] += take
                if take == 0:
                    if pos["run"] < len(runs) - 1 and "counters_L5" in r:
                        pos["run"] += 1; pos["i"] = 0
                    else:
                        break
        out += bytes([128]) * (frames - len(out))
        outdata[:] = bytes(out[:frames])
    spk = None
    if not a.no_play:
        out_dev = RP.pick_device(sd, a.out, "out") if a.out else None
        spk = sd.RawOutputStream(samplerate=FS, channels=1, dtype="uint8", callback=out_cb, blocksize=400, device=out_dev)

    threading.Thread(target=S.worker, daemon=True).start()
    if spk:
        time.sleep(0.6); spk.start()

    # ---- screen ----
    plt.rcParams.update({"font.size": 10, "keymap.back": [], "keymap.forward": []})   # left/right are the sea keys
    fig = plt.figure(figsize=(13.5, 8.2))
    fig.canvas.manager.set_window_title("Live underwater link on the FPGA")
    gs = fig.add_gridspec(3, 2, height_ratios=[0.55, 1.2, 1.0], hspace=0.55, wspace=0.22, left=0.13, right=0.98, top=0.93, bottom=0.07)
    ax_txt = fig.add_subplot(gs[0, :]); ax_txt.axis("off")
    ax_mu = fig.add_subplot(gs[1, 0]); ax_err = fig.add_subplot(gs[1, 1]); ax_w = fig.add_subplot(gs[2, :])
    fig.suptitle("Your voice through a moving underwater link, on the FPGA  (sea and receivers on the board, live)",
                 fontsize=13, fontweight="bold")
    title = ax_txt.text(-0.08, 1.0, "", fontsize=13, fontweight="bold", va="top")
    sub = ax_txt.text(-0.08, 0.55, "", fontsize=10.5, va="top", color="#333333")
    keys = ax_txt.text(-0.08, 0.05, "Keys:  up/down = sender faster/slower     left/right = quieter/noisier sea     hear: 0 original, 1 no correction, 2 frozen, "
                       "3 smart     q = stop", fontsize=9.5, va="top", color="#666666")
    COL = {"r1": "#9e9e9e", "r2": "#e8710a", "r3": "#1a73e8"}
    LAB = {"r1": "no echo correction", "r2": "trained once, then frozen", "r3": "smart modem (self-tuning)"}
    WIN = 30.0

    def series():
        """Per run: time axis (s, session time) of every received byte, step size, wrong bits per 0.25 s."""
        with S.lock:
            runs = [dict(r) for r in S.runs]
        return runs

    def on_key(e):
        if e.key == "up" and S.want_idx < len(PLATFORMS) - 1:
            S.want_idx += 1
        elif e.key == "down" and S.want_idx > 0:
            S.want_idx -= 1
        elif e.key == "left" and S.want_sea > 0:
            S.want_sea -= 1
        elif e.key == "right" and S.want_sea < len(S.seas) - 1:
            S.want_sea += 1
        elif e.key in ("0", "1", "2", "3"):
            hear["src"] = {"0": "orig", "1": "r1", "2": "r2", "3": "r3"}[e.key]
        elif e.key == "q":
            S.stop.set()
    fig.canvas.mpl_connect("key_press_event", on_key)

    # --plan: the viva schedule -- the settings change by themselves at fixed session times, each change marked on the graphs
    plan = [] if not a.plan else [
        (20, "hear", "r1", "you hear R1 (no equalizer)"), (35, "hear", "r3", "you hear R3 again"),
        (50, "speed", 3, "sender -> diver, 0.5 m/s"), (80, "sea", 0, "sea -> glassy, 30 dB"),
        (110, "sea", 5, "sea -> stormy, 8 dB"), (135, "stop", None, "end of the demo")]
    events = []                                                  # (session time, label) of the changes made
    if plan:
        print("plan (session time): " + ";  ".join(f"{t} s {lab}" for t, _, _, lab in plan), flush=True)
    t_auto = time.time()
    while not S.stop.is_set() and plt.fignum_exists(fig.number):
        if time.time() - S.t_start > a.seconds:
            break
        now_p = time.time() - S.t_start
        while plan and now_p >= plan[0][0]:
            tp, kind, val, lab = plan.pop(0)
            if kind == "hear":
                hear["src"] = val
            elif kind == "speed":
                S.want_idx = val
            elif kind == "sea":
                S.want_sea = val
            elif kind == "stop":
                S.stop.set()
            events.append((now_p, lab))
            print(f"[{now_p:6.1f} s] {lab}", flush=True)
        if a.plan:
            nxt = f"next at {plan[0][0]} s: {plan[0][3]}  (in {plan[0][0] - now_p:.0f} s)" if plan else ""
            keys.set_text(f"session time {now_p:5.1f} s     {nxt}")
        if a.auto and time.time() - t_auto > a.auto:
            t_auto = time.time()
            if a.auto_sea and S.want_sea < len(S.seas) - 1:
                S.want_sea += 1
            elif not a.auto_sea and S.want_idx < len(PLATFORMS) - 1:
                S.want_idx += 1
            else:
                break
        runs = series()
        now = time.time() - S.t_start
        if runs:
            r = runs[-1]
            name, v = PLATFORMS[S.speed_idx]
            title.set_text(f"Sender: {name}, {v:g} m/s   |   sea: {r['sea']} ({r['ebn0_db']:g} dB){', harsh + jumps' if a.harsh else ''}   |   you hear: "
                           + {"orig": "original", "r1": LAB['r1'], "r2": LAB['r2'], "r3": LAB['r3']}[hear["src"]])
            pn = r["p"][-1] if len(r["p"]) else P0
            sub.set_text(f"{v / RATED:.1f} x the speed a fixed modem is rated for (0.12 m/s).   Smart modem now: "
                         f"mu = 2^-{pn} ('{REACT.get(pn, pn)}'), chosen by the FPGA every {G_K} symbols (~{G_K / 64000:.2f} s of audio).")
        ax_mu.cla(); ax_err.cla(); ax_w.cla()
        for r in runs:
            n = min(len(r["p"]), len(r["r3"]), len(r["sent"]))
            if n < 8:
                continue
            t = r["t0"] + 0.5 + np.arange(n) / FS
            p = np.frombuffer(bytes(r["p"][:n]), np.uint8)
            ax_mu.step(t[::40], p[::40], where="post", color=COL["r3"], lw=1.6)
            ax_mu.axvline(r["t0"], color="#bbbbbb", lw=0.8)
            ax_mu.text(r["t0"] + 0.1, 5.55, f"{r['speed']:g} m/s, {r['ebn0_db']:g} dB", fontsize=8, color="#555555", va="top")
            sent = np.frombuffer(bytes(r["sent"][:n]), np.uint8)
            B = 2000
            m = n // B
            if m:
                for x in ("r1", "r2", "r3"):
                    rx = np.frombuffer(bytes(r[x][:m * B]), np.uint8)
                    e = np.unpackbits(np.bitwise_xor(rx, sent[:m * B])).reshape(m, -1).sum(axis=1) / (8 * B) * 1e4
                    ax_err.plot(r["t0"] + 0.5 + (np.arange(m) + 0.5) * B / FS, np.maximum(e, 0.3), color=COL[x], lw=1.5,
                                label=LAB[x] if r is runs[-1] else None)
        for te, lab in events:
            for ax in (ax_mu, ax_err):
                ax.axvline(te, color="#8e24aa", ls="--", lw=1.2)
            ax_mu.text(te + 0.2, 11.45, f"{te:.0f} s: {lab}", fontsize=8, color="#8e24aa", va="bottom", rotation=90)
        ax_mu.set_ylim(11.6, 5.4); ax_mu.set_yticks(range(6, 12))
        ax_mu.set_yticklabels([f"{REACT[q]}  (2^-{q})" for q in range(6, 12)], fontsize=8.5)
        ax_mu.set_xlim(max(0, now - WIN), max(WIN, now)); ax_mu.set_xlabel("time (s)")
        ax_mu.set_title("Smart modem's reaction setting, chosen live by the FPGA", loc="left", fontsize=11)
        ax_mu.grid(alpha=0.3)
        ax_err.set_yscale("log"); ax_err.set_ylim(0.25, 3000); ax_err.set_xlim(max(0, now - WIN), max(WIN, now))
        ax_err.set_title("Mistakes: wrong bits per 10,000 (every 1/4 s)", loc="left", fontsize=11)
        ax_err.set_xlabel("time (s)"); ax_err.grid(alpha=0.3, which="both")
        if ax_err.get_legend_handles_labels()[0]:
            ax_err.legend(loc="upper left", fontsize=8.5, frameon=False)
        if runs and len(runs[-1]["r3"]) > FS:
            r = runs[-1]; n = min(len(r["r3"]), len(r["sent"]))
            s = np.frombuffer(bytes(r["sent"][n - FS:n]), np.uint8).astype(float) - 128
            y = np.frombuffer(bytes(r[hear["src"] if hear["src"] != "orig" else "r3"][n - FS:n]), np.uint8).astype(float) - 128
            tt = np.arange(FS) / FS
            ax_w.plot(tt, s, color="#333333", lw=0.8, label="sent")
            ax_w.plot(tt, y, color=COL.get(hear["src"], COL["r3"]), lw=0.8, alpha=0.8, label="received")
            ax_w.legend(loc="upper right", fontsize=8.5, frameon=False)
        ax_w.set_title("Last second: sent and received sound", loc="left", fontsize=11)
        ax_w.set_yticks([]); ax_w.set_xlabel("seconds")
        if S.error:
            ax_w.text(0.5, 0.5, "board error: " + S.error, transform=ax_w.transAxes, ha="center", color="red")
        plt.pause(0.25)
    # ---- stop and save ----
    S.want_idx = -1 if S.want_idx == S.speed_idx else S.want_idx
    S.stop.set()
    time.sleep(4.0)                                        # the board ends the run 0.5 s after the last byte; report follows
    if mic: mic.stop()
    if spk: spk.stop()
    try:                                                   # leave the board's extension settings off
        import protocol as P
        b.s.write(P.ext_frame()); b.s.write(P.z_frame())
        if ident["version"] >= 5:
            b.s.write(P.v_frame())
        b.s.flush()
    except Exception:
        pass
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, time.strftime("%Y%m%d_%H%M%S")); os.makedirs(path)
    arr, meta = {}, []
    for k, r in enumerate(S.runs):
        if "counters_L5" not in r:
            continue
        n = len(r["sent"])
        arr[f"sent{k}"] = np.frombuffer(bytes(r["sent"]), np.uint8)
        for x in ("r1", "r2", "r3", "p"):
            arr[f"{x}_{k}"] = np.frombuffer(bytes(r[x][:n]), np.uint8)
        sent = arr[f"sent{k}"]
        errs = {x: int(np.unpackbits(np.bitwise_xor(arr[f"{x}_{k}"], sent[:len(arr[f'{x}_{k}'])])).sum()) for x in ("r1", "r2", "r3")}
        pr = np.bincount(arr[f"p_{k}"], minlength=16)
        meta.append(dict(platform=r["platform"], speed=r["speed"], sea=r["sea"], ebn0_db=r["ebn0_db"], run_idx=r["run_idx"], bytes=n, seconds=n / FS,
                         counters_L5=r["counters_L5"], wrong_bits=errs,
                         per_10k={x: 1e4 * v / max(1, 8 * n) for x, v in errs.items()},
                         step_size_share={int(q): float(pr[q] / max(1, n)) for q in range(16) if pr[q]}))
    np.savez_compressed(os.path.join(path, "session.npz"), **arr)
    json.dump(dict(level="L5 live session (input not repeatable; every byte checkable against L2 with --check)",
                   sea=a.sea, ebn0_db=SEA[a.sea], nlms=bool(a.nlms), harsh=bool(a.harsh), g_K=G_K, source=a.file or "microphone", runs=meta,
                   date=time.strftime("%Y-%m-%d %H:%M")), open(os.path.join(path, "session.json"), "w"), indent=1)
    try:
        fig.savefig(os.path.join(path, "screen.png"), dpi=110)
    except Exception:
        pass
    for m in meta:
        print(f"  {m['platform']:26s} {m['speed']:5g} m/s {m['ebn0_db']:4g} dB {m['seconds']:5.1f} s  wrong bits per 10,000: no correction "
              f"{m['per_10k']['r1']:7.1f}  frozen {m['per_10k']['r2']:7.2f}  smart {m['per_10k']['r3']:6.2f}  "
              f"mu mostly 2^-{max(m['step_size_share'], key=m['step_size_share'].get) if m['step_size_share'] else '-'}")
    print("saved:", path, (" | board error: " + S.error) if S.error else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
