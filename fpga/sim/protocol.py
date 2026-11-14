# protocol.py -- PC side of the host_if.v command protocol (used by the simulation test and by the board script).
# Responsible member: Gautam Garg (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import struct

REPORT_LEN = 48


def config_frame(p, S, c_lo, c_hi, static, sigma_q, n_t, n_total, pay_seed, seeds, payload=False, play=False):
    """'X' + 81 bytes. S = None or static=True gives a static channel (S is then sent as 1).
    payload=True: the payload bits come from the PC (bytes sent after this frame, MSB first, plus one padding byte);
    play=True: the board also plays the selected receiver on its audio output."""
    static = bool(static) or S is None
    flags = (1 if static else 0) | (2 if payload else 0) | (4 if play else 0)
    b = bytearray(b"X")
    b += struct.pack("<BHBBB", p, 1 if S is None else S, c_lo, c_hi, flags)
    b += sigma_q.to_bytes(3, "little")
    b += struct.pack("<III", n_t, n_total, pay_seed)
    assert len(seeds) == 12
    for s in seeds:
        b += int(s).to_bytes(5, "little")
    assert len(b) == 82
    return bytes(b)


def parse_report(r):
    """48-byte report -> dict; raises ValueError on a bad header or checksum."""
    if len(r) != REPORT_LEN or r[0] != 0xA5 or r[1] != 0x5A:
        raise ValueError("bad report header/length: %r" % bytes(r[:4]))
    body = r[2:47]
    x = 0
    for v in body:
        x ^= v
    if x != r[47]:
        raise ValueError("report checksum mismatch")
    status, sym_idx, n_eval, e1, e2, e3, sse2, sse3, stalls, updates = struct.unpack("<BIIIIIQQII", bytes(body))
    return dict(running=bool(status & 1), done=bool(status & 2), tracking=bool(status & 4), host=bool(status & 8),
                payload=bool(status & 16),
                sym_idx=sym_idx, counters=[n_eval, e1, e2, e3, sse2, sse3, stalls, updates])


def parse_ident(r):
    if len(r) != 8 or bytes(r[:4]) != b"LMSF":
        raise ValueError("bad identification: %r" % bytes(r))
    return dict(B_MUL=r[4], B_ACC=r[5], RND=r[6], version=r[7])


def payload_total(n_t, n_bytes):
    """Symbols of a payload run: training + the payload bytes + one padding byte (holds the last two R2/R3 decisions)."""
    return n_t + 8 * (n_bytes + 1)


def split_words(raw, wlen=3):
    """Decision stream (3 bytes per payload byte: R1, R2, R3; with 'Z' word4 a 4th byte = step size p) -> three byte
    arrays (and, for wlen = 4, the step sizes as a fourth)."""
    out = (bytes(raw[0::wlen]), bytes(raw[1::wlen]), bytes(raw[2::wlen]))
    return out + (bytes(raw[3::wlen]),) if wlen == 4 else out


# ---- v4 (bitstream version 4): hard-sea channels, NLMS, live step size ----
def z_frame(nlms=0, word4=0, mid=0, jump_thr=0, jump_size=0, jump_seed=1, k0=28):
    """'Z' + 11 bytes: v4 settings for the next 'X' runs (kept until changed or reset; no reply)."""
    assert 0 <= mid < 128 and 0 <= jump_thr < 2 ** 24 and 0 <= jump_size < 64 and 0 <= k0 < 64
    b = bytearray(b"Z") + bytes([(1 if nlms else 0) | (2 if word4 else 0), mid]) + int(jump_thr).to_bytes(3, "little")
    b += bytes([jump_size]) + struct.pack("<I", int(jump_seed) & 0xFFFFFFFF) + bytes([k0])
    assert len(b) == 12
    return bytes(b)


def z_from(rx=None, traj=None, word4=0):
    """app_ref receiver options + trajectory dict -> 'Z' frame (jump parameters as app_lib.jump_params)."""
    import app_lib as A
    rx = rx or {}; traj = traj or {}
    jt, js, jsd = A.jump_params(traj.get("jump_gap"), traj.get("jump_size", 19), traj.get("seed", 1))
    return z_frame(nlms=rx.get("nlms", 0), word4=word4, mid=traj.get("c_mid") or 0, jump_thr=jt, jump_size=js,
                   jump_seed=jsd, k0=rx.get("nlms_k0", 28))


