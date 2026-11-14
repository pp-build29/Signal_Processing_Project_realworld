# nlms_fxp_study.py -- NLMS as built in the v4 bitstream (lms_rx_syn.v: power-of-two NLMS, k0 = 28) against plain LMS, on the
# L2 bit-true model of the m12_a16_r1 build; same run format as app_study.py, so app_board.py nlms replays every run on the
# board.  Primary channel, triangle at S, 12 dB, 10^6 tracking symbols, fixed mu = 2^-6 .. 2^-11 and the gearbox G4.
#   python nlms_fxp_study.py   -> results/application/nlms_L2.json, summary on screen
# Responsible member: Pradeep Kumar (review, verification, viva)
# Written with AI assistance (Claude, Anthropic), project decision D-06.
import os, sys
import numpy as np
import app_study as S_
from app_study import GEARS, whole_periods

S_LIST = [None, 1000, 224, 112, 56, 28, 14, 5, 2, 1]
NL = dict(nlms=1, nlms_k0=28)


def specs(n=1_000_000):
    out = []
    for S in S_LIST:
        ne = whole_periods(S, n)
        for p in range(6, 12):
            out.append(("nlms", p, 12.0, ne, dict(kind="triangle", S=S), {}, f"lms{p}"))
            out.append(("nlms", p, 12.0, ne, dict(kind="triangle", S=S), dict(NL), f"nlms{p}"))
        out.append(("nlms", 8, 12.0, ne, dict(kind="triangle", S=S), dict(GEARS["G4"]), "G4"))
        out.append(("nlms", 8, 12.0, ne, dict(kind="triangle", S=S), dict(GEARS["G4"], **NL), "G4nlms"))
    return out


def main():
    import l2_ref as R, app_lib as A
    A.noise_cached(R.ff, S_.NT + 4_200_000, S_.NOISE_SEED)
    res = S_.run("nlms", specs(), min(16, os.cpu_count() or 1))
    t = {(r["spec"]["traj"]["S"], r["spec"]["tag"]): r for r in res}
    print("\nbest R3 MSE over mu = 2^-6..2^-11 at each rate: LMS | NLMS (power of two, k0 = 28) | ratio;  G4 | G4+NLMS")
    for S in S_LIST:
        bl = min(range(6, 12), key=lambda p: t[(S, f"lms{p}")]["mse"][1])
        bn = min(range(6, 12), key=lambda p: t[(S, f"nlms{p}")]["mse"][1])
        ml, mn = t[(S, f"lms{bl}")]["mse"][1], t[(S, f"nlms{bn}")]["mse"][1]
        print(f"  S={str(S):5s} LMS {ml:.4f} (2^-{bl:<2d}) NLMS {mn:.4f} (2^-{bn:<2d}) ratio {mn / ml:.3f} | "
              f"G4 {t[(S, 'G4')]['mse'][1]:.4f} G4+NLMS {t[(S, 'G4nlms')]['mse'][1]:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
