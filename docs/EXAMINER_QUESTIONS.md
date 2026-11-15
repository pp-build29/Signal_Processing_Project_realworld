# Anticipated examiner questions and answers

Viva preparation for the fpr-22 final report (submitted zip: commit `5eb84bb`). Every number below is quoted from the
report; section, figure and table numbers refer to the submitted PDF. This file was written after submission and is not
part of the report.

---

## 1. What exactly does "loses tracking" mean?

**Challenge.** The headline MSE boundary uses rho = 0.5, yet R3 can cross it and still have a lower BER than both
controls. In what sense has the receiver failed?

**Answer.** The report uses two criteria and keeps them separate (Sec. 11: they "answer different questions and are
reported separately"):

- **S\*_MSE** (rho_th = 0.5; 0.25 and 0.75 reported as bands) is the rate at which R3 loses half of its own tracking
  accuracy. It is an *accuracy* limit, not a failure point.
- **S\*_BER** is the PPR's own definition (f = 2): the BER is still within twice the static BER. It lies 1-3 grid steps
  slower than S\*_MSE and moves with SNR.
- **Advantage over the controls.** R3's BER advantage over both R1 and R2 is demonstrated at *every* rate down to
  S = 1, for all mu <= 2^-6 at 12, 14 and 16 dB. A loss of advantage is confirmed only for mu = 2^-5 at S <= 2
  (Sec. 5.3).

So there is no single physical limit. There are three operating limits: an accuracy limit (MSE), the PPR's degradation
limit (BER x2), and a usefulness limit (R3 still beating the frozen receiver), which is almost never reached. The
title's "loses it" refers to the accuracy limit.

## 2. How precisely is S\* ~ 0.11/mu established?

**Challenge.** S\* comes from a finite grid. Two boundaries can differ and still land in the same grid interval.

**Answer.** Agreed. The firm result is the **inverse scaling**:

- S\*·mu = 0.109-0.110 for 10 step sizes (mu <= 2^-7.5), on both channels at 14 and 16 dB.
- The first-order model explains it: the lag depends on mu·S only.

The **constant** is weaker:

- **Grid.** S\* is the last *passing* grid point, and neighbouring grid points differ by a factor of about 1.4. Sec. 8
  states that the continuous crossing is at mu·S ~ 0.085, and that 0.11 is where it lands on this grid.
- **Theory match.** "All 40 cases" means agreement *at grid resolution*. Tab. 11 classifies it that way, not as an
  exact match.
- **Scope.** The constant also depends on the threshold (rho = 0.5) and on the channel family. Sec. 11 says the law
  "holds for the tested channels and step sizes; it is not a universal law".

## 3. How different are the channels used to establish the law?

**Challenge.** Primary and control are both h = [1, a, 0.1]. Does the law survive when two echoes vary independently?

**Answer.** This is a fair limit and the main open scientific question.

- **What was tested.** Both channels vary along one coefficient, and so do the underwater channels (Limitations,
  Sec. 11).
- **What extends it.** The harder seas, Jakes fading and abrupt jumps (Sec. 10.8) change the *trajectory*, not the
  channel structure. Under them the rating holds within a factor of two, and the theory model predicts the change
  within 0.04.
- **What is still open.** Whether the same scaling or constant holds when two echoes vary independently is untested.
  More seeds on the existing channels cannot answer it; it needs a new channel family. This is the first experiment
  for future work.

## 4. How much survives when the receiver does not know the transmitted bits?

**Challenge.** The boundary study is supervised. Which conditions were shown with decisions or pilots?

**Answer.**

**Shown with decisions or pilots:**

- **L1 simulation (Sec. 5.7).** Decision-directed, pilot-assisted (one pilot every 10 or 50 symbols) and supervised
  R3 give the same BER and MSE within statistical noise. This holds at 14 dB for mu = 2^-6, 2^-8 and 2^-10, at all
  S from 1000 down to 1, over 20 seeds. R3's own decision error rate there is at most 7.3e-4.
- **Application extension (L2 model and L5 board; M4 in Sec. 10).**
  - At mu = 2^-8, no pilots are needed: no loss of lock in 840 runs.
  - At mu = 2^-6 without pilots, the filter locks onto a wrong solution in 25 % of runs (214 of 840).
  - One pilot every 64 symbols still loses lock in 15 % of runs (6-14 dB).
  - One pilot every 16 symbols (6.25 % overhead) prevents it: 0 losses in 600 runs, and a BER within 1.42 times the
    supervised value.

**Still supervised only:**

- The boundary sweeps and the 1500-seed study, including their board re-measurements.
- Decision-directed operation at large mu and low SNR: at mu = 2^-5 it loses lock below about 10 dB (Fig. 16).

The boundary was therefore *measured* under supervision and *shown to transfer* to decision-directed and pilot modes for
mu <= 2^-6 at 14 dB.

## 5. What does bit-for-bit board agreement prove?

**Challenge.** Matching the fixed-point model proves the arithmetic, not the science. The low-BER discrepancy deserves
more prominence.

**Answer.** Agreed. L2 = L5 proves *implementation correctness*: the FPGA computes exactly what the bit-true model
computes. It does not show that the model is physically right. Two separate checks address that.

**Check independent of our code (Sec. 10).** The board's R1 BER on static channels was compared with the closed-form
BPSK error rate under the generator's exact noise (a sum of 12 uniform words).

- At all nine SNRs from 4 to 12 dB (1e8 bits each), the measurement lies inside the 95 % interval, for example 9.58e-4
  measured against 9.60e-4 predicted at 10 dB.
- The Gaussian formula lies outside at every point.

**Where the hardware changes the scientific answer (Sec. 7.5).** The sum of 12 uniforms has the same variance as
Gaussian noise but lighter tails, bounded at ±6 sigma.

- Below about 1e-4 it gives fewer errors: 26 % fewer at 3e-4, and about five times fewer at 1e-6.
- At 14 dB the static reference makes 16-19 % fewer errors than in L1. The f = 2 BER test at the boundary point
  therefore becomes inconclusive instead of passing.
- MSE is unaffected, so every MSE result transfers to the board.
- BER boundaries above about 12 dB depend on the noise model, which is why hardware BER is quoted only down to about
  1e-4.

---

## On prioritisation

The finding worth remembering is that **R3 loses half of its MSE tracking accuracy long before it loses its BER
advantage over the frozen receiver**. At mu <= 2^-6 it never loses that advantage on the tested grid. This changes how
"failure" should be read, and it deserves at least as much weight as the 0.11/mu law. The report states it in Sec. 5.3
but does not headline it. The report is 41 pages.
