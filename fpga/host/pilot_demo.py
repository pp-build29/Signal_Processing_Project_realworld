# pilot_demo.py -- M4 as a live demonstration: can R3 adapt without knowing the transmitted data?  One voice clip through the
# Boolean Board (level L5) on the triangle channel at S = 5 (a diver gliding, about 0.33 m/s at 12 kHz / 2000 symbol/s) and
# 10 dB.  After the known training preamble R3 adapts
#   supervised          against the true symbol (what all other results use; not possible on unknown data),
#   decision-directed   against its own decision, with a known pilot symbol every K symbols (K = 64, 16) or none.
# mu = 2^-6 and 2^-8.  Every decoded byte is checked against the bit-true model.
#   python pilot_demo.py [--step] [--play] [--out <speaker name part>] [--seconds 8] [--ebn0 10] [--port COMx]
# Results: results/payload/pilot_demo/ (WAV per run, summary.json).
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from scipy.io import wavfile
import protocol as P
import run_payload as RP
import app_ref as X
import l2_ref as R
from run_board import Board, find_port

S, SEED = 5, 1
NO_PILOT = dict(dd=1, pilot_K=1 << 15, pilot_len=0)
RUNS = [("supervised (knows every symbol)", 6, {}, "the reference: R3 is told every transmitted bit -- impossible on real data"),
        ("own decisions, no pilots", 6, NO_PILOT, "after training R3 learns only from its own decisions"),
        ("own decisions, 1 pilot every 64", 6, dict(dd=1, pilot_K=64, pilot_len=1), "one known symbol every 64 (1.6 % overhead)"),
        ("own decisions, 1 pilot every 16", 6, dict(dd=1, pilot_K=16, pilot_len=1), "one known symbol every 16 (6.25 % overhead)"),
        ("own decisions, no pilots, mu 2^-8", 8, NO_PILOT, "no pilots at all, but the calmer step size 2^-8")]
OUT = os.path.join(HERE, "results", "payload", "pilot_demo")


def model(seg, p, rx, ebn0):
    nt = RP.N_T; nb = len(seg); ntot = P.payload_total(nt, nb)
    pay = np.unpackbits(np.frombuffer(bytes(seg) + b"\0", np.uint8)).astype(np.int64)
    c = R.triangle_counter(ntot, nt, RP.C_LO, RP.C_HI, S)
    q = dict(X.OFF); q.update(rx)
    o = X.chain_ext(ntot, nt, p, ebn0, SEED, 0, c, rx=q, return_arrays=True, payload=pay)
    bits, rq, dq, yA, yF, eA, eF = o["arrays"]
    pk = lambda v: np.packbits((v >= 0).astype(np.uint8)).tobytes()
    sl = slice(nt + 2, nt + 2 + 8 * nb)
    assert pk(dq[sl]) == bytes(seg)
    return pk(rq[nt:nt + 8 * nb]), pk(yF[sl]), pk(yA[sl])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--seconds", type=float, default=8.0); ap.add_argument("--ebn0", type=float, default=10.0)
    ap.add_argument("--play", action="store_true"); ap.add_argument("--out", default=None); ap.add_argument("--port")
    ap.add_argument("--step", action="store_true", help="pause before each run (presentation mode)")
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
    if ident["version"] < 3:
        raise SystemExit("needs the application bitstream (version 3 or later)")
    if ident["version"] >= 4:
        b.s.write(P.z_frame())
    if ident["version"] >= 5:
        b.s.write(P.v_frame())
    sd = dev = None
    if a.play:
        import sounddevice as sd
        dev = RP.pick_device(sd, a.out, "out") if a.out else None

    view = None
    if a.step:
        from demo_view import View, wait_enter
        view = View("No known data (M4): own decisions and pilots -- on the FPGA")
    from demo_view import play_audio

    def play(f, label):
        if sd is not None:
            play_audio(sd, os.path.join(OUT, f), dev, view, label)

    print(f"Triangle channel S = {S} (a diver gliding, about 0.33 m/s), {a.ebn0:g} dB, noise seed {SEED}; "
          f"training preamble {RP.N_T} known symbols, then the clip", flush=True)
    if a.step:
        wait_enter("Press Enter to play the original clip... ", view); play("original.wav", "original")
    rows, all_ok = [], True
    for k, (name, p, rx, what) in enumerate(RUNS):
        if a.step:
            print(f"\n=== {k + 1}. {name}, mu = 2^-{p} ===\n  {what}", flush=True)
            wait_enter("Press Enter to run it on the board... ", view)
        b.s.write(P.ext_frame(dd=rx.get("dd", 0), pilot_K=rx.get("pilot_K", 1), pilot_len=rx.get("pilot_len", 1)))
        b.s.flush(); time.sleep(0.05)
        r1, r2, r3, rep, dt = RP.stream(b, RP.frame_for(len(seg), p, S, a.ebn0, SEED), seg)
        same = (r1, r2, r3) == model(seg, p, rx, a.ebn0); all_ok &= same
        e = [RP.bit_errors(x, seg) for x in (r1, r2, r3)]
        snr = RP.snr_db(orig, r3)
        tag = f"{k + 1}_R3"
        wavfile.write(os.path.join(OUT, tag + ".wav"), 8000, np.frombuffer(r3, np.uint8))
        rows.append(dict(run=name, mu=f"2^-{p}", settings=rx or "supervised", bit_errors=e, bits=8 * len(seg),
                         r3_audio_snr_db=snr, identical_to_L2=bool(same)))
        print(f"{k + 1}. {name:36s} mu=2^-{p} | bit errors R1 / R2 / R3 = {e[0]:6d} / {e[1]:5d} / {e[2]:6d} of {8 * len(seg)}"
              f" | R3 audio SNR {snr:5.1f} dB | board == model {same}", flush=True)
        if a.step:
            view.show(seg, r3, f"{k + 1}. {name},  mu = 2^-{p}",
                      f"Triangle S = {S} (a diver gliding, ~0.33 m/s), {a.ebn0:g} dB, after {RP.N_T} known training symbols.  "
                      f"{what}.  Audio SNR of what you hear (R3): {snr:.1f} dB", e, 8 * len(seg), same)
            play(tag + ".wav", f"{name}, R3")
    b.s.write(P.ext_frame()); b.s.flush()
    json.dump(dict(level="L5 board, every byte compared with L2", S=S, ebn0_db=a.ebn0, rows=rows, all_identical=all_ok,
                   date=time.strftime("%Y-%m-%d %H:%M")), open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    print("ALL IDENTICAL TO THE MODEL" if all_ok else "SOME DIFFER", flush=True)
    if a.play and not a.step:
        play("original.wav", "original")
        for k, r in enumerate(rows):
            play(f"{k + 1}_R3.wav", f"{r['run']}, R3")


if __name__ == "__main__":
    main()
