# demo_view.py -- result window for the step-by-step board demos (speed_demo, nlms_audio, sea_demo, pilot_demo):
# after each board run it shows the original and the received waveform (samples with a wrong bit in red), the bit errors
# of R1 / R2 / R3, and whether the board's bytes equal the bit-true model.  Display only.
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import numpy as np


class View:
    def __init__(self, title):
        import matplotlib
        matplotlib.use("TkAgg")
        import matplotlib.pyplot as plt
        self.plt = plt
        plt.ion()
        self.fig = plt.figure(figsize=(12, 6.6))
        self.fig.canvas.manager.set_window_title(title)
        gs = self.fig.add_gridspec(3, 1, height_ratios=[0.55, 1, 1], hspace=0.45, left=0.06, right=0.98, top=0.95, bottom=0.08)
        self.ax_t = self.fig.add_subplot(gs[0]); self.ax_t.axis("off")
        self.ax_o = self.fig.add_subplot(gs[1]); self.ax_r = self.fig.add_subplot(gs[2], sharex=self.ax_o)
        self.fig.suptitle(title, fontsize=13, fontweight="bold")
        plt.show(block=False); plt.pause(0.05)

    def show(self, orig, rec, heading, detail, errors, n_bits, same, labels=("R1", "R2", "R3")):
        """orig, rec: uint8 audio (8 kHz); errors: bit errors per receiver; rec is the receiver that is played."""
        o = np.frombuffer(bytes(orig), np.uint8).astype(float) - 128
        r = np.frombuffer(bytes(rec), np.uint8).astype(float) - 128
        t = np.arange(len(o)) / 8000.0
        bad = np.frombuffer(bytes(orig), np.uint8) != np.frombuffer(bytes(rec), np.uint8)
        self.ax_t.clear(); self.ax_t.axis("off")
        self.ax_t.text(0, 0.95, heading, fontsize=14, fontweight="bold", va="top")
        import textwrap
        self.ax_t.text(0, 0.62, textwrap.fill(detail, 140), fontsize=10, va="top", color="#333")
        errs = "    ".join(f"{lab}: {e:,} wrong bits" for lab, e in zip(labels, errors))
        self.ax_t.text(0, 0.12, f"{errs}   (of {n_bits:,})", fontsize=12, va="top")
        self.ax_t.text(1, 0.12, "board == bit-true model" if same else "BOARD DIFFERS FROM MODEL", fontsize=12, va="top",
                       ha="right", color="#0b8043" if same else "#c5221f", fontweight="bold")
        for ax, y, lab in ((self.ax_o, o, "original (sent)"), (self.ax_r, r, f"received by {labels[-1]} (played)")):
            ax.clear(); ax.plot(t, y, lw=0.4, color="#1a73e8"); ax.set_ylim(-130, 130)
            ax.set_ylabel(lab, fontsize=9); ax.grid(alpha=0.3)
        if bad.any():
            self.ax_r.plot(t[bad], r[bad], ".", ms=2.5, color="#c5221f", label=f"{int(bad.sum()):,} samples with a wrong bit")
            self.ax_r.legend(loc="upper right", fontsize=9)
        self.ax_r.set_xlabel("time (s)")
        self.fig.canvas.draw_idle(); self.plt.pause(0.05)

    def wait(self, seconds):
        self.plt.pause(seconds)


def wait_enter(prompt, view=None):
    """Like input(prompt), but keeps the result window responsive while waiting (Windows console)."""
    import sys
    if view is None or not sys.stdin.isatty():
        return input(prompt)
    import msvcrt
    print(prompt, end="", flush=True)
    while True:
        while msvcrt.kbhit():
            if msvcrt.getwch() in ("\r", "\n"):
                print(flush=True)
                return ""
        view.wait(0.1)


def play_audio(sd, wav_path, dev, view=None, label=""):
    """Play an 8-bit WAV and keep the result window responsive while it plays."""
    import time
    from scipy.io import wavfile
    fs, x = wavfile.read(wav_path)
    print("  playing", label, flush=True)
    sd.play((x.astype(np.float32) - 128) / 128, fs, device=dev)
    t_end = time.time() + len(x) / fs + 0.2
    while time.time() < t_end:
        if view is not None:
            view.wait(0.1)
        else:
            time.sleep(0.1)
    sd.wait(); time.sleep(0.6)