# ---- v5 (bitstream version 5): real-sea effects in the front end ----
def v_frame(gain=0, g_hs=0, ex_d=0, ex_hq=0, imp_thr=0, imp_sh=0, imp_seed=1):
    """'V' + 13 bytes: v5 settings for the next 'X' runs (kept until changed or reset; no reply)."""
    assert 0 <= g_hs < 16 and 0 <= ex_d < 64 and -32768 <= ex_hq < 32768 and 0 <= imp_thr < 2 ** 24 and 0 <= imp_sh < 8
    b = bytearray(b"V") + bytes([1 if gain else 0, g_hs, ex_d]) + struct.pack("<h", int(ex_hq))
    b += int(imp_thr).to_bytes(3, "little") + bytes([imp_sh]) + struct.pack("<I", int(imp_seed) & 0xFFFFFFFF)
    assert len(b) == 14
    return bytes(b)


def w_frames(gtab):
    """'W' + address(2) + value(2) for every entry of a 4096-entry gain table (Q2.14)."""
    assert len(gtab) == 4096
    return b"".join(b"W" + struct.pack("<HH", a, int(v)) for a, v in enumerate(gtab))


def v_from(kw=None):
    """Keyword arguments of app_lib.front_end_v5 -> ('V' frame, 'W' frames or b"")."""
    kw = kw or {}
    gt = kw.get("gtab")
    vf = v_frame(gain=gt is not None, g_hs=kw.get("g_hs", 0), ex_d=kw.get("ex_d", 0), ex_hq=kw.get("ex_hq", 0),
                 imp_thr=kw.get("imp_thr", 0), imp_sh=kw.get("imp_sh", 0), imp_seed=kw.get("imp_seed", 1))
    return vf, (w_frames(gt) if gt is not None else b"")


# ---- application extension (bitstream version 3) ----
GEAR_LEN = 39


def ext_frame(dd=0, gear=0, fade=0, pilot_K=1, pilot_len=1, p_min=6, p_max=11, g_K=16384, gain=0, inc=None, ph0=None):
    """'Y' + 75 bytes: extension settings for the next 'X' runs (kept until changed or reset; no reply)."""
    inc = list(inc) if inc is not None else [0] * 8
    ph0 = list(ph0) if ph0 is not None else [0] * 8
    assert len(inc) == 8 and len(ph0) == 8 and 1 <= pilot_K < 65536 and 0 <= pilot_len < 65536 and 1 <= g_K < 65536
    flags = (1 if dd else 0) | (2 if gear else 0) | (4 if fade else 0)
    b = bytearray(b"Y") + struct.pack("<BHHBBHH", flags, pilot_K, pilot_len, p_min, p_max, g_K, gain)
    for v in inc + ph0:
        b += struct.pack("<I", int(v) & 0xFFFFFFFF)
    assert len(b) == 76
    return bytes(b)


def ext_from_rx(rx, sos=None):
    """app_ref receiver options (+ sum-of-sinusoids parameters (inc, ph0, gain) or None) -> 'Y' frame."""
    inc, ph0, gain = sos if sos is not None else (None, None, 0)
    return ext_frame(dd=rx.get("dd", 0), gear=1 if rx.get("gear", 0) == 2 else 0, fade=sos is not None,
                     pilot_K=rx.get("pilot_K", 1), pilot_len=rx.get("pilot_len", 1), p_min=rx.get("p_min", 6),
                     p_max=rx.get("p_max", 11), g_K=rx.get("g_K", 16384), gain=gain, inc=inc, ph0=ph0)


def parse_gear(r):
    """'G' reply (39 bytes) -> p in use, switches, residency {p: symbols} for p = 5..12 (nonzero entries)."""
    r = bytes(r)
    if len(r) != GEAR_LEN or r[:2] != b"GB":
        raise ValueError("bad gearbox reply: %r" % r[:4])
    p, sw = r[2], struct.unpack("<I", r[3:7])[0]
    res = struct.unpack("<8I", r[7:39])
    return dict(p=p, switches=sw, residency={5 + k: v for k, v in enumerate(res) if v})
