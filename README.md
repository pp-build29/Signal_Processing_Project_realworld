# Signal Processing Project

**FPGA-Based LMS Tracking of Time-Varying ISI Channels: How Fast Can a Channel Change Before a Fixed-Point Equalizer Loses It?**

EE2000 (Signal Processing) course project, IIT Hyderabad, team 22.
Mid-term submitted 25 October 2026; final report submitted 15 November 2026; presentation 20 November 2026.

An LMS equaliser tracks a time-varying intersymbol-interference channel. Three receivers are compared on every run:
R1 (no equaliser), R2 (equaliser frozen after training) and R3 (adaptive LMS). The project finds how many symbols per
channel step (S) the adaptive equaliser needs at each step size μ, first in floating point (L1) and fixed point (L2),
then in RTL (L3), in Vivado (L4) and measured on a Real Digital Boolean Board (Spartan-7, L5).

**First time here? Read [`READ_ME_FIRST.txt`](READ_ME_FIRST.txt)**: what is where, the order to read the report in, and how to check the claims.

**To run the board demonstration (presentation, 20 Nov), start with [`DEMO.md`](DEMO.md):** setup, two quick-start commands, and every stage with its command and expected result. Python packages: [`requirements.txt`](requirements.txt).

## This repository: the version with the real-world extension

This repository holds the **complete project including the real-world application extension** (an underwater
acoustic link). It starts from the same history as the team repository
([AniketMoh/Signal_Processing_Project](https://github.com/AniketMoh/Signal_Processing_Project), branch `main` =
commit `544a7fc`), which stays the version without the extension, and adds the extension on top, so either version
can be submitted. The work is in this order:

| Step | What | Where |
|---|---|---|
| 1. Preliminary report (PPR-22) | research question, plan P1–P10 | `reference/` |
| 2. Mid-term (P1–P6, tag `midterm-mtr22`) | floating-point and fixed-point simulation, theory | `midterm_mtr-22/`, `docs/` |
| 3. After the mid-term: FPGA (P7–P10) | bit-exact RTL, synthesis, board measurements, voice and image over the board | `fpga/`, report Sec. 7 |
| 4. After the mid-term: board confirmation (tag `fpga-board-confirmed`) | the mid-term findings re-measured on the board, live demo | `fpga/host/confirm/`, report Sec. 7.5–7.6 |
| 5. Real-world extension (this repository only) | speed rating M1, step-size gearbox M2, random fading M3, decision-directed M4, harder seas, NLMS, live audio with the step size chosen on the board, and NLMS against an unknown signal level; 15,040 further board runs confirmed the conclusions across 10–30 seeds | report Sec. 9–10, see below |

**Current status:** the final report PDF is [`final_report/main.pdf`](final_report/main.pdf), the final source is complete,
the RTL is implemented and tested through L4, and the board-confirmed results are available through L5.

### Real-world extension: where to look

| You want | Go to |
|---|---|
| The report section | [`final_report/s_app_ext.tex`](final_report/s_app_ext.tex) (Sec. 10, summary in Table 12) |
| Bit-true model of the extension | [`fpga/sim/app_lib.py`](fpga/sim/app_lib.py), [`fpga/sim/app_ref.py`](fpga/sim/app_ref.py), tests `fpga/sim/test_app_lib.py` |
| RTL and its bit-exact tests | `fpga/rtl/rx_chain_app.v`, `mu_ctrl_syn.v`, `sos_fading_syn.v`; `fpga/sim/run_app_chain_tests.py`, `run_top_app_test.py` |
| Bitstreams | `fpga/vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit` (version 5, current: everything below, plus a programmable gain stage), `..._app2.bit` (version 4) |
| Studies and board replays | `fpga/host/speed_rating.py`, `app_study.py`, `hard_sea_study.py`, `nlms_fxp_study.py`, `app_board.py`; results in `fpga/host/results/application/` |
| NLMS against an unknown signal level (v5): board study, voice demo | `fpga/host/nlms_level.py`, `nlms_audio.py`; results `fpga/host/results/application/nlms_level.json`, `fpga/host/results/payload/nlms_level_audio/` |
| Live audio demo (step size chosen on the board) | `fpga/host/live_sea.py`; saved sessions in `fpga/host/results/live_sea/`, each checkable with `python live_sea.py --check <folder>` |

## Key results

- The LMS tracking boundary is approximately \(S^* \sim 0.11/\mu\) for \(\mu \le 2^{-7.5}\), confirmed across
  simulation and FPGA-board measurements.
- A 16-bit coefficient accumulator retains the tracking boundary of the 26-bit design.
- The FPGA core uses 51 of 120 DSP48E1 slices and meets 100 MHz; the board reproduces the bit-true model in the
  checked counters and payload bytes.
- The underwater-link extension rated plain LMS at about 0.12 m/s in the 12 kHz, 2 ksymbol/s configuration.
- The self-tuning gearbox remains within 6% of the best fixed step size, and the conclusions hold across 15,040
  further board runs with 10–30 seeds.

## Where to start

| You want | Go to |
|---|---|
| The mid-term report | [`midterm_mtr-22/mtr-22.pdf`](midterm_mtr-22/mtr-22.pdf) |
| The final report source | [`final_report/main.tex`](final_report/main.tex) (FPGA, board confirmation and live demo: [`s_fpga.tex`](final_report/s_fpga.tex)) |
| FPGA design, how to build and program the board | [`fpga/README.md`](fpga/README.md) |
| Board results (L3–L5) | [`fpga/FPGA_RESULTS.md`](fpga/FPGA_RESULTS.md) |
| Board re-measurement of the mid-term findings | [`fpga/host/results/confirm/CONFIRMATION_REPORT.md`](fpga/host/results/confirm/CONFIRMATION_REPORT.md) |
| Simulation code and results of the mid-term, by phase | [`midterm_mtr-22/README.txt`](midterm_mtr-22/README.txt) |
| Project specification and decision log | [`docs/`](docs/) |

## Layout

| Path | Contents |
|---|---|
| `reference/` | Preliminary report (PPR-22) and the course project description |
| `docs/` | Specification, decision log (findings F-1 … F-7), audit, stage notes, misadjustment derivation, L1/L2 results |
| `midterm_mtr-22/` | Mid-term report PDF, its LaTeX source, and all simulation code and results grouped by phase |
| `fpga/rtl/`, `fpga/sim/` | Synthesisable RTL and the bit-exact regressions against the L2 model |
| `fpga/vivado/` | Build and programming scripts, timing/utilisation reports, ready bitstreams |
| `fpga/host/` | PC scripts for the board: sweeps, payloads (image, recorded and live audio), live dashboards, board confirmation |
| `final_report/` | LaTeX source and figures of the final report |

## Validation levels

L1 floating-point simulation · L2 fixed-point simulation · L3 RTL simulation · L4 Vivado synthesis/implementation · L5 board measurement.
Every result in the reports states its level.

## Branches and tags

- `main` — in the team repository: the project without the real-world extension.
- `fpga-implementation` — working branch for the FPGA stage; merged into `main`.
- Tags mark the milestones: `midterm-mtr22` (mid-term submission), `fpga-board-confirmed` (board re-measurement and live demo).

- `realworld-extension` (this repository's default branch) — steps 1–4 above plus the real-world extension (step 5).

## Not in the repository

A copyrighted song used once as a custom audio payload (`fpga/host/results/payload/custom_*`) is kept out of git on purpose.
