"""Dielectric loss tangent: DielectricLossTangent > 0 in the stackup is included as Debye terms that are fitted to
Permittivity and loss tangent over fstart..fstop. Models only, no openEMS run.

    python -m pytest tests/test_loss_tangent.py
"""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow"))
pytest.importorskip("openEMS")
from openEMS import openEMS  # noqa: E402
from gds2openEMS import util_gds_reader as gds_reader  # noqa: E402
from gds2openEMS import util_simulation_setup as setup  # noqa: E402
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402
from gds2openEMS.util_debye_fit import fit_wideband_debye  # noqa: E402

STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="3.2">
  <Materials>
    <Material Name="FR4" Type="Dielectric" Permittivity="4.3" DielectricLossTangent="{fr4}" Conductivity="0.001" />
    <Material Name="Mold" Type="Dielectric" Permittivity="3.8" DielectricLossTangent="{mold}" />
    <Material Name="Air" Type="Dielectric" Permittivity="1" />
    <Material Name="Cu" Type="Conductor" Conductivity="5.8e7" DielectricLossTangent="{cu}" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="Above" Material="Air" Thickness="500" />
      <Dielectric Name="Board" Material="FR4" Thickness="100" />
    </Dielectrics>
    <Layers>
      <Layer Name="GND" Type="conductor" Zmin="0" Zmax="5" Material="Cu" Layer="1" />
      <Layer Name="Trace" Type="conductor" Zmin="100" Zmax="105" Material="Cu" Layer="2" />
      <Layer Name="Drop" Type="dielectric" Zmin="105" Zmax="150" Material="Mold" Layer="3" />
    </Layers>
  </ELayers>
