# Running the demonstration (team 22)

This page lets someone who has never used the project run the full board demonstration: first the research question
(option A: how fast may the channel change before an LMS equalizer on the FPGA can no longer follow it?), then the
application extension (an underwater acoustic link). Every demo runs on the Real Digital Boolean Board, and every result
is checked byte for byte against the bit-true model on the laptop.

## Quick start: two commands

After the one-time setup below, open PowerShell and run:

```
cd fpga\host
python run_board.py ident
```
It should print `board: {... 'version': 5}`. That means the board is connected and programmed with the right bitstream. Then:
```
python live_sea.py --mic "OnePlus Buds" --out "Speakers (Realtek" --speed 0 --sea rough --harsh --plan
```
This is the live voice demo. Speak into the microphone; the settings change by themselves (see stage 10).
To use your own devices, change `"OnePlus Buds"` to part of your microphone's name and `"Speakers (Realtek"` to part
of your speaker's name.

## One-time setup

1. **Python 3.11 or later**, then the packages: `python -m pip install -r requirements.txt` (from the repository root).
2. **ffmpeg** for the voice clips: `winget install Gyan.FFmpeg` (open a new terminal afterwards).
3. **The board**:
   - Connect the Boolean Board by USB and switch it on.
   - Program it with `fpga/vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit` (version 5). In Vivado, use Hardware
     Manager > Open target > Program device, or run, from the `fpga` folder:
     `vivado -mode batch -nojournal -nolog -source vivado/program_board.tcl -tclargs vivado/bitstreams/top_boolean_m12_a16_r1_app3.bit`
   - Programming is lost when the board is switched off, so repeat this step after every power-up.
   - The scripts find the board's serial port by themselves. If not, add `--port COM8`, using your port number from
     Device Manager.
4. **Audio device names**: run `python -c "import sounddevice; print(sounddevice.query_devices())"`, then pass part of
   a name with `--out` (speaker) or `--mic` (microphone).

**Rules while presenting**
- Run every command from `fpga\host`.
- **Only one demo at a time.** The board's USB port can be used by one program only, so close a demo's window, or let
  the script finish, before starting the next one.
- For the live demo, keep the speaker volume low and the microphone away from the speaker. Otherwise the microphone
  picks up the playback and you hear yourself twice.

## The stages (about 25 minutes)

R1 is the receiver without an equalizer, R2 the LMS equalizer trained once and then frozen, and R3 the adaptive LMS
equalizer with step size mu. All numbers below are what the board produces. They repeat exactly, because the noise and
the channel are fixed by their seeds.

### Act 1: the research question (option A)

| # | Stage | How | What it shows |
|---|---|---|---|
| 1 | The question | Slides | How fast may a channel change before a fixed-point LMS on an FPGA can no longer follow it? Answer: while S > 0.11/mu. |
| 2 | Switch demo | Board switches: SW3 + SW4 up (mu = 2^-8), SW6 up (10 dB), SW0 up (S = 5000), then press BTN0. Step SW[2:0] from 1 to 7. Left display = R3 errors per 2^20 symbols, right = R2. | R3 near 380 while it tracks; about 670 at S = 28 and 1500-1700 at S = 5 and 1. R2 is near 7500 at every rate. Then SW5 up (mu = 2^-10): 260 at S = 5000 but 1020 at S = 28. |
| 3 | Live tracking curve | `python live_sweep.py --mus 6 8 10` | The bend of each R3 curve moves with mu: S* ~ 0.11/mu, and the curves cross (an optimum mu for each rate). |
| 4 | Image through the board | `python live_payload.py image` | At S = 1000 R3 is clean (16 wrong bits) and R2 is speckled (283). In the last scenario (mu = 2^-5) R3 (1508) is worse than R2 (523). |

Bridge (one slide): S is in symbols. With a carrier f_c, a symbol rate R_s and a moving sender, nu = v f_c / (c R_s) and
S = 1/(152 nu), so the limit becomes a speed.

### Act 2: the limit as a receiver design (option B, underwater link: 12 kHz, 2000 symbol/s, 1500 m/s)

Add `--out "Speakers (Realtek"` (your speaker) to each command. With `--step` the script pauses before every run (press
Enter), plays the result, and shows a window with the sent and received waveforms (wrong samples in red), the bit
errors, and whether the board equals the model.

