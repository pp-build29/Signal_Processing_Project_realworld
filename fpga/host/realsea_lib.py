# realsea_lib.py -- effects of a real sea that the project's channel left out (final report, Sec. 11), on the same link:
# deep fading of the received power, impulsive noise (snapping shrimp), an arrival beyond the 16-tap filter, and a
# faster-tracking receiver (RLS).
#   Channel: the bit-true front end of bitstream v5 (app_lib.front_end_v5 = chan_front_syn.v): gain table (Rayleigh
#   envelope at the Doppler of the platform), one extra arrival x[n-D], Bernoulli impulses (noise << sh).
#   L2: the hardware receivers, bit-true (app_lib.fxp_receivers_ext: LMS at fixed mu, gearbox G4, power-of-two NLMS).
#   L1: floating-point receivers on the same received samples (r_q / 4096): LMS, NLMS, LMS with a clipped error, LMS
#       behind an automatic gain control, RLS, longer LMS filters, and an LMS decision-feedback equalizer (supervised).
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import numpy as np
from numba import njit
import l2_ref as R
import app_lib as A
import app_ref as X

NT, EBN0, PAY_SEED = 30000, 12.0, 777
S_GRID = [None, 1000, 224, 112, 56, 28, 14, 5, 2, 1]


def nu_of_S(S):
    return 0.0 if S is None else 1.0 / (152 * S)


def n_eval_for(S, n):
    return n if S is None else max(1, round(n / (152 * S))) * 152 * S


def v5_kw(S, seed, fade=None, extra=None, imp=None):
    """front_end_v5 keyword arguments: fade = K (Rician factor, 0 = Rayleigh) at the Doppler of the platform
    nu = 1/(152 S); extra = (D, h); imp = (rate, k).  The fading and impulse realisations follow the noise seed."""
    kw = {}
    if fade is not None and S is not None:
        gt, hs = A.gain_table(nu_of_S(S), seed, K=fade)
        kw.update(gtab=gt, g_hs=hs)
    if extra is not None:
        kw.update(ex_d=int(extra[0]), ex_hq=int(round(extra[1] * 32768)))
    if imp is not None:
        thr, sh, isd = A.imp_params(imp[0], imp[1], seed)
        kw.update(imp_thr=thr, imp_sh=sh, imp_seed=isd)
    return kw


def signals(S, seed, kw, n_eval, ebn0=EBN0):
    """Bits and the bit-true received / desired samples of one run, exactly as app_ref.chain_ext builds them (training
    PRBS, payload LFSR PAY_SEED, the board's noise of `seed`, triangle channel at S)."""
    ne = n_eval_for(S, n_eval); ntot = NT + ne
    c = R.triangle_counter(ntot, NT, 40, 116, S)
    tr = R.lfsr_bits(NT, R.CFG["prbs_nbits"], R.CFG["prbs_taps"], R.CFG["prbs_seed"])
    bits = np.concatenate([tr, R.payload_bits(ntot - NT, PAY_SEED)]).astype(np.int64)
    noise = A.noise_cached(R.ff, ntot, seed)
    rq, dq = A.front_end_v5(bits, c, noise, R.ff.sigma_q_from_ebn0(ebn0), NT, **kw)
    return bits, rq, dq, c


def hw_run(S, seed, kw, n_eval, p, rx=None, ebn0=EBN0):
    """L2: app_ref.chain_ext (the board's receivers, bit-true) with the v5 front end.  Returns the chain_ext dict."""
    ne = n_eval_for(S, n_eval); ntot = NT + ne
    c = R.triangle_counter(ntot, NT, 40, 116, S)
    o = dict(X.OFF); o.update(rx or {})
    return X.chain_ext(ntot, NT, p, ebn0, seed, PAY_SEED, c, rx=o, v5=kw or None)


# ---------------------------------------------------------------- L1 receivers (floating point)
@njit(cache=True)
def lms(r, d, nt, L, mu, mode, eps, eclip):
    """mode 0 LMS, 1 NLMS (mu / (eps + |u|^2)); eclip > 0 limits |e| in the update.  (MSE, BER) over n >= nt."""
    w = np.zeros(L); u = np.zeros(L); pw = 0.0; sse = 0.0; nerr = 0
    for n in range(len(r)):
        old = u[L - 1]
        for k in range(L - 1, 0, -1):
            u[k] = u[k - 1]
        u[0] = r[n]
        pw += r[n] * r[n] - old * old
        if pw < 0.0:
            pw = 0.0
        y = 0.0
        for k in range(L):
            y += w[k] * u[k]
        e = d[n] - y
        if n >= nt:
            sse += e * e
            if (y >= 0.0) != (d[n] >= 0.0):
                nerr += 1
        eu = e
        if eclip > 0.0:
            if eu > eclip:
                eu = eclip
            elif eu < -eclip:
                eu = -eclip
        g = mu if mode == 0 else mu / (eps + pw)
        for k in range(L):
            w[k] += g * eu * u[k]
    m = len(r) - nt
    return sse / m, nerr / m


