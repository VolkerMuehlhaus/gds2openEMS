# Change list

This is an (incomplete) list of changes and new features.

## Highlights

The main new features of the last months, with the version that brought them:

- **Warning for PML boundaries too close to the layout** (0.13.1)
- **Loss tangent of dielectrics** from the stackup file in openEMS models (0.13.0)
- **Stackup format 4.0**: layers for thermal models only, left out of openEMS models; temperature coefficients of metals and resistors; the kinds of simulation a stackup is made for (0.12.0)
- **More accurate S-parameters** when all ports are simulated; ports found by their number (0.11.0)
- **Assemblies of dies**: drawn outlines of dielectrics exact, dies that are not in the layout left out (0.10.0)
- **Fill factor of merged vias**, stored by gds_prepare_for_EM and setupEM (0.8.2)
- **Stackup format 3.2**: Priority, datatype per layer, limits for stackup variables, also in the Stackup Editor (0.8.1)
- **gdstk instead of gdspy** (0.8.0)
- **Model file for the openEMS command line**: `openEMS <model>.xml` runs without Python (0.7.1)
- **GPU engine and new CPU engine** of openEMS (0.7.1)
- **Ports with different reference impedances**: S-parameters as ratios of power waves (0.7.0)
- **Ports with several polygons** (0.6.7)
- **`convert2settings`**: older model scripts converted to the `settings[]` syntax (26 October)
- **Stackup XML editor**: `stackupEditor` (October)
- **Resonance estimation**: stop when the result has converged (0.6.2)

## 2-Jan-2027 (0.13.1, released 2-Jan-2027)

**New: warning for PML boundaries too close to the layout.** `'PML_8'` absorbs in the 8 outermost mesh cells of a side. If these cells reach into the layout, the simulation can become unstable and never end. The log now names such sides and a value for `settings['air_around']` that is always enough. If the cells are outside of the layout, but in the dielectrics of the chip and not in air, there is a note. The model itself doesn't change. See [Antenna simulation](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#antenna-simulation) ([#100](https://github.com/VolkerMuehlhaus/gds2openEMS/issues/100)).

