"""Direction-dependent thermal conductivity in the stackup XML (ThermalConductivity.xy / .z and
ThermalConductivityTable.xy / .z): the reader part of the same tests in gds2palace (stackup reader 1.11.0).
openEMS doesn't use thermal values; the reader parses them so both readers accept the same files.

    python -m pytest tests/test_directional_thermal.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow"))
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402

TABLES = '''
  <Tables>
    <Table Name="k_lat"><Point Temperature="300" Value="200" /><Point Temperature="400" Value="150" /></Table>
    <Table Name="k_vert"><Point Temperature="250" Value="120" /><Point Temperature="350" Value="100" /></Table>
  </Tables>'''


def read_material(tmp_path, attributes, variables=''):
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="3.2">
  <Variables>{variables}</Variables>{TABLES}
  <Materials>
    <Material Name="M" Type="Dielectric" Permittivity="4" {attributes} />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics><Dielectric Name="D" Material="M" Thickness="10" /></Dielectrics>
    <Layers></Layers>
  </ELayers>
</Stackup>'''
    path = tmp_path / 'stackup.xml'
    path.write_text(xml, encoding='utf-8')
    materials, _, _ = stackup_reader.read_substrate(str(path))
    return materials.get_by_name('M')


def described(material):
    return [str(spec) for spec in material.thermal_xyz]


def test_plain_value_is_used_in_all_directions(tmp_path):
    m = read_material(tmp_path, 'ThermalConductivity="1.4"')
    assert described(m) == ['1.4', '1.4', '1.4']
    assert not m.thermal_is_directional()


def test_lateral_and_vertical_override_the_plain_value(tmp_path):
    m = read_material(tmp_path, 'ThermalConductivity="1.4" ThermalConductivity.z="0.3"')
    assert described(m) == ['1.4', '1.4', '0.3']
    m = read_material(tmp_path, 'ThermalConductivity.xy="0.9" ThermalConductivity.z="0.3"')
    assert described(m) == ['0.9', '0.9', '0.3']
    assert m.thermal_description() == 'xy 0.9, z 0.3'


def test_direction_beats_the_plain_table_and_the_other_way(tmp_path):
    m = read_material(tmp_path, 'ThermalConductivityTable="k_lat" ThermalConductivity.z="0.3"')
    assert described(m) == ['table k_lat', 'table k_lat', '0.3']
    m = read_material(tmp_path, 'ThermalConductivity="1.4" ThermalConductivityTable.z="k_vert"')
    assert m.thermal_xyz[2].table.name == 'k_vert'


def test_expressions_and_empty_attributes(tmp_path):
    m = read_material(tmp_path, 'ThermalConductivity="1.4" ThermalConductivity.z="=k_z * 2" ThermalConductivity.xy=""',
                      variables='<Variable Name="k_z" Value="0.15" />')
    assert described(m) == ['1.4', '1.4', '0.3']


@pytest.mark.parametrize('attributes', [
    'ThermalConductivity.z="1" ThermalConductivityTable.z="k_vert"',
    'ThermalConductivity.x="1"',
    'Permittivity.z="3"',
])
def test_unsupported_attributes_stop(tmp_path, attributes):
    with pytest.raises(SystemExit):
        read_material(tmp_path, attributes)
