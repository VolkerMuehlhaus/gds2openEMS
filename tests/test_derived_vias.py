"""Vias on a derived layer (a stackup via layer that is computed, e.g. the vias of a drawn layer that end on a resistor
or a MIM capacitor plate, and the rest of them): via array merging, fill factors and the note about datatypes work as on
a drawn via layer.

    python -m pytest tests/test_derived_vias.py
"""
import os
import sys

import gdstk
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workflow"))
from gds2openEMS import util_gds_reader as gds_reader  # noqa: E402
from gds2openEMS import util_stackup_reader as stackup_reader  # noqa: E402

# Lower metal 50, plate 146 above it, upper metal 67. Vias are drawn on 66/44 only: VP are those on the plate, V4 the rest
STACKUP = '''<?xml version="1.0" encoding="UTF-8"?>
<Stackup schemaVersion="3.2">
  <Materials>
    <Material Name="Ox" Type="Dielectric" Permittivity="4" />
    <Material Name="Cu" Type="Conductor" Conductivity="5.8e7" />
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      <Dielectric Name="Box" Material="Ox" Zmin="0" Zmax="10" />
    </Dielectrics>
    <Layers>
      <Layer Name="M5" Type="conductor" Material="Cu" Layer="67" Zmin="3" Zmax="4" />
      <Layer Name="VP" Type="via" Material="Cu" Layer="900" Zmin="2.5" Zmax="3" />
      <Layer Name="Plate" Type="conductor" Material="Cu" Layer="@PLATE@" Zmin="2.2" Zmax="2.5" />
      <Layer Name="V4" Type="via" Material="Cu" Layer="901" Zmin="2" Zmax="3" />
      <Layer Name="M4" Type="conductor" Material="Cu" Layer="50" Zmin="1" Zmax="2" />@MORE@
    </Layers>
    <DerivedLayers>
      <DerivedLayer Name="VP" Layer="900" Operation="AND">
        <Operand Layer="66" Datatype="44" />
        <Operand Layer="@PLATE@" />
      </DerivedLayer>
      <DerivedLayer Name="V4" Layer="901" Operation="NOT">
        <Operand Layer="66" Datatype="44" />
        <Operand Layer="@PLATE@" />
      </DerivedLayer>@DERIVED@
    </DerivedLayers>
  </ELayers>
</Stackup>'''

ARRAY_FILL = 25 * 0.25 / 4.5 ** 2       # 5 x 5 vias of 0.5 at pitch 1.0, merged into 4.5 x 4.5
LEFT, RIGHT, FREE = 0, 5, 20            # x0 of the arrays: on two plates with a gap of 0.3 um, and next to them


def read(tmp_path, merge, plate="146", more="", derived="", fill_factor=None, purposes=(0,), vias=(66, 44), extra=()):
    lib = gdstk.Library()
    cell = lib.new_cell("top")
    for layer in (50, 67):
        cell.add(gdstk.rectangle((-2, -2), (30, 10), layer=layer))
    for x0, x1 in ((-0.1, 4.6), (4.9, 9.6)):                    # the two plates
        cell.add(gdstk.rectangle((x0, -0.1), (x1, 4.6), layer=146))
    for x0 in (LEFT, RIGHT, FREE):
        for i in range(5):
            for j in range(5):
                via = gdstk.rectangle((x0 + i, j), (x0 + i + 0.5, j + 0.5), layer=vias[0], datatype=vias[1])
                if fill_factor is not None:
                    via.set_gds_property(1, f"fill_factor={fill_factor:.4f}")
                cell.add(via)
    cell.add(*extra)
    lib.write_gds(str(tmp_path / "layout.gds"))
    text = STACKUP.replace("@PLATE@", plate).replace("@MORE@", more).replace("@DERIVED@", derived)
    (tmp_path / "stackup.xml").write_text(text, encoding="utf-8")
    _, _, metals = stackup_reader.read_substrate(str(tmp_path / "stackup.xml"))
    polygons = gds_reader.read_gds(str(tmp_path / "layout.gds"), metals.getlayernumbers(), list(purposes), metals,
                                   merge_polygon_size=merge)
    polygons.compute_via_fill_factors()
    return polygons


def shapes(polygons, layernum):
    """(xmin, xmax, ymin, ymax, fill factor) of each polygon of a layer"""
    return sorted((round(min(p.pts_x), 3), round(max(p.pts_x), 3), round(min(p.pts_y), 3), round(max(p.pts_y), 3),
                   round(p.fill_factor, 4)) for p in polygons.polygons if int(p.layernum) == layernum)


def merged(x0, fill_factor=ARRAY_FILL):
    return (x0, x0 + 4.5, 0, 4.5, round(fill_factor, 4))


