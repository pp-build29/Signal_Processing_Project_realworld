# underwater_demo.py -- live demo of the application: a voice (or whale) clip sent through the sea from a moving sender to a
# boat, with the sea and the receivers running on the Boolean Board in real time (level L5, application-extension bitstream).
#
# The clip is cut into stretches; in each stretch the sender moves faster (moored sensor -> drifting buoy -> diver -> underwater
# drone).  The sender's speed sets how fast the echoes change (Doppler: nu = v f_c / (c R_s), 12 kHz carrier, 2000 symbol/s,
# sound speed 1500 m/s), and the board's random-fading generator (M3) makes a sea with that speed.  Every stretch goes through
# the board twice through the same sea and the same noise:
#     "Standard modem"  = R3 with the fixed reaction setting mu = 2^-6 (the original design, rated to 0.12 m/s, M1)
#     "Smart modem"     = R3 with the self-tuning gearbox (M2, perturb and observe, mu = 2^-6 .. 2^-11)
#     "No echo correction" = R1 of the first pass.
# The screen shows, in plain words and in step with the sound you hear, how clear each receiver is, how many bits it gets
# wrong, and what reaction setting the smart modem picks.  Keys: 0 original, 1 no correction, 2 standard, 3 smart, space pause.
#
#   python underwater_demo.py                                   speech clip (Armstrong, NASA, public domain), moderate sea
#   python underwater_demo.py --clip demo_clips/humpback_whale_alaska.ogg --sea rough
#   python underwater_demo.py --replay results/demo/<run>       replay a saved run without the board (backup)
# Options: --port COMx, --sea calm|moderate|rough|stormy, --no-play, --volume, --out <audio device name part>
# Needs the version-3 bitstream vivado/bitstreams/top_boolean_m12_a16_r1_app1.bit on the board.
# Saved in results/demo/<clip>_<sea>/: the four sound tracks (wav), metrics.json, the final screen (png), run.npz (replay).
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, queue, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
from scipy.io import wavfile

FC, C_WATER, RS = 12e3, 1500.0, 2000.0          # acoustic modem: carrier, sound speed in water, symbol rate
RATED = 0.12                                    # m/s: speed rating of the fixed design at mu = 2^-6, 12 dB (M1)
GAIN = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * 2 ** 14)))
# standard modem setting, smart modem start setting and range, symbols per trial block; stretch k uses sea seed SOS_SEED0 + k
# and noise seed NOISE_SEED0 + k (shared with check_demo.py, which re-runs a saved demo through the bit-true model)
from check_demo import P_STD, P_SMART0, P_MIN, P_MAX, G_K, SOS_SEED0, NOISE_SEED0
JOURNEY = [("Sensor on a mooring line", 0.05), ("Drifting buoy", 0.10), ("Diver gliding", 0.30),
           ("Diver swimming", 0.50), ("Underwater drone", 1.50), ("Drone at top speed", 2.50)]
SEA = {"calm": 14.0, "moderate": 12.0, "rough": 10.0, "stormy": 8.0}
SRC = ("orig", "none", "standard", "smart")
NAMES = {"orig": "Original (what was sent)", "none": "R1: no equalizer", "standard": "R3, fixed step size 2^-6",
         "smart": "R3 + gearbox (chooses its step size)"}
COL = {"orig": "#333333", "none": "#9e9e9e", "standard": "#e8710a", "smart": "#1a73e8"}
SHORT = {"orig": "original", "none": "R1: no equalizer", "standard": "R3, fixed 2^-6", "smart": "R3 + gearbox"}
REACT = {6: "2^-6", 7: "2^-7", 8: "2^-8", 9: "2^-9", 10: "2^-10", 11: "2^-11"}
BLOCK = 2000                                    # clarity is measured over 0.25 s pieces
CAP = 45.0                                      # clarity shown for a piece with no wrong bits
FS = 8000


def nu_of(v):
    return v * FC / C_WATER / RS


def clarity(orig, rec):
    xo = orig.astype(float) - 128; xr = rec.astype(float) - 128
    e = np.sum((xo - xr) ** 2)
    return CAP if e == 0 else float(np.clip(10 * np.log10(max(np.sum(xo ** 2), 1.0) / e), -5, CAP))


def bit_err(a, b):
    return int(np.unpackbits(np.bitwise_xor(a, b)).sum())


