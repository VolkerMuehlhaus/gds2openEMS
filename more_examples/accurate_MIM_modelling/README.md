# Accurate modelling of MIM capacitors in openEMS

A MIM capacitor is a difficult structure for openEMS. Its dielectric is only 40 nm thick, and the mesh must resolve it. The openEMS stackups therefore use a thicker equivalent dielectric. How accurate is this? And what else matters, if we want the right capacitance and the right loss from openEMS?

This example looks at each effect separately. It is the openEMS counterpart of [Accurate modelling of MIM capacitors](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/tree/main/more_examples/accurate_MIM_modelling) for gds2palace, with the same two capacitors.

**The short version:**

1. The shipped stackup with its thicker dielectric is a good choice. It is 2.5 times faster than the real dielectric thickness, and with the same mesh it is even more accurate.
2. The cell size matters most. With 0.25 µm cells, the capacitance agrees with Palace within 0.5 %. With 1 or 2 µm cells, it is 7 % to 9 % too high.
3. The loss needs `settings['resonance_estimation'] = True`. Stopping at −60 dB gives the right capacitance, but a useless series resistance.
4. Feed lines matter for the self-resonance and for the loss. In our layout, they lower the self-resonance from 49 GHz to 32 GHz and triple the series resistance. The capacitance itself hardly changes.
5. For a very small capacitor, openEMS gives the capacitance, but not the series resistance.

## The test case