@njit(cache=True)
def agc(r, shift):
    """Automatic gain control: r / sqrt(P), P a leaky average of r^2 (time constant 2^shift symbols, P(0) = 1)."""
    out = np.empty_like(r); P = 1.0; a = 2.0 ** -shift
    for n in range(len(r)):
        out[n] = r[n] / np.sqrt(P)
        P += a * (r[n] * r[n] - P)
        if P < 1e-4:
            P = 1e-4
    return out


@njit(cache=True)
def rls(r, d, nt, L, lam, delta):
    """Exponentially weighted RLS (forgetting factor lam), a priori error.  (MSE, BER) over n >= nt."""
    w = np.zeros(L); u = np.zeros(L); P = np.eye(L) / delta; sse = 0.0; nerr = 0
    k = np.zeros(L); Pu = np.zeros(L)
    il = 1.0 / lam
    for n in range(len(r)):
        for i in range(L - 1, 0, -1):
            u[i] = u[i - 1]
        u[0] = r[n]
        y = 0.0
        for i in range(L):
            y += w[i] * u[i]
        e = d[n] - y
        if n >= nt:
            sse += e * e
            if (y >= 0.0) != (d[n] >= 0.0):
                nerr += 1
        den = lam
        for i in range(L):
            s = 0.0
            for j in range(L):
                s += P[i, j] * u[j]
            Pu[i] = s
            den += u[i] * s
        for i in range(L):
            k[i] = Pu[i] / den
            w[i] += k[i] * e
        for i in range(L):
            for j in range(L):
                P[i, j] = (P[i, j] - k[i] * Pu[j]) * il
        # keep P symmetric (numerical drift over 10^6 updates)
        for i in range(L):
            for j in range(i + 1, L):
                s = 0.5 * (P[i, j] + P[j, i])
                P[i, j] = s; P[j, i] = s
    m = len(r) - nt
    return sse / m, nerr / m


@njit(cache=True)
def dfe(r, d, nt, Lf, Lb, mu):
    """LMS decision-feedback equalizer: Lf feedforward taps on r, Lb feedback taps on the past desired symbols
    d[n-1] ... d[n-Lb] (supervised, i.e. correct past decisions).  (MSE, BER) over n >= nt."""
    wf = np.zeros(Lf); wb = np.zeros(Lb); u = np.zeros(Lf); b = np.zeros(Lb); sse = 0.0; nerr = 0
    for n in range(len(r)):
        for i in range(Lf - 1, 0, -1):
            u[i] = u[i - 1]
        u[0] = r[n]
        y = 0.0
        for i in range(Lf):
            y += wf[i] * u[i]
        for i in range(Lb):
            y -= wb[i] * b[i]
        e = d[n] - y
        if n >= nt:
            sse += e * e
            if (y >= 0.0) != (d[n] >= 0.0):
                nerr += 1
        for i in range(Lf):
            wf[i] += mu * e * u[i]
        for i in range(Lb):
            wb[i] -= mu * e * b[i]
        for i in range(Lb - 1, 0, -1):
            b[i] = b[i - 1]
        b[0] = d[n]
    m = len(r) - nt
    return sse / m, nerr / m


def envelope(tab, keys, S):
    """Best (lowest MSE) setting over keys at rate S: (key, mse, ber)."""
    k = min(keys, key=lambda q: tab[(q, S)][0])
    return k, tab[(k, S)][0], tab[(k, S)][1]


def nu_star_env(env_mse, S_list, plat):
    """Proxy boundary of a lower envelope (best setting at each rate): rho~ = (E(S) - E(1000)) / (plat - E(1000)) = 0.5."""
    js = env_mse[1000]
    Ss = [S for S in S_list if S is not None]
    rho = [(env_mse[S] - js) / (plat - js) for S in Ss]
    nus = [1 / (152 * S) for S in Ss]
    for i in range(len(rho) - 1):
        if rho[i] < 0.5 <= rho[i + 1]:
            f = (0.5 - rho[i]) / (rho[i + 1] - rho[i])
            return float(np.exp(np.log(nus[i]) + f * (np.log(nus[i + 1]) - np.log(nus[i]))))
    return None
