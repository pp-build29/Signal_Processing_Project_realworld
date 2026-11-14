# app_lib.py -- application extension of the L2 bit-true model (milestones M2, M3, M4).  Level L2.
# Extends fxp_lib.fxp_receivers (mid-term P6a, unchanged) with three optional features, each OFF by default; with every
# feature off, fxp_receivers_ext gives exactly the outputs and counters of fxp_receivers (checked by test_app_lib.py).
#
#   M2  step-size gearbox: R3 chooses mu = 2^-p itself, p_min <= p <= p_max, from a leaky average of |e|.
#         A[n]   = A[n-1] + ((|e[n]| << 8) - A[n-1]) >> g_kavg          (integer, |e| in s16.12 -> A has 20 fractional bits)
#         at n = N_T (end of training, channel static):  P_ref = A,  T_hi = P_ref + (P_ref >> g_hi),  T_lo = P_ref + (P_ref >> g_lo)
#         every g_K tracking symbols:  A > T_hi -> p - 1 (larger mu),  A < T_lo -> p + 1 (smaller mu), else unchanged.
#         The thresholds are relative to the receiver's own static error level, measured at the end of training, so they need no
#         knowledge of the SNR.  The new p applies from the next symbol on.  Training uses the fixed p0.
#       gear = 2 (perturb and observe, the design kept after the study): B = sum of |e| over each block of g_K tracking
#         symbols; at the end of a block, if B > B_previous the search direction reverses; then p moves one step in the search
#         direction (reversing at p_min / p_max).  It searches for the mu with the smallest error directly, so it also picks a
#         SMALL mu when the channel is too fast for any mu to follow (where the threshold rule of gear = 1 fails).
#   M4  decision-directed adaptation with pilots: after training, R3 updates with e = dhat - y, dhat = +-1 from its own decision
#         (y >= 0), except in pilot slots ((n - N_T) mod K_p) < pilot_len, where the true symbol is used.  K_p = pilot_len = 1 is
#         supervised operation.  The reported eA is always d - y against the TRUE symbol (for the MSE counters only).
#   M3  random fading: sos_counter() replaces lms_lib.triangle_counter with a sum-of-sinusoids (Jakes-type) trajectory of the
#         same channel coefficient counter c (7-bit, a = c/128), integer phase accumulators and a cosine table, so it can be
#         implemented in RTL exactly as written.
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import os
import numpy as np
from numba import njit

FR = 12


@njit(cache=True)
def sat(x, nbits):
    lo = -(1 << (nbits - 1)); hi = (1 << (nbits - 1)) - 1
    return lo if x < lo else (hi if x > hi else x)


@njit(cache=True)
def rshift(x, s, rnd):
    if s <= 0:
        return x << (-s)
    if rnd == 1:
        return (x + (1 << (s - 1))) >> s
    return x >> s