**Faster models with a loss tangent in a wide frequency band**, for example with `settings['fstart'] = 0`. They were very slow with `settings['engine'] = 'cpu'`, and slower than needed with `'gpu'`, because the loss tangent was described by more than 4 relaxation terms. Now it is always 4. The loss changes slightly, within a few percent, and such models are simulated again. With `fstop` above 400 times `fstart`, the loss tangent is right from `fstop`/400 up. See [Dielectric loss tangent](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#dielectric-loss-tangent).

**Fix, `settings['air_around']` ignored by `runOpenEMS()`:** the model had no extra air, without a message. Scripts that call `setupSimulation()` were not affected.

## 28-Dec-2026 to 1-Jan-2027 (0.13.0, released 1-Jan-2027)

**New: loss tangent of dielectrics.** openEMS models now include the `DielectricLossTangent` of the stackup file, as gds2palace does for Palace; before, it was ignored. Results change only for stackups with a value above 0, and such models are simulated again. The bundled stackups have none. Use `settings['engine'] = 'gpu'` or `'cpu'` with it: the standard engine of openEMS is very slow with lossy dielectrics. Older scripts that call `setupSimulation()` without `settings` must pass `fstart` and `fstop` for such a stackup. See [Dielectric loss tangent](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#dielectric-loss-tangent) and the [microstrip example](../more_examples/loss_tangent/README.md). Based on a contribution by EngGhaith ([#52](https://github.com/VolkerMuehlhaus/gds2openEMS/pull/52)). New required package: `scipy`, installed by pip.

**New: stackup files can name MoM solvers.** `MOM` is a new name in `<Stackup Simulators="...">`, for a stackup that also fits planar method of moments solvers of other tools. The Stackup Editor has a check box for it. gds2openEMS makes no MoM models. gds2openEMS 0.12.0 prints a warning that it doesn't know the name, and reads the file as before. See [XML stackup format](XML_stackup_format.md).

**Fix, via array merging for vias on derived layers:** a stackup can split the drawn vias of a layer with derived layers, e.g. into those that end on a resistor or a MIM capacitor plate and the rest. `merge_polygon_size` had no effect on such layers, and neither had the fill factor correction. Now they are merged like drawn via layers, never across two plates, and keep a fill factor stored by gds_prepare_for_EM. None of the stackups that come with gds2openEMS has such a layer.

**Fix, derived layers from a layer with several datatypes:** if `purposelist` had more than one datatype, a derived layer used only the last one drawn on a layer that is also in the stackup. It now uses all of them.

**Fix, misleading note "in the file but not read":** `read_gds()` printed it also for shapes that a derived layer uses. It no longer does.

**Fix, too much inductance removed at wide ports (`scripts/deembed_openEMS.py`):** the formula for the port inductance was made for narrow strips. For ports much wider than long it was far too large: 3 times for a port 10 times wider than long, 80 times at 50. The `_deembedded` result then had a negative inductance at the port, and circuit models made from it could be unstable. The script now uses the exact formula for a flat strip. For ports up to 3 times wider than long, the value changes by 8 % or less. The S-parameters without de-embedding were right. To correct an existing result, run the new script again on its Touchstone file.

## 21-26-Dec-2026 (0.12.0, released 26-Dec-2026)

**Stackup format 4.0: layers for thermal models only.** A stackup layer with `Type="thermal"` is meant for gds2palace's Elmer thermal models, for example the body of a thin film resistor that takes a heat source, while the same GDS layer is a resistive sheet for EM. openEMS models leave such a layer out, also where shapes are drawn on it. Stackup files of format 4.0 can therefore be used for openEMS too; before, the stackup reader warned that the file was newer than it is. The Stackup Editor offers the type and marks such layers "thermal only" in its preview. See [XML_stackup_format.md](https://github.com/VolkerMuehlhaus/gds2openEMS/blob/main/doc/XML_stackup_format.md).

**Temperature coefficients of metals and resistors.** A material can give `TC1`, `TC2`, `TNom` and the valid range `TMin`..`TMax` (°C) for its conductivity or sheet resistance, as in a SPICE resistor model. `settings['temperature']` (°C) builds the model at that temperature; without it nothing changes. Outside the valid range, the log shows a warning.

**Simulators of a stackup.** `<Stackup Simulators="FDTD FEM_EM FEM_thermal">` names the kinds of simulation a stackup is made for: FDTD (openEMS), FEM for EM models (Palace, Elmer), FEM for thermal models. If it doesn't name FDTD, the model is still built, with a warning in the log.

**Thermal conductivity tables in °C.** `<Table TemperatureUnit="C">` gives the temperatures of a table in °C; a table without it stays in kelvin. openEMS doesn't use the tables; the reader reads them as gds2palace does. The Stackup Editor has a Temperature unit column on its Thermal Tables tab: new tables are in °C, and changing the unit can convert the points. The editor now really sorts the points of a table by temperature when saving.

**Stackup Editor: temperature coefficients and simulators.** The Materials tab has a column **Temp. Coeff.** for Conductor and Resistor materials, with a dialog for TC1, TC2, the nominal temperature and the valid range (°C); cells that don't apply to a material's type are grey. Thermal Cond. and Thermal Table are now one column (a number or a table name, … for values per direction), and the headers are on two lines. On the Layers tab, Priority now follows Datatype, and its headers are on two lines too. The File Description tab has checkboxes for the kinds of simulation a stackup is made for: FDTD, FEM (EM), FEM (thermal). Convert to legacy format removes the format 4.0 items.

**Fix, de-embedding of in-plane ports in `-x` or `-y`:** `port_information.json` had a negative length and width for these ports, so `scripts/deembed_openEMS.py` added the estimated port inductance instead of taking it out. The S-parameters without de-embedding were right. `deembed_openEMS.py` now also gives the right result for models that were built before: run it again on their Touchstone file.

**Fix, dual dipole examples: the antenna pattern always belongs to the current model.** After a change of the model, the scripts could show the stored pattern of the earlier run. In your own antenna scripts, add `read_cached=False` to the call of `CalcNF2FF()`.

## 17-21-Dec-2026 (0.11.0, released 21-Dec-2026)

**Fix, `runOpenEMS()` ignored `settings['no_gui']`:** it opened the AppCSXCAD preview window anyway, and an unattended run waited until the window was closed. Scripts that call `setupSimulation()` and `runSimulation()` themselves were not affected.

**More accurate S-parameters when all ports are simulated (`utilities.calculate_Sij()`):** the waves that come back from the ports that are not excited are now taken into account. Before, these ports were taken as perfect loads, but a lumped port has a small capacitance in parallel to its resistor, so it reflects a little. This costs no simulation time. Examples at 100 GHz: a line with via ports of 10 µm height, S11 -32.8 dB instead of -33.8 dB; a short line with in-plane ports of 2 µm length, S11 0.039 instead of 0.025. S21 of both hardly changes. The results of older simulations change in the same way when you run the model script again: the simulation itself is not repeated. Where only some of the ports were simulated, the S-parameters are calculated as before.

**Fix, resonance estimation: it could read files that were not complete or not new.** The check that stops openEMS started while openEMS still prepared the simulation. It could take a part of the excitation pulse for all of it, or, when a changed model was run again in the same folder, the port signals of the run before. openEMS could then stop too early, with wrong S-parameters. The old signals are now removed first, and the check waits for the new ones.

**Fix, models with one port:** a script that uses `runOpenEMS()` stopped with an error after the simulation and didn't write the `.s1p` file. Run the script again to get the file: the simulation itself is not repeated. Scripts that write the file themselves, as `run_dual_dipole.py` does, are not affected.

**Fix, S-parameters when ports are not added in the order of their numbers:** a script that added port 2 before port 1 got wrong S-, Y- and Z-parameters, without a message. Ports are now found by their number, so the order doesn't matter. Scripts that add port 1 first, then port 2 and so on, as all examples do, are not affected.

**Port numbers are checked before the simulation:** `runOpenEMS()` stops at once when the ports are not numbered 1 to N, each number once. Before, such a model was simulated and then ended with an error, without an S-parameter file.

**Fix, Stackup Editor, import from ADS (`*.subst`): vias connect to sheet layers.** A layer with a material in Ohm/square, such as the MIM plate, is imported as a sheet without thickness. The via on it (Vmim) started above the sheet, by the thickness given in ADS, so the two were not connected. Such a via now starts at the sheet. If you imported a stackup with such layers before, import it again or correct Zmin of these vias. The same as in setupEM.

**Fix, Stackup Editor, import from ADS: the same names on every import.** The importer removes a name ending that many layers share, such as `_SG25H5Cu`. When two endings were equally common, it picked one at random, so a layer could have another name after the next import. The same as in setupEM.

## 11-Dec-2026 (0.10.0, released 11-Dec-2026)

**Fix, Stackup Editor, preview of metal at the edge of a dielectric:** a metal that ends at the top of its dielectric is drawn up to that edge. In flip-chip stackups it could stick out into the next dielectric, with a red "-0µm" label. Metal on top of the uppermost dielectric or below the lowest one (circuit board, backside metal) now has its own place outside; the one below was missing before.

**Drawn outlines of dielectrics are exact:** a dielectric whose outline is drawn in the layout (`Boundary` in the stackup file, for example a die on an interposer) now has exactly the size of that outline. Before, `margin` was added on every side, so each die came out larger than drawn. The simulation volume stays the same, with air between the outline and the edge of the margin. Dielectrics without an outline get the margin as before. The same as in gds2palace.

**Chips that are not in the layout are left out:** the stackup of an assembly of several dies now also works for a layout that shows only some of them. The message `Not in this layout, left out of the model` names the dielectrics that are left out. Before, the missing chip's dielectrics got the size of the whole model and filled the place of the other chips. The same as in gds2palace.

## 10-Dec-2026 (0.9.0, released 10-Dec-2026)

**Via merging, vias with metal on one side only (`util_gds_reader.py` 1.4.1):** where a merged via array would connect different metal shapes, it is split per metal shape. Vias there that have a metal shape only above or only below stayed single; they are now merged too, per metal shape on that side. The same as in gds2palace.

**Stackup Editor, preview:** a via box that passes a row of layers no longer covers their labels. The label moves next to the box, or is shortened (first the layer number, then the name); a via's own label stays inside its box where it would run into another label. What is cut is in the tooltip. A drawn dielectric with the same height range as a metal is shown beside that metal in its row, not as a box on top of it.

**Stackup Editor, preview with more decimals:** permittivity is shown with up to 2 decimals (3.95 instead of 4.0), thicknesses and distances between layers with up to 4 decimals (0.6763µm instead of 0.676µm), without trailing zeros. The labels left of the metals have more room, so they are no longer cut off. The same as in setupEM.

## 1-7-Dec-2026 (0.8.2, released 7-Dec-2026)

**Fill factor of vias merged before reading (`util_gds_reader.py` 1.4.0):** gds_prepare_for_EM (1.10.0 and newer) and setupEM's Simplify GDS store the fill factor of each merged via polygon in the GDSII file, as a property with the value `fill_factor=0.1770`. With `settings['fill_factor_correction']`, gds2openEMS uses it: a merged via keeps its fill factor without `merge_polygon_size`, and when vias are merged again at run time, its area counts with its fill factor. Before, such vias were solid metal (fill factor 1.0). Vias merged by an older gds_prepare_for_EM still have no fill factor, with a note as before. The same as in gds2palace (reader 1.4.0).

**Stackup Editor, date of the last change (`stackup_writer.py` 1.7.0):** on every save, the editor adds the date as the last line of the file description ("Last changed: YYYY-MM-DD"). The date is not part of the editable description text. The same as in setupEM.

## 22-29-Nov-2026 (0.8.1, released 29-Nov-2026)

**Fix, holes in merged shapes (`util_gds_reader.py` 1.3.1):** where shapes are merged (via arrays with `merge_polygon_size`, derived layers), a hole of the merged shape could come out filled. The geometry library (gdstk 1.0.2) returned it as a separate polygon in some unions of many shapes, which became metal. The same fix as in gds2palace (reader 1.3.5) and gds_prepare_for_EM 1.9.1.

**Stackup format 3.2:** stackup files can use the new features of gds2palace 0.13.0: limits for stackup variables (minimum/maximum or a list of allowed values), `Priority`, which sets the material used where volumes overlap, and `Datatype` per stackup layer, so that a metal and a keepout can share one GDS layer number. Existing stackups give the same models as before. Thermal conductivity per direction is read but not used by openEMS.

**Stackup reader: four edge cases (`util_stackup_reader.py` 1.10.0):** a `<Layer>` whose `Zmin` and `Zmax` are the same number becomes a sheet also when they are written differently (`"0.4"` and `"0.40"`); before, the text was compared. A negative `<Substrate Offset>` shifts the layers down; before, it was ignored without a message. `<Point>`s of a `<Table>` are sorted by temperature, and two points at the same temperature stop with an error. Two `<Layer>`s with the same `Name` stop with an error; before, the first one was used for `Reference` and ports. None of the stackup files in this repository is affected. The same fixes as in gds2palace 0.12.1. New tests: `tests/test_stackup_reader.py`.

**Stackup Editor (`stackupEditor`):** the editor has the new columns and dialogs for these features, the same as in setupEM: Priority, Datatype, limits and description for variables, and thermal conductivity lateral and vertical.

**Unknown attributes in a stackup file:** a misspelled attribute, e.g. `DataType="20"` instead of `Datatype="20"`, now gives a warning that names the attribute and the closest known one. Before, it was ignored without a message. The same as in gds2palace 0.13.0.

**Stackup Editor, saving:** a comment in `<Layers>` stays in front of its layer when the layers are sorted; before, all comments moved to the top of the section. The comment about format 3.2 names the features the file uses. The file ends with a newline. In the preview, two dielectrics that overlap with different Priority show their Priority, and a layer in the overlap is drawn once. The same as in setupEM 0.21.0.

**Stackup Editor, from setupEM's editor:** Ctrl+C in the preview window copies the cross-section to the clipboard as an image. Deselecting a row in the Layers or Dielectric Stack table clears the highlight in the preview. `stackupEditor --version` prints the version.

**SG13G2 stackups:** `SG13G2_FDTD_300um.xml` and `SG13G2_FDTD_300um_passicut.xml` have a minimum of 25 µm for `total_thickness`.

**Fix, `Boundary` of a `<Dielectric>`:** a dielectric with a `Boundary` layer now takes the size of the shapes on that layer, plus `margin`. Before, `Boundary` had no effect in gds2openEMS: every dielectric got the size of the whole model. The model script must give `read_gds()` the boundary layers: `gds_boundary_layers=dielectrics_list.get_boundary_layers()`. A warning is printed when no shapes were read on a boundary layer.

**Fix:** a dielectric layer whose material has an empty `Color` was missing in the model. A `<Dielectric>` or a layer whose material has no `Color` at all stopped the model setup with a Python error.

## 19-Nov-2026 (0.8.0)

**gdstk instead of gdspy:** the GDSII reader uses [gdstk](https://github.com/heitzmann/gdstk) instead of gdspy, which is no longer maintained and whose polygon fracturing could hang. `pip install gds2openEMS` installs gdstk. The results are the same: `read_gds()` on all GDS files shipped in `workflow/` and `more_examples/`, with and without via merging, gives every layer the same area as before. The mirror/offset options of `read_gds()` now also move paths; before, only polygons moved. The same port as gds2palace 0.11 and gds_prepare_for_EM 1.8.

**Changed behaviour, the cell read without a cell name:** with `cellname=""` (or a name not in the file), `read_gds()` reads the design cell: the top-level cell with the largest bounding box, never KLayout's `$$$CONTEXT_INFO$$$`. Before, it read the first top-level cell, which depends on the order in the file. gds2palace, gds_prepare_for_EM, setupEM and the gds2palace MCP server use the same rule (`select_design_cell()`).

**Fix, via array merging:** with `merge_polygon_size > 0`, merged vias no longer have strips cut out of them. A via array around an opening, e.g. a guard ring of contacts, came out cut open: shrinking back after merging opened the slit that encodes the hole, and, for large arrays, the lines along which the merged shape was split into pieces. The same for derived layers with a negative `Oversize`. Of the shipped layouts only `gsg_through_50ohm.gds` changes, by +0.003 % merged via area.

**Fix, model files with decimal commas:** openEMS and CSXCAD write the numbers of the model file (`sub-<n>/<model>.xml`) and of the CSX file for the model hash in the number format of the C library. When the program had set a locale with decimal commas (Qt does that from `LANG`, e.g. a model script that opens a Qt matplotlib window first, with `LANG=de_DE`), the files got numbers like `endCriteria="0,0001"`, which the openEMS binary does not read as the number, and the model hash changed. The files are now always written with decimal points. The simulation started from Python was not affected: it does not read these files.

## 17-Nov-2026 (0.7.1)

**Model file for the openEMS command line:** `sub-<n>/<model>.xml` is now the complete openEMS model, written with `FDTD.Write2XML()` (openEMS v0.37.0 and newer): besides geometry, mesh and ports, it has the excitation, the end criterion and the boundaries, so `openEMS <model>.xml` runs it without Python. Before, it held only the CSX (`CSX.Write2XML()`), which the openEMS program can't run. `runSimulation()` prints the command for each excitation, with the options the script passes to openEMS (`--engine`, `--gpu-device`, `--numThreads`, `--verbose`), since they are not part of the file. Nothing else changes: the simulation still starts from Python as before, and the hash that detects an unchanged model is still taken from the CSX alone, so existing results are not simulated again. With an older openEMS the file holds the CSX only, as before. Checked: the via port line run from the command line gives the same S-parameters as the run from the script.

**L6n2 study redone** ([`more_examples/measured_vs_simulated/more_accurate_models_L6n2`](../more_examples/measured_vs_simulated/more_accurate_models_L6n2/README.md)). All models were run again with a larger simulation box and today's software, so that all numbers and times in the README come from one setup:

- **The box:** the PEC walls were too close: 250 µm margin and no air beyond it, with the bottom wall directly under the 180 µm substrate. A sweep of the air around the model (step 0 of the README) shows L 1.8 % too low and the SRF 0.9 % too high with that box. All models now use 250 µm margin and 800 µm air on all sides.
- **The software:** gds2openEMS 0.7.0 and openEMS built from source (1d710c2), with its new CPU engine, on the same machine as before. The earlier runs used gds2openEMS 0.5.0 (the 1 µm models with the z mesh fix of 28-Sep-2026, which removed a 0.1 µm cell in TopMetal2) and openEMS v0.0.36 with its default engine; the 1 µm model took 34 min then, 7 min now.
- **The order of the steps:** the end criterion now comes before the mesh check, which runs at −60 dB. Before, the mesh was checked at −40 dB, where the low-frequency resistance still carries the truncation error of the end criterion. At −60 dB, peak Q changes by 6 % from 1 µm to 0.5 µm, so the final model now uses a 0.5 µm mesh (102 min).
- **What changed in the results:** the conclusions of all steps hold. Against the measurement, the earlier final model (1 µm mesh) was 3.9 % low in L, 8.9 % low in peak Q and within 0.1 % in SRF; the new final model (0.5 µm mesh, box far enough) is 2.1 % low in L, 2.4 % low in peak Q and 0.5 % high in SRF.
- **The comparison with Palace** now uses the gds2palace v5 model, whose boundary is far enough away too. The earlier comparison used the v2 model (100 µm margin) and agreed within 1.9 % in peak Q. With both boundaries far enough and the 0.5 µm mesh in openEMS, the two solvers agree within 1.4 % in peak Q and 0.5 % in SRF; L is 2.3 % lower in openEMS, not explained yet.

## 16-Nov-2026

**GPU device:** `settings['gpu_device']` selects the GPU of the GPU engine on a machine with more than one GPU (default: openEMS takes the best one). It is passed to openEMS only if the installed openEMS has this option; older ones would stop with an unknown-option error, so gds2openEMS prints a warning instead. See [Choosing the GPU](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#choosing-the-gpu) in the user's guide.

**More openEMS messages:** openEMS now runs at verbose level 1. Its output adds about 30 lines per excitation: the model statistics (cells, memory of operator and field data, PEC edges, timestep, excitation length, time to build the operator) and, for the GPU engine, the list of GPU devices.

**Engine from the environment:** without `settings['engine']`, current openEMS takes the engine from the environment variable `OPENEMS_ENGINE`. gds2openEMS now writes that engine to `time_information.txt` too, and warns for `OPENEMS_ENGINE=gpu` with an openEMS without the GPU engine, as for `settings['engine']`. Older openEMS ignores the variable; gds2openEMS warns about that. See [The engine from the environment](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#the-engine-from-the-environment) in the user's guide.

## 12-Nov-2026

**New CPU engine of openEMS:** `settings['engine'] = 'cpu'` selects the new CPU engine of openEMS, in addition to `'gpu'` for the GPU engine:

```python
settings['engine'] = 'cpu'   # new CPU engine
settings['engine'] = 'gpu'   # GPU engine
```

Without `settings['engine']`, nothing changes: no engine is passed, and openEMS uses its default (the multithreaded SSE engine). The new CPU engine is experimental in openEMS and not in an openEMS release yet (v0.37.0 doesn't have it): openEMS has to be built from its current source code. openEMS without this engine ignores `'cpu'` and runs its default engine, without a warning; the openEMS output shows which engine runs. Example, on an AMD Ryzen AI Max+ PRO 395: `run_line_full2port.py` (PML boundaries) took 7.7 s per port instead of 33 s, with S-parameters equal to 1e-6. See [The new CPU engine](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#the-new-cpu-engine) in the user's guide.

**`convert2settings`**, the tool that converts model scripts from the older loose-variable syntax to the `settings[]` syntax (see 26-Oct-2026 below), can set both engines:

```
convert2settings my_model.py --engine cpu       # also use the new CPU engine
convert2settings my_model.py --engine gpu       # also run on the GPU
convert2settings --gui my_model.py              # preview side by side in a window, then convert
```

In the `--gui` window, the "Run on the GPU" checkbox is now a choice of `settings['engine']`: not set, `'cpu'` or `'gpu'`. The tool is described in [Converting older models](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#converting-older-models-to-the-settings-syntax) in the user's guide, and now also mentioned in the README.

## 03-Nov-2026 (0.7.0)

**Bugfix: ports that excite nothing.** A lumped port acts only on the mesh edges inside its box. A via port drawn as a zero-width line needs a mesh line exactly in its plane, and the xy mesh could lose it: lines closer than 0.8 × `refined_cellsize` are merged, and two port edges of equal weight were replaced by one line in the middle, e.g. the planes of two ports 0.1 µm apart. Such a port injected no energy, its probes stayed 0, and openEMS never reached `energy_limit`. Found with a 15-port export from the KLayout plug-in klayout_em_export, where 3 ports were dead at `refined_cellsize` 0.5. After the xy mesh, every port without a mesh line in x or y now gets one, at its center or in the plane of a zero-width port ("Port meshing: added N mesh line(s)"). Other ports and the rest of the mesh are unchanged.

**Ports with different reference impedances:** S-parameters are now ratios of power waves, `S_ij = uf_ref_i / uf_inc_j · sqrt(Z0_j / Z0_i)` (`utilities.power_wave_ratio()`). Before, the plain ratio of voltage waves gave wrong values when the ports had different `port_Z0`, e.g. S21 ≠ S12 for a plain connection between a 50 Ω and a 25 Ω port. With equal impedances nothing changes. `simulation_ports.get_reference_impedance()` returns one value as before when all ports have the same `port_Z0`, else the list of port impedances, and `utilities.write_snp()` then writes a Touchstone 2.0 file with a `[Reference]` line (Touchstone 1.0 has only one reference impedance). Before, `get_reference_impedance()` stopped the script with "All ports must use the same reference impedance". The Y and Z parameter functions still require equal impedances.

**GDSII layers read once:** in the SG13G2 stackups, GDS layer 36 makes two stackup layers (the MIM top plate and the MIM dielectric below it), and every polygon is given to both. `read_gds()` read such a layer once per stackup layer, so every MIM polygon was in the model twice, and openEMS warned "Unused primitive ... MIM_equiv" and "... TopVia1" for the second copies. Now each GDS layer number is read once. The S-parameters do not change (MIM capacitor example: identical). `read_gds()` also no longer adds `gds_boundary_layers` to the caller's layer list. `more_examples/local_modules_copy` is synced with `workflow/modules` again.

Tests: `tests/test_port_meshing.py`, `tests/test_gds_reader_layers.py`.

**Stackup files moved:** the XML stackup files from `workflow/` are now in [`XML_stackup/legacy/`](../XML_stackup/legacy/), with the same file names and content. The `workflow/` examples read them from there. Models that used a stackup from `workflow/` by relative path need the new folder.

**New stackup files:** [`XML_stackup/latest/IHP/`](../XML_stackup/latest/IHP/) has the latest openEMS stackups `SG13G2_FDTD_300um.xml`, `SG13G2_FDTD_300um_passicut.xml` and `SG13CMOS5L_FDTD_300um.xml`. Chip height and air height are `<Variables>` (`total_thickness`, `air_thickness`), so one file replaces the legacy files for different substrate heights. SUBGND is a PEC sheet on layer 250 (legacy: a LOWLOSS volume on layer 210), BACKSIDEGND a PEC sheet on layer 251, and the RSIL/RPPD/RHIGH resistors and the REF_FOR_TRANSISTOR sheet are included. The metal, via and MIM positions are the same as in the legacy files; the default total height is 300 µm, the same as the legacy `SG13G2.xml` and `SG13CMOS5L.xml` used by the `workflow/` examples (for SG13G2 the substrate is 0.12 µm thicker, so the total height is exactly 300 µm). See [the README](../XML_stackup/latest/IHP/README.md) for which file replaces each legacy file. The files are installed with the pip package: `utilities.get_stackup_path('SG13G2_FDTD_300um.xml')` returns the full path of one, `utilities.get_stackup_path()` without an argument prints the folder and the available files. Legacy stackups are not included in the package.

## 31-Oct-2026 (0.6.7)

**Ports with several polygons:** several separate polygons on one port layer are now the elements of one port, in parallel, e.g. for a terminal on several transistor fingers. Each element gets N·Z0, so the port is terminated with Z0; the port voltage is the mean of the element voltages, the port current their sum. Touching polygons are one element. Before, every polygon became a port of its own with the same number: openEMS stopped with "a probe named port_ut_1 already exists", or, in older openEMS versions, ran with the port terminated by Z0/N and wrong S-parameters. Resonance estimation and `deembed_openEMS.py` (element inductances in parallel) know the elements. See "Ports with several polygons" in the user's guide.

## 31-Oct-2026 (0.6.6)

**Bugfix:** `direction='-z'` did not reverse a via port: the sign only swapped the port's x and y extent, and the port
kept the polarity of `'z'`. A via port with `'-z'` now runs from its upper to its lower metal, the opposite polarity of
`'z'`. In-plane ports (`'-x'`, `'-y'`) are unchanged. Models that use `'-z'` get the opposite sign for that port's
S-parameters than before.

The `core_transistor_3port_bce` example now explains how to use the 5-port result in a circuit simulator: the
transistor model at ports 3, 4 and 5, inductors for the DC bias, and the 0 Hz point. See
[its README](../more_examples/core_transistor_3port_bce/README.md#using-the-result-in-a-circuit-simulator).

## 26-Oct-2026

New option `settings['engine']` to choose the openEMS engine, e.g. the new GPU engine of openEMS (Metal on macOS, HIP on AMD and NVIDIA GPUs):

```python
settings['engine'] = 'gpu'
```

Without it, nothing changes: openEMS uses its default multithreaded CPU engine. The GPU engine is not in an openEMS release yet (v0.37.0 doesn't have it): openEMS has to be built from its current source code. openEMS without the GPU engine ignores `'gpu'` and runs on the CPU; gds2openEMS warns about that. See [Running on the GPU](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#running-on-the-gpu) in the user's guide.

**New tool `convert2settings`:** converts model scripts in the older loose-variable syntax (`fstart = 0e9`, ..., `setupSimulation(excite_ports, simulation_ports, FDTD, ...)`) to the `settings[]` syntax of the current examples, and switches the imports of a local `modules` folder to the installed gds2openEMS package.

It is installed together with gds2openEMS. Run it in a terminal (Windows: Command Prompt or PowerShell) in which the Python environment with gds2openEMS is active, the same one you use to run your models, for example:

```
convert2settings my_model.py
convert2settings my_model.py --engine gpu       # also run on the GPU
convert2settings models_folder --dry-run        # show the changes, write nothing
convert2settings --gui my_model.py              # preview side by side in a window, then convert
```

The converted model is written to `my_model_settings.py` next to the original; the original and existing files are never overwritten. A variable is only moved into `settings[]` when its meaning is certain, everything else stays a variable, and models that can't be converted safely are refused with the reason. See [Converting older models](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#converting-older-models-to-the-settings-syntax) in the user's guide.

**Bugfix:** if openEMS failed during setup, gds2openEMS still reported "FDTD simulation completed successfully". It now stops with an error.

**Bugfix:** with `settings['resonance_estimation'] = True`, numpy could print "RuntimeWarning: overflow encountered in power" during a run. The results were not affected. The warning no longer appears.

Version 0.6.5 (the GPU option and both bugfixes were already in 0.6.4).

## 22-Oct-2026

**Stackup XML Editor, ADS Momentum (*.ltd) import:** metals with an EXPAND thickness operation now make the dielectric next to them thicker, as in ADS, instead of reaching into the dielectric below. Before, a thick EXPAND DOWN metal (e.g. MET1/MET2 in a GaAs stackup) overlapped the layers underneath it, and a via could end up with zero height. Files where long lines are wrapped or END_... markers follow the last entry on the same line now import too; before, they failed with "No usable dielectric slabs".

## 16-Oct-2026

**Stackup XML Editor:** while the stackup has errors, the cross-section preview can't be redrawn and keeps the last valid drawing. It is now marked as not up to date: dimmed, crossed by a thin red line, with a banner above it. **Show errors** in the banner opens the editor's XML Preview tab, which lists the errors. The status line now points there too, instead of to Save.

## 12-Oct-2026

**Bugfix:** port de-embedding in `scripts/deembed_openEMS.py` put the negative inductance of all ports in series at port 1, and the other ports were not de-embedded. For a 3-port, port 1 got the sum of all three values. Now each port gets the value for its own port number; a port without geometry data in `port_information.json` is not de-embedded. The raw `.sNp` files were not affected. De-embedded files created with earlier versions should be created again by running `deembed_openEMS.py` again. The same bug was fixed in gds2palace, where Gianluca Simone and David Lurz (FAU) found it.

## 10-Oct-2026

New option `settings['resonance_estimation']`: shorter simulations with accurate low-frequency results.

openEMS ends a simulation when the energy left in the model has dropped below `energy_limit`. With the usual −40 dB, this can be too early for inductors and capacitors, and their low-frequency values come out wrong: for example, an inductor's low-frequency resistance 20 % too low. −60 dB gives the right result, but takes longer. With resonance estimation, gds2openEMS predicts how the simulation would continue, ends it as soon as the predicted result no longer changes, and includes the prediction in the result.

```python
settings['energy_limit'] = -60            # the simulation ends here at the latest
settings['resonance_estimation'] = True   # end earlier, once the result no longer changes
```

- In tests with inductors, a MIM capacitor and PA core layouts, the simulations took 0.45–0.85× as long as with −60 dB alone. For the inductors and the capacitor, the results were as accurate as with −60 dB or better.
- Layouts that are already accurate at −40 dB, such as transistor and PA core layouts, end right after the excitation, with about −40 dB accuracy.
- If the prediction is not reliable, the simulation continues, or the normal result is used. The file `resonance_estimation.txt` in each `sub-N` output folder says what happened.
- Models with field dumps are not ended early.
- The option is off by default; without it, nothing changes.

See [Resonance estimation](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#resonance-estimation-stop-when-the-result-has-converged) in the user's guide, and the example [`more_examples/resonance_estimation`](../more_examples/resonance_estimation/README.md), which shows the problem and the results step by step.

Fixed `utilities.write_snp()` for models with 3 or more ports: the Touchstone files contained the transposed S-matrix (S11 S21 S31 … instead of S11 S12 S13 …), all on one line. The Touchstone format requires the matrix row by row for 3 and more ports, each row on a new line and at most 4 value pairs per line. Programs that read these files (e.g. scikit-rf, circuit simulators) therefore got S21 where S12 belongs. For reciprocal structures the difference is small (in the examples up to 0.015 at 350 GHz), but it is wrong in principle. 1-port and 2-port files are unchanged. To correct an existing 3+-port file, run the model script again: the simulation is skipped (unchanged model, see [the hash-based skip](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#re-running-a-model-the-hash-based-skip)) and the Touchstone file is written again from the existing data.

## 04-Oct-2026

The PDF user's guide is now generated from the Markdown user's guide [`userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md`](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md), which is the only source from now on: `python doc/pdf_build/build_userguide_pdf.py`, see [`pdf_build/README.md`](pdf_build/README.md). A GitHub workflow builds the PDF when the guide changes and attaches it to each release.

## 02-Oct-2026

Via array merging (`merge_polygon_size > 0`) could short different metal shapes: closely spaced via arrays that connect different metal shapes above or below merged into one via. Now a merged via region that touches more than one metal shape above or below is built again: its vias are grouped by the metal shapes they connect, each group is merged on its own and clipped to the overlap of its metal shapes. The metal layers above and below each via layer come from the XML stackup. Vias without metal above or below stay unmerged. Merged vias that do not connect different metal shapes are not changed, so models without this problem give the same results as before.

## 28-Sep-2026

New study [L6n2 inductor with openEMS vs. measurement](../more_examples/measured_vs_simulated/more_accurate_models_L6n2/README.md): step by step from the default model to a result within 3% of the measured low-frequency resistance and 0.1% of the measured SRF, with via fill factor correction, the energy end criterion (use −60 dB, or at least −50 dB, for low-frequency R), a passivation cut stackup, and a comparison with gds2palace.

Rewrote the z mesher `util_meshlines.create_z_mesh()`. Metal subdivision lines now respect dielectric interfaces inside a metal, and z lines closer than 1 nm are merged. The old code created unnecessarily small cells in some cases: 0.1 µm instead of 0.4 µm for the [L6n2](../more_examples/measured_vs_simulated/more_accurate_models_L6n2/README.md) passivation-cut stackup at 0.8–1.4 µm `refined_cellsize`, and sub-picometer cells from floating point noise in `Reference=` stackups with the MIM layer. Both force a very small FDTD time step. For standard stackups, the z mesh is unchanged. A scan over all example stackups and `refined_cellsize` 0.3–3 µm changed only the cases with these artifacts. The previous function is still available as `create_z_mesh_legacy`, see [Meshing](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#meshing).

`settings['air_around']` as a 6-element list `[xmin, xmax, ymin, ymax, zmin, zmax]` now works, as the user guide already stated. Previously the mesh functions only accepted a single value and failed on a list.

`setupSimulation()` now warns when a field dump's `source_layernum` has no polygons. The dump box then silently covered the bounding box of the entire layout, which happens when the dump layer was not passed to `read_gds()`. The fix is to add `layernumbers.extend(field_dumps.dumplayers)` before `read_gds()`; the [Field dumps](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#field-dumps) section now says so.

`settings[]` keys are now case-insensitive, e.g. `settings['numthreads']` works like `settings['numThreads']`. Previously a key in the wrong case was silently ignored and the default used. `setupSimulation()` prints a note for each key used in a different case, and a warning if both spellings are set with different values; the canonical spelling wins.


## 27-Sep-2026

New option `settings['fill_factor_correction']` (default `False`), ported from gds2palace: with via array merging (`merge_polygon_size > 0`), the conductivity of each merged via polygon is multiplied by its via fill factor (original via area / merged area, rounded to 2 decimals), because the stackup via conductivity is derived from the per-via resistance. Scaled vias get their own material, e.g. `TopVia2_x0.49`. See [Input files](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#input-files). With the option off, the generated model is unchanged.

Stackup Editor (`stackup_editor/`), ported from setupEM:

- **Stackup Preview**: metals that extend past the dielectric boundary above are drawn up to their true height, and the distance to that boundary shows as a negative value in red instead of 0. A dielectric fill layer anchored to a metal (`Reference=`, e.g. conformal passivation) is drawn at its real position, straddling the boundaries it crosses, in its own amber color; one that overlaps another conductor is flagged in orange.
- Saving a stackup without a file extension appends `.xml`.
- The editor pins a light color scheme, so it stays readable on Windows accounts with dark mode enabled.

## 22-Sep-2026

The [hash-based skip](userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#re-running-a-model-the-hash-based-skip) in `runSimulation()` now also hashes the calling model script itself (up to and including the `runSimulation()` call), not just the generated CSX file. This catches changes to solver-runtime settings like `numThreads` or `EndCriteria` that never end up in the CSX file and were previously missed, causing stale results to be silently reused. Code after the call (post-processing, plotting, ...) is still excluded from the hash, so editing that still doesn't force a re-solve. Existing `simulation_model.hash` files from before this change will mismatch once, forcing one re-simulation per cached result.

## 12-Sep-2026

Added two reserved stackup materials that need no `<Materials>` entry: `PEC` (ideal conductor, on conductor/via/sheet Layers, modeled with `CSX.AddMetal`) and `AIR` (built-in default dielectric, overridable). Also supported in the Stackup Editor (`stackup_editor/`).

Ported the Stackup Editor's Layers-tab column-header click-to-sort (Name alphabetically, Zmin/Zmax resulting position largest-first) from setupEM, closing a gap since this repo's editor was forked off.

## 03-Sep-2026

Added a graphical **Stackup XML Editor** (`pip install gds2openEMS` now also installs a `stackupEditor` console command). Covers Variables, Materials, the Dielectric stack, drawn Layers, Reference-relative positioning, Derived Layers, and Thermal Tables, with a live cross-section preview, undo, and an "Import from ADS Momentum" option (`*.subst`/`*.ltd`). `PySide6` is now a dependency of `gds2openEMS`.

This is a port of the equivalent editor from the sibling `gds2palace_ihp_sg13g2`/`setupEM` project, re-pointed at this repo's own `util_stackup_reader.py` (identical XML schema, independently-maintained reader) - a new top-level `stackup_editor/` package, a separate copy, not shared code with setupEM's original.

## 02-Sep-2026

New user's guide, v3

Migrated all 10 `workflow/run_*.py` examples to the `settings{}` dictionary syntax and the `gds2openEMS` PyPI package (`from gds2openEMS import *`), instead of loose top-level variables and a local `modules/` copy. Behavior is unchanged.

This was really two separate things that had gotten tangled together: which code you use (a local `modules/` copy vs. `pip install gds2openEMS`) and which coding style you use (loose variables vs. `settings{}`). They're independent. README.md now documents them as two separate choices.

Removed the `postprocess_only` switch from all example model scripts. It's no longer needed: `runSimulation()` already skips the FDTD solve automatically via a content hash of the model. If the model hasn't changed since the last run, it just reuses the existing result. 

Added `more_examples/local_modules_copy/`, a fully self-contained example (its own `modules/` copy, GDSII layout, and XML stackup) demonstrating the local-copy distribution method on its own. 

`util_simulation_setup.py` module load `import shapely` now fails with a clear error message if shapely module is missing. 

`voltage=0` ports are now actually skipped in scripts that build their excitation list from `simulation_ports.all_active_excitations()`, saving simulation time instead of wasting it. Referencing a never-excited port's S-parameters now fails with a clear error instead of crashing.

Added `scripts/sync_local_modules_copy.py`, so `more_examples/local_modules_copy/modules/` (used to demonstrate the local `modules` folder method) doesn't silently drift out of sync with the canonical source. Run it whenever `workflow/modules/` changes.


## 01-Sep-2026
Fixed a crash in `resolve_derived_layers()`: `gdspy.boolean()` raises `IndexError` when called with an empty operand (e.g. a resistor recognition layer with no polygons in the current cell), which previously aborted the whole GDSII read. The boolean fold now short-circuits using the OR/AND/NOT identity instead whenever either operand is empty. Same fix applied to gds2palace_ihp_sg13g2's independent copy of this reader.

Added a new example, `more_examples/parameterized_XML_stackup`, showing how to override stackup `<Variable>`s (`total_thickness`, `air_thickness`) from a model script via `read_substrate(variable_overrides=...)`, in both the loose top-level variable style and the `settings{}` dictionary style.

## 20-Aug-2026
Corrected a license inconsistency: the repository's LICENSE file said Apache-2.0, while every source file's own header comment already said GPLv3. The code headers were correct — this workflow directly imports and drives the GPLv3-licensed openEMS solver object in-process, with no linking exception covering that use, so GPLv3 is the license actually required here. LICENSE, `pyproject.toml`, and the remaining files that were missing a header now all agree on GPLv3.

The `gds2openEMS` PyPI package can now be built directly with `python -m build` from this repository (`pyproject.toml` at the repo root, publishing `workflow/modules/` under the `gds2openEMS` name), instead of maintaining a separate manually-synced copy.

Fixed `write_snp()` writing a hardcoded 50 Ohm reference impedance into the Touchstone (`*.snp`) file header regardless of the actual port impedance used in the simulation. All model scripts now pass the real port reference impedance from `simulation_ports`, so the header correctly reflects non-50 Ohm setups (e.g. differential/GSG ports).

## 13-18-Aug-2026
Added support for derived layers in the stackup XML format, with a new IHP resistor example under `more_examples`.

The stackup reader (`util_stackup_reader.py`) now supports a `<Variables>` block and `=`-prefixed expressions, ported from gds2palace_ihp_sg13g2's reader to keep the two independent copies in sync. This allows a stackup XML file to define named values that other attributes can reference, instead of repeating the same physical value in multiple places.

Keyhole/hole polygons are now split before CSXCAD extrusion, fixing incorrect geometry for layers with holes. This requires the `shapely` package, now a documented dependency.

## 12-Jul-2026
Added `calculate_Zij()` for multiport Z-parameter extraction (previously only available for 2-port).

## 19-Jun-2026
New `numThreads` workflow option to force the number of openEMS solver threads, instead of relying on automatic thread count detection. Two examples are provided in the `more_examples` folder.
