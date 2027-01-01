# Temperature coefficients and Simulators in the Stackup Editor (stackup format 4.0, gds2palace stackup reader
# 1.12.0):
#  - stackup_writer: TC1/TC2/TNom/TMin/TMax checked like the reader does,
#  - Materials tab: one "Temp. Coeff." summary column with a "..." button and TemperatureCoefficientsDialog,
#    gray and empty for dielectric and semiconductor materials,
#  - File Description tab: Simulators checkboxes,
#  - conversion to the legacy format removes the 4.0 items.
#
# The Stackup Editor tests of setupEM, for this repository's copy of the editor (stackup_editor/).
#
# Run from the repo root:   python -m pytest tests

import os
import sys
import xml.etree.ElementTree as ET

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from stackup_editor import stackup_writer  # noqa: E402
from stackup_editor import stackupEditor  # noqa: E402

# Metal1 values as in gds2palace's example (IHP process specification): TC1 3.4e-3 1/K at 26.85 degC, -40..125 degC
STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="{schema}"{simulators}>
  <Materials>
    <Material Name="SiO2" Type="Dielectric" Permittivity="4.1" ThermalConductivity="1.4" />
    <Material Name="Si" Type="Semiconductor" Permittivity="11.9" Conductivity="2" />
    <Material Name="Metal1" Type="Conductor" Conductivity="2.17e7" {metal1} />
    <Material Name="RS" Type="Resistor" Rs="10" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="SiO2" Material="SiO2" Thickness="10" />
      <Dielectric Name="Si" Material="Si" Thickness="200" />
    </Dielectrics>
    <Layers>
      <Layer Name="Metal1" Type="conductor" Zmin="1" Zmax="1.4" Material="Metal1" Layer="8" />
      <Layer Name="R" Type="sheet" Zmin="2" Zmax="2" Material="RS" Layer="5" />
      <Layer Name="HEAT_R" Type="thermal" Zmin="2" Zmax="2.2" Material="SiO2" Layer="5" />
    </Layers>
  </ELayers>
