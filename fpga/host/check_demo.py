# check_demo.py -- checks a saved underwater_demo.py run against the bit-true model (L2): every stretch is run through
# app_ref.chain_ext with the same sound bytes, sea (sum-of-sinusoids fading) seed, noise seed and receiver settings as on the
# board, and the board's decisions are compared bit by bit:
#     no echo correction  = R1 of the standard pass,   standard modem = R3 with mu = 2^-6,
#     smart modem         = R3 with the gearbox, plus the gearbox readout (switches, symbols spent at each mu).
#   python check_demo.py results/demo/armstrong_small_step_moderate [results/demo/...]      (default: every saved run)
# Writes l2_check.json next to the run.  Level: L5 board result == L2 model.
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import glob, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np

# the demo's sea and receiver settings: underwater_demo.py imports them from here, so the run and its check always agree
FC, C_WATER, RS = 12e3, 1500.0, 2000.0
P_STD, P_SMART0, P_MIN, P_MAX, G_K = 6, 8, 6, 11, 4096
SOS_SEED0, NOISE_SEED0, N_T = 100, 5000, 30000


def model_pass(job):
    import protocol as P, app_ref as X
    k, v, mode, seg, ebn0, build = job
    nt, nb = N_T, 8 * len(seg)
    ntot = P.payload_total(nt, len(seg))
    payload = np.unpackbits(np.frombuffer(seg + b"\x00", np.uint8)).astype(np.int64)
    c = X.trajectory("sos", ntot, nt, nu=v * FC / C_WATER / RS, seed=SOS_SEED0 + k)
    rx = dict(gear=2, p_min=P_MIN, p_max=P_MAX, g_K=G_K) if mode == "smart" else {}
    g = X.chain_ext(ntot, nt, P_SMART0 if mode == "smart" else P_STD, ebn0, NOISE_SEED0 + k, 0, c, build=build, rx=rx,
                    return_arrays=True, payload=payload)
    bits, rq, dq, yA, yF, eA, eF = g["arrays"]
    pk = lambda y: np.packbits((y >= 0).astype(np.uint8)).tobytes()
    return k, mode, pk(rq[nt:nt + nb]), pk(yA[nt + 2:nt + 2 + nb]), g["switches"], \
        {p: n for p, n in g["residency"].items() if 5 <= p <= 12}


def main():
    runs = sys.argv[1:] or sorted(d for d in glob.glob(os.path.join(HERE, "results", "demo", "*")) if
                                  os.path.isfile(os.path.join(d, "run.npz")))
    all_ok = True
    for run in runs:
        z = np.load(os.path.join(run, "run.npz"))
        meta = json.loads(str(z["meta"]))
        st = meta["stretches"]; n_seg = len(z["orig"]) // len(st)
        build = {k: meta["board"][k] for k in ("B_MUL", "B_ACC", "RND")}
        jobs = [(k, r["speed_m_s"], mode, z["orig"][k * n_seg:(k + 1) * n_seg].tobytes(), meta["ebn0_db"], build)
                for k, r in enumerate(st) for mode in ("standard", "smart")]
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(model_pass, jobs))
        rows, ok = [], True
        for k, mode, r1, r3, sw, resid in res:
            a, b = k * n_seg, (k + 1) * n_seg
            row = dict(stretch=st[k]["stretch"], speed_m_s=st[k]["speed_m_s"], modem=mode, bits=8 * n_seg)
            if mode == "standard":
                row["no_correction_identical"] = r1 == z["none"][a:b].tobytes()
                row["standard_identical"] = r3 == z["standard"][a:b].tobytes()
                row["bits_differing"] = int(np.unpackbits(np.frombuffer(r3, np.uint8) ^ z["standard"][a:b]).sum()) + \
                    int(np.unpackbits(np.frombuffer(r1, np.uint8) ^ z["none"][a:b]).sum())
                same = row["no_correction_identical"] and row["standard_identical"]
            else:
                g = st[k]["smart_gear"]
                row["smart_identical"] = r3 == z["smart"][a:b].tobytes()
                row["gear_identical"] = g is not None and g["switches"] == sw and \
                    {int(p): n for p, n in g["residency"].items()} == resid
                row["bits_differing"] = int(np.unpackbits(np.frombuffer(r3, np.uint8) ^ z["smart"][a:b]).sum())
                row["model_gear"] = dict(switches=sw, residency={str(p): n for p, n in resid.items()})
                same = row["smart_identical"] and row["gear_identical"]
            row["identical"] = bool(same); ok &= same; rows.append(row)
            print(f"  {row['stretch']:26s} {mode:8s}: board == model {same}  (bits differing {row['bits_differing']} "
                  f"of {row['bits'] * (2 if mode == 'standard' else 1)})")
        nbits = sum(r["bits"] * (2 if r["modem"] == "standard" else 1) for r in rows)
        json.dump(dict(level="L5 board decisions of the underwater demo == L2 model (app_ref.chain_ext, payload mode)",
                       run=os.path.basename(run), clip=meta["clip"], sea=meta["sea"], ebn0_db=meta["ebn0_db"], build=build,
                       all_identical=bool(ok), decisions_checked=nbits, rows=rows, date=time.strftime("%Y-%m-%d %H:%M")),
                  open(os.path.join(run, "l2_check.json"), "w"), indent=1)
        print(f"{os.path.basename(run)}: {'ALL IDENTICAL' if ok else 'SOME DIFFER'} -- {nbits:,} board decisions and "
              f"{len(st)} gearbox readouts checked ({time.time() - t0:.0f} s)")
        all_ok &= ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