@njit(cache=True)
def fxp_receivers_ext(r_q, d_q, L, p0, N_T, B_mul, B_acc, rnd,
                      gear, g_kavg, g_K, g_hi, g_lo, p_min, p_max,
                      dd, pilot_K, pilot_len, nlms=0, nlms_k0=28):
    """NLMS (power-of-two, lms_rx_syn.v v4): with nlms = 1 the update of every symbol uses p_e = p + k - nlms_k0, limited
    to 0..15, where P = sum of r^2 over the 16 samples in the delay line (units 2^-24) and k = round(log2 P) to the nearest
    power of two in the linear sense (k = msb(P) + bit msb-1 of P; P = 0 -> k = nlms_k0).  The gearbox and the residency
    counters keep using p (the normalisation sits inside the LMS).
    Returns yA, yF, eA (vs true d), eF, stalls, updates, residency[16] (tracking symbols spent at each p), switches,
    p_trace (p after every g_K tracking symbols; empty without the gearbox), dd_wrong (decision-directed updates whose
    decision was wrong)."""
    n_total = len(r_q)
    FA = B_acc - 2; FM = B_mul - 2
    acc = np.zeros(L, np.int64); wm = np.zeros(L, np.int64); wf = np.zeros(L, np.int64); u = np.zeros(L, np.int64)
    yA = np.zeros(n_total, np.int64); yF = np.zeros(n_total, np.int64)
    eA = np.zeros(n_total, np.int64); eF = np.zeros(n_total, np.int64)
    res = np.zeros(16, np.int64)
    n_tr = max(0, n_total - N_T)
    p_trace = np.zeros(n_tr // g_K + 1 if gear >= 1 else 0, np.int64)
    stalls = 0; updates = 0; switches = 0; dd_wrong = 0
    p = p0
    A = 0; t_hi = 0; t_lo = 0; kc = 0; nk = 0
    B = 0; B_prev = -1; dirn = 1                      # gear = 2: block sum, previous block, search direction (+1 = smaller mu)
    for n in range(n_total):
        for k in range(L - 1, 0, -1):
            u[k] = u[k - 1]
        u[0] = r_q[n]
        for k in range(L):
            wm[k] = sat(rshift(acc[k], FA - FM, rnd), B_mul)
        if n == N_T:
            for k in range(L):
                wf[k] = wm[k]
        s = 0
        for k in range(L):
            s += wm[k] * u[k]
        ya = sat(rshift(s, FM, rnd), 16)
        if n < N_T:
            yf = ya
        else:
            s2 = 0
            for k in range(L):
                s2 += wf[k] * u[k]
            yf = sat(rshift(s2, FM, rnd), 16)
        e_true = sat(d_q[n] - ya, 16)
        e = e_true
        if dd == 1 and n >= N_T and ((n - N_T) % pilot_K) >= pilot_len:
            dhat = 4096 if ya >= 0 else -4096
            e = sat(dhat - ya, 16)
            if dhat != d_q[n]:
                dd_wrong += 1
        yA[n] = ya; yF[n] = yf; eA[n] = e_true; eF[n] = sat(d_q[n] - yf, 16)
        pe = p
        if nlms == 1:
            P = 0
            for k in range(L):
                P += u[k] * u[k]
            kk = nlms_k0
            if P > 0:
                msb = 0
                while (P >> (msb + 1)) > 0:
                    msb += 1
                kk = msb + ((P >> (msb - 1)) & 1 if msb >= 1 else 0)
            pe = p + kk - nlms_k0
            pe = 0 if pe < 0 else (15 if pe > 15 else pe)
        for k in range(L):
            t = e * u[k]
            sh = 2 * FR + pe - FA
            dlt = rshift(t, sh, rnd) if sh > 0 else (t << (-sh))
            if t != 0:
                updates += 1
                if dlt == 0:
                    stalls += 1
            acc[k] = sat(acc[k] + dlt, B_acc)
        if gear == 1:
            ae = e if e >= 0 else -e
            A = A + (((ae << 8) - A) >> g_kavg)
            if n == N_T - 1:                    # end of training: reference level and thresholds
                t_hi = A + (A >> g_hi)
                t_lo = A + (A >> g_lo)
            if n >= N_T:
                res[p] += 1
                kc += 1
                if kc == g_K:
                    kc = 0
                    if A > t_hi and p > p_min:
                        p -= 1; switches += 1
                    elif A < t_lo and p < p_max:
                        p += 1; switches += 1
                    p_trace[nk] = p; nk += 1
        elif gear == 2 and n >= N_T:
            res[p] += 1
            B += e if e >= 0 else -e
            kc += 1
            if kc == g_K:
                kc = 0
                if B_prev >= 0 and B > B_prev:
                    dirn = -dirn
                B_prev = B; B = 0
                pn = p + dirn
                if pn < p_min or pn > p_max:
                    dirn = -dirn; pn = p + dirn
                    if pn < p_min or pn > p_max:          # p_min == p_max: nowhere to go
                        pn = p
                if pn != p:
                    switches += 1
                p = pn
                p_trace[nk] = p; nk += 1
        elif n >= N_T:
            res[p] += 1
    return yA, yF, eA, eF, stalls, updates, res, switches, p_trace[:nk], dd_wrong


# ------------------------------------------------------------------------------------------------ channel trajectories
def profile_counter(n_total, N_T, c_lo, c_hi, segments):
    """Triangle trajectory whose step interval changes during the run: segments = [(S, n_symbols_from_N_T), ...] with the
    last segment running to the end (its length is ignored).  The counter position carries over at each change, so it
    is lms_lib.triangle_counter exactly when there is one segment."""
    c = np.full(n_total, c_lo, dtype=np.int64)
    steps = c_hi - c_lo
    pos, up, n = 0, True, N_T                      # pos = c - c_lo
    for j, (S, length) in enumerate(segments):
        end = n_total if j == len(segments) - 1 else min(n_total, n + length)
        if S is None:
            c[n:end] = c_lo + pos; n = end; continue
        sc = 0
        while n < end:                            # vectorised per counter value
            run = min(S - sc, end - n)
            c[n:n + run] = c_lo + pos
            n += run; sc += run
            if sc == S:
                sc = 0
                if up:
                    pos += 1
                    if pos == steps: up = False
                else:
                    pos -= 1
                    if pos == 0: up = True
        # sc is reset at a segment change: the new interval starts with a full S
    return c


COS_BITS, COS_ONE = 10, 1 << 14                    # 1024-entry cosine table, s1.14
COS_LUT = np.round(np.cos(2 * np.pi * np.arange(1 << COS_BITS) / (1 << COS_BITS)) * COS_ONE).astype(np.int64)


def sos_params(nu, n_sin, seed):
    """Phase increments (32-bit accumulators) and start phases for N sinusoids: Doppler frequencies nu*cos(alpha_k),
    alpha_k = (2 pi k - pi + theta) / (4 N) (Zheng-Xiao style), random start phases, all from 'seed'."""
    rng = np.random.default_rng(seed)
    theta = rng.uniform(-np.pi, np.pi)
    k = np.arange(1, n_sin + 1)
    alpha = (2 * np.pi * k - np.pi + theta) / (4 * n_sin)
    inc = np.round(nu * np.cos(alpha) * 2 ** 32).astype(np.int64)
    ph0 = rng.integers(0, 2 ** 32, n_sin, dtype=np.int64)
    return inc, ph0




@njit(cache=True)
def _sos(n_total, N_T, c_mid, c_lo, c_hi, gain, shift, inc, ph0, lut, cos_bits, j_thr, j_size, j_seed):
    # The value is formed with 3 extra fractional bits (vf, units of 1/8 step) and the counter moves only when vf is at least
    # 5/8 of a step away from it (hysteresis): without it the table quantisation makes c toggle by +-1 around every rounding
    # boundary, a fast flicker that real fading does not have.
    # Jumps (hard-sea extension, sos_fading_syn.v v4): a xorshift32 generator (Marsaglia 13/17/5, state j_seed, never 0) steps
    # together with the phases; after each step r = state (a shift-register LFSR was tried first and rejected: successive states
    # are shifted copies, so a third of the jumps came within 10 symbols of the previous one): if (r & 0xFFFFFF) < j_thr the offset becomes ((r >> 24) * (2 j_size + 1) >> 8) - j_size
    # (uniform in [-j_size, j_size]); c = cur + offset limited to [c_lo, c_hi].  j_thr = 0: no jumps (the original design).
    c = np.empty(n_total, np.int64)
    ph = ph0.copy()
    mask = (1 << 32) - 1
    cur = -1
    off = 0
    s = j_seed & mask
    for n in range(n_total):
        x = 0
        for k in range(len(ph)):
            x += lut[ph[k] >> (32 - cos_bits)]
        vf = 8 * c_mid + ((x * gain + (1 << (shift - 4))) >> (shift - 3))
        if cur < 0:
            cur = (vf + 4) >> 3
        elif vf - 8 * cur >= 5 or 8 * cur - vf >= 5:
            cur = (vf + 4) >> 3
        v = cur + off
        c[n] = c_lo if v < c_lo else (c_hi if v > c_hi else v)
        if n >= N_T - 1:                        # static during training (phases advance from the first tracking symbol on)
            for k in range(len(ph)):
                ph[k] = (ph[k] + inc[k]) & mask
            s ^= (s << 13) & mask
            s ^= s >> 17
            s ^= (s << 5) & mask
            if (s & 0xFFFFFF) < j_thr:
                off = ((((s >> 24) & 0xFF) * (2 * j_size + 1)) >> 8) - j_size
    return c


SOS_GAIN = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * COS_ONE)))     # sigma_c = 12.7 steps, 8 sinusoids