def test_merged_and_not_across_the_plates(tmp_path):
    """One merged via per plate (the arrays are 0.5 um apart, merging reaches 0.6 um) and one for the other vias"""
    polygons = read(tmp_path, merge=0.6)
    assert shapes(polygons, 900) == [merged(LEFT), merged(RIGHT)]
    assert shapes(polygons, 901) == [merged(FREE)]


def test_unmerged_without_via_merging(tmp_path):
    polygons = read(tmp_path, merge=0)
    assert [len(shapes(polygons, n)) for n in (900, 901)] == [50, 25]
    assert all(p.fill_factor == 1.0 for p in polygons.polygons)
    assert not polygons.via_originals


@pytest.mark.parametrize("merge, count, fill_factor", [(0, 25, 0.3), (0.6, 1, 0.3 * ARRAY_FILL)])
def test_fill_factor_stored_on_the_drawn_vias(tmp_path, merge, count, fill_factor):
    """Vias merged before (gds_prepare_for_EM) keep their fill factor on the derived layers"""
    polygons = read(tmp_path, merge, fill_factor=0.3)
    for layernum, arrays in ((900, 2), (901, 1)):
        result = shapes(polygons, layernum)
        assert len(result) == count * arrays
        assert [s[4] for s in result] == pytest.approx([fill_factor] * len(result), abs=2e-4)


def test_drawn_via_layer_in_the_stackup_too(tmp_path):
    """The drawn vias are a stackup layer themselves, merged on their own: the derived ones are still made from the
    single vias, also through another derived layer, or they would be solid"""
    more = '''
      <Layer Name="V4drawn" Type="via" Material="Cu" Layer="66" Datatype="44" Zmin="2" Zmax="3" />
      <Layer Name="V4copy" Type="via" Material="Cu" Layer="903" Zmin="2" Zmax="3" />'''
    derived = '''
      <DerivedLayer Name="all" Layer="902" Operation="OR">
        <Operand Layer="66" Datatype="44" />
        <Operand Layer="77" />
      </DerivedLayer>
      <DerivedLayer Name="V4copy" Layer="903" Operation="NOT">
        <Operand Layer="902" />
        <Operand Layer="146" />
      </DerivedLayer>'''
    polygons = read(tmp_path, merge=0.6, more=more, derived=derived)
    assert shapes(polygons, 900) == [merged(LEFT), merged(RIGHT)]
    assert shapes(polygons, 901) == shapes(polygons, 903) == [merged(FREE)]


def test_plate_on_a_derived_layer(tmp_path):
    """The metal below the vias is a derived layer, too, defined after them: its shapes keep the arrays apart"""
    derived = '''
      <DerivedLayer Name="Plate" Layer="910" Operation="AND">
        <Operand Layer="146" />
        <Operand Layer="50" />
      </DerivedLayer>'''
    polygons = read(tmp_path, merge=0.6, plate="910", derived=derived)
    assert shapes(polygons, 900) == [merged(LEFT), merged(RIGHT)]


def test_operand_with_several_datatypes(tmp_path):
    """A plate drawn on two datatypes of the purpose list: both parts count (before: the last one only)"""
    extra = [gdstk.rectangle((FREE - 0.1, -0.1), (FREE + 4.6, 4.6), layer=146, datatype=5)]
    polygons = read(tmp_path, merge=0.6, purposes=(0, 5), extra=extra)
    assert shapes(polygons, 900) == [merged(LEFT), merged(RIGHT), merged(FREE)]
    assert shapes(polygons, 901) == []


def test_note_about_datatypes_not_read(tmp_path, capsys):
    """Vias drawn on a metal's layer number (sky130: 70/20 is metal 3, 70/44 via 3), used by a derived layer only,
    are read; other datatypes of that number are still reported"""
    text = STACKUP.replace('<Operand Layer="66" Datatype="44" />', '<Operand Layer="50" Datatype="44" />')
    (tmp_path / "stackup.xml").write_text(text.replace("@PLATE@", "146").replace("@MORE@", "").replace("@DERIVED@", ""))
    _, _, metals = stackup_reader.read_substrate(str(tmp_path / "stackup.xml"))
    for datatype, reported in ((44, False), (16, True)):
        lib = gdstk.Library()
        lib.new_cell("top").add(gdstk.rectangle((0, 0), (9, 9), layer=50),
                                gdstk.rectangle((1, 1), (2, 2), layer=50, datatype=datatype))
        lib.write_gds(str(tmp_path / "layout.gds"))
        gds_reader.read_gds(str(tmp_path / "layout.gds"), metals.getlayernumbers(), [0], metals)
        assert ("not read: 50/%d" % datatype in capsys.readouterr().out) == reported
