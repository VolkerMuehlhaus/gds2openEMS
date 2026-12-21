"""Thermal-only layers (stackup reader 1.12.0, schemaVersion 4.0): a <Layer Type="thermal"> is meant for gds2palace's
Elmer thermal models. openEMS models leave it out, also when shapes are drawn on its GDS layer: read_substrate()
doesn't return it in metals_list. parse_substrate(), which the Stackup Editor uses, keeps it. The reader checks are
the same as in gds2palace.

    python -m pytest tests/test_thermal_only_layers.py
"""
import os
import sys
import xml.etree.ElementTree as ET

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", "workflow")
sys.path.insert(0, WORKFLOW)
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402

STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="4.0">
  <Materials>
    <Material Name="Oxide" Type="Dielectric" Permittivity="4.1" ThermalConductivity="1.1" />
    <Material Name="Cu" Type="Conductor" Conductivity="5.8e7" ThermalConductivity="400" />
    <Material Name="Poly" Type="Conductor" ThermalConductivity="{poly_k}" />
    <Material Name="Film" Type="Resistor" Rs="25" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="Oxide" Material="Oxide" Zmin="0" Zmax="50" />
    </Dielectrics>
    <Layers>
      <Layer Name="M_A" Type="conductor" Zmin="20" Zmax="21" Material="Cu" Layer="10" />
      <Layer Name="FILM" Type="sheet" Zmin="10" Zmax="10" Material="Film" Layer="11" />
      <Layer Name="FILM_BODY" Type="thermal" Zmin="10" Zmax="{body_zmax}" Material="Poly" Layer="11" />
      <Layer Name="HEAT_ONLY" Type="thermal" Zmin="25" Zmax="26" Material="Poly" Layer="14" />
    </Layers>
  </ELayers>