def jump_params(mean_gap, size, seed):
    """Hard-sea jumps: (j_thr, j_size, j_seed) for a mean gap of 'mean_gap' symbols (geometric, p = j_thr / 2^24)."""
    if not mean_gap:
        return 0, 0, 1
    s = (0x9E3779B9 * (seed + 12345)) & 0xFFFFFFFF
    return int(round(2 ** 24 / mean_gap)), int(size), s if s else 1


def sos_counter(n_total, N_T, c_lo, c_hi, nu, seed, n_sin=8, sigma_c=12.7, c_mid=None, jump_gap=None, jump_size=19):
    """Sum-of-sinusoids trajectory of c: mean in the middle of [c_lo, c_hi] (or at c_mid), standard deviation sigma_c
    counter steps, clipped to the range; normalised Doppler nu = f_D T_s.  Static at the start value during training.
    jump_gap: abrupt jumps of the counter (mean gap in symbols, size +-jump_size), as generated by the RTL (v4)."""
    inc, ph0 = sos_params(nu, n_sin, seed)
    shift = 20
    # sum of N cosines of amplitude 2^14 has standard deviation sqrt(N/2) * 2^14
    gain = int(round(sigma_c * 2 ** shift / (np.sqrt(n_sin / 2) * COS_ONE)))
    mid = (c_lo + c_hi) // 2 if c_mid is None else int(c_mid)
    jt, js, jseed = jump_params(jump_gap, jump_size, seed)
    return _sos(n_total, N_T, mid, c_lo, c_hi, gain, shift, inc, ph0, COS_LUT, COS_BITS, jt, js, jseed)


