# run_app_chain_tests.py -- bit-exact regression of the application extension (rx_chain_app.v with mu_ctrl_syn.v,
# sos_fading_syn.v and the decision-directed path of lms_rx_syn.v) against the L2 model app_ref.chain_ext.  Level L3.
# Checks per case: every per-symbol signal (r_q d_q ya yf ea ef) identical, the channel counter c of every symbol identical,
# all eight counters identical, the gearbox residency (symbols per mu) and switch count identical, no symbol overlap.
# Negative controls (must FAIL to compare, which shows the comparison detects small differences):
#   N1 model block length 1 longer than the RTL's;  N2 one entry of the RTL's cosine table off by 1/4;  N3 pilot length differs;
#   N4 jump generator seed differs (v4);  N5 NLMS reference exponent differs (v4);
#   N6 one gain-table entry differs by 1 LSB (v5);  N7 impulse generator seed differs (v5);  N8 extra-arrival delay differs (v5).
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
# Usage (from fpga/sim):  python run_app_chain_tests.py [name parts]
import os, subprocess, sys, time
import numpy as np
import l2_ref as R
import app_lib as A
import app_ref as X

RTL = os.path.join(R.REPO, "fpga", "rtl")
MID = os.path.join(R.PKG, "09_P7-P8_RTL", "code")
SOURCES = [os.path.join(R.HERE, "tb_app_chain.v")] + [os.path.join(RTL, f) for f in
           ("rx_chain_app.v", "mu_ctrl_syn.v", "sos_fading_syn.v", "lms_rx_syn.v", "chan_front_syn.v", "var_ctrl_syn.v")] + \
          [os.path.join(MID, f) for f in ("lfsr_noise.v", "prbs15.v")]
LUT = os.path.join(RTL, "cos_lut.hex").replace("\\", "/")
LOG = os.path.join(R.HERE, "results", "app_chain_test_log.txt")

