# How the dielectric loss tangent is implemented

For developers. For using it, see [Dielectric loss tangent](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#dielectric-loss-tangent) in the user's guide.

The implementation is based on [PR #52](https://github.com/VolkerMuehlhaus/gds2openEMS/pull/52) by EngGhaith, for [issue #44](https://github.com/VolkerMuehlhaus/gds2openEMS/issues/44).

## Why a sum of Debye terms

openEMS works in the time domain and has no material with a loss tangent that is constant over frequency. A constant conductivity is no replacement: its loss tangent falls with 1/f, so it is right at one frequency only.

Relaxation (Debye) is the usual description of loss in polymers, laminates and oxides. One Debye term has its loss around one frequency. Several terms, spread evenly over a logarithmic frequency axis, add up to a nearly constant loss tangent. This is the idea of the Djordjevic-Sarkar model for circuit board materials. The Lorentz material of openEMS describes a resonance and does not fit here.

## The fit (`util_debye_fit.fit_wideband_debye()`)

- **Number of terms:** 4 for every band. The GPU engine and the new CPU engine of openEMS have a fast loop for up to 4 terms; with more, they use a much slower one.
- **Positions of the terms:** spread evenly over the band on a logarithmic frequency axis. In a narrow band they reach up to half a decade beyond `fstart` and `fstop`, because the loss tangent falls at the outer terms. The wider the band, the less they reach beyond it, so that the gaps between them don't become too large.
- **Start of the band:** `fstart`. With `fstart = 0`, it is 1 % of `fstop`. 4 terms cover a ratio `fstop`/`fstart` of up to 400: in a wider band, the fit starts at `fstop`/400, and the loss tangent falls below that.
- **Strengths of the terms:** a linear least-squares fit, because the positions are fixed.
- **No negative strengths:** a negative term would amplify, and the simulation could become unstable. The fit (`scipy.optimize.nnls`) excludes that.
- **Permittivity and loss count equally:** both errors are relative to their own stackup value.

## What limits the accuracy

Loss and permittivity of a material are tied together (Kramers-Kronig relations): with a constant loss tangent, the permittivity must fall slowly with frequency. More terms do not change that. The fit puts the stackup permittivity in the middle of this fall, so the deviation is the same at both ends of the band.

| Permittivity, tan δ | Band | Terms | Permittivity | tan δ |
|---|---|---|---|---|
| 4.3, 0.02 | 1 to 4 GHz | 4 | ±0.9 % | ±1.0 % |
| 4.2, 0.02 | 0 to 40 GHz | 4 | ±3.0 % | −3.5 to +2.8 % |
| 3.38, 0.0027 | 0 to 110 GHz | 4 | ±0.4 % | −2.2 to +1.7 % |
| 4.0, 0.05 | 0 to 50 GHz | 4 | ±7.6 % | −7.4 to +7.8 % |
| 4.1, 0.01 | 1 to 350 GHz | 4 | ±2.0 % | −3.5 to +3.2 % |

## Where it is used

`util_simulation_setup._add_material()` creates all dielectrics and metals of the model. It makes a `CSPropDebyeMaterial` if the loss tangent is above 0 and the material is not a conductor or resistor. The conductivity of the material is kept in addition. All other materials are the same as without this feature. If the script gives no frequency range, the model stops with an error message, so that the loss is not left out unnoticed.

## Checks

- `tests/test_loss_tangent.py`: the fit, the model with and without loss tangent as openEMS gets it, the messages.
- [`more_examples/loss_tangent`](../more_examples/loss_tangent/README.md): openEMS result against the textbook formula, run times on CPU and GPU.