**Underwater sound instead of speech:** stages 5, 8 and 9 also run on a humpback whale song (NOAA, public domain):
add `--file demo_clips/humpback_whale_alaska.ogg`. Results go to their own folder (`results/payload/<demo>_humpback_whale_alaska/`).
The numbers differ from the table below, because the clip is different, but every byte still equals the model. In stage
9 the whale clip happens not to lose lock with one pilot every 64 symbols, because losing lock is a chance event (15 %
of runs over 30 seeds). Use the speech clip if you want to show the loss.

| # | Stage | Command | What you should get (R3 bit errors) | What it shows |
|---|---|---|---|---|
| 5 | Speed rating (M1) | `python speed_demo.py --step --play` | Moored sensor 0.05 m/s: 23. Buoy 0.10 m/s: 140. Diver 0.5 m/s: 504. Vehicle 1.5 m/s: 759 (of 512 000). | The limit is a speed limit, about 0.12 m/s for plain LMS here, and you hear quality fall beyond it. |
| 6 | Gearbox (M2) | `python underwater_demo.py` (keys 2 = R3 fixed 2^-6, 3 = R3 + gearbox) | R3 + gearbox 0.04-0.35 per 10 000 at every speed; R3 fixed 2^-6 0.66-2.2 | The board chooses mu itself (perturb and observe) and beats the fixed design at every speed, without knowing the speed. |
| 7 | NLMS against an unknown level | `python nlms_audio.py --step --play` | LMS at 0 dB: 63. LMS at +9 dB: 92 573 (12 %). NLMS at +9 dB: 53 (of 768 000). | NLMS does not track faster, but it makes the receiver independent of the received level. LMS loses lock 9 dB above its tuning; NLMS does not. |
| 8 | Real seas (M3, harder seas) | `python sea_demo.py --step --play` | Triangle: 140. Random Jakes fading: 28. Harsh sea with jumps: 351. Harsh sea with mu = 2^-8: 31. | The speed rating holds within a factor of two either way; a smaller mu (which the gearbox finds) fixes the harsh case. |
| 9 | No known data (M4) | `python pilot_demo.py --step --play` | Supervised: 1164. Own decisions, no pilots: 89 307. One pilot every 64: 80 443. One every 16: 1461. No pilots at mu = 2^-8: 533. | Decision-directed adaptation needs no pilots at mu = 2^-8, but one pilot every 16 symbols at mu = 2^-6. |
| 10 | Live voice | `python live_sea.py --mic "OnePlus Buds" --out "Speakers (Realtek" --speed 0 --sea rough --harsh --plan` | See the schedule below | Your own voice through the board's sea, with mu chosen live by the FPGA. |

**Stage 10 schedule** (`--plan`; you only speak, and every change is marked on the graphs with a purple dashed line):

| Session time | Change | Typical result (wrong bits per 10 000) |
|---|---|---|
| 0 s | Mooring line 0.05 m/s, rough harsh sea (10 dB), you hear R3 | R1 ~ 890, R2 ~ 12, R3 ~ 8; mu mostly 2^-10 |
| 20 s | You hear R1 (no equalizer) | Garbled voice |
| 35 s | You hear R3 again | Clear |
| 50 s | Diver, 0.5 m/s | R1 ~ 1000, R2 ~ 12, R3 ~ 9 |
| 80 s | Glassy sea (30 dB) | Near 0; mu moves to larger steps (2^-7) |
| 110 s | Stormy sea (8 dB) | All rise; mu moves to 2^-10 or 2^-11 |
| 135 s | End; the session is saved in `results/live_sea/<date_time>/` | |

Afterwards, check that the session reproduces exactly in the bit-true model (no board needed, a few minutes):
`python live_sea.py --check results/live_sea/<date_time>`. It should print `ALL IDENTICAL to the L2 model`.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `could not open port ... Access is denied` | Another demo still holds the board's port. Close its window and run the command again. |
| `version` below 5, or no board found | Program `top_boolean_m12_a16_r1_app3.bit` again (the board forgets it at power-off), or pass `--port COMx`. |
| No sound | Check the volume and the `--out` name. The terminal prints the result even without sound. |
| `no input audio device matching ...` | Pass part of your microphone's name to `--mic`; leave `--mic` out to use the Windows default. |
| The board stops answering in the middle of a run | Press BTN3 (reset) on the board, then run the command again. |
| No board at all | `python underwater_demo.py --replay results/demo/armstrong_small_step_moderate` replays a saved stage-6 run. The WAV files of stages 5 and 7-9 are in `results/payload/`. |