# ------------------------------------------------------------------------------------------------------------ board side
def board_worker(b, clip, n_seg, stages, ebn0, q, stop):
    import protocol as P, run_payload as RP, app_lib as A
    try:
        for k, (name, v) in enumerate(stages):
            if stop.is_set():
                break
            seg = clip[k * n_seg:(k + 1) * n_seg].tobytes()
            inc, ph0 = A.sos_params(nu_of(v), 8, SOS_SEED0 + k)           # the same sea for both passes
            res, gear = {}, None
            for mode in ("standard", "smart"):
                b.s.write(P.ext_frame(gear=mode == "smart", fade=1, p_min=P_MIN, p_max=P_MAX, g_K=G_K, gain=GAIN, inc=inc, ph0=ph0))
                b.s.flush(); time.sleep(0.01)
                frame = RP.frame_for(len(seg), P_STD if mode == "standard" else P_SMART0, 1, ebn0, NOISE_SEED0 + k)

                def on_words(out, w0, w1, mode=mode):
                    q.put(("progress", k, mode, min(w1, len(seg)) / len(seg)))
                for attempt in range(3):          # a repeated frame restarts the run from the same seeds: same result
                    try:
                        r1, r2, r3, rep, dt = RP.stream(b, frame, seg, on_words=on_words)
                        break
                    except (TimeoutError, ValueError) as e:
                        q.put(("note", f"serial problem ({e}), repeating"))
                        if attempt == 2:
                            raise
                res[mode] = np.frombuffer(r3, np.uint8).copy()
                if mode == "standard":
                    res["none"] = np.frombuffer(r1, np.uint8).copy()
                else:
                    b.s.reset_input_buffer(); b.s.write(b"G")
                    gear = P.parse_gear(b.read_exact(P.GEAR_LEN, 2.0))
            q.put(("stage", k, res, gear))
        b.s.write(P.ext_frame()); b.s.flush()                             # extension off again
        q.put(("done",))
    except Exception as e:                                                # shown on screen, not lost in the thread
        q.put(("error", repr(e)))


