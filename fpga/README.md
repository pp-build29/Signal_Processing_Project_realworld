# fpga — synthesisable RTL, verification, Vivado flow and board (P7–P10)

Target: Real Digital Boolean Board, Spartan-7 XC7S50 (`xc7s50csga324-1`), 100 MHz. Vivado 2025.2; iverilog for regression.
Results and their levels: **`FPGA_RESULTS.md`**.

The mid-term RTL in `midterm_mtr-22/2_code_and_results_by_phase/09_P7-P8_RTL/` is kept unchanged. Its `lfsr_noise.v` and `prbs15.v` are used as they are; the other blocks were rewritten here for synthesis and must match it and the L2 model (`fxp_lib.py`, `fxp_front.py`) bit for bit.

Every file names its responsible member and states that it was written with AI assistance (decision D-06).

## Levels
L3 = RTL simulation, L4 = Vivado synthesis/implementation, L5 = measured on the board. Out-of-context (OOC) numbers are for the LMS core alone, without I/O; the full-design numbers are in `vivado/reports/top_summary.txt`.

## Layout
| Path | Contents | Responsible |
|---|---|---|
| `rtl/lms_rx_syn.v` | R3 adaptive LMS + R2 frozen bank, real widths, 10-clock sequence per symbol, run-time μ | Pradeep Kumar |
| `rtl/chan_front_syn.v`, `var_ctrl_syn.v`, `rx_chain_syn.v` | Channel + noise front end, variation counter, complete chain with counters | Aniket Mohapatra |
| `rtl/payload_lfsr.v`, `exp_core.v` | On-chip payload (x³¹+x²⁸+1) and run control (load, train, track, stop after N symbols) | Aniket Mohapatra |
| `rtl/uart_rx.v`, `uart_tx.v`, `host_if.v`, `board_io.v` | 1-Mbaud UART (glitch filter, framing-error count), PC command protocol incl. 'D' link diagnostics, debounce, seven-segment displays | Gautam Garg |
| `rtl/payload_io.v`, `fifo_sync.v` | Payload transport: PC bytes -> transmitted bits, delay-aligned R1/R2/R3 bytes back, 8 kHz PWM playback on the audio jack | Gautam Garg |
| `rtl/top_boolean.v`, `vivado/boolean.xdc` | Board top level (host mode + switch demo), pins | Bhavyam Shankar |
| `sim/` | Testbenches and bit-exact regressions (`run_lms_syn_tests.py`, `run_xsim_check.py`, `run_chain_syn_tests.py`, `run_top_test.py`), shared L2 reference `l2_ref.py`, protocol `protocol.py`; logs in `sim/results/` | per file |
| `vivado/` | `build_top.tcl` (full design + bitstream), `ooc_lms_rx_syn.tcl` (core only), `program_board.tcl`; reports in `vivado/reports/` | Bhavyam Shankar |
| `host/` | `run_board.py` (board vs L2, BER/MSE sweeps), `plot_board.py`; results in `host/results/` | Gautam Garg |
| `../final_report/s_fpga.tex`, `../final_report/figs/board.pdf` | FPGA section of the final report (made by `host/plot_board.py --report` for the figure) | all |
| `vivado/bitstreams/` | Ready bitstreams: `top_boolean_m12_a16_r1.bit` (default, demo) and `top_boolean_m12_a26_r1.bit`; load with `program_board.tcl` (JTAG, volatile) | Bhavyam Shankar |

## Running
```
cd fpga/sim
python run_lms_syn_tests.py        # LMS core vs L2 (15 cases)          needs numpy, numba, iverilog
python run_chain_syn_tests.py      # full chain vs L2 (13 cases)
python run_top_test.py             # top level over the UART model vs L2
python run_xsim_check.py           # LMS core in the Vivado simulator    VIVADO_BIN, default D:/2025.2/Vivado/bin
cd ../vivado
vivado -mode batch -nojournal -log build/top.log -source build_top.tcl -tclargs 12 16 1      # B_MUL B_ACC RND -> bitstream
vivado -mode batch -nojournal -nolog -source program_board.tcl -tclargs build/top_m12_a16_r1/top_boolean.bit
cd ../host
python run_board.py verify         # board counters == L2 counters (needs pyserial; port auto-detected, or --port COM8)
python run_board.py sweep --ebn0 10 --p 8
python run_payload.py image       # P5 image through the board, every byte checked vs L2
python run_payload.py audio       # P5 voice recording (about 5 min because of the L2 check)
python run_payload.py live --seconds 20 --pc-play R3      # microphone demo (not yet evaluated)
python diag_link.py --trials 20   # PC -> board link test using the board's link counters
python plot_board.py
```

