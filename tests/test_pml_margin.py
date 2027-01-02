"""PML boundaries absorb in the outermost 8 mesh cells of a side: a warning if these reach into the layout, a note if
they are outside of the layout, but not all of them in air (issue #100). Models only, no openEMS run.

    python -m pytest tests/test_pml_margin.py
"""
import os
import re
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow"))
pytest.importorskip("openEMS")
from openEMS import openEMS  # noqa: E402
from gds2openEMS import util_gds_reader as gds_reader  # noqa: E402
from gds2openEMS import util_simulation_setup as setup  # noqa: E402
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402

STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="3.2">
  <Materials>
    <Material Name="Oxide" Type="Dielectric" Permittivity="4" />
    <Material Name="Air" Type="Dielectric" Permittivity="1" />
    <Material Name="Cu" Type="Conductor" Conductivity="5.8e7" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="Above" Material="Air" Thickness="{air}" />
      <Dielectric Name="Chip" Material="Oxide" Thickness="120" />
    </Dielectrics>
    <Layers>
      <Layer Name="GND" Type="conductor" Zmin="20" Zmax="25" Material="Cu" Layer="1" />
      <Layer Name="Trace" Type="conductor" Zmin="100" Zmax="105" Material="Cu" Layer="2" />
      <Layer Name="Unused" Type="conductor" Zmin="0" Zmax="5" Material="Cu" Layer="3" />
    </Layers>
  </ELayers>