# ------------------------------------------------------------------------------------------------------------ screen
class Screen:
    def __init__(self, clip, n_seg, stages, sea, clip_label, play, volume, out_dev):
        self.stages, self.n_seg, self.sea = stages, n_seg, sea
        self.total = n_seg * len(stages)
        self.buf = {s: np.full(self.total, 128, np.uint8) for s in SRC}
        self.buf["orig"][:] = clip[:self.total]
        nb = self.total // BLOCK
        self.clar = {s: np.full(nb, np.nan) for s in SRC[1:]}
        self.berr = {s: np.zeros(nb, int) for s in SRC[1:]}
        self.gear, self.prog, self.ready, self.pos = {}, (0, "standard", 0.0), 0, 0
        self.sel, self.paused, self.done, self.error, self.saved = "smart", False, False, None, False
        self.volume, self.t_last = volume, time.time()
        self.play = play
        T = self.total / FS
        self.t_stage = [k * n_seg / FS for k in range(len(stages) + 1)]

        plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
        self.fig = fig = plt.figure(figsize=(15.5, 8.7))
        try:
            fig.canvas.manager.set_window_title("Underwater voice link - live on the FPGA board")
        except Exception:
            pass
        gs = fig.add_gridspec(3, 3, height_ratios=[1.0, 1.35, 1.3], width_ratios=[1, 1.15, 1], hspace=0.55, wspace=0.28,
                              left=0.075, right=0.985, top=0.875, bottom=0.15)
        fig.suptitle(f"Sending sound through the sea to a boat  -  {clip_label}", fontsize=15, fontweight="bold", x=0.075,
                     ha="left")
        fig.text(0.075, 0.915, "The sea (moving echoes + sea noise) and every receiver run live on the FPGA board; "
                 "the laptop only sends the sound and plays what the boat hears.",
                 fontsize=10, color="#555")

        # speed of the sender along the journey
        ax = self.ax_speed = fig.add_subplot(gs[0, :2])
        sp = [v for _, v in stages]
        ax.step(self.t_stage, sp + [sp[-1]], where="post", color="#333", lw=2)
        ax.axhline(RATED, ls="--", color=COL["standard"], lw=1.2)
        ax.text(T, RATED * 1.12, f"rated speed of R3 at fixed 2^-6 ({RATED} m/s)", color=COL["standard"],
                ha="right", va="bottom", fontsize=9)
        ax.set_yscale("log"); ax.set_ylim(0.03, 9)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:g}"))
        ax.set_yticks([0.05, 0.1, 0.5, 1, 2.5])
        ax.set_ylabel("sender speed\n(metres per second)")
        ax.set_xlim(0, T); ax.set_xticklabels([])
        for k, (name, v) in enumerate(stages):
            ax.text((self.t_stage[k] + self.t_stage[k + 1]) / 2, 5.0, name.replace(" ", "\n", 1) if len(name) > 16 else name,
                    ha="center", va="center", fontsize=8.5,
                    color="#333")
        self.head1 = ax.axvline(0, color="#d93025", lw=1.5)

        # status box
        self.ax_txt = fig.add_subplot(gs[0, 2]); self.ax_txt.axis("off")
        self.txt = self.ax_txt.text(0, 1.05, "", va="top", ha="left", fontsize=10.5, linespacing=1.55,
                                    transform=self.ax_txt.transAxes)

        # clarity over time
        ax = self.ax_clar = fig.add_subplot(gs[1, :])
        ax.axhspan(-5, 10, color="#fce8e6", zorder=0); ax.axhspan(10, 25, color="#fef7e0", zorder=0)
        ax.axhspan(25, CAP + 5, color="#e6f4ea", zorder=0)
        for y, s in ((2.5, "garbled"), (17.5, "crackles"), (CAP - 5, "clear")):
            ax.text(T * 0.998, y, s, ha="right", va="center", fontsize=9, color="#777", style="italic")
        for t in self.t_stage[1:-1]:
            ax.axvline(t, color="#bbb", lw=0.8)
        tb = (np.arange(nb) + 1) * BLOCK / FS
        self.lc = {}
        for s in SRC[1:]:
            self.lc[s], = ax.plot(tb, self.clar[s], color=COL[s], lw=2.2 if s == "smart" else 1.6, label=SHORT[s])
        self.tb = tb
        ax.set_xlim(0, T); ax.set_ylim(-5, CAP + 5)
        ax.set_ylabel("sound clarity (dB)\nhigher = clearer"); ax.set_xlabel("time in the clip (seconds)")
        ax.set_title("How clear is what the boat hears?  (every 1/4 second)", loc="left", fontsize=11)
        ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=9, ncol=3, frameon=False)
        self.head2 = ax.axvline(0, color="#d93025", lw=1.5)

        # wrong bits in this stretch
        ax = self.ax_err = fig.add_subplot(gs[2, 0])
        self.bars = ax.barh([2, 1, 0], [0.05] * 3, color=[COL[s] for s in SRC[1:]], height=0.6)
        ax.set_yticks([2, 1, 0]); ax.set_yticklabels(["R1", "R3\nfixed 2^-6", "R3 +\ngearbox"])
        ax.set_xscale("log"); ax.set_xlim(0.05, 2000)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}"))
        ax.set_xlabel("wrong bits per 10,000 received")
        ax.set_title("Mistakes in this stretch, so far", loc="left", fontsize=11)
        self.bar_txt = [ax.text(0.06, y, "", va="center", fontsize=9, fontweight="bold") for y in (2, 1, 0)]

        # waveform
        ax = self.ax_w = fig.add_subplot(gs[2, 1])
        self.tw = np.arange(-FS // 2, 0) / FS
        self.lw_o, = ax.plot(self.tw, np.zeros_like(self.tw), color="#444", lw=0.9, label="what was sent")
        self.lw_r, = ax.plot(self.tw, np.zeros_like(self.tw), color=COL["smart"], lw=0.9, alpha=0.85, label="what you hear")
        ax.set_ylim(-135, 135); ax.set_xlim(self.tw[0], 0); ax.set_yticks([])
        ax.set_xlabel("last half second"); ax.set_title("Sound wave: sent vs heard", loc="left", fontsize=11)
        ax.legend(loc="upper left", fontsize=8, ncol=2)

        # smart modem reaction setting
        ax = self.ax_g = fig.add_subplot(gs[2, 2])
        ps = list(REACT)
        self.gbars = ax.bar(range(len(ps)), [0] * len(ps), color=COL["smart"], width=0.65)
        ax.set_xticks(range(len(ps))); ax.set_xticklabels([REACT[p] for p in ps], fontsize=9)
        ax.set_ylim(0, 115); ax.set_yticks([0, 25, 50, 75, 100]); ax.set_ylabel("% of the time")
        ax.set_title("R3 + gearbox: step size it chooses", loc="left", fontsize=11)
        self.g_txt = ax.text(0.02, 0.95, "", transform=ax.transAxes, ha="left", va="top", fontsize=9, color="#333")

        # buttons
        from matplotlib.widgets import Button
        self.btns = []
        lab = {"orig": "0  original", "none": "1  R1", "standard": "2  R3 fixed 2^-6", "smart": "3  R3 + gearbox"}
        for i, s in enumerate(SRC):
            bax = fig.add_axes([0.075 + 0.13 * i, 0.012, 0.12, 0.042])
            bt = Button(bax, lab[s], color=COL[s], hovercolor="#ccc")
            bt.label.set_color("white"); bt.label.set_fontweight("bold")
            bt.on_clicked(lambda ev, s=s: self.select(s)); self.btns.append(bt)
        fig.text(0.61, 0.033, "keys 0-3: choose what you hear      space: pause", fontsize=9, color="#666", va="center")
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)

        self.stream = None
        if play:
            import sounddevice as sd, run_payload as RP
            dev = RP.pick_device(sd, out_dev, "out") if out_dev else None
            self.stream = sd.RawOutputStream(samplerate=FS, channels=1, dtype="uint8", blocksize=400, device=dev,
                                             callback=self.audio_cb)
            self.stream.start()

    # ---- audio and keys
    def audio_cb(self, outdata, frames, t, status):
        if not self.paused and self.pos + frames <= self.ready:
            x = self.buf[self.sel][self.pos:self.pos + frames].astype(np.float64) - 128
            outdata[:] = np.clip(np.round(128 + self.volume * x), 0, 255).astype(np.uint8).tobytes()
            self.pos += frames
        else:
            outdata[:] = bytes([128]) * frames

    def on_key(self, ev):
        if ev.key in ("0", "1", "2", "3"):
            self.select(SRC[int(ev.key)])
        elif ev.key == " ":
            self.paused = not self.paused

    def select(self, s):
        self.sel = s
        self.lw_r.set_color(COL[s])

    # ---- data from the board
    def add_stage(self, k, res, gear):
        a, b = k * self.n_seg, (k + 1) * self.n_seg
        for s in ("none", "standard", "smart"):
            self.buf[s][a:b] = res[s][:b - a]
        for j in range(a // BLOCK, b // BLOCK):
            o = self.buf["orig"][j * BLOCK:(j + 1) * BLOCK]
            for s in ("none", "standard", "smart"):
                r = self.buf[s][j * BLOCK:(j + 1) * BLOCK]
                self.clar[s][j] = clarity(o, r); self.berr[s][j] = bit_err(o, r)
        self.gear[k] = gear
        self.ready = b

    # ---- drawing
    def update(self):
        if not self.play and not self.paused:                               # no sound card: a real-time clock instead
            self.pos = min(self.ready, self.pos + int((time.time() - self.t_last) * FS))
        self.t_last = time.time()
        pos = self.pos
        t = pos / FS
        k = min(len(self.stages) - 1, pos // self.n_seg)
        self.head1.set_xdata([t, t]); self.head2.set_xdata([t, t])
        jb = pos // BLOCK
        for s in SRC[1:]:
            y = self.clar[s].copy(); y[jb:] = np.nan
            self.lc[s].set_ydata(y)
        # mistakes so far in the stretch being heard
        a = (k * self.n_seg) // BLOCK
        heard = max(0, jb - a)
        for i, s in enumerate(SRC[1:]):
            e = int(self.berr[s][a:a + heard].sum()); nbits = heard * BLOCK * 8
            r = 1e4 * e / nbits if nbits else 0.0
            self.bars[i].set_width(max(r, 0.05))
            self.bar_txt[i].set_text("" if not nbits else (f"{r:.1f}" if r < 100 else f"{r:.0f}") if e else "0")
            self.bar_txt[i].set_x(max(r, 0.05) * 1.15)
        # waveform
        lo = max(0, pos - FS // 2)
        o = np.zeros(FS // 2); r = np.zeros(FS // 2)
        o[FS // 2 - (pos - lo):] = self.buf["orig"][lo:pos].astype(float) - 128
        r[FS // 2 - (pos - lo):] = self.buf[self.sel][lo:pos].astype(float) - 128
        self.lw_o.set_ydata(o); self.lw_r.set_ydata(r)
        # smart modem settings in this stretch
        g = self.gear.get(k) if pos < self.ready or self.done else None
        if g:
            tot = max(1, sum(g["residency"].values()))
            for i, p in enumerate(REACT):
                self.gbars[i].set_height(100 * g["residency"].get(p, 0) / tot)
            top = max(g["residency"], key=g["residency"].get)
            self.g_txt.set_text(f"mostly {REACT[top]} in this stretch\n"
                                f"(R3 fixed: always 2^-6)")
        # status
        name, v = self.stages[k]
        ratio = v / RATED
        lim = (f"echoes change {ratio:.0f}x faster than the\nrated speed of R3 at 2^-6" if ratio >= 1.5 else
               "within the rated speed of R3 at 2^-6" if ratio <= 1 else "just past the rated speed of R3 at 2^-6")
        kp, mode, fr = self.prog
        if self.error:
            board = f"board: ERROR {self.error[:60]}"
        elif self.done:
            board = "board: all stretches sent"
        else:
            board = f"board: stretch {kp + 1}/{len(self.stages)}, {'R3 fixed 2^-6' if mode == 'standard' else 'R3 + gearbox'}, {100 * fr:.0f} %"
        if pos == 0 and self.ready == 0:
            heard_line = "first stretch is going through the board ..."
        else:
            heard_line = f"you hear: {SHORT[self.sel]}" + ("   (paused)" if self.paused else "")
        self.txt.set_text(f"$\\bf{{Now:}}$ {name}, {v:g} m/s\n{lim}\n"
                          f"sea noise: {self.sea}\n{heard_line}\n{board}")
        self.txt.set_color("#b00020" if self.error else "#222")
        self.fig.canvas.draw_idle()


def save_run(scr, outdir, meta):
    os.makedirs(outdir, exist_ok=True)
    for s in SRC:
        wavfile.write(os.path.join(outdir, f"{s}.wav"), FS, scr.buf[s])
    rows = []
    for k, (name, v) in enumerate(scr.stages):
        a, b = k * scr.n_seg, (k + 1) * scr.n_seg
        row = dict(stretch=name, speed_m_s=v, nu=nu_of(v), times_rated_speed=v / RATED)
        for s in SRC[1:]:
            e = bit_err(scr.buf["orig"][a:b], scr.buf[s][a:b])
            row[s] = dict(wrong_bits=e, per_10k=1e4 * e / (8 * (b - a)), clarity_db=clarity(scr.buf["orig"][a:b], scr.buf[s][a:b]))
        g = scr.gear.get(k)
        row["smart_gear"] = None if g is None else dict(p_end=g["p"], switches=g["switches"],
                                                         residency={str(p): n for p, n in g["residency"].items()})
        rows.append(row)
    meta = dict(meta, stretches=rows)
    json.dump(meta, open(os.path.join(outdir, "metrics.json"), "w"), indent=1)
    np.savez_compressed(os.path.join(outdir, "run.npz"), **{s: scr.buf[s] for s in SRC},
                        meta=json.dumps(dict(meta, gear={str(k): g for k, g in scr.gear.items()})))
    scr.fig.savefig(os.path.join(outdir, "screen.png"), dpi=110)
    print("saved:", outdir)
    for r in rows:
        print(f"  {r['stretch']:26s} {r['speed_m_s']:4.2f} m/s  wrong bits per 10,000: R1 {r['none']['per_10k']:7.1f}  "
              f"R3 fixed 2^-6 {r['standard']['per_10k']:6.2f}  R3+gearbox {r['smart']['per_10k']:6.2f}   clarity dB: "
              f"{r['none']['clarity_db']:5.1f} / {r['standard']['clarity_db']:5.1f} / {r['smart']['clarity_db']:5.1f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--sea", default="moderate", choices=list(SEA))
    ap.add_argument("--port"); ap.add_argument("--out", default="")
    ap.add_argument("--no-play", action="store_true"); ap.add_argument("--volume", type=float, default=1.0)
    ap.add_argument("--replay", help="folder of a saved run (no board needed)")
    ap.add_argument("--close-at-end", action="store_true", help="close the window 3 s after the journey ends")
    a = ap.parse_args()
    q, stop = queue.Queue(), threading.Event()

    if a.replay:
        z = np.load(os.path.join(a.replay, "run.npz"))
        meta = json.loads(str(z["meta"]))
        stages = [(r["stretch"], r["speed_m_s"]) for r in meta["stretches"]]
        clip = z["orig"]; n_seg = len(clip) // len(stages)
        scr = Screen(clip, n_seg, stages, meta["sea"], meta["clip_label"] + "  (saved run)", not a.no_play, a.volume, a.out)
        for k in range(len(stages)):
            g = meta["gear"].get(str(k))
            if g:
                g = dict(g, residency={int(p): n for p, n in g["residency"].items()})
            scr.add_stage(k, {s: z[s][k * n_seg:(k + 1) * n_seg] for s in SRC[1:]}, g)
        scr.done, scr.saved = True, True
        outdir, meta = a.replay, meta
    else:
        import run_payload as RP
        from run_board import Board, find_port
        clip = RP.load_clip(a.clip, 60.0)
        n_seg = (len(clip) // len(JOURNEY)) // BLOCK * BLOCK
        b = Board(a.port or find_port())
        ident = b.ident()
        if ident["version"] < 3:
            raise SystemExit("the board has no application extension (version < 3): program "
                             "vivado/bitstreams/top_boolean_m12_a16_r1_app1.bit first")
        import protocol as PR                                      # settings of other demos persist until reset: clear them
        if ident["version"] >= 4:
            b.s.write(PR.z_frame())
        if ident["version"] >= 5:
            b.s.write(PR.v_frame())
        b.s.flush(); time.sleep(0.05)
        base = os.path.splitext(os.path.basename(a.clip))[0]
        label = {"armstrong_small_step": "Neil Armstrong's voice (NASA, public domain)",
                 "humpback_whale_alaska": "humpback whale song (NOAA, public domain)"}.get(base, base)
        scr = Screen(clip, n_seg, JOURNEY, a.sea, label, not a.no_play, a.volume, a.out)
        meta = dict(clip=os.path.basename(a.clip), clip_label=label, sea=a.sea, ebn0_db=SEA[a.sea], board=ident,
                    carrier_hz=FC, symbol_rate=RS, sound_speed=C_WATER, rated_speed_m_s=RATED,
                    standard_mu=f"2^-{P_STD}", smart="gearbox mu 2^-6..2^-11, block 4096 symbols, start 2^-8",
                    date=time.strftime("%Y-%m-%d %H:%M"))
        outdir = os.path.join(HERE, "results", "demo", f"{base}_{a.sea}")
        th = threading.Thread(target=board_worker, args=(b, clip, n_seg, JOURNEY, SEA[a.sea], q, stop), daemon=True)
        th.start()

    plt.show(block=False)

    def tick():
        try:
            while True:
                m = q.get_nowait()
                if m[0] == "progress":
                    scr.prog = (m[1], m[2], m[3])
                elif m[0] == "stage":
                    scr.add_stage(m[1], m[2], m[3])
                elif m[0] == "done":
                    scr.done = True
                elif m[0] == "error":
                    scr.error = m[1]; print("board error:", m[1])
                elif m[0] == "note":
                    print(m[1])
        except queue.Empty:
            pass
        scr.update()
        if scr.done and not scr.saved and scr.pos >= scr.total:
            scr.saved = True
            save_run(scr, outdir, meta)
        if a.close_at_end and scr.done and scr.pos >= scr.total:
            scr.t_end = getattr(scr, "t_end", time.time())
            if time.time() - scr.t_end > 3:
                plt.close(scr.fig)

    timer = scr.fig.canvas.new_timer(interval=100)
    timer.add_callback(tick); timer.start()
    plt.show()
    stop.set()
    if scr.stream:
        scr.stream.stop(); scr.stream.close()
    if not a.replay and scr.done and not scr.saved:          # window closed before the end of playback: still save
        save_run(scr, outdir, meta)


if __name__ == "__main__":
    main()
