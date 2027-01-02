# gds2openEMS: FDTD simulation workflow for RFIC

The files provided here enable openEMS EM simulation with layouts
created for the IHP SG13G2 RFIC technology.

![Intro](./doc/png/gds2openEMS_banner.png)

# What's New

- **Warning for PML boundaries too close to the layout**, and much faster models with a loss tangent in a wide frequency band (0.13.1)
- **Loss tangent of dielectrics** (0.13.0): openEMS models include the `DielectricLossTangent` of the stackup file, so results change for stackups with a value above 0 (the bundled ones have none), see the [microstrip example](./more_examples/loss_tangent/README.md)
- **Stackup format 4.0** (0.12.0): layers for thermal models only are left out of openEMS models, and `settings['temperature']` builds a model at another temperature, with the temperature coefficients of metals and resistors, see [`XML_stackup_format.md`](./doc/XML_stackup_format.md)
- **More accurate S-parameters** (0.11.0): when all ports are simulated, the small reflections of the ports that are not excited are taken into account, and ports are found by their number, so the order in which a script adds them doesn't matter
- **Assemblies of dies** (0.10.0): a dielectric with a drawn outline has exactly that size, and dies that are not in the layout are left out of the model, see [`XML_stackup_format.md`](./doc/XML_stackup_format.md)
- **Fill factor of merged vias** (0.8.2): vias merged by gds_prepare_for_EM or setupEM keep their real conductance with `settings['fill_factor_correction']`
- **Stackup format 3.2** (0.8.1): Priority for overlapping volumes, datatype per layer, limits for stackup variables, also in the Stackup Editor
- **gdstk instead of gdspy** (0.8.0) for reading GDSII files
- **Model file for the openEMS command line** (0.7.1): `openEMS <model>.xml` runs a model without Python, e.g. on another computer
- **GPU engine and new CPU engine** of openEMS (0.7.1), chosen with `settings['engine']`, see [Running on the GPU](./doc/userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#running-on-the-gpu)
- **Ports with different reference impedances** give correct S-parameters (0.7.0)
- **Ports with several polygons**: separate polygons on one port layer form one port (0.6.7)
- **`convert2settings`** converts older model scripts to the `settings[]` syntax (October 2026)
- **Resonance estimation** (0.6.2): openEMS stops when the extrapolated S-parameters have converged
- **Stackup XML editor**: `stackupEditor` on the command line (October 2026)
- **Installed from PyPI** (`pip install gds2openEMS`), and models in the **`settings[]` syntax**, as in the gds2palace workflow; the older ways still work

See [CHANGES.md](./doc/CHANGES.md) for all changes and fixes.

# Documentation
An extensive User's Guide of this GDSII to openEMS workflow is available both as Markdown (renders directly on GitHub) and as PDF, generated from the same Markdown source with [`doc/pdf_build`](./doc/pdf_build/README.md):  
[Using openEMS with IHP SG13: Python Workflow User's Guide, Markdown](./doc/userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md)  
[Using openEMS with IHP SG13: Python Workflow User's Guide, PDF v3](./doc/Using_OpenEMS_Python_with_IHP_SG13G2_v3.pdf)

An overview of the EM solver ecosystem (tools and utilities) for IHP SG13 can be found here:  
https://github.com/IHP-GmbH/IHP-Open-PDK/tree/main/ihp-sg13g2/libs.doc/doc

# System requirements
This workflow is based on the Python interface of [openEMS](https://www.openems.de/), which runs on Linux, Windows and macOS.

openEMS and its Python modules (`openEMS`, `CSXCAD`) are not on PyPI. Install them first, then gds2openEMS **into the same Python environment**. In an environment without openEMS, `pip install gds2openEMS` stops with an error, because pip finds no `openEMS` and `CSXCAD` packages.

**Linux and macOS:** build openEMS from source with its Python modules. The build script creates a Python environment in the install folder, or uses the one that is active when you call it. From the openEMS documentation, [Install Python Extensions Automatically](https://docs.openems.de/en/latest/install/auto_install.html), which also lists the system packages needed:

```bash
git clone --recursive https://github.com/thliebig/openEMS-Project.git
cd openEMS-Project
./update_openEMS.sh ~/opt/openEMS --python
source ~/opt/openEMS/venv/bin/activate
pip install gds2openEMS
```

**Windows:** download the ready-made openEMS package and unzip it, e.g. to `C:\openEMS` ([Installing Ready-Made Packages](https://docs.openems.de/en/latest/install/package.html)). The package brings the Python modules as wheel files, each for one Python version (named in the file name, e.g. `cp313` for Python 3.13). In the Python environment you want to use ([Install Python Extensions Manually](https://docs.openems.de/en/latest/install/manual_install.html)):

```
python -m pip install numpy h5py matplotlib
python -m pip install --no-index --find-links C:\openEMS\python openEMS
setx CSXCAD_INSTALL_PATH "C:\openEMS"
pip install gds2openEMS
```

Open a new command prompt after `setx`. The GPU engine and other features newer than the latest openEMS release need openEMS built from source.

**Check** in that environment, before you look for errors anywhere else:

```
python -c "import CSXCAD, openEMS, gds2openEMS; print(gds2openEMS.__version__)"
```

`pip install gds2openEMS` also installs gdstk, shapely, numpy and PySide6 (gds2openEMS 0.7 and older used gdspy). The example scripts plot their results with matplotlib.

gds2openEMS is one of several tools for EM simulation of IHP SG13G2 layouts (KLayout plug-in, FEM workflow with a user interface, layout clean-up, result plots, circuit models). For an overview, see [Which tool for what](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2/blob/main/doc/toolchain_overview.md).

# Getting the code: pip package vs. local copy

There are two independent ways to get this workflow's code into your model script — pick one, they're interchangeable:

- The recommended new method is **`pip install gds2openEMS`**, using a PyPI package built directly from this repository's `workflow/modules/` folder. Your model script then does `from gds2openEMS import *` and needs no local copy of the workflow code. You can update the gds2openEMS module with `pip install gds2openEMS --upgrade`. All examples under `workflow/` use this type of module import.
- The traditional **local copy of `workflow/modules/`** means that you clone/download this repository and copy the `modules` folder next to your own model script, which then does `sys.path.insert(...)` + `from modules import *`.  
This is still fully supported, useful if you want to vendor a specific version, or edit the workflow code itself. `more_examples/local_modules_copy/` is a fully self-contained example written this way (its own `modules/` copy, GDSII layout, and XML stackup, no PyPI package needed).

This is a separate choice from the *coding style* below — you can mix either distribution method with either style. `more_examples/parameterized_XML_stackup/` shows both style options using the local-copy import, for example.

# Model configuration syntax: settings{} dict vs. loose variables

Model scripts can pass their configuration to `setupSimulation()`/`runSimulation()` two ways — again, pick one, the underlying functions accept both:

- The new, recommended method is to use a **`settings = {}` dictionary**, where every parameter/option is a key in one dict: (`settings['fstart'] = 0e9`, `settings['refined_cellsize'] = 1`, ...). This is then passed as `setupSimulation(FDTD=FDTD, settings=settings)`.  
This style is used in all `workflow/` examples now, and it's also what `gds2palace_ihp_sg13g2` (the sibling AWS Palace / Elmer FEM workflow) uses.  
As a bonus, `max_cellsize` is computed for you from `fstop`/`unit`/`cells_per_wavelength` instead of you having to compute this explicitely in your own model code.
- The traditional method was to create model code with **Loose top-level variables** (`fstart = 0e9`, `refined_cellsize = 1`, ...) that are passed individually and positionally. This original style is still fully supported, if you wish to use it. You can find an example for this in `more_examples/local_modules_copy/run_line_viaport.py`.

To convert a model from the loose-variable style to the `settings = {}` style, use the `convert2settings` tool that is installed with gds2openEMS: `convert2settings my_model.py` writes `my_model_settings.py` next to the original, and `convert2settings --gui my_model.py` shows both side by side first. See [Converting older models to the settings syntax](./doc/userguide_md_format/Using_OpenEMS_Python_with_IHP_SG13G2_v3.md#converting-older-models-to-the-settings-syntax) in the User's Guide.

# Automatic meshing
The default used in all models in this repository is to use **automatic meshing based on geometry**, which tries to detect edges and diagonal areas that need local refinement. Mesh lines that are too close (resulting in slow simulation) will be removed or merged automatically.

![plot](./doc/png/automatic_meshing.png)

# Minimum configuration
The screenshot below shows a minimum configuration for the traditional local-copy path: the XML technology stackup, the GDSII layout, one simulation model file (here named run_inductor_diffport.py) and the utility modules with all the “behind the scenes” code that you don’t need to modify.  

When using the new, recommended installation method with `pip install gds2openEMS` instead, the `modules` folder is NOT required, you just need the XML stackup, the GDSII layout, and your model script. The latest IHP stackup files from [XML_stackup/latest/IHP](XML_stackup/latest/IHP) are installed with the package: `utilities.get_stackup_path('SG13G2_FDTD_300um.xml')` returns the full path of one, and `utilities.get_stackup_path()` prints the folder and the available files.

![Minimum files](./doc/png/minimum_files.png)

# Stackup XML editor
`pip install gds2openEMS` also installs a graphical **Stackup XML Editor** (console command `stackupEditor`), for creating/editing the XML technology stackup file without hand-editing XML. It covers Variables, Materials, the Dielectric stack, drawn Layers, Reference-relative positioning, Derived Layers (boolean layer operations), and Thermal Tables, with a live cross-section preview, undo, and an "Import from ADS Momentum" option (`*.subst` + `materials.matdb`, or `*.ltd`). See [doc/XML_stackup_format.md](./doc/XML_stackup_format.md) for the underlying file format.

```bash
stackupEditor                      # start with a new, empty stackup
stackupEditor mystackup.xml        # open an existing stackup file
```

This is a standalone tool with no other gds2openEMS setup required. It is a separate, independently-maintained port of the equivalent editor in the sibling `gds2palace_ihp_sg13g2`/`setupEM` project (same UI, same XML schema, but reading/writing through this repo's own `util_stackup_reader.py` instead of gds2palace's) - the two are not shared code, so always use `stackupEditor` from this package's own installation (the venv where gds2openEMS is installed) to edit an openEMS stackup file, not setupEM's.

# Examples
For all models, the output directory contains the *.XML file for preview in the AppCSXCAD viewer. You can use this to inspect the model and preview the mesh that is generated by this model code.

## run_line_viaport
This model simulates a simple thru line, with via ports on both ends. Excitation is only from one side, the reverse path is "faked" for S2P export assuming symmetry. The EM stackup does not include the lossy substrate, because that is shielded by the ground layer anyway. 

![plot](./doc/png/run_line_viaport.png)

Note that the Metal1 ground plane is modelled and meshed explicitely. It is not recommended to use the bottom PEC boundary for this, because that is a lossless boundary and the Metal1 resistance would not show up in results.  

Also note that port size will lead to **parasitic inductance**. You can find a "quick & dirty" port parasitic removal approach in the script folder: `deembed_openEMS.py` which reads port geometry information created by gds2openEMS and then estimates the inductance that is "built into" each lumped port. This inductance is then removed per port, by cascading a negative inductance value. Note that this method is not exact, and not applicable for composite port configurations like the GSG port example. Take it with a grain of salt!

## run_line_GSG_complex
This model simulates a thru line with GSG pads on both ends. To properly simulate this, we use a composite port from two in-plane openEMS ports, one to each side from signal line to the ground pad. To drive the center conductor in-phase between these two ports, one is defined with opposite polarity. Both ports are in parallel, so each of then is defined with 2x the normal impedance.
The resulting S-parameters for each GSG port are calculated in the evaluation code section, combining the data from the "sub-ports" into one effective GSG port result on each end of the line.

In the model code, layout pre-processing is done to properly handle the cutouts (holes) in polygons. In the latest gds2openEMS code, that layout pre-processing is always active in the GDSII reader and does not need to be configured in your model code. 

![plot](./doc/png/run_line_gsg_complex.png)

## run_inductor_diffport
This model simulates an octagon inductor. There is only one in-plane port, placed between the inductor terminals. Results are valid for differential model of operation, and the code plots differential L and Q as well as numerical value for series L and series R at one extraction frequency. That extraction frequency is defined in the evaluation code section.

![plot](./doc/png/run_inductor_diffport.png)

## run_inductor_2port
This is the 2-port simulation of the same inductor as mentioned above. Here, two via ports are created down to an artifical common ground reference placed at the surface of the silicon. This ground polygon was added manually in the GDSII file, just like the port polygons.

The resulting S-parameters can be used for simulation, but you can also extract a narrowband lumped element pi model using the [pi-from-s2p](https://github.com/VolkerMuehlhaus/lumpedmodel/tree/main/pi_from_s2p) tool.

![plot](./doc/png/run_inductor_2port.png)

![plot](./doc/png/inductor_twoport_extrametal.png)

## run_dual_dipole
This is an example for antenna simulation, based on a design by IHP authors Klaus Schmalz et al: 
K. Schmalz, W. Ruoyu, J. Borngräber, W. Debski, W. Winkler , and C.Meliani, “245 GHz SiGe transmitter with integrated antenna and external PLL,” in IEEE IMS, 2013, pp. 1–3

An additional layer of air is added all around the drawn layout, and PML_8 absorbing boundaries are defined instead of the PEC metal box walls in most other models. To enable antenna pattern calculation, a NF2FF field sampling box is added to the model. The data evaluation code demonstrates various details of antenna pattern calculation as well as radiation efficiency etc.

![plot](./doc/png/run_dual_dipole.png)

![plot](./doc/png/dipole_pattern.png)

## run_rfcmim_2port_full
This is an example for MIM capacitor modelling, demonstrating features like via array merging.
The ultra thin MIM dielectric in the stackup is replaced by a thicker dielectric with larger permittivity, resulting in the same area capacitance. This is to prevent an ultra-small time step in simulation that would be required to resolve the ultra-thin MIM dielectric, slowing down simulation.

The resulting S-parameters can be used for simulation, but you can also extract a lumped element pi model using the [mim-from-s2p](https://github.com/VolkerMuehlhaus/lumpedmodel/tree/main/mim_from_s2p) tool.

![plot](./doc/png/run_rfcmim_2port_full.png)

## run_line_noGDSII
For all models listed above, polygons for layout and port shape are read from GDSII files. This model is different, it shows how rectangles and polygons can be added by code lines. This can be used in addition to GDSII layout, or instead of GDSII layout.

![plot](./doc/png/run_line_noGDSII.png)

# How to cite

If you use gds2openEMS in a publication, please cite it. The **Cite this repository** button on the GitHub repository page gives APA and BibTeX entries, generated from [CITATION.cff](./CITATION.cff).

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23918129.svg)](https://doi.org/10.5281/zenodo.23918129)

Each release of gds2openEMS is archived on Zenodo with its own DOI. The DOI above, 10.5281/zenodo.23918129, always resolves to the latest version; the record lists the DOIs of all versions, so you can cite the version you used.

Please also cite openEMS, as its authors [ask](https://github.com/thliebig/openEMS-Project/blob/master/doc-src/publications.rst). Both openEMS references are listed in CITATION.cff.

# License

This project is licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later) - see [LICENSE](./LICENSE) for the full text.
