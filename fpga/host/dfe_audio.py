# dfe_audio.py -- hear what a decision-feedback equalizer (DFE) adds against an arrival beyond the 16-tap filter
# (final report, Sec. 10.8).  A voice clip (or a recording from the microphone) goes through the board's triangle channel
# (S = 28, 12 dB) without and with an extra arrival 24 symbols late, gain 0.5 (bitstream v5); the board's LMS (mu = 2^-9,
# its best step size on this channel) decodes it (L5, every byte checked against the bit-true model).  The DFE is not built:
# it runs in floating point (L1) on exactly the board's received samples (the model reproduces them bit for bit): 16
# feedforward taps on r, 64 feedback taps on its OWN past decisions after training (not the true symbols), LMS update.
#   python dfe_audio.py [--file clip | --mic <name part> --seconds 10] [--play] [--out <speaker name part>]
# Results: results/payload/dfe_audio/ (WAV per case, summary.json).
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from numba import njit
from scipy.io import wavfile
import protocol as P
import run_payload as RP
import l2_ref as R
import app_ref as X
import realsea_lib as Q
from run_board import Board, find_port

S, EBN0, P_MU, SEED, EXTRA = 28, 12.0, 9, 1, (24, 0.5)
LF, LB = 16, 64
OUT = os.path.join(HERE, "results", "payload", "dfe_audio")


@njit(cache=True)
def dfe_dd(r, d, nt, Lf, Lb, mu):
    """LMS DFE; the feedback holds the true symbols during training (n < nt) and its own decisions after.  Returns y."""
    wf = np.zeros(Lf); wb = np.zeros(Lb); u = np.zeros(Lf); b = np.zeros(Lb); yo = np.zeros(len(r))
    for n in range(len(r)):
        for i in range(Lf - 1, 0, -1):
            u[i] = u[i - 1]
        u[0] = r[n]
        y = 0.0
        for i in range(Lf):
            y += wf[i] * u[i]
        for i in range(Lb):
            y -= wb[i] * b[i]
        yo[n] = y
        e = d[n] - y
        for i in range(Lf):
            wf[i] += mu * e * u[i]
        for i in range(Lb):
            wb[i] -= mu * e * b[i]
        for i in range(Lb - 1, 0, -1):
            b[i] = b[i - 1]
        b[0] = d[n] if n < nt else (1.0 if y >= 0.0 else -1.0)
    return yo


def model(seg, kw):
    nt = RP.N_T; nb = len(seg); ntot = P.payload_total(nt, nb)
    pay = np.unpackbits(np.frombuffer(bytes(seg) + b"\0", np.uint8)).astype(np.int64)
    c = R.triangle_counter(ntot, nt, RP.C_LO, RP.C_HI, S)
    o = X.chain_ext(ntot, nt, P_MU, EBN0, SEED, 0, c, rx=dict(X.OFF), v5=kw or None, return_arrays=True, payload=pay)
    bits, rq, dq, yA, yF, eA, eF = o["arrays"]
    pk = lambda v: np.packbits((v >= 0).astype(np.uint8)).tobytes()
    sl = slice(nt + 2, nt + 2 + 8 * nb)
    assert pk(dq[sl]) == bytes(seg)
    return (pk(rq[nt:nt + 8 * nb]), pk(yF[sl]), pk(yA[sl])), rq, dq, sl, pk


def record(mic, seconds, gain):
    import sounddevice as sd
    dev = RP.pick_device(sd, mic, "in")
    print(f"recording {seconds:.0f} s from the microphone -- speak now", flush=True)
    x = sd.rec(int(seconds * 8000), samplerate=8000, channels=1, dtype="int16", device=dev); sd.wait()
    return np.clip(np.round(x[:, 0].astype(np.float64) * gain / 256) + 128, 0, 255).astype(np.uint8).tobytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "demo_clips", "armstrong_small_step.ogg"))
    ap.add_argument("--mic", default=None, help="record from this microphone instead of the clip")
    ap.add_argument("--seconds", type=float, default=12.0); ap.add_argument("--gain", type=float, default=4.0)
    ap.add_argument("--play", action="store_true"); ap.add_argument("--out", default=None); ap.add_argument("--port")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    seg = record(a.mic, a.seconds, a.gain) if a.mic else RP.load_clip(a.file, a.seconds).astype(np.uint8).tobytes()
    wavfile.write(os.path.join(OUT, "original.wav"), 8000, np.frombuffer(seg, np.uint8))
    b = Board(a.port or find_port()); ident = b.ident(); print("board:", ident, flush=True)
    if ident["version"] < 5:
        raise SystemExit("needs the version-5 bitstream (app3)")
    for f in (P.z_frame(), P.ext_frame()):
        b.s.write(f)
    rows, all_ok, keep = [], True, {}
    for name, extra in (("no_echo_LMS_board", None), ("late_echo_LMS_board", EXTRA)):
        kw = Q.v5_kw(S, SEED, extra=extra) if extra else {}
        vf, wf = P.v_from(kw) if kw else (P.v_frame(), None)
        for f in (wf, vf):
            if f:
                b.s.write(f); b.s.flush(); time.sleep(0.05)
        r1, r2, r3, rep, dt = RP.stream(b, RP.frame_for(len(seg), P_MU, S, EBN0, SEED), seg)
        (m1, m2, m3), rq, dq, sl, pk = model(seg, kw)
        same = (r1, r2, r3) == (m1, m2, m3); all_ok &= same
        keep[name] = (r3, rq, dq, sl, pk)
        rows.append(dict(case=name, receiver="board LMS 16 taps", level="L5", identical_to_L2=bool(same), data=r3))
        print(f"{name}: board == bit-true model: {same}", flush=True)
    b.s.write(P.v_frame()); b.s.flush()
    _, rq, dq, sl, pk = keep["late_echo_LMS_board"]
    y = dfe_dd(rq / 4096.0, dq / 4096.0, RP.N_T, LF, LB, 2.0 ** -P_MU)
    rows.append(dict(case="late_echo_DFE_software", receiver=f"DFE {LF}+{LB}, own decisions", level="L1", data=pk(y[sl])))
    orig = np.frombuffer(seg, np.uint8)
    for r in rows:
        e = RP.bit_errors(r["data"], seg)
        r.update(bit_errors=e, bits=8 * len(seg), ber=e / (8 * len(seg)), audio_snr_db=RP.snr_db(orig, r["data"]))
        wavfile.write(os.path.join(OUT, r["case"] + ".wav"), 8000, np.frombuffer(r.pop("data"), np.uint8))
        print(f"{r['case']:24s} {r['receiver']:30s} bit errors {e:6d} of {r['bits']} ({r['ber']:.1e}), "
              f"audio SNR {r['audio_snr_db']:.1f} dB", flush=True)
    json.dump(dict(source="microphone" if a.mic else os.path.basename(a.file), S=S, ebn0_db=EBN0, mu=f"2^-{P_MU}",
                   extra_arrival=dict(delay=EXTRA[0], gain=EXTRA[1]), rows=rows, board_identical=all_ok,
                   date=time.strftime("%Y-%m-%d %H:%M")), open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    if a.play:
        import sounddevice as sd
        dev = RP.pick_device(sd, a.out, "out") if a.out else None
        for name in ["original"] + [r["case"] for r in rows]:
            fs, x = wavfile.read(os.path.join(OUT, name + ".wav"))
            print("playing", name, flush=True)
            sd.play((x.astype(np.float32) - 128) / 128, fs, device=dev); sd.wait(); time.sleep(1.0)


if __name__ == "__main__":
    main()