Our main test case is the RF MIM capacitor `cap_rfcmim` from the IHP SG13G2 PDK, 30 × 15 µm, about 0.7 pF. The second one is a very small capacitor, 2.3 × 2.3 µm with a single via, about 9 fF. Ports and feed lines are removed by calibration, so the results are for the capacitor alone. How this works is described in [Effect 3](#effect-3-ports-and-feed-lines).

The capacitor is the area between Metal5 and a thin extra metal, the MIM plate. Small vias (Vmim) connect this plate to TopMetal1 above.

![Cross section of the MIM capacitor: real process, shipped and modified openEMS stackup](stackups.png)

- **In the real process**, the dielectric is 40 nm thick. With the specified 1.5 fF/µm², its permittivity must be about 6.8.
- **The shipped stackup** `SG13G2_FDTD_300um.xml` has a 100 nm thick dielectric with a higher permittivity, for the same capacitance per area. The MIM plate and the vias are one solid block of via metal.
- **The modified stackup** has the same dielectric, but describes the plate and the vias separately. The plate is a resistive sheet. We use it to check what the solid block hides.

The references are Palace with filled metal (`solve_inside`), and the PDK model for the large capacitor.

## Effect 1: The thicker dielectric

**Why is it there?** openEMS calculates the field in small time steps, and the smallest cell in the model limits the step. A thin dielectric needs a thin cell, so every time step gets shorter, for the whole model. A smaller time step means that the simulation needs to calculate more time steps in total, so it makes simulation slower. These are the numbers for our models:

| Model | Cell size | Dielectric | Smallest cell (x × y × z) | Time step |
|---|---|---|---|---|
| Large capacitor | 2 µm | 100 nm | 2 × 2 × 0.1 µm | 0.52 fs |
| | 1 µm | 100 nm | 1 × 1 × 0.1 µm | 0.51 fs |
| | 0.5 µm | 100 nm | 0.5 × 0.5 × 0.1 µm | 0.47 fs |
| | **0.25 µm** | **100 nm** | 0.25 × 0.25 × 0.1 µm | **0.42 fs** |
| | **0.25 µm** | **real 40 nm** | 0.25 × 0.25 × 0.04 µm | **0.15 fs** |
| | 0.125 µm | 100 nm | 0.11 × 0.11 × 0.1 µm | 0.22 fs |
| Small capacitor | 0.1 µm | 100 nm | 0.1 × 0.1 × 0.1 µm | 0.18 fs |
| | 0.1 µm | real 40 nm | 0.1 × 0.1 × 0.04 µm | 0.17 fs |
| | 0.05 µm | 100 nm | 0.05 × 0.05 × 0.033 µm | 0.094 fs |
| | 0.05 µm | real 40 nm | 0.05 × 0.04 × 0.04 µm | 0.083 fs |

- **With coarse cells, the dielectric sets the time step.** Going from 2 µm to 0.25 µm cells costs only 20 % in time step. But the real dielectric thickness would make it almost three times shorter, taking ~3x more total simulation time.
- **With very fine cells, the thicker dielectric saves almost nothing**, because the cells are then just as small in x and y.

**Does it change the result?** We built a check stackup with the real 40 nm dielectric and simulated the large capacitor with the same 0.25 µm cells. It took 2.5 times as long, and the capacitance was not better but worse: 2 % above the Palace value, compared with 0.5 % for the shipped stackup. Only about half a percent of this is the real difference between the two dielectrics. The rest comes from the mesh at the plate edge, see Effect 2. In short, the same edge cells add more capacitance when the dielectric is thin.

So the thicker dielectric is not a compromise here. It is faster, and it needs fewer cells for the same accuracy.

## Effect 2: Cell size at the plate edge

This is the effect that matters most for the capacitance.

![One corner of the MIM plate in the mesh for three cell sizes, and the capacitance compared with Palace](cell_size.png)

With coarse cells, the capacitance doesn't move smoothly to its final value. It is 7 % to 9 % too high at first, then 2 % too low, and then it is right. The pictures of the plate corner show the two reasons:

- **The plate can have the wrong size (violet).** In openEMS, a metal edge can only sit on a mesh line. The edges of the MIM plate, TopMetal1 and Metal5 are less than 1 µm apart. With coarse cells, the mesher can't place a line at each of them, so some edges move. With 1 µm cells, the plate area is 3 % too large, with 0.5 µm it is 4 % too small. With 0.25 µm, the plate has its drawn size.
- **The edge cells add some capacitance (orange).** The charge of a mesh line at the plate edge belongs to the cells on both sides of it. So half a cell outside the plate also counts as capacitor area, filled with normal oxide. The smaller the cells, the smaller this extra area.

Both effects can be calculated from the mesh lines alone (black lines in the figure), and they explain the simulated values.

**What to do:** For this capacitor, 0.25 µm cells (`settings['refined_cellsize'] = 0.25`) are enough. Halving the cells again changes the capacitance by only 0.2 %, but takes four times as long.

**What about a large layout** that can't be simulated with such small cells? `refined_cellsize` is one value for the whole model. With 1 or 2 µm cells, expect this capacitance error. It is still inside the process tolerance of ±10 %, but it always adds to it. If that is too much, leave the MIM capacitor out of the EM model, place ports at its terminals and use the PDK model in the circuit simulation.

## Effect 3: Ports and feed lines

Our layout has 35 µm feed lines on both sides, with via ports down to the Metal1 ground at their ends. What happens if we take the simulated result as it is?

![Layout with ports and feed lines, and the results with and without them](ports_and_feeds.png)

**The self-resonance drops from 49 GHz to 32 GHz.** The feed lines add inductance in series with the capacitor. The total is 36 pH, and only 16 pH of this belongs to the capacitor. This doesn't only matter at the resonance. Already well below it, the inductance cancels a part of the capacitor's reactance, so the capacitor looks larger than it is. At 18 GHz, the effective capacitance is 28 % higher with the feed lines than without them.

**The series resistance is three times as high.** Two thirds of it is not in the capacitor at all, but in the feed lines.

**The capacitance itself is fine.** Once the inductance is taken into account, it changes by only 0.5 %.

This is not an error. The feed lines are real metal, and if they are part of the circuit, they belong in the result. But then they must not be simulated or modelled a second time. If you want the capacitor alone, there are two ways:

- **Place the ports close to the capacitor.** This is the simplest solution. The ports themselves add little, only 1 to 2 pH in this layout. `scripts/deembed_openEMS.py` removes an estimate of this port inductance, but it doesn't know about feed lines.
- **Remove the feed lines by calibration**, as we did here. For each feed metal, we simulate two lines with the same cross section and the same port, one twice as long as the other. The difference between them gives the line, and the rest is the port. `calibrate.py` then removes both from the result.

**Is the calibration itself accurate enough?** Yes. The lines are small models, 10 s each for the large capacitor. They see almost 50 Ω at both ends, so the pulse leaves quickly. Stopping the lines at −60 dB instead of −100 dB changes the series resistance by only about 1 %. The capacitor is the difficult part.

## Effect 4: The end of the simulation

openEMS sends a pulse into the model and stops when its energy has died away. The capacitor blocks low frequencies, so part of the energy swings back and forth for a long time. If openEMS stops too early, the rest of the signal is missing, and the result has a ripple over frequency.

![Series resistance over frequency for different end criteria, compared with Palace](end_of_simulation.png)

| End of the simulation | Capacitance | Series resistance | Time with calibration lines |
|---|---|---|---|
| −60 dB | correct | useless below 20 GHz | 5.5 min |
| −80 dB | correct | ripple below 10 GHz | 9 min |
| −100 dB | correct | within 5 % above 4 GHz | 19 min |
| **resonance estimation, target −100 dB** | correct | within 3 % to 13 % from 4 to 10 GHz, within about 5 % above | **2.5 min** |

The best solution is `settings['resonance_estimation'] = True`. gds2openEMS then calculates how the signal would continue, and stops openEMS when the result has converged. This is faster than the −60 dB run, and the ripple is gone. How it works is described in [`resonance_estimation`](../resonance_estimation).

**The energy limit in these models** is `settings['energy_limit'] = -100`. With resonance estimation, this is the target, and openEMS doesn't have to simulate all the way down to it. That is the idea of the method: the rest of the signal is calculated, so openEMS can stop much earlier. For the large capacitor with 0.25 µm cells, it stopped at about −37 dB. Keep the target low, because openEMS always stops there, even if the estimation is not ready yet. Some of our models were ready only below −50 dB, so a target of −40 dB would have stopped them too early.

Between 4 and 10 GHz, the result varies a little from model to model, because openEMS stops at a slightly different time. Below about 4 GHz, the resistance is not reliable, with any end criterion. If you need the loss there, use the PDK model.

### Why a very small capacitor is different

For the capacitor with 2.3 × 2.3 µm, openEMS even gave a negative series resistance in some frequency ranges. Resonance estimation is not the cause: a run down to −100 dB gave the same.

The cause is the method. We read the series resistance from R + jX, and here X is huge compared with R. A tiny error in the S-parameters then becomes a large error in R. This is what an S-parameter error of only 0.0001 does at 10 GHz:

| Capacitor | Reactance X | Series resistance R | Error in R |
|---|---|---|---|
| Large, 0.7 pF | 22 Ω | 0.4 Ω | 0.01 Ω |
| Small, 9 fF | 1700 Ω | 4 Ω | **3 Ω** |

This is also the most likely reason why the large capacitor is not reliable at low frequency, where its reactance is high.

So don't trust R or Q of a very small MIM capacitor from openEMS. Its capacitance is reliable. And in most circuits, a few ohms in series with more than 1000 Ω don't matter anyway.

## Effect 5: The solid block instead of plate and vias

The shipped stackup has one solid block where the real capacitor has a thin plate and vias. Does this matter?

**For the large capacitor: no.** It has more than 500 vias, spread over the whole plate. The modified stackup with a separate plate and merged vias gives the same capacitance and, within the accuracy of the method, the same series resistance.

**For the small capacitor: yes, for the loss.** It has only one via in the middle.

![Current path in the small capacitor, and its capacitance compared with Palace](small_capacitor.png)

In the real capacitor, all current flows through the thin plate to this single via. That gives about 4 Ω in Palace. In the solid block, the current goes straight up, and this resistance is missing. We can see it in openEMS too, in spite of the poor accuracy: at 18 GHz, both models with a separate via give more than 3 Ω, the shipped stackup gives about zero (−0.5 Ω, which is just the numerical error).

**The capacitance** is good with the shipped stackup: 0.6 % above the value that Palace gives for the real dielectric, with 0.05 µm cells. This is partly luck. The thicker dielectric has less fringing field at the plate edge, but the side walls of the block and the edge cells add some. With the real 40 nm dielectric and 0.1 µm cells, the edge cells add almost 5 %, so this check would need an even finer mesh.

> **Side finding: the sheet can become unstable.** With the modified stackup and 0.05 µm cells, the small capacitor became unstable: the energy in the openEMS log was `nan`, and the run would never have stopped. With 0.1 µm cells it worked, and the large capacitor also worked. We used the GPU engine and didn't look for the cause. If a model with resistive sheets and very small cells doesn't finish, check the log for `nan`.

## The key numbers

All models use resonance estimation with `energy_limit = -100`, unless noted. The time is for the capacitor and its four calibration lines, on a laptop with an RTX 3060 GPU. Without a GPU, it takes longer.

**Large capacitor, 30 × 15 µm:**

| openEMS model | Cell size | C (fF) | R at 5.4 GHz (Ω) | R at 18 GHz (Ω) | Time |
|---|---|---|---|---|---|
| shipped stackup | 2 µm | **741** | 0.33 | 0.50 | 0.8 min |
| shipped stackup | 1 µm | **731** | 0.31 | 0.47 | 0.8 min |
| shipped stackup | 0.5 µm | 668 | 0.32 | 0.45 | 1.2 min |
| **shipped stackup** | **0.25 µm** | **686** | **0.32** | **0.44** | **2.3 min** |
| shipped stackup | 0.125 µm | 684 | 0.35 | 0.44 | 9 min |
| modified stackup | 0.25 µm | 686 | 0.35 | 0.45 | 2.6 min |
| modified stackup, stopped at −100 dB | 0.25 µm | 685 | 0.31 | 0.45 | 19 min |
| real 40 nm dielectric | 0.25 µm | 696 | 0.34 | 0.45 | 5.9 min |
| *Reference: Palace with its finest mesh, 100 nm dielectric* | | *682* | *0.31* | *0.45* | |
| *Reference: PDK model* | | *682* | *0.28* | *0.44* | |

The self-resonance is 49 GHz in all models, openEMS and Palace, within about 1 GHz.

**Small capacitor, 2.3 × 2.3 µm** (without R, see above):

| openEMS model | Cell size | C (fF) | Time |
|---|---|---|---|
| shipped stackup | 0.1 µm | 9.20 | 2.6 min |
| **shipped stackup** | **0.05 µm** | **9.13** | 7.6 min |
| modified stackup | 0.1 µm | 9.09 | 2.7 min |
| real 40 nm dielectric | 0.1 µm | 9.49 | 2.7 min |
| *Reference: Palace, real 40 nm dielectric* | | *9.07* | |

C is the capacitance without the effect of the series inductance.

## What we learned

| Effect | How much here | Physical reason | What to do |
|---|---|---|---|
| Thicker equivalent dielectric | 0.5 % in capacitance, 2.5 times faster | a thin cell shortens the time step of the whole model | nothing, use the shipped stackup |
| Coarse cells at the plate edge | **up to 9 % in capacitance** | metal edges sit on mesh lines, and edge cells count as capacitor area | `refined_cellsize = 0.25` for this size, smaller for very small capacitors |
| Feed lines left in the result | **self-resonance at 32 GHz instead of 49 GHz, 3 times the series resistance** | the feed lines add inductance and resistance in series | ports close to the capacitor, or calibration |
| Simulation stopped too early | series resistance useless | the capacitor rings for a long time | `resonance_estimation = True` |
| Very small capacitor | no reliable series resistance | R is tiny compared with the reactance | use only the capacitance from openEMS |
| Solid block instead of plate and vias | nothing for many vias, about 4 Ω missing with a single via | the current doesn't have to flow through the plate to the via | nothing for the capacitance; take the loss of small capacitors from the PDK model |

**For a MIM capacitor of normal size in openEMS, we recommend:**

```python
XML_filename = utilities.get_stackup_path('SG13G2_FDTD_300um.xml')
settings['refined_cellsize'] = 0.25              # um
settings['resonance_estimation'] = True          # stop when the result has converged
settings['energy_limit'] = -100                  # target in dB, resonance estimation stops earlier
```

The numbers are for these two capacitors. Other sizes have the same effects, but not the same numbers.

## Files

| File | Content |
|---|---|
| `mim_openems.py` | openEMS model of both capacitors and their calibration lines; cell size, stackup, end criterion and engine are options, see `--help` |
| `calibrate.py` | removes ports and feed lines, writes the Touchstone file to `results/`; use the same options as for `mim_openems.py` |
| `make_layouts.py` | makes the layouts of the small capacitor and of all calibration lines |
| `rfcmim_boxwall.gds`, `cmim_2u3.gds` | layouts of the large and the small capacitor |
| `rfcmim_line_*.gds`, `cmim_2u3_line_*.gds` | calibration lines for both feed metals, length L and 2 L |
| `SG13G2_FDTD_300um.xml` | shipped stackup, a copy of the one that was current for this study |
| `SG13G2_FDTD_modified.xml` | MIM plate as a resistive sheet, vias as a separate layer |
| `SG13G2_FDTD_MIM_40nm_check.xml` | real dielectric thickness, only for the checks in this study |
| `results/` | S-parameters of the capacitors, named by capacitor, stackup and cell size |

To run the recommended model:

```
python mim_openems.py rfcmim --cell 0.25
python calibrate.py rfcmim --cell 0.25
```

`mim_openems.py` uses the GPU engine. If your openEMS doesn't have it, add `--engine multithreaded`.

The stackups are copied into this folder, so that the results can be reproduced later. For new designs, use the current files from [`XML_stackup/latest/IHP`](../../XML_stackup/latest/IHP). We used gds2openEMS 0.10.0 with a development version of openEMS that has the GPU engine. The runs that stop at −60, −80 and −100 dB were made with a chip height of 200 µm instead of 300 µm, which changes the capacitance by less than 0.1 %.