G4 = dict(gear=2, p_min=6, p_max=11)
# name, B_ACC, B_MUL, RND, p, ebn0, noise seed, payload seed, NSYM, NT, trajectory, receiver options, negative-control tweak
CASES = [
    ("01_all_off_S28",                16, 12, 1, 8, 12.0, 4001, 11, 8000, 1500, dict(kind="triangle", S=28), {}, None),
    ("02_dd_pilot_every_symbol",      16, 12, 1, 8, 12.0, 4002, 12, 8000, 1500, dict(kind="triangle", S=28),
     dict(dd=1, pilot_K=1, pilot_len=1), None),
    ("03_dd_no_pilots_mu2-6_8dB_S5",  16, 12, 1, 6, 8.0,  4003, 13, 12000, 1500, dict(kind="triangle", S=5),
     dict(dd=1, pilot_K=1, pilot_len=0), None),
    ("04_dd_K16_mu2-6_6dB_S28",       16, 12, 1, 6, 6.0,  4004, 14, 12000, 1500, dict(kind="triangle", S=28),
     dict(dd=1, pilot_K=16, pilot_len=1), None),
    ("05_dd_K7_len3_static",          16, 12, 1, 8, 10.0, 4005, 15, 8000, 1500, dict(kind="triangle", S=None),
     dict(dd=1, pilot_K=7, pilot_len=3), None),
    ("06_gear_G4_K256_S28",           16, 12, 1, 8, 12.0, 4006, 16, 20000, 1500, dict(kind="triangle", S=28),
     dict(G4, g_K=256), None),
    ("07_gear_static_K128_limits",    16, 12, 1, 9, 12.0, 4007, 17, 20000, 1500, dict(kind="triangle", S=None),
     dict(G4, g_K=128), None),
    ("08_gear_locked_p8",             16, 12, 1, 8, 12.0, 4008, 18, 10000, 1500, dict(kind="triangle", S=5),
     dict(gear=2, p_min=8, p_max=8, g_K=64), None),
    ("09_gear_narrow_7_9_K100_S1",    16, 12, 1, 8, 10.0, 4009, 19, 16000, 1500, dict(kind="triangle", S=1),
     dict(gear=2, p_min=7, p_max=9, g_K=100), None),
    ("10_gear_and_dd_K16",            16, 12, 1, 6, 8.0,  4010, 20, 20000, 1500, dict(kind="triangle", S=14),
     dict(G4, g_K=256, dd=1, pilot_K=16, pilot_len=1), None),
    ("11_sos_nu1.3e-3",               16, 12, 1, 8, 12.0, 4011, 21, 12000, 1500, dict(kind="sos", nu=1 / (152 * 5), seed=5), {}, None),
    ("12_sos_nu1e-2_everything_on",   16, 12, 1, 6, 10.0, 4012, 22, 20000, 1500, dict(kind="sos", nu=1e-2, seed=6),
     dict(G4, g_K=200, dd=1, pilot_K=16, pilot_len=1), None),
    ("13_sos_slow_NT30000",           16, 12, 1, 8, 12.0, 4013, 23, 40000, 30000, dict(kind="sos", nu=2e-4, seed=7), {}, None),
    ("14_acc26_gear_dd_sos",          26, 12, 1, 7, 12.0, 4014, 24, 16000, 1500, dict(kind="sos", nu=5e-3, seed=8),
     dict(G4, g_K=128, dd=1, pilot_K=4, pilot_len=1), None),
    ("15_trunc_12_12_gear",           12, 12, 0, 8, 12.0, 4015, 25, 16000, 1500, dict(kind="triangle", S=10),
     dict(G4, g_K=128), None),
    # v4: hard-sea channels (fading centre, jumps) and power-of-two NLMS
    ("16_sos_harsh_mid97",            16, 12, 1, 8, 12.0, 4016, 26, 12000, 1500, dict(kind="sos", nu=1 / (152 * 5), seed=9, c_mid=97),
     {}, None),
    ("17_sos_jumps_gap300",           16, 12, 1, 8, 12.0, 4017, 27, 16000, 1500, dict(kind="sos", nu=1 / (152 * 28), seed=10,
     jump_gap=300, jump_size=19), {}, None),
    ("18_harsh_jumps_gear_dd",        16, 12, 1, 7, 10.0, 4018, 28, 20000, 1500, dict(kind="sos", nu=5e-3, seed=11, c_mid=97,
     jump_gap=200, jump_size=30), dict(G4, g_K=200, dd=1, pilot_K=16, pilot_len=1), None),
    ("19_nlms_k28_tri_S28",           16, 12, 1, 8, 12.0, 4019, 29, 12000, 1500, dict(kind="triangle", S=28), dict(nlms=1, nlms_k0=28),
     None),
    ("20_nlms_k27_8dB_gear",          16, 12, 1, 8, 8.0,  4020, 30, 16000, 1500, dict(kind="triangle", S=5),
     dict(G4, g_K=256, nlms=1, nlms_k0=27), None),
    ("21_nlms_k30_clip_acc26",        26, 12, 1, 6, 12.0, 4021, 31, 12000, 1500, dict(kind="sos", nu=2e-3, seed=12, jump_gap=500),
     dict(nlms=1, nlms_k0=34), None),
    # v5: real-sea effects in the front end (gain table, extra arrival, impulses); v5 = (gain nu, K, extra (d, h), impulses (rate, k))
    ("22_gain_rayleigh_tri_S28",      16, 12, 1, 8, 12.0, 4022, 32, 12000, 1500, dict(kind="triangle", S=28), {}, None,
     dict(gain=(1e-3, 0.0, 1))),
    ("23_gain_deep_8dB_gear_nlms",    16, 12, 1, 8, 8.0,  4023, 33, 16000, 1500, dict(kind="triangle", S=5),
     dict(G4, g_K=256, nlms=1, nlms_k0=28), None, dict(gain=(2e-2, 0.0, 2))),
    ("24_extra_d24_h0.4",             16, 12, 1, 8, 12.0, 4024, 34, 12000, 1500, dict(kind="triangle", S=28), {}, None,
     dict(extra=(24, 0.4))),
    ("25_extra_d63_h-0.6_sos",        16, 12, 1, 7, 10.0, 4025, 35, 12000, 1500, dict(kind="sos", nu=2e-3, seed=13), {}, None,
     dict(extra=(63, -0.6))),
    ("26_impulses_1e-2_x16",          16, 12, 1, 8, 12.0, 4026, 36, 12000, 1500, dict(kind="triangle", S=28), {}, None,
     dict(imp=(1e-2, 16.0))),
    ("27_impulses_clip_x128_8dB_gear", 16, 12, 1, 8, 8.0, 4027, 37, 16000, 1500, dict(kind="triangle", S=14),
     dict(G4, g_K=256), None, dict(imp=(3e-2, 128.0))),
    ("28_v5_everything_on_acc26",     26, 12, 1, 7, 10.0, 4028, 38, 20000, 1500, dict(kind="sos", nu=5e-3, seed=14, c_mid=97,
     jump_gap=400), dict(G4, g_K=200, dd=1, pilot_K=16, pilot_len=1, nlms=1, nlms_k0=28), None,
     dict(gain=(5e-3, 3.0, 3), extra=(40, 0.3), imp=(5e-3, 8.0))),
    ("N1_neg_block_length",           16, 12, 1, 8, 12.0, 4006, 16, 20000, 1500, dict(kind="triangle", S=28),
     dict(G4, g_K=256), "gk"),
    ("N2_neg_cos_table_entry",        16, 12, 1, 8, 12.0, 4011, 21, 12000, 1500, dict(kind="sos", nu=1 / (152 * 5), seed=5), {}, "lut"),
    ("N3_neg_pilot_length",           16, 12, 1, 6, 6.0,  4004, 14, 12000, 1500, dict(kind="triangle", S=28),
     dict(dd=1, pilot_K=16, pilot_len=1), "plen"),
    ("N4_neg_jump_seed",              16, 12, 1, 8, 12.0, 4017, 27, 16000, 1500, dict(kind="sos", nu=1 / (152 * 28), seed=10,
     jump_gap=300, jump_size=19), {}, "jseed"),
    ("N5_neg_nlms_k0",                16, 12, 1, 8, 12.0, 4019, 29, 12000, 1500, dict(kind="triangle", S=28), dict(nlms=1, nlms_k0=28),
     "k0"),
    ("N6_neg_gain_entry",             16, 12, 1, 8, 12.0, 4022, 32, 12000, 1500, dict(kind="triangle", S=28), {}, "gtab",
     dict(gain=(1e-3, 0.0, 1))),
    ("N7_neg_impulse_seed",           16, 12, 1, 8, 12.0, 4026, 36, 12000, 1500, dict(kind="triangle", S=28), {}, "iseed",
     dict(imp=(1e-2, 16.0))),
    ("N8_neg_extra_delay",            16, 12, 1, 8, 12.0, 4024, 34, 12000, 1500, dict(kind="triangle", S=28), {}, "exd",
     dict(extra=(24, 0.4))),
]