## Timing of one symbol
One symbol every 16 clocks (the noise generator needs 16 LFSR steps per sample), i.e. 6.25 Msymbol/s at 100 MHz.
Noise word complete → front end (2 clocks) → LMS (10 clocks: coefficients, products, 2 adder stages, y, e, update products with the rounding constant, μ shift, limit, accumulator write) → counters. The update of symbol n is in the accumulators before symbol n+1 starts, so the algorithm is plain LMS with D = 0, not delayed LMS. The testbenches check the spacing; a negative control at 9 clocks is expected to fail and does.

## Using the board (demo mode, after power-up or BTN0)
| Control | Function |
|---|---|
| SW[2:0] | variation rate S: 0 static, 1 → 5000, 2 → 1000, 3 → 224, 4 → 112, 5 → 28, 6 → 5, 7 → 1 |
| SW[5:3] | μ = 2^-(5+value) (value 7 → 2^-11) |
| SW[7:6] | Eb/N0 = 8 / 10 / 12 / 14 dB |
| SW[8] | channel: 0 primary (a 0.31–0.91), 1 control (a 0.20–0.60); changing it retrains |
| SW[9] | display 1 shows R1 instead of R2 |
| SW[11:10] | receiver on the audio jack in payload mode with playback: 0 R3, 1 R2, 2 R1 |
| SW12 | 1: channel held static at its maximum a (primary 0.906, control 0.60), overrides SW[2:0]; a change retrains. Only in `bitstreams/top_boolean_m12_a16_r1_sw12.bit` |
| BTN0 | retrain with the switch settings (also leaves host mode) |
| BTN1 | clear counters |
| BTN3 | reset |
| Display 1 (right) / display 0 (left) | errors of R2 (or R1) / R3 per window of 2^20 tracking symbols (≈ BER in parts per million), refreshed every 0.17 s |
| LED[9:0] | switch positions; LED13 host mode, LED14 tracking, LED15 training |
| RGB0 | blue training, green tracking |
| RGB1 | R3 errors per window: green < 100, yellow 100–999, red ≥ 1000 |

Suggested demonstration (μ = 2^-8: SW[5:3] = 3; 10 dB: SW[7:6] = 1): step SW[2:0] from 1 (S = 5000) to 7 (S = 1). From the L5 sweep (`host/results/board_sweep_10dB_mu2-8.json`), per 2^20-symbol window: R2 stays at about 7500 errors at every rate (it cannot follow the channel); R3 stays near 380 for S ≥ 224 (RGB1 yellow), reaches about 670 at S = 28 and about 1500–1700 at S = 5 and 1 (RGB1 red) — the adaptive equalizer losing track while still beating R2. With μ = 2^-6 (SW[5:3] = 1) the loss happens at faster variation; with μ = 2^-10 (SW[5:3] = 5) at slower variation.

Checked by eye on the board (13 Nov): digits read correctly; display 0 (R3) is the left display, display 1 (R2/R1) the right one.

Known demo-mode limit: the 32-bit symbol index wraps after 2^32 symbols (about 11.5 min of continuous running at 6.25 Msymbol/s); the chain then retrains for N_T symbols at the current channel point, so R2 is refrozen there and the right display can stick near 9999. Press BTN0 before demonstrating. Host-mode runs (all measurements, at most 2*10^7 symbols) are unaffected.

## Application extension (branch `application`, final report Sec. "Application Extension")
Four milestones on top of the verified design, each OFF by default; with all of them off the design is the original one
(`rtl/rx_chain_syn.v` is now `rtl/rx_chain_app.v` with every extension tied off, so all original regressions exercise the new code).
Levels reached: L2 (model), L3 (bit-exact RTL), L4, and **L5: 737 board runs (~7.8e8 symbols) identical to the model**
(bitstream `vivado/bitstreams/top_boolean_m12_a16_r1_app1.bit`, version 3: commands 'Y' = extension settings, 'G' = gearbox readout).

| Milestone | Model (L2) | RTL (L3) | Study / script |
|---|---|---|---|
| M1 speed rating: platform speed -> S -> rated mu | `l2_ref.py` (unchanged) | -- (host only) | `host/speed_rating.py rate / measure [--board] / audio` |
| M2 step-size gearbox (perturb and observe, G4) | `sim/app_lib.py` (gear = 2) | `rtl/mu_ctrl_syn.v` | `host/app_study.py gear`, `profile` |
| M3 sum-of-sinusoids (Jakes) random fading | `sim/app_lib.py` sos_counter | `rtl/sos_fading_syn.v`, `rtl/cos_lut.hex` | `host/app_study.py fading` |
| M4 decision-directed adaptation with pilots | `sim/app_lib.py` (dd = 1) | `rtl/lms_rx_syn.v` (dd_now, eu) | `host/app_study.py dd` |

