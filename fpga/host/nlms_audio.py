# nlms_audio.py -- hear the worth of NLMS (final report, Sec. 10.8): a voice clip through the board's triangle channel
# (S = 28, 12 dB) at the nominal level and with the whole received signal 9 dB louder (v5 gain table + scaled noise, the
# SNR unchanged), received by the board's LMS (mu = 2^-7) and by the board's power-of-two NLMS (mu = 2^-7, nlms_k0 = 28),
# both tuned at the nominal level.  Every decoded byte is checked against the bit-true model (L5 == L2).
#   python nlms_audio.py [--file clip] [--seconds 12] [--play] [--out <speaker name part>]
# Results: results/payload/nlms_level_audio/ (WAV per case, summary.json).
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from scipy.io import wavfile
import protocol as P
import run_payload as RP
import l2_ref as R
import app_ref as X
from run_board import Board, find_port
from nlms_level import level_kw, S

P_MU, SEED = 7, 1
CASES = [("nominal_LMS", 0, {}), ("plus9dB_LMS", 9, {}), ("plus9dB_NLMS", 9, dict(nlms=1, nlms_k0=28))]
OUT = os.path.join(HERE, "results", "payload", "nlms_level_audio")


def model(seg, kw, ebn0, rx):
    nt = RP.N_T; nb = len(seg); ntot = P.payload_total(nt, nb)
    pay = np.unpackbits(np.frombuffer(bytes(seg) + b"\0", np.uint8)).astype(np.int64)
    c = R.triangle_counter(ntot, nt, RP.C_LO, RP.C_HI, S)
    o = dict(X.OFF); o.update(rx)
    r = X.chain_ext(ntot, nt, P_MU, ebn0, SEED, 0, c, rx=o, v5=kw, return_arrays=True, payload=pay)
    bits, rq, dq, yA, yF, eA, eF = r["arrays"]
    pk = lambda v: np.packbits((v >= 0).astype(np.uint8)).tobytes()
    sl = slice(nt + 2, nt + 2 + 8 * nb)
    assert pk(dq[sl]) == bytes(seg)
    return pk(rq[nt:nt + 8 * nb]), pk(yF[sl]), pk(yA[sl])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--seconds", type=float, default=12.0)
    ap.add_argument("--play", action="store_true"); ap.add_argument("--out", default=None); ap.add_argument("--port")
    ap.add_argument("--step", action="store_true", help="pause before each run (presentation mode); play each result after it")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    seg = RP.load_clip(a.file, a.seconds).astype(np.uint8).tobytes()
    b = Board(a.port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
    if ident["version"] < 5:
        raise SystemExit("needs the version-5 bitstream (app3)")
    wavfile.write(os.path.join(OUT, "original.wav"), 8000, np.frombuffer(seg, np.uint8))
    sd = dev = None
    if a.play:
        import sounddevice as sd
        dev = RP.pick_device(sd, a.out, "out") if a.out else None

    view = None
    if a.step:
        from demo_view import View, wait_enter
        view = View("NLMS against an unknown signal level -- on the FPGA")
    from demo_view import play_audio

    def play(name):
        if sd is not None:
            play_audio(sd, os.path.join(OUT, name + ".wav"), dev, view, name)

    print(f"Triangle channel S = {S}, SNR 12 dB (signal and noise scaled together), mu = 2^-{P_MU} for both receivers, "
          f"noise seed {SEED}", flush=True)
    if a.step:
        wait_enter("Press Enter to play the original clip... ", view); play("original")
    rows, all_ok = [], True
    for name, gdb, rx in CASES:
        if a.step:
            what = ("the level the receivers were tuned for" if gdb == 0 else
                    f"the whole received signal {gdb} dB louder (sender closer); the receiver is not told")
            print(f"\n=== {'NLMS' if rx else 'LMS'} at {gdb:+d} dB ===\n  {what}", flush=True)
            wait_enter("Press Enter to run it on the board... ", view)
        kw, ebn0, g = level_kw(gdb)
        vf, wf = P.v_from(kw)
        for f in (wf, vf, P.z_from(rx, None), P.ext_from_rx(rx, None)):
            b.s.write(f); b.s.flush(); time.sleep(0.05)
        r1, r2, r3, rep, dt = RP.stream(b, RP.frame_for(len(seg), P_MU, S, ebn0, SEED), seg)
        same = (r1, r2, r3) == model(seg, kw, ebn0, rx)
        all_ok &= same
        e = RP.bit_errors(r3, seg)
        row = dict(case=name, level_db=gdb, receiver="NLMS" if rx else "LMS", mu=f"2^-{P_MU}", bit_errors=e, bits=8 * len(seg),
                   ber=e / (8 * len(seg)), audio_snr_db=RP.snr_db(np.frombuffer(seg, np.uint8), r3), identical_to_L2=bool(same))
        rows.append(row)
        wavfile.write(os.path.join(OUT, name + ".wav"), 8000, np.frombuffer(r3, np.uint8))
        print(f"{name:14s} level {gdb:+d} dB {row['receiver']:4s}: bit errors {e} of {row['bits']} ({row['ber']:.1e}), "
              f"audio SNR {row['audio_snr_db']:.1f} dB, board == L2: {same}", flush=True)
        if a.step:
            ee = [RP.bit_errors(x, seg) for x in (r1, r2, r3)]
            view.show(seg, r3, f"{'NLMS' if rx else 'LMS'} at {gdb:+d} dB  (mu = 2^-{P_MU})",
                      f"Triangle channel S = {S}, SNR 12 dB; the received signal and noise are {gdb:+d} dB from the level the "
                      f"receivers were tuned for.  Audio SNR of what you hear: {row['audio_snr_db']:.1f} dB",
                      ee, row["bits"], same, labels=("R1", "R2", "NLMS" if rx else "LMS"))
            play(name)
    for f in (P.v_frame(), P.z_frame(), P.ext_frame()):
        b.s.write(f)
    b.s.flush()
    json.dump(dict(level="L5 board (bitstream v5), every byte compared with L2", clip=os.path.basename(a.file), S=S,
                   ebn0_db=12.0, rows=rows, all_identical=all_ok, date=time.strftime("%Y-%m-%d %H:%M")),
              open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    print("ALL IDENTICAL TO THE MODEL" if all_ok else "SOME DIFFER", flush=True)
    if a.play and not a.step:
        for name in ["original"] + [c[0] for c in CASES]:
            play(name)


if __name__ == "__main__":
    main()