</Stackup>'''


def write_stackup(tmp_path, body_zmax="10.5", poly_k="20"):
    xml = tmp_path / "stackup.xml"
    xml.write_text(STACKUP.format(body_zmax=body_zmax, poly_k=poly_k), encoding="utf-8")
    return str(xml)


def test_read_substrate_leaves_thermal_layers_out(tmp_path):
    _, _, metals = stackup_reader.read_substrate(write_stackup(tmp_path))
    assert [m.name for m in metals.metals] == ["FILM", "M_A"]
    assert sorted(metals.getlayernumbers()) == [10, 11]
    assert metals.getbylayername("HEAT_ONLY") is None
    assert [m.name for m in metals.getallbylayernumber(11)] == ["FILM"]


def test_the_stackup_editor_still_sees_them(tmp_path):
    root = ET.parse(write_stackup(tmp_path)).getroot()
    _, _, metals = stackup_reader.parse_substrate(root)
    thermal = {m.name for m in metals.metals if m.is_thermal}
    assert thermal == {"FILM_BODY", "HEAT_ONLY"}
    assert all(m.is_metal for m in metals.metals if m.is_thermal)
    assert {m.name for m in metals.without_thermal_layers().metals} == {"FILM", "M_A"}


def test_schema_4_0_is_supported(tmp_path, capsys):
    stackup_reader.read_substrate(write_stackup(tmp_path))
    assert stackup_reader.SUPPORTED_SCHEMA_VERSION == "4.0"
    assert "newer" not in capsys.readouterr().out


@pytest.mark.parametrize("change", [{"body_zmax": "10"}, {"poly_k": "0"}])
def test_wrong_thermal_layer_stops(tmp_path, change):
    with pytest.raises(SystemExit):
        stackup_reader.read_substrate(write_stackup(tmp_path, **change))


def build_line(tmp_path, monkeypatch, stackup_file, settings_extra=None, keep_colors=False):
    """The via port line of workflow/run_line_viaport.py, as in test_full_xml.py, with the given stackup; returns
    the ContinuousStructure of the model file as text."""
    pytest.importorskip("openEMS")
    import numpy as np
    from openEMS import openEMS
    from gds2openEMS import gds_reader, simulation_setup
    monkeypatch.setattr(simulation_setup.os, "system", lambda command: 0)   # no AppCSXCAD window
    settings = {'preview_only': True, 'unit': 1e-6, 'margin': 50, 'fstart': 0, 'fstop': 110e9, 'numfreq': 11,
                'refined_cellsize': 1, 'cells_per_wavelength': 20, 'energy_limit': -40,
                'Boundaries': ['PEC', 'PEC', 'PEC', 'PEC', 'PMC', 'MUR']}
    settings.update(settings_extra or {})
    ports = simulation_setup.all_simulation_ports()
    for n, layer in ((1, 201), (2, 202)):
        ports.add_port(simulation_setup.simulation_port(portnumber=n, voltage=1, port_Z0=50, source_layernum=layer,
                                                        from_layername='Metal1', to_layername='TopMetal2',
                                                        direction='z'))
    materials, dielectrics, metals = stackup_reader.read_substrate(stackup_file)
    layers = metals.getlayernumbers() + ports.portlayers
    polygons = gds_reader.read_gds(os.path.join(WORKFLOW, "line_simple_viaport.gds"), layers, purposelist=[0],
                                   metals_list=metals)
    FDTD = openEMS(EndCriteria=np.exp(-40 / 10 * np.log(10)))
    FDTD.SetGaussExcite(55e9, 55e9)
    FDTD.SetBoundaryCond(settings['Boundaries'])
    settings.update({'simulation_ports': ports, 'materials_list': materials, 'dielectrics_list': dielectrics,
                     'metals_list': metals, 'layernumbers': layers, 'allpolygons': polygons,
                     'sim_path': str(tmp_path), 'model_basename': 'line', 'excite_portnumbers': [1]})
    simulation_setup.setupSimulation(FDTD=FDTD, settings=settings)
    excitation_path = simulation_setup.runSimulation(FDTD=FDTD, settings=settings)
    csx = ET.parse(os.path.join(excitation_path, 'line.xml')).getroot().find('ContinuousStructure')
    # CSXCAD gives a material without a Color attribute a random color
    for parent in csx.iter():
        for color in [child for child in parent if child.tag in ('FillColor', 'EdgeColor')]:
            parent.remove(color)
    return ET.tostring(csx, encoding="unicode")


def test_openems_model_is_the_same_with_a_thermal_layer_on_metal1(tmp_path, monkeypatch):
    """A thermal-only layer on Metal1's GDS layer, where the line is drawn: the model is the same as without it."""
    legacy = os.path.join(WORKFLOW, "..", "XML_stackup", "legacy", "SG13G2_nosub.xml")
    with open(legacy, encoding="utf-8") as f:
        text = f.read()
    thermal = (text.replace('schemaVersion="2.0"', 'schemaVersion="4.0"')
               .replace('</Materials>', '<Material Name="HeatBody" Type="Conductor" ThermalConductivity="100" />\n'
                                        '    </Materials>')
               .replace('</Layers>', '<Layer Name="HEAT_M1" Type="thermal" Zmin="1.0400" Zmax="3.0000" '
                                     'Material="HeatBody" Layer="8" />\n      </Layers>'))
    assert thermal.count("HEAT_M1") == 1 and thermal.count("HeatBody") == 2
    with_thermal = tmp_path / "with_thermal.xml"
    with_thermal.write_text(thermal, encoding="utf-8")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert build_line(tmp_path / "a", monkeypatch, str(with_thermal)) == build_line(tmp_path / "b", monkeypatch, legacy)


def test_the_stackup_editor_offers_the_type_and_writes_format_4_0(tmp_path):
    from stackup_editor import stackup_writer
    assert "thermal" in stackup_writer.VALID_LAYER_TYPES
    root = ET.fromstring(STACKUP.format(body_zmax="10.5", poly_k="20").replace('schemaVersion="4.0"', 'schemaVersion="3.1"'),
                         parser=stackup_writer._comment_preserving_parser())
    assert stackup_writer.required_schema_version(root) == "4.0"
    assert stackup_writer.validate_stackup(root) == []
    path = tmp_path / "out.xml"
    stackup_writer.save_stackup_tree(ET.ElementTree(root), str(path))
    text = path.read_text(encoding="utf-8")
    assert 'schemaVersion="4.0"' in text
    assert "Stackup format 4.0 features used (thermal-only layers) require gds2openEMS util_stackup_reader.py " \
           "version 1.12.0 or newer" in text


def test_the_stackup_editor_preview_marks_them(tmp_path):
    pytest.importorskip("PySide6")
    from stackup_editor import editor_common as engine
    materials, dielectrics, metals = stackup_reader.parse_substrate(ET.parse(write_stackup(tmp_path)).getroot())
    calls, entries = engine.compute_stackup_layout(
        materials, dielectrics, metals, 1020, 1290,
        dielectric_color_fn=lambda m: engine.epsilon_to_color(m.eps, 95),
        dielectric_label_fn=engine.default_stackup_dielectric_label,
        metal_label_fn=engine.default_stackup_metal_label,
        via_label_suffix_fn=lambda metal, material: "")
    assert engine.THERMAL_ONLY_MARK in [args[2] for method, args in calls if method == "drawText"]
    assert "Only in thermal models" in {e["key"]: e["tooltip"] for e in entries}["HEAT_ONLY"]


def legacy_with_coefficients(tmp_path, simulators=""):
    """SG13G2_nosub.xml with temperature coefficients on Metal1 (TC1 from the IHP process specification, as in
    gds2palace's more_examples/EM_temperature_coefficient)."""
    legacy = os.path.join(WORKFLOW, "..", "XML_stackup", "legacy", "SG13G2_nosub.xml")
    with open(legacy, encoding="utf-8") as f:
        text = f.read()
    old = 'Conductivity="21640000.0"'
    assert text.count(old) == 1
    text = (text.replace('schemaVersion="2.0"', f'schemaVersion="4.0" {simulators}')
            .replace(old, old + ' TC1="3.4e-3" TNom="26.85" TMin="-40" TMax="125"'))
    path = tmp_path / "tc.xml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def kappa_of(csx_text, material):
    root = ET.fromstring(csx_text)
    for element in root.iter("Material"):
        if element.get("Name") == material:
            return float(element.find("Property").get("Kappa").split(",")[0])
    raise AssertionError(material)


def test_openems_model_at_a_temperature(tmp_path, monkeypatch, capsys):
    stackup = legacy_with_coefficients(tmp_path)
    (tmp_path / "hot").mkdir()
    (tmp_path / "room").mkdir()
    hot = build_line(tmp_path / "hot", monkeypatch, stackup, {"temperature": 125})
    room = build_line(tmp_path / "room", monkeypatch, stackup)
    assert kappa_of(room, "Metal1") == pytest.approx(21640000.0, rel=1e-6)
    assert kappa_of(hot, "Metal1") == pytest.approx(21640000.0 / (1 + 3.4e-3 * (125 - 26.85)), rel=1e-6)
    assert kappa_of(hot, "TopMetal2") == kappa_of(room, "TopMetal2")
    assert "Temperature 125 degC" in capsys.readouterr().out


def test_openems_warns_for_a_stackup_of_other_simulators(tmp_path, monkeypatch, capsys):
    build_line(tmp_path, monkeypatch, legacy_with_coefficients(tmp_path, 'Simulators="FEM_EM FEM_thermal"'))
    assert "made for FEM (EM), FEM (thermal), not for FDTD models" in capsys.readouterr().out


def test_the_stackup_editor_writes_format_4_0_for_coefficients_and_simulators(tmp_path):
    from stackup_editor import stackup_writer
    text = STACKUP.format(body_zmax="10.5", poly_k="20").replace('schemaVersion="4.0"', 'schemaVersion="3.1" Simulators="FDTD"')
    text = text.replace('<Material Name="Film" Type="Resistor" Rs="25" />',
                        '<Material Name="Film" Type="Resistor" Rs="25" TC1="-1e-3" TNom="25" TMin="-40" TMax="125" />')
    root = ET.fromstring(text, parser=stackup_writer._comment_preserving_parser())
    path = tmp_path / "out.xml"
    stackup_writer.save_stackup_tree(ET.ElementTree(root), str(path))
    saved = path.read_text(encoding="utf-8")
    assert 'schemaVersion="4.0"' in saved
    assert "(thermal-only layers, temperature coefficients, Simulators) require gds2openEMS" in saved
