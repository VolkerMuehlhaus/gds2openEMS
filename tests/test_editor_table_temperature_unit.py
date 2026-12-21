# Temperature unit of thermal conductivity tables in the Stackup Editor (stackup format 4.0, gds2palace stackup
# reader 1.12.0): <Table TemperatureUnit="C"> has its points in degC, a table without it (or with "K") in kelvin.
#  - stackup_writer: TemperatureUnit checked, a format 4.0 feature; points sorted by temperature on save,
#  - Thermal Tables tab: a Temperature unit column, new tables in degC, the points header follows the selected
#    table, a new unit converts the points or keeps the numbers.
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

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from stackup_editor import stackup_writer  # noqa: E402
from stackup_editor import stackupEditor  # noqa: E402

STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="{schema}">
  <Variables><Variable Name="t_mid" Value="350" /></Variables>
  <Tables>
    <Table Name="k_old"><Point Temperature="400" Value="60" /><Point Temperature="298.15" Value="83" /></Table>
    <Table Name="k_new" TemperatureUnit="C"><Point Temperature="25" Value="83" /><Point Temperature="125" Value="62" /></Table>
  </Tables>
  <Materials>
    <Material Name="Si" Type="Semiconductor" Permittivity="11.9" ThermalConductivityTable="k_old" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics><Dielectric Name="Si" Material="Si" Thickness="10" /></Dielectrics>
    <Layers></Layers>
  </ELayers>
</Stackup>'''


def root_of(schema="4.0"):
    return ET.fromstring(STACKUP.format(schema=schema))


def table_el(root, name):
    return next(t for t in root.iter("Table") if t.get("Name") == name)


# ---------- stackup_writer ----------

def test_temperature_unit_is_a_format_40_feature():
    root = root_of()
    assert stackup_writer.validate_stackup(root) == []
    assert "table temperatures in degC" in stackup_writer.format_40_features_used(root)
    assert stackup_writer.required_schema_version(root) == "4.0"
    del table_el(root, "k_new").attrib["TemperatureUnit"]
    assert stackup_writer.format_40_features_used(root) == []


def test_invalid_temperature_unit():
    root = root_of()
    table_el(root, "k_new").set("TemperatureUnit", "F")
    assert any("invalid TemperatureUnit='F'" in e for e in stackup_writer.validate_stackup(root))


def test_points_are_sorted_on_save():
    # the points of k_old are 400, 298.15 in the file; one with an expression sorts by its value
    root = root_of()
    ET.SubElement(table_el(root, "k_old"), "Point", {"Temperature": "=t_mid", "Value": "70"})
    stackup_writer._sort_table_points_by_temperature(root)
    assert [p.get("Temperature") for p in table_el(root, "k_old").iter("Point")] == ["298.15", "=t_mid", "400"]


# ---------- Thermal Tables tab ----------

@pytest.fixture
def editor(tmp_path):
    QApplication.instance() or QApplication([])
    path = tmp_path / "stackup.xml"
    path.write_text(STACKUP.format(schema="4.0"), encoding="utf-8")
    window = stackupEditor.StackupEditorWindow(stackupEditor._StandaloneMainWindow(), initial_filename=str(path))
    yield window
    window.close()


def select_table(window, name):
    tables = window.tables_editor
    row = next(i for i, el in enumerate(tables.row_elements) if el.get("Name") == name)
    tables.table.selectRow(row)
    window._sync_points_editor_from_table_selection()
    return tables.row_elements[row]


def unit_cell(window, name):
    tables = window.tables_editor
    row = next(i for i, el in enumerate(tables.row_elements) if el.get("Name") == name)
    col = [a for a, _h, _k in stackupEditor.TABLE_COLUMNS].index("TemperatureUnit")
    return tables.table.cellWidget(row, col)


def test_unit_column_and_points_header(editor):
    assert unit_cell(editor, "k_old").currentText() == "K"
    assert unit_cell(editor, "k_new").currentText() == "\u00b0C"
    select_table(editor, "k_new")
    assert editor.points_editor.table.horizontalHeaderItem(0).text() == "Temperature (\u00b0C)"
    select_table(editor, "k_old")
    assert editor.points_editor.table.horizontalHeaderItem(0).text() == "Temperature (K)"


def test_a_new_table_is_in_celsius(editor):
    attrs = editor._default_table_attrs()
    assert attrs["TemperatureUnit"] == "C"


@pytest.mark.parametrize("unit, attribute", [("K", None), ("C", "C")])
def test_a_new_table_follows_the_temperature_unit_preference(editor, monkeypatch, unit, attribute):
    """Opened from setupEM or setupThermal: the window's temperature unit; kelvin is a table without the attribute."""
    monkeypatch.setattr(editor.MainWindow, "temperature_unit", lambda: unit, raising=False)
    assert editor._default_table_attrs().get("TemperatureUnit") == attribute


@pytest.mark.parametrize("answer", [QMessageBox.Yes,     # converted: the table keeps its meaning
                                    QMessageBox.No])     # the numbers stay, only the unit changes
def test_changing_the_unit(editor, monkeypatch, answer):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answer)
    table = select_table(editor, "k_old")
    editor.tables_editor._set_attr(table, "TemperatureUnit", "C")
    assert table.get("TemperatureUnit") == "C"
    assert "from K to \u00b0C" in asked[0]
    temperatures = [p.get("Temperature") for p in table.iter("Point")]
    if answer == QMessageBox.Yes:
        assert [float(t) for t in temperatures] == pytest.approx([400 - 273.15, 25])
        assert temperatures[1] == "25"
    else:
        assert temperatures == ["400", "298.15"]
    assert editor.points_editor.table.horizontalHeaderItem(0).text() == "Temperature (\u00b0C)"
    # back to kelvin: the attribute goes, as in files written before it existed
    editor.tables_editor._set_attr(table, "TemperatureUnit", "")
    assert "TemperatureUnit" not in table.attrib
    editor.undo()
    editor.undo()
    assert "TemperatureUnit" not in editor.tree.getroot().find("./Tables/Table").attrib


def test_expression_points_are_not_converted(editor, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    table = select_table(editor, "k_new")
    ET.SubElement(table, "Point", {"Temperature": "=t_mid", "Value": "70"})
    editor.tables_editor._set_attr(table, "TemperatureUnit", "")
    assert "A point with an \"=\" expression is not converted" in asked[0]
    assert [p.get("Temperature") for p in table.iter("Point")] == ["298.15", "398.15", "=t_mid"]
