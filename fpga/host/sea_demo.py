# sea_demo.py -- M3 and the harder seas as a live demonstration: one voice clip from a sender at the rated speed (drifting
# buoy, 0.1 m/s; 12 kHz carrier, 2000 symbol/s) through three seas on the Boolean Board (level L5):
#   1. the triangle channel that sets the speed rating (S = 1/(152 nu) = 16),
#   2. random Jakes fading (M3, sum of 8 sinusoids at the same Doppler, centred),
#   3. a harsh sea: the same fading centred at the harsh end (c = 97) with abrupt jumps (bitstream v4 features),
# all received by R3 at the rated step size mu = 2^-6, and finally the harsh sea again with mu = 2^-8.
# Every decoded byte is checked against the bit-true model.
#   python sea_demo.py [--step] [--play] [--out <speaker name part>] [--seconds 8] [--ebn0 12] [--port COMx]
# Results: results/payload/sea_demo/ (WAV per run, summary.json).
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
import app_lib as A
import l2_ref as R
from run_board import Board, find_port

FC, C, RS, V = 12e3, 1500.0, 2000.0, 0.10
NU = V * FC / C / RS
S_TRI = max(1, round(1.0 / (152 * NU)))
SOS_SEED, NOISE_SEED = 300, 1
HARSH = dict(c_mid=97, jump_gap=20000, jump_size=19)
RUNS = [("triangle (the rating's channel)", "tri", 6, "the channel the speed rating was measured on"),
        ("random Jakes fading (M3)", "jakes", 6, "the textbook model of a moving sender: random, mostly near its average"),
        ("harsh sea with jumps", "harsh", 6, "fading that lingers at the harsh end, plus sudden jumps (a path appearing)"),
        ("harsh sea, smaller step", "harsh", 8, "same harsh sea, mu = 2^-8 instead of 2^-6")]
OUT = os.path.join(HERE, "results", "payload", "sea_demo")


def model(seg, kind, p, ebn0):
    nt = RP.N_T; nb = len(seg); ntot = P.payload_total(nt, nb)
    pay = np.unpackbits(np.frombuffer(bytes(seg) + b"\0", np.uint8)).astype(np.int64)
    if kind == "tri":
        c = R.triangle_counter(ntot, nt, RP.C_LO, RP.C_HI, S_TRI)
    else:
        c = X.trajectory("sos", ntot, nt, nu=NU, seed=SOS_SEED, **(HARSH if kind == "harsh" else {}))
    o = X.chain_ext(ntot, nt, p, ebn0, NOISE_SEED, 0, c, rx=dict(X.OFF), return_arrays=True, payload=pay)
    bits, rq, dq, yA, yF, eA, eF = o["arrays"]
    pk = lambda v: np.packbits((v >= 0).astype(np.uint8)).tobytes()
    sl = slice(nt + 2, nt + 2 + 8 * nb)
    assert pk(dq[sl]) == bytes(seg)
    return pk(rq[nt:nt + 8 * nb]), pk(yF[sl]), pk(yA[sl])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--seconds", type=float, default=8.0); ap.add_argument("--ebn0", type=float, default=12.0)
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
    if ident["version"] < 4:
        raise SystemExit("needs bitstream version 4 or 5 (harsh sea and jumps)")
    if ident["version"] >= 5:
        b.s.write(P.v_frame())
    sd = dev = None
    if a.play:
        import sounddevice as sd
        dev = RP.pick_device(sd, a.out, "out") if a.out else None

    view = None
    if a.step:
        from demo_view import View, wait_enter
        view = View("Is the rating right in a real sea? (M3, harder seas) -- on the FPGA")
    from demo_view import play_audio

    def play(f, label):
        if sd is not None:
            play_audio(sd, os.path.join(OUT, f), dev, view, label)

    print(f"Sender: drifting buoy, {V} m/s (about the rated 0.12 m/s): nu = {NU:.5f} cycles/symbol, triangle S = {S_TRI}; "
          f"{a.ebn0:g} dB; noise seed {NOISE_SEED}, sea seed {SOS_SEED}", flush=True)
    if a.step:
        wait_enter("Press Enter to play the original clip... ", view); play("original.wav", "original")
    rows, all_ok = [], True
    for k, (name, kind, p, what) in enumerate(RUNS):
        if a.step:
            print(f"\n=== {k + 1}. {name}, mu = 2^-{p} ===\n  {what}", flush=True)
            wait_enter("Press Enter to run it on the board... ", view)
        if kind == "tri":
            b.s.write(P.ext_frame()); b.s.write(P.z_frame())
            frame = RP.frame_for(len(seg), p, S_TRI, a.ebn0, NOISE_SEED)
        else:
            inc, ph0 = A.sos_params(NU, 8, SOS_SEED)
            b.s.write(P.ext_frame(fade=1, gain=A.SOS_GAIN, inc=inc, ph0=ph0))
            b.s.write(P.z_from(None, dict(HARSH, seed=SOS_SEED) if kind == "harsh" else None))
            frame = RP.frame_for(len(seg), p, 1, a.ebn0, NOISE_SEED)
        b.s.flush(); time.sleep(0.05)
        r1, r2, r3, rep, dt = RP.stream(b, frame, seg)
        same = (r1, r2, r3) == model(seg, kind, p, a.ebn0); all_ok &= same
        e = [RP.bit_errors(x, seg) for x in (r1, r2, r3)]
        snr = RP.snr_db(orig, r3)
        tag = f"{k + 1}_{kind}_mu{p}"
        wavfile.write(os.path.join(OUT, tag + "_R3.wav"), 8000, np.frombuffer(r3, np.uint8))
        rows.append(dict(run=name, sea=kind, mu=f"2^-{p}", bit_errors=e, bits=8 * len(seg), r3_audio_snr_db=snr,
                         identical_to_L2=bool(same)))
        print(f"{k + 1}. {name:32s} mu=2^-{p} | bit errors R1 / R2 / R3 = {e[0]:6d} / {e[1]:5d} / {e[2]:5d} of {8 * len(seg)}"
              f" | R3 audio SNR {snr:5.1f} dB | board == model {same}", flush=True)
        if a.step:
            view.show(seg, r3, f"{k + 1}. {name},  mu = 2^-{p}",
                      f"Drifting buoy, {V} m/s (the rated speed), {a.ebn0:g} dB.  {what}.  "
                      f"Audio SNR of what you hear (R3): {snr:.1f} dB", e, 8 * len(seg), same)
            play(tag + "_R3.wav", f"{name}, R3")
    b.s.write(P.ext_frame()); b.s.write(P.z_frame()); b.s.flush()
    json.dump(dict(level="L5 board, every byte compared with L2", speed_mps=V, nu=NU, S_triangle=S_TRI, ebn0_db=a.ebn0,
                   rows=rows, all_identical=all_ok, date=time.strftime("%Y-%m-%d %H:%M")),
              open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    print("ALL IDENTICAL TO THE MODEL" if all_ok else "SOME DIFFER", flush=True)
    if a.play and not a.step:
        play("original.wav", "original")
        for k, r in enumerate(rows):
            play(f"{k + 1}_{r['sea']}_mu{r['mu'][3:]}_R3.wav", f"{r['run']}, R3")


if __name__ == "__main__":
    main()
