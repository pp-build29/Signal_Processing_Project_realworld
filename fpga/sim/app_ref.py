# app_ref.py -- complete chain for the application extension (L2): l2_ref.chain with a choice of channel trajectory
# (triangle, speed profile, sum-of-sinusoids) and the extended receivers of app_lib.  With trajectory "triangle" and all
# receiver features off it is l2_ref.chain exactly (test_app_lib.py T1).
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import numpy as np
import l2_ref as R
import app_lib as A

C_LO, C_HI, N_T = 40, 116, 30000
OFF = dict(gear=0, g_kavg=10, g_K=2048, g_hi=1, g_lo=3, p_min=6, p_max=11, dd=0, pilot_K=1, pilot_len=1, nlms=0, nlms_k0=28)


def trajectory(kind, ntot, nt, c_lo=C_LO, c_hi=C_HI, S=None, segments=None, nu=None, seed=1, c_mid=None,
               jump_gap=None, jump_size=19):
    """c_mid moves the centre of the sum-of-sinusoids fading (hard-sea study); jump_gap adds abrupt jumps of the counter
    (app_lib._sos, generated the same way by sos_fading_syn.v, bitstream v4).  The defaults give the original trajectories."""
    if kind == "triangle":
        return R.triangle_counter(ntot, nt, c_lo, c_hi, S)
    if kind == "profile":
        return A.profile_counter(ntot, nt, c_lo, c_hi, segments)
    if kind == "sos":
        return A.sos_counter(ntot, nt, c_lo, c_hi, nu, seed, c_mid=c_mid, jump_gap=jump_gap, jump_size=jump_size)
    raise ValueError(kind)


def chain_ext(ntot, nt, p, ebn0, noise_seed, pay_seed, c, build=None, rx=None, return_arrays=False, payload=None, v5=None):
    """c: channel counter array (from trajectory()).  rx: receiver options (keys of OFF).  payload: ntot - nt bits from the
    PC (board payload mode, e.g. audio) instead of the payload LFSR started from pay_seed.  v5: real-sea effects
    (keyword arguments of app_lib.front_end_v5: gtab, g_hs, ex_d, ex_hq, imp_thr, imp_sh, imp_seed).  Returns a dict with the
    l2_ref counters [n_eval, e1, e2, e3, sse2, sse3, stalls, updates] and the extension outputs."""
    b = build or dict(B_MUL=12, B_ACC=16, RND=1)
    o = dict(OFF); o.update(rx or {})
    tr = R.lfsr_bits(nt, R.CFG["prbs_nbits"], R.CFG["prbs_taps"], R.CFG["prbs_seed"])
    pay = R.payload_bits(ntot - nt, pay_seed) if payload is None else np.asarray(payload, dtype=np.int64)
    assert len(pay) == ntot - nt
    bits = np.concatenate([tr, pay]).astype(np.int64)
    noise = A.noise_cached(R.ff, ntot, noise_seed)
    if v5:                                   # real-sea effects of bitstream v5 (app_lib.front_end_v5)
        rq, dq = A.front_end_v5(bits, c, noise, R.ff.sigma_q_from_ebn0(ebn0), nt, **v5)
    else:
        rq, dq = R.ff.front_end_int(bits, c, noise, R.ff.sigma_q_from_ebn0(ebn0))
    yA, yF, eA, eF, st, up, res, sw, ptr, ddw = A.fxp_receivers_ext(
        rq, dq, R.L, p, nt, b["B_MUL"], b["B_ACC"], b["RND"], o["gear"], o["g_kavg"], o["g_K"], o["g_hi"], o["g_lo"],
        o["p_min"], o["p_max"], o["dd"], o["pilot_K"], o["pilot_len"], o["nlms"], o["nlms_k0"])
    w = np.arange(nt, ntot)
    cnt = [len(w), int(np.sum((rq[w] >= 0).astype(int) != bits[w])), int(np.sum((yF[w] >= 0).astype(int) != bits[w - 2])),
           int(np.sum((yA[w] >= 0).astype(int) != bits[w - 2])), int(np.sum(eF[w].astype(object) ** 2)),
           int(np.sum(eA[w].astype(object) ** 2)), int(st), int(up)]
    n = cnt[0]
    out = dict(counters=cnt, ber=[cnt[1] / n, cnt[2] / n, cnt[3] / n], mse=[cnt[4] / n / 2 ** 24, cnt[5] / n / 2 ** 24],
               residency={int(k): int(v) for k, v in enumerate(res) if v}, switches=int(sw), p_trace=ptr.tolist(),
               dd_wrong=int(ddw))
    if return_arrays:
        out["arrays"] = (bits, rq, dq, yA, yF, eA, eF)
    return out