</Stackup>'''
SIDES = ["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]


@pytest.fixture(autouse=True)
def notes_again(monkeypatch):
    monkeypatch.setattr(setup, "_printed_once", set())


def model(tmp_path, capsys, boundaries, air=500, positional=False, **settings):
    """({side: um} of the warning, {side: um} of the note, the lines, the mesh lines x, y, z)"""
    stackup = tmp_path / "stackup.xml"
    stackup.write_text(STACKUP.format(air=air), encoding="utf-8")
    materials, dielectrics, metals = stackup_reader.read_substrate(str(stackup))
    polygons = gds_reader.all_polygons_list()
    polygons.add_rectangle(x1=0, y1=-200, x2=1000, y2=200, layernum=1)
    polygons.add_rectangle(x1=0, y1=-50, x2=1000, y2=50, layernum=2)
    polygons.add_rectangle(x1=0, y1=-50, x2=1, y2=50, layernum=201, is_port=True)
    ports = setup.all_simulation_ports()
    ports.add_port(setup.simulation_port(portnumber=1, voltage=1, port_Z0=50, source_layernum=201,
                                         from_layername="GND", to_layername="Trace", direction="z"))
    values = dict(excite_portnumbers=[1], simulation_ports=ports, materials_list=materials,
                  dielectrics_list=dielectrics, metals_list=metals, allpolygons=polygons, refined_cellsize=25,
                  margin=100, unit=1e-6, fstart=1e9, fstop=40e9, max_cellsize=150, Boundaries=boundaries)
    values.update(settings)
    FDTD = openEMS()
    if positional:
        names = ("simulation_ports", "materials_list", "dielectrics_list", "metals_list", "allpolygons", "max_cellsize",
                 "refined_cellsize", "margin", "unit")
        given = [values[name] for name in names]
        setup.setupSimulation([1], given[0], FDTD, *given[1:], boundaries=boundaries)
    else:
        setup.setupSimulation(FDTD=FDTD, settings=values)
    lines = [line for line in capsys.readouterr().out.splitlines() if "PML" in line]
    grid = FDTD.GetCSX().GetGrid()

    def depths(start):
        found = [line for line in lines if line.startswith(start)]
        assert len(found) <= 1
        return {side: float(um) for side, um in re.findall(r"([xyz]m\w\w) \((.*?) um\)", "".join(found))}
    return depths("[WARNING]"), depths("Note"), lines, [np.sort(grid.GetLines(axis)) for axis in "xyz"]


@pytest.mark.parametrize("boundaries", [["PEC"]*6, ["MUR"]*6, ["PMC"]*6, [0, 1, 2, 0, 1, 2]])
def test_nothing_without_pml(tmp_path, capsys, boundaries):
    assert model(tmp_path, capsys, boundaries, margin=1)[2] == []


def test_warning_for_cells_in_the_layout(tmp_path, capsys):
    """the depth is that of the 8th mesh line, and only the sides with PML count"""
    warning, note, lines, (x, y, z) = model(tmp_path, capsys, ["PML_8", "PEC", "MUR", "PML_8", "PEC", "MUR"], margin=10)
    assert list(warning) == ["xmin", "ymax"] and note == {} and len(lines) == 1
    assert warning["xmin"] == pytest.approx(x[8] - 0, abs=0.06) and warning["xmin"] > 0
    assert warning["ymax"] == pytest.approx(200 - y[-9], abs=0.06) and warning["ymax"] > 0


def test_note_for_cells_in_the_dielectrics(tmp_path, capsys):
    warning, note, lines, (x, y, z) = model(tmp_path, capsys, ["PML_8", "PML_8", "PEC", "PEC", "PEC", "PEC"], margin=900)
    assert warning == {} and list(note) == ["xmin", "xmax"] and len(lines) == 1
    assert x[8] < 0 and note["xmin"] == pytest.approx(x[8] + 900, abs=0.06)
    assert note["xmax"] == pytest.approx(1900 - x[-9], abs=0.06)


def test_height_goes_by_the_layers_that_are_drawn(tmp_path, capsys):
    """zmin: GND at 20 um is the lowest drawn layer, zmax: little air in the stackup, Trace ends at 105 um"""
    warning, note, _, (x, y, z) = model(tmp_path, capsys, ["PEC"]*4 + ["PML_8", "PML_8"], air=5)
    depths = {"zmin": z[8] - 20, "zmax": 105 - z[-9]}
    assert min(depths.values()) > 0
    assert note == {} and warning == {side: pytest.approx(depth, abs=0.06) for side, depth in depths.items()}


def test_air_in_the_stackup_counts(tmp_path, capsys):
    assert model(tmp_path, capsys, ["PEC"]*5 + ["PML_8"], air=2000)[2] == []


@pytest.mark.parametrize("margin", [1, 100, 900])
@pytest.mark.parametrize("max_cellsize, refined_cellsize", [(150, 25), (40, 25), (333, 2)])
def test_the_recommended_air_is_enough(tmp_path, capsys, margin, max_cellsize, refined_cellsize):
    sizes = dict(margin=margin, max_cellsize=max_cellsize, refined_cellsize=refined_cellsize)
    lines = model(tmp_path, capsys, ["PML_8"]*6, air=5, **sizes)[2]
    values = {int(value) for value in re.findall(r"settings\['air_around'\] = (\d+) ", "".join(lines))}
    assert values == {8*max_cellsize}
    setup._printed_once.clear()
    assert model(tmp_path, capsys, ["PML_8"]*6, air=5, air_around=values.pop(), **sizes)[2] == []


def test_other_sizes_and_numbers(tmp_path, capsys):
    """openEMS also takes PML_<cells>, and 3 for PML_8"""
    by_name = model(tmp_path, capsys, ["PML_8", "PEC", "PEC", "PEC", "PEC", "PEC"], margin=10)[0]
    setup._printed_once.clear()
    assert model(tmp_path, capsys, [3, 0, 0, 0, 0, 0], margin=10)[0] == by_name
    setup._printed_once.clear()
    warning, _, _, (x, _, _) = model(tmp_path, capsys, ["PML_12", "PEC", "PEC", "PEC", "PEC", "PEC"], margin=10)
    assert warning == {"xmin": pytest.approx(x[12], abs=0.06)} and warning["xmin"] > by_name["xmin"]


def test_printed_once_for_all_ports_and_without_settings(tmp_path, capsys):
    warning = model(tmp_path, capsys, ["PML_8"]*6, margin=10)[0]
    assert warning
    assert model(tmp_path, capsys, ["PML_8"]*6, margin=10)[2] == []            # the next port
    setup._printed_once.clear()
    assert model(tmp_path, capsys, ["PML_8"]*6, margin=10, positional=True)[0] == warning
    setup._printed_once.clear()
    assert model(tmp_path, capsys, None, margin=10, positional=True)[2] == []  # an older script


def test_run_openems_passes_boundaries_and_air(tmp_path, monkeypatch):
    passed = []
    monkeypatch.setattr(setup, "setupSimulation", lambda *args, **options: passed.append(
        (options["boundaries"], options["air_around"])) or sys.exit())
    ports = setup.all_simulation_ports()
    ports.add_port(setup.simulation_port(1, 1, 50, 201, target_layername="Trace", direction="x"))
    materials = type("Materials", (), {"eps_max": 4})()
    boundaries = ["PML_8"]*4 + ["PEC", "MUR"]
    with pytest.raises(SystemExit):
        setup.runOpenEMS([1], dict(margin=1, air_around=300, fstart=1e9, fstop=2e9, energy_limit=-40, refined_cellsize=1, sim_path="",
                                   cells_per_wavelength=10, Boundaries=boundaries, simulation_ports=ports, model_basename="",
                                   materials_list=materials, dielectrics_list=None, metals_list=None, allpolygons=None))
    assert passed == [(boundaries, 300)]