def v5_settings(v, seed):
    """Model keyword arguments (app_lib.front_end_v5) and RTL parameters of a v5 case."""
    kw, par = {}, dict(GEN=0, GHS=0, EXD=0, EXH=0, ITHR=0, ISH=0, ISEED=1)
    if v and "gain" in v:
        nu, K, sd = v["gain"]
        gt, hs = A.gain_table(nu, sd, K=K, hs=2)
        kw.update(gtab=gt, g_hs=hs); par.update(GEN=1, GHS=hs)
    if v and "extra" in v:
        d, h = v["extra"]
        hq = int(round(h * 32768))
        kw.update(ex_d=d, ex_hq=hq); par.update(EXD=d, EXH=hq & 0xFFFF)
    if v and "imp" in v:
        thr, sh, isd = A.imp_params(v["imp"][0], v["imp"][1], seed)
        kw.update(imp_thr=thr, imp_sh=sh, imp_seed=isd); par.update(ITHR=thr, ISH=sh, ISEED=isd)
    return kw, par


def main():
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    out, ok_all = [], True
    only = sys.argv[1:]                                     # optional: run only the cases whose name contains one of these
    for case in CASES:
        (name, ba, bm, rnd, p, eb, ns, ps, nsym, nt, traj, rx, neg), v5 = case[:13], (case[13] if len(case) > 13 else None)
        if only and not any(o in name for o in only):
            continue
        t0 = time.time()
        d = os.path.join(R.HERE, "build", "vec_app", name); os.makedirs(d, exist_ok=True)
        o = dict(X.OFF); o.update(rx)
        c = X.trajectory(traj["kind"], nsym, nt, **{k: v for k, v in traj.items() if k != "kind"})
        v5kw, v5par = v5_settings(v5, ns)
        gold = X.chain_ext(nsym, nt, p, eb, ns, ps, c, build=dict(B_MUL=bm, B_ACC=ba, RND=rnd), rx=o, return_arrays=True,
                           v5=v5kw or None)
        if v5par["GEN"]:
            gt = np.array(v5kw["gtab"], dtype=np.int64)
            if neg == "gtab":                                       # RTL table: the entry used at the first tracking symbols + 1
                gt[0] += 1
            with open(os.path.join(d, "gtab.hex"), "w") as f:
                for v in gt: f.write("%04x\n" % int(v))
        if neg == "iseed":
            v5par["ISEED"] ^= 1
        if neg == "exd":
            v5par["EXD"] += 1
        bits, rq, dq, yA, yF, eA, eF = gold["arrays"]
        g = np.stack([rq, dq, yA, yF, eA, eF], axis=1)
        states = R.ff.lfsr_start_values(ns + 500000)
        with open(os.path.join(d, "seeds.hex"), "w") as f:
            for s_ in states: f.write("%09x\n" % s_)
        with open(os.path.join(d, "bits.hex"), "w") as f:
            for b in bits: f.write("%d\n" % b)
        lut = LUT
        rtl_o = dict(o)
        if traj["kind"] == "sos":
            inc, ph0 = A.sos_params(traj["nu"], 8, traj["seed"])
            gain = int(round(12.7 * 2 ** 20 / (np.sqrt(8 / 2) * A.COS_ONE)))
            with open(os.path.join(d, "sos.hex"), "w") as f:
                for v in list(inc) + list(ph0) + [gain]: f.write("%08x\n" % int(v))
            if neg == "lut":                                        # RTL table with the entry used at symbol 0 off by 1/4
                t = A.COS_LUT.copy(); t[int(ph0[0]) >> 22] += 4096
                lut = os.path.join(d, "cos_lut_bad.hex").replace("\\", "/")
                open(lut, "w").write("".join("%04x\n" % (int(v) & 0xFFFF) for v in t))
        jt, js_, jsd = A.jump_params(traj.get("jump_gap"), traj.get("jump_size", 19), traj.get("seed", 1))
        if neg == "jseed":
            jsd = jsd ^ 1
        if neg == "k0":
            rtl_o["nlms_k0"] = o["nlms_k0"] + 1
        if neg == "gk":
            rtl_o["g_K"] = o["g_K"] - 1
        if neg == "plen":
            rtl_o["pilot_len"] = 2
        par = dict(NSYM=nsym, NT=nt, B_MUL=bm, B_ACC=ba, P=p, RND=rnd, C_LO=40, C_HI=116,
                   SVAL=1 if traj.get("S") is None else traj["S"], SIGQ=R.ff.sigma_q_from_ebn0(eb),
                   STATIC=1 if (traj["kind"] == "triangle" and traj.get("S") is None) else 0,
                   DD=rtl_o["dd"], PK=rtl_o["pilot_K"], PLEN=rtl_o["pilot_len"], GEAR=1 if rtl_o["gear"] == 2 else 0,
                   PMIN=rtl_o["p_min"], PMAX=rtl_o["p_max"], GK=rtl_o["g_K"], FADE=1 if traj["kind"] == "sos" else 0,
                   MID=traj.get("c_mid") or 0, JTHR=jt, JSIZE=js_, JSEED=jsd, NLMS=rtl_o["nlms"], K0=rtl_o["nlms_k0"], **v5par)
        vvp = os.path.join(d, "sim.vvp")
        cmd = ["iverilog", "-g2012", "-o", vvp] + [f"-Ptb_app_chain.{k}={v}" for k, v in par.items()] + \
              [f'-Ptb_app_chain.DIR="{d.replace(chr(92), "/")}"', f'-Ptb_app_chain.LUT="{lut}"'] + SOURCES
        r1 = subprocess.run(cmd, capture_output=True, text=True)
        if r1.returncode != 0:
            msg = f"{name} COMPILE ERROR {r1.stderr[:1500]}"; print(msg); out.append(msg); ok_all = False; continue
        r2 = subprocess.run(["vvp", vvp], capture_output=True, text=True)
        overlap = "ERROR" in r2.stdout
        lines = open(os.path.join(d, "out_chain.txt")).read().strip().splitlines()
        rcount = [int(v) for v in lines[-1].split()[1:]]
        rtl = np.array([[int(v) for v in ln.split()] for ln in lines[:-1]], dtype=np.int64)
        ext = open(os.path.join(d, "out_ext.txt")).read().strip().splitlines()
        e_last = [int(v) for v in ext[-1].split()[1:]]
        pc = np.array([[int(v) for v in ln.split()] for ln in ext[:-1]], dtype=np.int64)
        same = rtl.shape == g.shape and np.array_equal(rtl, g)
        nbad = int(np.sum(np.any(rtl != g, axis=1))) if rtl.shape == g.shape else -1
        c_same = pc.shape[0] == nsym and np.array_equal(pc[:, 1], c)
        cok = rcount == gold["counters"]
        res_rtl = {k: v for k, v in enumerate(e_last[1:]) if v}
        if o["gear"] == 2:
            gok = e_last[0] == gold["switches"] and res_rtl == gold["residency"]
        else:
            gok = True
        match = same and c_same and cok and gok and not overlap
        ok = (not match and not overlap) if neg else match
        ok_all &= ok
        tag = "negative control, must differ: " + ("differs -> PASS" if ok else "IDENTICAL -> FAIL") if neg else ("PASS" if ok else "FAIL")
        msg = (f"{name:30s} {tag} | per-symbol identical {same} ({nbad} differ) | c identical {c_same} | counters {cok} | "
               f"gearbox residency/switches {gok} | overlap {overlap} ({time.time() - t0:.0f} s)\n"
               f"      L2: err R1/R2/R3 = {gold['counters'][1]}/{gold['counters'][2]}/{gold['counters'][3]} of {gold['counters'][0]}"
               + (f", residency {gold['residency']}, switches {gold['switches']}" if o["gear"] == 2 else ""))
        if not cok and not neg:
            msg += f"\n      RTL counters {rcount}"
        if o["gear"] == 2 and not gok and not neg:
            msg += f"\n      RTL residency {res_rtl}, switches {e_last[0]}"
        print(msg); out.append(msg)
    out.append("ALL PASS" if ok_all else "SOME FAIL"); print(out[-1])
    with open(LOG, "w") as fh:
        fh.write("# rx_chain_app.v (application extension) vs L2 app_ref.chain_ext, iverilog, level L3\n" + "\n".join(out) + "\n")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