# ------------------------------------------------------------------------------------------------------------- noise cache
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "noise_cache")


def noise_cached(ff, n, seed):
    """ff.noise_int_stream(n, ff.lfsr_start_values(seed + 500000)) with a disk cache (a stream is a prefix of a longer one)."""
    os.makedirs(CACHE, exist_ok=True)
    have = [f for f in os.listdir(CACHE) if f.startswith(f"noise_{seed}_")]
    for f in sorted(have, key=lambda f: -int(f.split("_")[2].split(".")[0])):
        if int(f.split("_")[2].split(".")[0]) >= n:
            return np.load(os.path.join(CACHE, f), mmap_mode="r")[:n].copy()
    x = ff.noise_int_stream(n, ff.lfsr_start_values(seed + 500000))
    tmp = os.path.join(CACHE, f"noise_{seed}_{n}.tmp.npy")
    np.save(tmp, x)
    os.replace(tmp, os.path.join(CACHE, f"noise_{seed}_{n}.npy"))
    return x


# ---------------------------------------------------------------------------------------------------------------- v5
# Real-sea effects in the front end (chan_front_syn.v / rx_chain_app.v, bitstream v5).  front_end_v5 with its defaults is
# fxp_front.front_end_int exactly; the arithmetic is the RTL's:
#   rest  = 512*c*x[n-1] + H2Q*x[n-2] + 2*ex_hq*x[n-ex_d]          (x = 0 before the first symbol; ex_d = 0: no extra arrival)
#   sig   = 65536*x[n] + rest;  with a gain table: sig = floor((g[n]*sig + 8192) / 2^14), g[n] = gtab[0] for n < N_T and
#           gtab[((n - N_T) >> g_hs) mod 4096] after, Q2.14
#   noise = round(sigma_q*noise_int / 65536); a xorshift32 steps once per symbol (from symbol 0, start imp_seed, 0 -> 1) and
#           when its new state has s[23:0] < imp_thr the noise of that symbol is noise << imp_sh
#   r_q   = saturate16(floor((sig + noise + 8) / 16)),  d_q = 4096*x[n-2]
GTAB_N = 4096