```
cd fpga/sim
python test_app_lib.py            # L2: 29 checks (features off == mid-term model, locks, negative control, fading statistics)
python run_app_chain_tests.py     # L3: 15 cases + 3 negative controls, rx_chain_app.v vs app_ref.chain_ext, bit for bit
python run_top_app_test.py        # L3: top level over the UART model with 'Y', 'X', 'G' vs the model
python run_lms_syn_tests.py; python run_chain_syn_tests.py; python run_top_test.py; python run_payload_test.py   # unchanged, must pass
cd ../host
python speed_rating.py rate                         # instant rating table; custom: --fc 12e3 --speed 1.5 --rs 2000 --medium water
python speed_rating.py measure                      # M1 on the model (add --board when the board is free: every counter vs L2)
python app_study.py all                             # M2-M4 studies (minutes; noise is cached in sim/build/noise_cache)
python plot_app.py                                  # final_report/figs/app_ext.pdf, tab_speedrating.tex, app_numbers.tex
cd ../vivado
vivado -mode batch -nojournal -log build/ooc_app.log -source ooc_app.tcl -tclargs rx_chain_app    # L4 cost (also: rx_chain_syn)
```
Board (L5), with the app1 bitstream programmed:
```
python run_board.py verify                 # original 8 configurations, still identical with the extension bitstream
python speed_rating.py measure --board     # M1, 27 runs (reuses the saved L2 counters)
python app_board.py                        # M2-M4: 710 runs replayed from results/application/*_L2.json, all checked
```
Model only: the rejected threshold gearbox G1 and the speed profile (host mode keeps S fixed during a run).
The default demo bitstream stays `top_boolean_m12_a16_r1.bit` (version 2); the app1 bitstream has the same switch demo.

## Underwater demo (presentation)

`host/underwater_demo.py` sends a sound clip "through the sea" to a boat while the sender speeds up (moored sensor 0.05 m/s ->
drifting buoy -> diver -> underwater drone 2.5 m/s). The sea (random fading echoes from the speed, 12 kHz carrier, 2000
symbol/s, plus sea noise) and all receivers run on the board; the laptop plays what the boat hears and shows, in plain words,
the sender speed, the sound clarity over time, the wrong bits per 10,000 and the smart modem's reaction setting.
Each stretch goes through the board twice through the same sea and noise: standard modem (fixed mu = 2^-6) and smart modem
(self-tuning gearbox, M2); "no echo correction" is R1. Keys 0/1/2/3 switch what you hear (original / no correction / standard /
smart), space pauses.

    # board must hold the version-3 bitstream:
    vivado -mode batch -nojournal -nolog -source vivado/program_board.tcl -tclargs vivado/bitstreams/top_boolean_m12_a16_r1_app1.bit
    cd host
    python underwater_demo.py                                        # Neil Armstrong (NASA), moderate sea
    python underwater_demo.py --clip demo_clips/humpback_whale_alaska.ogg --sea rough
    python underwater_demo.py --clip <any audio file>                 # any format ffmpeg reads
    python underwater_demo.py --replay results/demo/armstrong_small_step_moderate     # no board needed (backup)

Clips (public domain, Wikimedia Commons): `demo_clips/armstrong_small_step.ogg` (NASA), `demo_clips/humpback_whale_alaska.ogg`
(NOAA). Each run saves the four sound tracks, `metrics.json`, `screen.png` and `run.npz` (for `--replay`) in
`host/results/demo/<clip>_<sea>/`. Same clip and sea give identical board results every time.

Check a saved run against the bit-true model (L2, `app_ref.chain_ext` with the sound as payload):

    python check_demo.py                      # every run in results/demo; writes l2_check.json per run

Result (14 Nov 2026): both saved runs identical to the model bit for bit -- Armstrong 4,608,000 and whale 8,928,000 board
decisions (no correction, standard and smart modem), and all 12 smart-modem gearbox readouts. Negative control: one bit
flipped in a copy of a saved run is reported (`SOME DIFFER`, 1 bit of 256,000).

