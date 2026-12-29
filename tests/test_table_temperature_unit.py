"""Temperature unit of thermal conductivity tables (stackup reader 1.12.0, schemaVersion 4.0): <Table
TemperatureUnit="C"> has its points in degC, a table without it (or with "K") in kelvin. openEMS doesn't use the
tables; the reader reads them the same way as gds2palace's, so a stackup file reads alike in both.

    python -m pytest tests/test_table_temperature_unit.py
"""
import os
import sys
import xml.etree.ElementTree as ET

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402


def table(attributes, points):
    return stackup_reader.thermal_table(ET.fromstring(f'<Table Name="k" {attributes}>{points}</Table>'))


def test_kelvin_without_unit():
    t = table('', '<Point Temperature="400" Value="60" /><Point Temperature="298.15" Value="83" />')
    assert t.temperature_unit == "K" and t.points == [(298.15, 83.0), (400.0, 60.0)]


def test_celsius_converted_to_kelvin():
    t = table('TemperatureUnit="C"', '<Point Temperature="25" Value="83" /><Point Temperature="126.85" Value="60" />')
    assert t.temperature_unit == "C"
    assert [T for T, _ in t.points] == pytest.approx([298.15, 400.0])


def test_unknown_unit_stops(capsys):
    with pytest.raises(SystemExit):
        table('TemperatureUnit="F"', '<Point Temperature="25" Value="83" />')
    assert 'TemperatureUnit="F"' in capsys.readouterr().out


def test_the_attribute_is_known():
    root = ET.fromstring('<Stackup schemaVersion="4.0"><Tables><Table Name="k" TemperatureUnit="C" /></Tables></Stackup>')
    assert not any("TemperatureUnit" in m for m in stackup_reader.find_unknown_names(root))
