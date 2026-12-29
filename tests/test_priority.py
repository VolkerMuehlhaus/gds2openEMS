"""Priority on <Dielectric> and <Layer> (stackup reader 1.11.0) as CSXCAD primitive priorities (csx_priorities()): the
higher Priority wins where volumes overlap, within dielectrics and within metals; metals always over dielectrics.
Without Priority the values used before: <Dielectric> 10, via 50, conductor 200. No openEMS run.

    python -m pytest tests/test_priority.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow"))
pytest.importorskip("CSXCAD")
from gds2openEMS import util_simulation_setup as setup  # noqa: E402
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402

STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="3.2">
  <Materials>
    <Material Name="Mold" Type="Dielectric" Permittivity="3.8" Color="a0a0f0" />
    <Material Name="Si" Type="Semiconductor" Permittivity="11.9" Conductivity="2" Color="01e0ff" />
    <Material Name="Cu" Type="Conductor" Conductivity="5.8e7" Color="ff8000" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="Mold" Material="Mold" Zmin="0" Zmax="50" {mold} />
      <Dielectric Name="Die" Material="Si" Zmin="0" Zmax="20" />
    </Dielectrics>
    <Layers>
      <Layer Name="M1" Type="conductor" Zmin="20" Zmax="21" Material="Cu" Layer="8" {m1} />
      <Layer Name="V1" Type="via" Zmin="21" Zmax="22" Material="Cu" Layer="19" {v1} />
      <Layer Name="M2" Type="conductor" Zmin="22" Zmax="23" Material="Cu" Layer="10" />
      <Layer Name="Cavity" Type="dielectric" Zmin="5" Zmax="15" Material="Mold" Layer="12" {cavity} />
      <Layer Name="GND" Type="sheet" Zmin="0" Zmax="0" Material="PEC" Layer="13" />
    </Layers>
  </ELayers>
</Stackup>'''


def priorities(tmp_path, mold="", m1="", v1="", cavity=""):
    path = tmp_path / "stackup.xml"
    path.write_text(STACKUP.format(mold=mold, m1=m1, v1=v1, cavity=cavity), encoding="utf-8")
    _, dielectrics, metals = stackup_reader.read_substrate(str(path))
    return setup.csx_priorities(dielectrics, metals)


def test_without_priority_the_values_from_before(tmp_path):
    by_name, sheet = priorities(tmp_path)
    assert by_name == {"Mold": 10, "Die": 10, "M1": 200, "V1": 50, "M2": 200, "Cavity": 11, "GND": 200}
    assert sheet == 200


def test_priority_orders_within_dielectrics_and_within_metals(tmp_path):
    by_name, sheet = priorities(tmp_path, mold='Priority="-1"', m1='Priority="1"', v1='Priority="1"',
                                cavity='Priority="-2"')
    # dielectrics: Cavity (-2) < Mold (-1) < Die (0); all below every metal
    assert by_name["Cavity"] < by_name["Mold"] < by_name["Die"] == 10
    # metals: M2 (0) < V1 (1, via) < M1 (1, conductor); the via with Priority 1 beats the conductor with 0
    assert by_name["M2"] == 200 < by_name["V1"] < by_name["M1"]
    assert max(by_name[n] for n in ("Cavity", "Mold", "Die")) < min(by_name[n] for n in ("M1", "V1", "M2"))
    # sheets stay over all volumes, the PEC bottom over everything
    assert sheet == by_name["GND"] == max(by_name[n] for n in ("M1", "V1", "M2")) < setup.CSX_PRIORITY_PEC_BOTTOM


def test_negative_metal_priority_stays_over_dielectrics(tmp_path):
    by_name, _ = priorities(tmp_path, mold='Priority="5"', m1='Priority="-3"')
    assert by_name["Mold"] > by_name["Die"]
    assert by_name["M1"] < by_name["V1"] == 50
    assert by_name["Mold"] < by_name["M1"]