## Harder seas, theory and NLMS (model only, no board)

    python theory_fading.py      # M3 from the mid-term theory model -> results/application/theory_fading.json
    python hard_sea_study.py     # L2: Jakes at the harsh end, abrupt jumps, both; rating and gearbox (about 3 min, 16 workers)
    python theory_hard_sea.py    # theory model on the same channels (after hard_sea_study.py)
    python nlms_study.py         # L1: LMS vs NLMS vs power-of-two NLMS on the L2 front-end samples (about 4 min)

Results (14 Nov 2026, report sections "Seas harder than Jakes fading" and "NLMS"): a sea that lingers at the harsh end
has its boundary at 0.70x the triangle's (mu = 2^-8; theory 0.74), so the rating holds within 1.5x either way; the gearbox
stays within 4 % of the best fixed mu on every channel; NLMS improves the best achievable MSE by at most 3 %.
The new channels are options of `app_ref.trajectory` (`c_mid`, `jump_gap`); the defaults are unchanged
(`test_app_lib.py` all pass).

## Version 4 bitstream: hard seas, NLMS and the live step size on the board

`vivado/bitstreams/top_boolean_m12_a16_r1_app2.bit` (identification version 4; 56 DSP48E1, WNS +0.095 ns at 100 MHz)
adds, behind a new command `'Z'` (11 bytes; reset = everything off, so all earlier scripts behave as before):

* fading centre `sos_mid` and abrupt jumps (xorshift32 generator, probability `jump_thr / 2^24` per symbol, size
  `+-jump_size`) in `sos_fading_syn.v`;
* power-of-two NLMS in `lms_rx_syn.v` (running sum of r^2 over the delay line, two DSP48E1, leading-one detector; the
  update shift becomes `p + k - k0`);
* `word4`: in payload mode every decoded byte comes back with a 4th byte, the gearbox step size used for it.

Checks: `run_app_chain_tests.py` (21 cases + 5 negative controls, incl. harsh sea, jumps, NLMS), `run_top_app_test.py`
('Z' over the UART model), and the original regressions -- all pass. On the board:

    python app_board.py hard_sea nlms gear fading dd     # every L2 run replayed, counters and gearbox readout compared

## Version 5 bitstream: a programmable gain stage (for the NLMS signal-level test)

`vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit` (identification version 5) adds a programmable gain on the received
signal, used to test NLMS against a received level the receiver is not told (`host/nlms_level.py`, `host/nlms_audio.py`).
The bitstream also contains an impulse generator and an extra delayed arrival; they are off by default, verified in RTL,
and not studied in the report.  All of this sits in `chan_front_syn.v` / `rx_chain_app.v`, behind two new commands (reset = everything off, so all
earlier scripts behave exactly as before, and the front end keeps its timing):

* `'V'` + 13 bytes: flags (bit 0: fading gain on), `g_hs`, `ex_d`, `ex_h`, `imp_thr`, `imp_sh`, `imp_seed`;
* `'W'` + 4 bytes: one entry (address, Q2.14 value) of a 4096-entry gain table in block RAM.

Fading: the received signal (not the noise) is multiplied by `g[n]`, the table entry `(n - N_T) >> g_hs` (one DSP48E1;
since x[n] = +-1 the product g*rest is formed between symbols and only +-(g << 16) is added at the symbol).  For the level
test every entry holds the same level G.  Extra arrival:
`2*ex_h*x[n-ex_d]`, delay up to 63 symbols (a 64-bit symbol history, no multiplier).  Impulses: a xorshift32 per symbol;
on a hit the noise of that symbol is `noise << imp_sh` (snapping-shrimp-like bursts, clipped by the 16-bit input).
Bit-exact model: `app_lib.front_end_v5` (with its defaults it is `front_end_int` exactly).

Checks: `run_app_chain_tests.py` (28 cases + 8 negative controls; v5 cases 22-28, controls N6-N8), `run_top_app_test.py`
('V' and the gain table through 'W' over the UART model), and all original regressions.  Level test and voice demo:

    python nlms_level.py                   # LMS vs NLMS at levels -20..+12 dB: L2 model and the board, every counter compared
    python nlms_audio.py --play            # voice clip at the nominal level and 9 dB louder: LMS vs NLMS on the board

## Live audio through the underwater link, step size chosen live by the board

    python live_sea.py                       # microphone; up/down = sender speed, 0-3 = what you hear, q = stop
    python live_sea.py --file demo_clips/humpback_whale_alaska.ogg --sea rough
    python live_sea.py --check results/live_sea/<run>    # every byte and every step size vs the bit-true model

The smart modem (gearbox, decision every 4096 symbols, about 64 ms of audio) chooses mu on the board while you speak; the
screen plots the step size the board reports with every byte.