@njit(cache=True)
def xorshift_hits(n, thr, seed):
    s = np.uint32(seed if seed != 0 else 1)
    hit = np.zeros(n, np.bool_)
    for i in range(n):
        s ^= np.uint32(s << np.uint32(13))
        s ^= np.uint32(s >> np.uint32(17))
        s ^= np.uint32(s << np.uint32(5))
        hit[i] = (s & np.uint32(0xFFFFFF)) < thr
    return hit


def front_end_v5(bits, c, noise_int, sigma_q, n_t, gtab=None, g_hs=0, ex_d=0, ex_hq=0, imp_thr=0, imp_sh=0, imp_seed=1,
                 h2q=6554):
    x = 2 * np.asarray(bits, dtype=np.int64) - 1
    n = len(x)
    def lag(D):
        return np.concatenate([np.zeros(D, np.int64), x[:-D]])
    rest = 512 * np.asarray(c, dtype=np.int64) * lag(1) + h2q * lag(2)
    if ex_d:
        rest = rest + 2 * int(ex_hq) * lag(int(ex_d))
    sig = 65536 * x + rest
    if gtab is not None:
        k = np.arange(n, dtype=np.int64)
        idx = np.where(k < n_t, 0, ((k - n_t) >> int(g_hs)) & (GTAB_N - 1))
        g = np.asarray(gtab, dtype=np.int64)[idx]
        sig = (sig * g + 8192) >> 14
    n16 = (int(sigma_q) * np.asarray(noise_int, dtype=np.int64) + 32768) >> 16
    if imp_thr:
        hit = xorshift_hits(n, np.uint32(imp_thr), int(imp_seed) & 0xFFFFFFFF)
        n16 = np.where(hit, n16 << int(imp_sh), n16)
    r_q = np.clip((sig + n16 + 8) >> 4, -32768, 32767)
    return r_q.astype(np.int64), (4096 * lag(2)).astype(np.int64)


def gain_hs(nu):
    """Hold of each gain-table entry (2^hs symbols): at least 64 entries per Doppler cycle, at most 2^8 symbols per entry."""
    if not nu:
        return 8
    return int(np.clip(np.floor(np.log2(1.0 / (64.0 * nu))), 0, 8))


def gain_table(nu, seed, K=0.0, hs=None, M=16):
    """Gain table (4096 x Q2.14) of a Rician (K) / Rayleigh (K = 0) fading envelope with Jakes Doppler nu (cycles per symbol),
    sampled every 2^hs symbols; sum of M sinusoids per quadrature, normalised so that the table's mean of g^2 is 1,
    limited to < 4."""
    hs = gain_hs(nu) if hs is None else hs
    rng = np.random.default_rng(seed + 9100)
    t = np.arange(GTAB_N, dtype=np.float64) * 2.0 ** hs
    I = np.zeros(GTAB_N); Q = np.zeros(GTAB_N)
    for _ in range(M):
        a = rng.uniform(0, 2 * np.pi); p1, p2 = rng.uniform(0, 2 * np.pi, 2)
        f = (nu or 0.0) * np.cos(a)
        I += np.cos(2 * np.pi * f * t + p1); Q += np.cos(2 * np.pi * f * t + p2)
    h = np.sqrt(K / (K + 1.0)) + np.sqrt(1.0 / (K + 1.0)) * (I + 1j * Q) / np.sqrt(M)
    h = h / np.sqrt(np.mean(np.abs(h) ** 2))                  # this table's mean power = 1 (average SNR as nominal)
    return np.clip(np.round(np.abs(h) * 16384), 0, 65535).astype(np.int64), hs


def imp_params(rate, k, seed):
    """Impulses: probability per symbol rate (x 2^24), amplitude noise << sh with 2^sh nearest to k, generator seed."""
    return int(round(rate * 2 ** 24)), int(np.clip(round(np.log2(k)), 0, 7)), (0x85EBCA6B * (seed + 777)) & 0xFFFFFFFF