</Stackup>'''

TC = 'TC1="3.4e-3" TNom="26.85" TMin="-40" TMax="125"'


def root_of(metal1, schema="4.0", simulators=""):
    return ET.fromstring(STACKUP.format(metal1=metal1, schema=schema, simulators=simulators))


# ---------- stackup_writer ----------

def test_valid_temperature_coefficients():
    assert stackup_writer.validate_stackup(root_of(TC)) == []
    assert stackup_writer.format_40_features_used(root_of(TC)) == ["thermal-only layers", "temperature coefficients"]
    assert stackup_writer.required_schema_version(root_of(TC)) == "4.0"
    # an "=" expression needs a declared Variable
    errors = stackup_writer.validate_stackup(root_of('TC1="=tc" TNom="26.85" TMin="-40" TMax="125"'))
    assert any("invalid TC1" in e for e in errors), errors


@pytest.mark.parametrize('metal1, message', [
    ('TC1="abc" TNom="26.85" TMin="-40" TMax="125"', "invalid TC1"),
    ('TNom="26.85" TMin="-40" TMax="125"', "without TC1 or TC2"),
    ('TC1="3.4e-3" TNom="26.85"', "missing: TMin, TMax"),
    ('TC1="3.4e-3" TNom="26.85" TMin="125" TMax="-40"', "TMin < TMax"),
    ('TC1="3.4e-3" TNom="200" TMin="-40" TMax="125"', "TNom between them"),
    ('TC1="-0.1" TNom="26.85" TMin="-40" TMax="125"', "resistance of 0 or below at 125"),
])
def test_invalid_temperature_coefficients(metal1, message):
    errors = stackup_writer.validate_stackup(root_of(metal1))
    assert any(message in e for e in errors), errors


def test_temperature_coefficients_only_on_conductor_and_resistor():
    root = root_of("")
    next(el for el in root.iter("Material") if el.get("Name") == "SiO2").attrib.update(
        {"TC1": "1e-3", "TNom": "25", "TMin": "0", "TMax": "100"})
    assert any("Conductor and Resistor materials only" in e for e in stackup_writer.validate_stackup(root))


# ---------- Stackup Editor ----------

@pytest.fixture
def editor(tmp_path, request):
    QApplication.instance() or QApplication([])
    metal1, simulators = request.param
    path = tmp_path / "stackup.xml"
    path.write_text(STACKUP.format(metal1=metal1, schema="4.0", simulators=simulators), encoding="utf-8")
    window = stackupEditor.StackupEditorWindow(stackupEditor._StandaloneMainWindow(), initial_filename=str(path))
    yield window
    window.close()


def material_row(window, name):
    return next(i for i, el in enumerate(window.materials_editor.row_elements) if el.get("Name") == name)


def material(window, name):
    return window.materials_editor.row_elements[material_row(window, name)]


def tc_item(window, name):
    col = next(i for i, (a, _h, _k) in enumerate(stackupEditor.MATERIAL_COLUMNS) if a == "TemperatureCoefficients")
    return window.materials_editor.table.item(material_row(window, name), col)


@pytest.mark.parametrize("editor", [(TC, "")], indirect=True)
def test_summary_column(editor):
    item = tc_item(editor, "Metal1")
    assert item.text() == "TC1 3.4e-3"
    assert not item.flags() & stackupEditor.Qt.ItemIsEditable
    assert "TNom 26.85 \u00b0C, valid from -40 to 125 \u00b0C" in item.toolTip()
    assert editor.materials_editor._has_dialog_button(material_row(editor, "Metal1"), "TemperatureCoefficients")
    # a resistor without coefficients: empty, with a button
    assert tc_item(editor, "RS").text() == ""
    assert editor.materials_editor._has_dialog_button(material_row(editor, "RS"), "TemperatureCoefficients")
    # dielectric and semiconductor: gray, no button
    for name in ("SiO2", "Si"):
        item = tc_item(editor, name)
        assert item.text() == "" and item.background().color() == stackupEditor.ElementTableEditor._GRAY
        assert not editor.materials_editor._has_dialog_button(material_row(editor, name), "TemperatureCoefficients")


@pytest.mark.parametrize("editor", [("", "")], indirect=True)
def test_dialog_writes_coefficients_and_undo(editor, monkeypatch):
    def run(dialog):
        dialog.fields["TC1"].setText("3.4e-3")
        assert "missing: TNom, TMin, TMax" in dialog.problem_label.text()
        dialog.fields["TNom"].setText("26.85")
        dialog.fields["TMin"].setText("-40")
        dialog.fields["TMax"].setText("125")
        assert dialog.problems() == []
        return QDialog.Accepted

    monkeypatch.setattr(stackupEditor.TemperatureCoefficientsDialog, "exec", run)
    # the column's own dialog, through the dispatch the "..." button and a double-click use
    editor.materials_editor._open_directional_dialog(material_row(editor, "Metal1"), "TemperatureCoefficients")
    metal1 = material(editor, "Metal1")
    assert {a: metal1.get(a) for a in stackup_writer.TEMPERATURE_COEFFICIENT_ATTRIBUTES} == {
        "TC1": "3.4e-3", "TC2": None, "TNom": "26.85", "TMin": "-40", "TMax": "125"}
    assert tc_item(editor, "Metal1").text() == "TC1 3.4e-3"
    assert stackup_writer.validate_stackup(editor.tree.getroot()) == []

    editor.undo()
    assert "TC1" not in material(editor, "Metal1").attrib


@pytest.mark.parametrize("editor", [(TC, "")], indirect=True)
def test_dialog_clears_coefficients(editor, monkeypatch):
    def run(dialog):
        for field in dialog.fields.values():
            field.setText("")
        return QDialog.Accepted

    monkeypatch.setattr(stackupEditor.TemperatureCoefficientsDialog, "exec", run)
    editor._edit_material_dialog(material(editor, "Metal1"), "TemperatureCoefficients")
    assert not any(a in material(editor, "Metal1").attrib for a in stackup_writer.TEMPERATURE_COEFFICIENT_ATTRIBUTES)
    assert tc_item(editor, "Metal1").text() == ""


@pytest.mark.parametrize("editor", [(TC, "")], indirect=True)
def test_thermal_columns_keep_their_dialog(editor, monkeypatch):
    opened = []
    monkeypatch.setattr(editor, "_edit_thermal_directions", lambda element, attr=None: opened.append(element))
    editor.materials_editor._open_directional_dialog(material_row(editor, "SiO2"), "ThermalConductivity")
    assert [el.get("Name") for el in opened] == ["SiO2"]


@pytest.mark.parametrize("editor", [(TC, "")], indirect=True)
def test_type_change_to_dielectric_drops_coefficients(editor):
    metal1 = material(editor, "Metal1")
    editor.materials_editor._set_attr(metal1, "Type", "Dielectric")
    editor.materials_editor.reload()
    assert not any(a in material(editor, "Metal1").attrib for a in stackup_writer.TEMPERATURE_COEFFICIENT_ATTRIBUTES)


@pytest.mark.parametrize("editor", [("", ' Simulators="FEM_EM fem_thermal"')], indirect=True)
def test_simulator_checkboxes(editor):
    boxes = editor.simulator_checkboxes
    assert {n: box.text() for n, box in boxes.items()} == {
        "FDTD": "FDTD", "FEM_EM": "FEM (EM)", "MOM": "MoM", "FEM_thermal": "FEM (thermal)"}
    assert [n for n, box in boxes.items() if box.isChecked()] == ["FEM_EM", "FEM_thermal"]
    root = editor.tree.getroot()
    boxes["FDTD"].setChecked(True)
    assert root.get("Simulators") == "FDTD FEM_EM FEM_thermal"
    boxes["MOM"].setChecked(True)
    assert root.get("Simulators") == "FDTD FEM_EM MOM FEM_thermal"
    boxes["MOM"].setChecked(False)
    boxes["FEM_EM"].setChecked(False)
    boxes["FEM_thermal"].setChecked(False)
    assert root.get("Simulators") == "FDTD"
    boxes["FDTD"].setChecked(False)
    assert "Simulators" not in root.attrib
    editor.undo()
    assert editor.tree.getroot().get("Simulators") == "FDTD"
    assert editor.simulator_checkboxes["FDTD"].isChecked()


@pytest.mark.parametrize("editor", [("", ' Simulators="FEM_EM future_kind"')], indirect=True)
def test_simulator_checkboxes_keep_unknown_names(editor):
    assert editor.simulator_checkboxes["FEM_EM"].isChecked()
    editor.simulator_checkboxes["FDTD"].setChecked(True)
    assert editor.tree.getroot().get("Simulators") == "FDTD FEM_EM future_kind"


@pytest.mark.parametrize("editor", [(TC, ' Simulators="FEM_EM"')], indirect=True)
def test_legacy_conversion_removes_format_40_items(editor):
    editor._convert_to_legacy_format()
    root = editor.tree.getroot()
    assert root.get("schemaVersion") == "2.0" and "Simulators" not in root.attrib
    assert not any(a in el.attrib for el in root.iter("Material") for a in stackup_writer.TEMPERATURE_COEFFICIENT_ATTRIBUTES)
    assert [el.get("Name") for el in root.iter("Layer")] == ["Metal1", "R"]
    assert not stackup_writer.format_40_features_used(root)