</Stackup>'''


@pytest.fixture(autouse=True)
def notes_again(monkeypatch):
    monkeypatch.setattr(setup, "_printed_once", set())


def model(tmp_path, fr4=0.02, mold=0.01, cu=0, drop=True, **settings):
    """The materials of the model, as openEMS gets them: {name: XML element}, and the text of the whole model."""
    stackup = tmp_path / "stackup.xml"
    stackup.write_text(STACKUP.format(fr4=fr4, mold=mold, cu=cu), encoding="utf-8")
    materials, dielectrics, metals = stackup_reader.read_substrate(str(stackup))
    polygons = gds_reader.all_polygons_list()
    polygons.add_rectangle(x1=0, y1=-200, x2=1000, y2=200, layernum=1)
    polygons.add_rectangle(x1=0, y1=-50, x2=1000, y2=50, layernum=2)
    if drop:
        polygons.add_rectangle(x1=300, y1=-100, x2=700, y2=100, layernum=3)
    polygons.add_rectangle(x1=0, y1=-50, x2=1, y2=50, layernum=201, is_port=True)
    ports = setup.all_simulation_ports()
    ports.add_port(setup.simulation_port(portnumber=1, voltage=1, port_Z0=50, source_layernum=201,
                                         from_layername="GND", to_layername="Trace", direction="z"))
    values = dict(excite_portnumbers=[1], simulation_ports=ports, materials_list=materials,
                  dielectrics_list=dielectrics, metals_list=metals, allpolygons=polygons, refined_cellsize=25,
                  margin=100, unit=1e-6, fstart=1e9, fstop=40e9, cells_per_wavelength=20)
    values.update(settings)
    FDTD = openEMS()
    setup.setupSimulation(FDTD=FDTD, settings={k: v for k, v in values.items() if v is not None})
    path = tmp_path / "model.xml"
    FDTD.GetCSX().Write2XML(str(path))
    text = re.sub(r'<(Fill|Edge)Color [^>]*>', '', path.read_text())      # CSXCAD picks the display colors at random
    root = ET.fromstring(text)
    return {p.get("Name"): p for p in root.find(".//Properties")}, text


def permittivity(material, f):
    """Complex permittivity of a DebyeMaterial element, without its conductivity."""
    prop = material.find("Property")
    first = lambda text: float(text.split(",")[0])
    eps = first(prop.get("Epsilon")) + 0j
    for i in range(1, 100):
        if prop.get(f"EpsilonDelta_{i}") is None:
            break
        eps = eps + first(prop.get(f"EpsilonDelta_{i}")) / (1 + 2j * np.pi * f * first(prop.get(f"EpsilonRelaxTime_{i}")))
    return eps


@pytest.mark.parametrize("eps_r, tand, fstart, fstop, limit", [
    (4.3, 0.02, 1e9, 4e9, 1.2), (3.38, 0.0027, 0, 110e9, 2.5), (4.1, 0.001, 0, 350e9, 2.5), (4.2, 0.02, 0, 40e9, 3.7),
    (4.1, 0.01, 1e9, 350e9, 4)])
def test_fit_is_centered_on_the_stackup_values(eps_r, tand, fstart, fstop, limit):
    eps_inf, poles = fit_wideband_debye(eps_r, tand, fstart, fstop)
    f = np.logspace(np.log10(fstart or fstop / 100), np.log10(fstop), 300)
    eps = eps_inf + sum(d / (1 + 2j * np.pi * f * t) for d, t in poles)
    real, loss = 100 * (eps.real / eps_r - 1), 100 * (-eps.imag / eps.real / tand - 1)
    assert abs(real).max() < limit and abs(loss).max() < limit
    # the first version of the fit was always above the permittivity and below the loss tangent
    assert abs(real.max() + real.min()) < 0.2 * limit and real.min() < 0 < real.max()
    assert eps_inf >= 1 and all(d > 0 and t > 0 for d, t in poles)


@pytest.mark.parametrize("fstart", [90e9, 50e9, 10e9, 1e9, 0.25e9, 10e6, 1, 0])
def test_never_more_than_four_terms(fstart):
    """The 'cpu' and 'gpu' engines of openEMS are fast up to 4 terms."""
    _, poles = fit_wideband_debye(4.1, 0.01, fstart, 100e9)
    assert 1 <= len(poles) <= 4


def test_upper_part_of_a_very_wide_band():
    """4 terms can't cover it all: fstop / 400 and above is right, below the loss tangent falls."""
    eps_inf, poles = fit_wideband_debye(4.1, 0.01, 10e6, 100e9)
    f = np.append(np.logspace(np.log10(0.25e9), 11, 300), 10e6)
    eps = eps_inf + sum(d / (1 + 2j * np.pi * f * t) for d, t in poles)
    loss = -eps.imag / eps.real / 0.01
    assert abs(loss[:-1] - 1).max() < 0.05 and loss[-1] < 0.2


def test_plain_materials_without_loss_tangent_in_the_model(tmp_path, capsys):
    _, text = model(tmp_path, fr4=0, drop=False)          # Mold has one, but nothing is drawn on its layer
    assert "DebyeMaterial" not in text
    assert "Loss tangent" not in capsys.readouterr().out


def test_included_with_one_log_line(tmp_path, capsys):
    materials, _ = model(tmp_path)
    assert "Loss tangent included: FR4, Mold." in capsys.readouterr().out
    model(tmp_path)
    assert "Loss tangent" not in capsys.readouterr().out, "once per model, not per excitation"
    assert {name for name, m in materials.items() if m.tag == "DebyeMaterial"} == {"Board", "Mold"}
    f = np.logspace(9, np.log10(40e9), 50)
    for name, eps_r, tand in (("Board", 4.3, 0.02), ("Mold", 3.8, 0.01)):
        eps = permittivity(materials[name], f)
        assert eps.real == pytest.approx(eps_r, rel=0.03)
        assert -eps.imag / eps.real == pytest.approx(tand, rel=0.04)
    assert float(materials["Board"].find("Property").get("Kappa").split(",")[0]) == pytest.approx(0.001)


def test_priorities_and_volumes_stay(tmp_path):
    def volumes(materials):
        return {name: [ET.tostring(p) for p in m.find("Primitives")] for name, m in materials.items()
                if m.find("Primitives") is not None}
    assert volumes(model(tmp_path, fr4=0, mold=0)[0]) == volumes(model(tmp_path)[0])


def test_metals_never_get_debye_terms(tmp_path, capsys):
    materials, _ = model(tmp_path, fr4=0, mold=0, cu=0.01)
    assert materials["Cu"].tag == "Material" and "Loss tangent" not in capsys.readouterr().out


def test_frequency_range_needed(tmp_path):
    with pytest.raises(ValueError, match="fstart.*fstop"):
        model(tmp_path, fstop=None, max_cellsize=100)
    with pytest.raises(ValueError, match="fstart < fstop"):
        model(tmp_path, fstart=50e9)
    model(tmp_path, fr4=0, mold=0, fstop=None, max_cellsize=100)      # nothing to fit


@pytest.mark.parametrize("call", ["runOpenEMS", "positional"])
def test_older_ways_to_call_pass_the_frequency_range(tmp_path, monkeypatch, call):
    values = {}
    original = setup.setupSimulation
    monkeypatch.setattr(setup, "setupSimulation",
                        lambda FDTD, settings: (values.update(settings), original(FDTD=FDTD, settings=settings)))
    model(tmp_path)                             # to collect the settings
    monkeypatch.undo()

    class Built(Exception):
        pass

    def stop(excitation, FDTD, *args, **kwargs):
        raise Built(FDTD)
    if call == "runOpenEMS":
        monkeypatch.setattr(setup, "runSimulation", stop)
        values.update(energy_limit=-40, Boundaries=["PEC"] * 6, sim_path=str(tmp_path), model_basename="x")
        with pytest.raises(Built) as built:
            setup.runOpenEMS([1], values)
        FDTD = built.value.args[0]
    else:
        FDTD = openEMS()
        setup.setupSimulation([1], values["simulation_ports"], FDTD, values["materials_list"],
                              values["dielectrics_list"], values["metals_list"], values["allpolygons"], 500, 25, 100,
                              1e-6, fstart=1e9, fstop=40e9)
    FDTD.GetCSX().Write2XML(str(tmp_path / "older.xml"))
    assert (tmp_path / "older.xml").read_text().count("<DebyeMaterial") == 2


def test_scipy_only_loaded_for_a_fit():
    workflow = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow")
    code = "import sys; from gds2openEMS import util_debye_fit; sys.exit('scipy.optimize' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], env=dict(os.environ, PYTHONPATH=workflow)).returncode == 0
