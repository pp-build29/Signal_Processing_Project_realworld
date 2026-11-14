# test_app_lib.py -- L2 tests of the application extension (app_lib.py, app_ref.py).  Run: python test_app_lib.py
#   T1  every feature off == l2_ref.chain (mid-term model), all counters and every per-symbol output, 6 configurations
#   T2  profile_counter with one segment == lms_lib.triangle_counter; two segments switch at the right symbol
#   T3  gearbox locked (p_min = p_max = p0) == fixed mu, counters and outputs
#   T4  decision-directed with a pilot in every slot (K_p = 1) == supervised;  negative control: K_p = 2 must differ
#   T5  gearbox limits: static channel -> settles at p_max; S = 1 -> settles at p_min; residency adds up
#   T6  sum-of-sinusoids: range, mean, reproducible per seed, autocorrelation close to J0(2 pi nu tau) up to the first zero
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import sys, time
import numpy as np
from scipy.special import j0
import l2_ref as R
import app_lib as A
import app_ref as X

NT = 3000
fails = []


def check(name, ok, info=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {info}")
    if not ok:
        fails.append(name)


def same_arrays(a, b):
    return all(np.array_equal(x, y) for x, y in zip(a, b))


def t1():
    cases = [(8, 28, 10.0, 16, 12, 1), (8, None, 14.0, 16, 12, 1), (5, 1, 8.0, 16, 12, 1), (11, 224, 12.0, 16, 12, 1),
             (8, 20, 14.0, 26, 12, 1), (8, 20, 14.0, 16, 12, 0)]
    for (p, S, eb, ba, bm, rnd) in cases:
        n = 60000
        st = R.ff.lfsr_start_values(2000 + 500000)
        bits, g, cnt = R.chain(n, NT, ba, bm, rnd, p, S, 40, 116, R.ff.sigma_q_from_ebn0(eb), st, R.payload_bits(n - NT, 777))
        c = X.trajectory("triangle", n, NT, S=S)
        o = X.chain_ext(n, NT, p, eb, 2000, 777, c, build=dict(B_MUL=bm, B_ACC=ba, RND=rnd), return_arrays=True)
        _, rq, dq, yA, yF, eA, eF = o["arrays"]
        ok = o["counters"] == cnt and same_arrays((rq, dq, yA, yF, eA, eF), [g[:, k] for k in range(6)])
        check(f"T1 off == mid-term model  p={p} S={S} {eb} dB B_acc={ba} rnd={rnd}", ok)


def t2():
    for S in (1, 5, 28, 1000):
        a = R.triangle_counter(200000, NT, 40, 116, S)
        b = A.profile_counter(200000, NT, 40, 116, [(S, 0)])
        check(f"T2 profile one segment == triangle S={S}", np.array_equal(a, b))
    c = A.profile_counter(100000, NT, 40, 116, [(1000, 20000), (5, 0)])
    d1 = np.diff(c[NT:NT + 20000]); d2 = np.diff(c[NT + 20000:])
    check("T2 two segments: slow then fast", np.max(np.abs(d1)) <= 1 and np.count_nonzero(d1) == 19 and
          np.count_nonzero(d2) > 10000, f"(steps in segment 1: {np.count_nonzero(d1)})")


def t3():
    n = 80000
    for p in (6, 8, 11):
        c = X.trajectory("triangle", n, NT, S=28)
        a = X.chain_ext(n, NT, p, 12.0, 2000, 777, c, return_arrays=True)
        b = X.chain_ext(n, NT, p, 12.0, 2000, 777, c, rx=dict(gear=1, p_min=p, p_max=p), return_arrays=True)
        check(f"T3 gearbox locked at p={p} == fixed mu", a["counters"] == b["counters"] and
              same_arrays(a["arrays"], b["arrays"]) and b["switches"] == 0)
        g = X.chain_ext(n, NT, p, 12.0, 2000, 777, c, rx=dict(gear=2, g_K=4096, p_min=p, p_max=p), return_arrays=True)
        check(f"T3 perturb-and-observe locked at p={p} == fixed mu", a["counters"] == g["counters"] and
              same_arrays(a["arrays"], g["arrays"]) and g["switches"] == 0)


def t4():
    n = 80000
    c = X.trajectory("triangle", n, NT, S=28)
    a = X.chain_ext(n, NT, 8, 12.0, 2000, 777, c, return_arrays=True)
    b = X.chain_ext(n, NT, 8, 12.0, 2000, 777, c, rx=dict(dd=1, pilot_K=1, pilot_len=1), return_arrays=True)
    check("T4 decision-directed with K_p = 1 == supervised", a["counters"] == b["counters"] and same_arrays(a["arrays"], b["arrays"]))
    d = X.chain_ext(n, NT, 8, 12.0, 2000, 777, c, rx=dict(dd=1, pilot_K=2, pilot_len=1))
    check("T4 negative control: K_p = 2 differs from supervised", d["counters"] != a["counters"],
          f"(R3 errors {a['counters'][3]} vs {d['counters'][3]}, wrong decisions used {d['dd_wrong']})")


def t5():
    n = 400000
    gear = dict(gear=1, p_min=6, p_max=11)
    s = X.chain_ext(n, NT, 8, 12.0, 2000, 777, X.trajectory("triangle", n, NT, S=None), rx=gear)
    f = X.chain_ext(n, NT, 8, 12.0, 2000, 777, X.trajectory("triangle", n, NT, S=1), rx=gear)
    check("T5 static channel -> p settles at p_max = 11", s["p_trace"][-1] == 11, f"(trace end {s['p_trace'][-5:]})")
    check("T5 S = 1 -> p settles at p_min = 6", f["p_trace"][-1] == 6, f"(trace end {f['p_trace'][-5:]})")
    check("T5 residency adds up to the tracking symbols", sum(s["residency"].values()) == n - NT)
    po = dict(gear=2, g_K=8192, p_min=6, p_max=11)
    s2 = X.chain_ext(n, NT, 8, 12.0, 2000, 777, X.trajectory("triangle", n, NT, S=None), rx=po)
    f2 = X.chain_ext(n, NT, 8, 12.0, 2000, 777, X.trajectory("triangle", n, NT, S=28), rx=po)
    ms = sum(k * v for k, v in s2["residency"].items()) / (n - NT); mf = sum(k * v for k, v in f2["residency"].items()) / (n - NT)
    check("T5 perturb-and-observe: static channel spends its time at small mu, S = 28 at larger mu (mean p static > S=28 + 1.5)",
          ms > mf + 1.5, f"(mean p: static {ms:.2f}, S=28 {mf:.2f})")
    check("T5 perturb-and-observe: p stays in [p_min, p_max] and moves one step per block",
          min(s2["p_trace"]) >= 6 and max(s2["p_trace"]) <= 11 and all(abs(a_ - b_) == 1 for a_, b_ in zip(s2["p_trace"], s2["p_trace"][1:])))


def t6():
    n = 2_000_000
    nu = 1e-4
    cs = [A.sos_counter(n, NT, 40, 116, nu, seed) for seed in (1, 2, 3, 4)]
    c1b = A.sos_counter(n, NT, 40, 116, nu, 1)
    check("T6 same seed -> same trajectory", np.array_equal(cs[0], c1b))
    check("T6 static during training", all(np.all(c[:NT] == c[0]) for c in cs))
    allc = np.concatenate([c[NT:] for c in cs]).astype(float)
    clip = np.mean((allc == 40) | (allc == 116))
    check("T6 range 40..116, mean near 78, clipped < 2 %", allc.min() >= 40 and allc.max() <= 116 and abs(allc.mean() - 78) < 3
          and clip < 0.02, f"(mean {allc.mean():.1f}, std {allc.std():.1f}, clipped {100 * clip:.2f} %)")
    # autocorrelation over many seeds against J0, lags up to the first zero of J0 (2.405 / (2 pi nu))
    seeds = range(10, 40)
    lags = np.linspace(0, 2.405 / (2 * np.pi * nu), 12).astype(int)
    acs = []
    for sd in seeds:
        x = A.sos_counter(200000, 1, 40, 116, nu, sd).astype(float)
        x -= 78
        acs.append([np.mean(x[: len(x) - L] * x[L:]) for L in lags])
    ac = np.mean(acs, axis=0); ac /= ac[0]
    th = j0(2 * np.pi * nu * lags)
    err = np.max(np.abs(ac - th))
    check("T6 autocorrelation follows J0 up to its first zero (max deviation < 0.1)", err < 0.1, f"(max deviation {err:.3f})")
    # zero-crossing rate of the fading process vs nu (level-crossing rate at the mean: sqrt(2) nu for Jakes)
    zc = []
    for sd in seeds:
        x = A.sos_counter(400000, 1, 40, 116, nu, sd).astype(float) - 77.5   # half-integer level: no samples exactly on it
        zc.append(np.count_nonzero(np.diff(np.sign(x)) != 0) / len(x))
    ratio = np.mean(zc) / (np.sqrt(2) * nu)
    check("T6 mean-crossing rate = sqrt(2) nu within 15 %", abs(ratio - 1) < 0.15, f"(ratio {ratio:.3f})")


if __name__ == "__main__":
    t0 = time.time()
    for t in (t1, t2, t3, t4, t5, t6):
        t()
    print(f"\n{'ALL PASS' if not fails else 'FAILED: ' + ', '.join(fails)}  ({time.time() - t0:.0f} s)")
    sys.exit(1 if fails else 0)
