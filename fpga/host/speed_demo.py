# speed_demo.py -- M1 as a live demonstration: one voice clip through the Boolean Board (level L5) for four underwater
# senders, each mapped onto the board's variation rate S by the speed rating (S = 1/(152 nu), nu = v f_c / (c R_s),
# 12 kHz carrier, 2000 symbol/s), and received by R3 with the step size the rating gives (mu = 2^-8 for the moored
# sensor; 2^-6, the fastest-rated step size, for the others).  Every decoded byte is checked against the bit-true model.
# You hear R3's audio for each sender, in order of speed; the table shows the bit errors of R1, R2 and R3.
#   python speed_demo.py [--seconds 8] [--ebn0 12] [--play] [--step] [--out <speaker name part>] [--port COMx]
#   --step: before each sender, show its settings and wait for Enter; play each result right after its run.
# Results: results/payload/speed_demo/ (WAV per sender, summary.json).
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from scipy.io import wavfile
import protocol as P
import run_payload as RP
from run_board import Board, find_port

FC, C, RS, RATED = 12e3, 1500.0, 2000.0, 0.117
SENDERS = [("moored sensor", 0.05, 8), ("drifting buoy", 0.10, 6), ("diver", 0.50, 6), ("underwater vehicle", 1.50, 6)]
OUT = os.path.join(HERE, "results", "payload", "speed_demo")


def S_of(v):
    return max(1, round(1.0 / (152 * v * FC / C / RS)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--seconds", type=float, default=8.0); ap.add_argument("--ebn0", type=float, default=12.0)
    ap.add_argument("--play", action="store_true"); ap.add_argument("--out", default=None); ap.add_argument("--port")
    ap.add_argument("--step", action="store_true", help="pause before each sender (presentation mode)")
    a = ap.parse_args()
    global OUT
    base = os.path.splitext(os.path.basename(a.file))[0]
    if base != "armstrong_small_step":                       # other clips: results in their own folder
        OUT = OUT + "_" + base
    os.makedirs(OUT, exist_ok=True)
    seg = RP.load_clip(a.file, a.seconds).astype(np.uint8).tobytes()
    orig = np.frombuffer(seg, np.uint8)
    wavfile.write(os.path.join(OUT, "original.wav"), 8000, orig)
    b = Board(a.port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
    if ident["version"] >= 3:
        b.s.write(P.ext_frame())
    if ident["version"] >= 4:
        b.s.write(P.z_frame())
    if ident["version"] >= 5:
        b.s.write(P.v_frame())
    b.s.flush(); time.sleep(0.05)
    sd = dev = None
    if a.play:
        import sounddevice as sd
        dev = RP.pick_device(sd, a.out, "out") if a.out else None

    view = None
    if a.step:
        from demo_view import View, wait_enter
        view = View("Speed rating (M1): one voice, four underwater senders -- on the FPGA")
    from demo_view import play_audio

    def play(f, label):
        if sd is not None:
            play_audio(sd, os.path.join(OUT, f), dev, view, label)

    if a.step:
        wait_enter("Press Enter to play the original clip... ", view)
        play("original.wav", "original")
    head = (f"{'sender':20s} {'speed':>8s} {'x rated':>8s} {'S':>4s} {'mu':>6s} | bit errors R1 / R2 / R3 (of {8 * len(seg)})"
            f" | R3 audio SNR | board == model")
    print("\n" + head, flush=True)
    rows, all_ok = [], True
    for name, v, p in SENDERS:
        S = S_of(v)
        if a.step:
            nu = v * FC / C / RS
            print(f"\n=== {name}: {v} m/s ({v / RATED:.1f} x the rated 0.12 m/s) ===")
            print(f"  f_D = v f_c / c = {v * FC / C:.1f} Hz,  nu = f_D / R_s = {nu:.5f} cycles/symbol,"
                  f"  S = 1/(152 nu) = {1 / (152 * nu):.1f} -> run at S = {S}")
            print(f"  mu = 2^-{p},  {a.ebn0:g} dB,  noise seed 1", flush=True)
            wait_enter("Press Enter to run it on the board... ", view)
        r1, r2, r3, rep, dt = RP.stream(b, RP.frame_for(len(seg), p, S, a.ebn0, 1), seg)
        (m1, m2, m3), cnt = RP.l2_decisions(seg, ident, p, S, a.ebn0, 1)
        same = (r1, r2, r3) == (m1, m2, m3) and cnt == rep["counters"]; all_ok &= same
        e = [RP.bit_errors(x, seg) for x in (r1, r2, r3)]
        snr = RP.snr_db(orig, r3)
        tag = name.replace(" ", "_")
        wavfile.write(os.path.join(OUT, f"{tag}_R3.wav"), 8000, np.frombuffer(r3, np.uint8))
        rows.append(dict(sender=name, speed_mps=v, times_rated=v / RATED, S=S, mu=f"2^-{p}", bit_errors=e, bits=8 * len(seg),
                         r3_audio_snr_db=snr, identical_to_L2=bool(same)))
        print(f"{name:20s} {v:6.2f}m/s {v / RATED:7.1f}x {S:4d} {'2^-%d' % p:>6s} | {e[0]:6d} / {e[1]:5d} / {e[2]:5d}"
              f" | {snr:6.1f} dB | {same}", flush=True)
        if a.step:
            view.show(seg, r3, f"{name}: {v} m/s  ({v / RATED:.1f} x the rated 0.12 m/s)",
                      f"12 kHz carrier, 2000 symbol/s, {a.ebn0:g} dB  ->  S = {S}, mu = 2^-{p}.  "
                      f"Audio SNR of what you hear (R3): {snr:.1f} dB", e, 8 * len(seg), same)
            play(f"{tag}_R3.wav", f"{name}, R3")
    json.dump(dict(level="L5 board, every byte compared with L2", ebn0_db=a.ebn0, clip=os.path.basename(a.file), rows=rows,
                   all_identical=all_ok, date=time.strftime("%Y-%m-%d %H:%M")),
              open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    print("ALL IDENTICAL TO THE MODEL" if all_ok else "SOME DIFFER", flush=True)
    if a.play and not a.step:
        play("original.wav", "original")
        for r in rows:
            play(r["sender"].replace(" ", "_") + "_R3.wav", f"{r['sender']} ({r['speed_mps']} m/s), R3")


if __name__ == "__main__":
    main()
