fpr-22  --  EE2000 final project, team 22
FPGA-Based LMS Tracking of Time-Varying ISI Channels:
How Fast Can a Channel Change Before a Fixed-Point Equalizer Loses It?

Team: Pradeep Kumar, Gautam Garg, Bhavyam Shankar, Aniket Mohapatra
(who did what: report Sec. 13 "Team Contributions"; every code file names its responsible member in its header)

==========================================================================================================================
1. WHAT IS IN THIS ZIP
==========================================================================================================================

  fpr-22_final_report.pdf   the final report (39 pages, IEEE CVF template; text new since the preliminary report in blue)
  AI_Prompt_Record.pdf      the AI prompts, in the order of the work (the AI use itself is described in report Sec. 12)
  READ_ME_FIRST.txt         this guide
  fpr-22/                   all code and data, as in the team's repository:
      final_report/           LaTeX source of the report and all its figures (figs/)
      midterm_mtr-22/         the submitted mid-term report and the code and results of phases P1-P6
      fpga/                   the hardware: Verilog (rtl/), simulation and tests (sim/), Vivado scripts, reports and
                              bitstreams (vivado/), and the laptop-side scripts and every board result (host/)
      docs/                   the team's decision log and specification (DECISIONS.md, PROJECT_SPEC.md, audit notes)
      figs/                   working figures of the simulation phases
      reference/              the course project description (project.pdf) and our preliminary report (PPR-22.pdf)
      README.md               repository overview;  DEMO.md: how to run the board demonstration

==========================================================================================================================
2. HOW TO READ IT  (suggested order, about one hour)
==========================================================================================================================

  Step 1 -- the question and the answer (10 min): report Abstract and Sec. 1 (Introduction).
           One line: an LMS equalizer keeps up with a changing channel while the channel changes more slowly than
           about one step every 0.11/mu symbols (S* ~ 0.11/mu); this is measured, explained by theory, and
           reproduced bit for bit on the FPGA board.

  Step 2 -- how every number is labelled: report Sec. 2 (Method).  Each result carries its verification level:
           L1 floating-point simulation, L2 bit-true fixed-point model, L3 RTL (Verilog) simulation,
           L4 Vivado synthesis and timing, L5 measurement on the Boolean Board.

  Step 3 -- the core results, in the order of the project plan:
           Sec. 3  further literature review          Sec. 4  seven published results rebuilt
           Sec. 5  simulation results P1-P4 (the tracking boundary and the optimum step size)
           Sec. 6  P5-P6: audio and image payloads, word length (fixed point)
           Sec. 7  FPGA implementation and board results P7-P10, including the mid-term findings re-measured on
                   the board (Sec. 7.5)
           Sec. 8  the theory model that predicts the boundary

  Step 4 -- what the result is good for: Sec. 9 (real links, future work) and Sec. 10 (application extension
           towards an underwater acoustic link: speed rating, a receiver that chooses its own step size, random and
           harder seas, operation without known data, NLMS, live audio).  Sec. 10.8 shows that these conclusions
           hold over 10-30 repetitions, and gives three further independent checks.

  Step 5 -- conclusions and limits: Sec. 11.   AI use: Sec. 12.   Team: Sec. 13.
           Appendix A lists every change made to the preliminary report, with the reason.

==========================================================================================================================
3. WHERE EACH PART OF THE REPORT LIVES IN THE CODE
==========================================================================================================================

  Report section                          Code                                         Results / data
  --------------------------------------  -------------------------------------------  -----------------------------------
  Sec. 4  replication                     midterm_mtr-22/2_code_and_results_by_phase/  same folder (02_replications_R1-R7)
                                          02_replications_R1-R7/
  Sec. 5  P1-P4 (boundary, optimum mu)    midterm_mtr-22/.../03_P1 ... 06_*            same folders
  Sec. 6  P5-P6 (payloads, fixed point)   midterm_mtr-22/.../07_P5..., 08_P6...        same folders
  Sec. 7  FPGA design                     fpga/rtl/ (Verilog), fpga/vivado/            fpga/vivado/reports/ (resources,
                                                                                       timing), fpga/vivado/bitstreams/
  Sec. 7  RTL tests (L3)                  fpga/sim/run_*_tests.py, tb_*.v             fpga/sim/results/
  Sec. 7  board measurements (L5)         fpga/host/run_board.py, run_payload.py      fpga/host/results/ (board_*.json,
                                                                                       payload/)
  Sec. 7.5 mid-term re-measured on board  fpga/host/confirm/                           fpga/host/results/confirm/
  Sec. 8  theory model                    midterm_mtr-22/.../10_theory_model/          same folder
  Sec. 10 application extension           fpga/host/app_study.py, hard_sea_study.py,  fpga/host/results/application/
                                          speed_rating.py, nlms_*.py, app_board.py
  Sec. 10.7 live audio                    fpga/host/live_sea.py                        fpga/host/results/live_sea/
  Sec. 10.8 repetition over many seeds    fpga/host/seed_study.py, verify_extra.py    fpga/host/results/application/
                                                                                       seeds_*.json, results/verify/
  Report figures                          fpga/host/plot_*.py and the mid-term          final_report/figs/
                                          figure script in midterm_mtr-22/.../00_shared_library/

  Every result file is JSON or text and states the level (L1-L5), the settings and the seeds it was made with.

==========================================================================================================================
4. HOW TO CHECK THE CLAIMS YOURSELF
==========================================================================================================================

  Setup: Python 3.11 or later;  python -m pip install -r fpr-22/requirements.txt
  (ffmpeg for the audio clips; Icarus Verilog for the RTL tests; the board only for step c.)

  a) Without any hardware -- the bit-true model passes its own checks:
         cd fpr-22/fpga/sim  &&  python test_app_lib.py
     and every saved board run can be compared with the model offline, e.g. a live session:
         cd fpr-22/fpga/host &&  python live_sea.py --check results/live_sea/20261115_151525
     (prints "ALL IDENTICAL to the L2 model").

  b) RTL equals the model, bit for bit (needs Icarus Verilog):
         cd fpr-22/fpga/sim  &&  python run_lms_syn_tests.py  &&  python run_chain_syn_tests.py  &&  python run_app_chain_tests.py
     Each suite also contains negative controls that must fail, and do.

  c) On the Boolean Board (program fpga/vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit first; see DEMO.md):
         cd fpr-22/fpga/host  &&  python run_board.py ident        (should print version 5)
         python run_board.py verify                                (board counters equal the model in 8 configurations)
     The full ten-stage demonstration, with the expected numbers for every step, is in fpr-22/DEMO.md.

==========================================================================================================================
5. KEY NUMBERS AT A GLANCE
==========================================================================================================================

  Tracking boundary          S*_MSE ~ 0.11/mu for mu <= 2^-7.5, both channels, 14 and 16 dB (100 seeds, L1);
                             the theory model reproduces it in all 40 cases; re-measured on the board up to 1500 seeds.
  Word length                a 16-bit coefficient accumulator keeps the boundary of the 26-bit design (L2, L5).
  Hardware                   51 of 120 DSP48E1 slices, meets 100 MHz without delayed LMS (L4); the board equals the
                             bit-true model in every counter of every run checked (L5).
  Extension                  plain LMS rated to about 0.12 m/s underwater at 2 ksymbol/s; the self-tuning receiver is
                             within 6 % of the best fixed step size; conclusions repeated over 10-30 seeds
                             (15,040 board runs).
