"""Tests for the size of in-plane ports in port_information.json, which deembed_openEMS.py reads.

Run: python -m pytest tests/test_port_length_sign.py
Needs the openEMS / CSXCAD Python bindings, numpy, scikit-rf and pytest. No openEMS run.
A port in -x or -y has its box reversed for the polarity. Its length and width must stay positive, else the
estimated port inductance is negative, and the de-embedding adds it instead of taking it out.
"""

import json
import os
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
pytest.importorskip("openEMS")
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))

from openEMS import openEMS  # noqa: E402

from gds2openEMS import gds_reader, simulation_setup, stackup_reader  # noqa: E402
from gds2openEMS import util_simulation_setup  # noqa: E402

WORKFLOW = os.path.join(HERE, "..", "workflow")
STACKUP = os.path.join(HERE, "..", "XML_stackup", "legacy", "SG13G2_nosub.xml")


def port_sizes(tmp_path, direction_of_port_2):
    """Builds the model of run_line_full2port.py (ports 1 in x, 2 in the given direction), returns its port records."""
    ports = simulation_setup.all_simulation_ports()
    ports.add_port(simulation_setup.simulation_port(portnumber=1, voltage=1, port_Z0=50, source_layernum=201,
                                                    target_layername='TopMetal2', direction='x'))
    ports.add_port(simulation_setup.simulation_port(portnumber=2, voltage=1, port_Z0=50, source_layernum=202,
                                                    target_layername='TopMetal2', direction=direction_of_port_2))
    materials_list, dielectrics_list, metals_list = stackup_reader.read_substrate(STACKUP)
    layernumbers = metals_list.getlayernumbers() + ports.portlayers
    allpolygons = gds_reader.read_gds(os.path.join(WORKFLOW, "line_simple.gds"), layernumbers, purposelist=[0],
                                      metals_list=metals_list, preprocess=True, merge_polygon_size=0)
    settings = {'unit': 1e-6, 'margin': 50, 'fstart': 20e9, 'fstop': 100e9, 'refined_cellsize': 1.5,
                'cells_per_wavelength': 20, 'simulation_ports': ports, 'materials_list': materials_list,
                'dielectrics_list': dielectrics_list, 'metals_list': metals_list, 'layernumbers': layernumbers,
                'allpolygons': allpolygons, 'sim_path': str(tmp_path), 'model_basename': 'line',
                'excite_portnumbers': [1]}
    FDTD = openEMS()
    FDTD.SetGaussExcite(60e9, 40e9)
    FDTD.SetBoundaryCond(['PML_8', 'PML_8', 'PML_8', 'PML_8', 'PEC', 'PML_8'])
    simulation_setup.setupSimulation(FDTD=FDTD, settings=settings)
    records = util_simulation_setup.all_port_information_struct['ports']
    return {r['portnumber']: (r['length'], r['width']) for r in records}


def test_a_port_in_minus_x_has_the_size_of_the_same_port_in_x(tmp_path):
    forward = port_sizes(tmp_path / "x", 'x')
    backward = port_sizes(tmp_path / "minus_x", '-x')
    assert backward[2] == forward[2]
    assert backward[2][0] > 0 and backward[2][1] > 0


def test_deembedding_takes_the_same_inductance_out_for_a_negative_size(tmp_path):
    """Models built before the fix have a negative length and width: they count as positive."""
    rf = pytest.importorskip("skrf")
    f = rf.Frequency(1, 100, 3, unit='GHz')
    line = rf.Network(frequency=f, s=np.tile(np.array([[0.1, 0.9], [0.9, 0.1]], complex), (3, 1, 1)), z0=50)
    results = []
    for sign in (1, -1):
        folder = tmp_path / f"sign_{sign}"
        folder.mkdir()
        line.write_touchstone(str(folder / "line"))
        info = {"name": "line", "unit": 1e-6, "ports": [
            {"portnumber": 1, "Z0": 50, "length": 15, "width": 9},
            {"portnumber": 2, "Z0": 50, "length": sign * 15, "width": sign * 9}]}
        (folder / "port_information.json").write_text(json.dumps(info))
        subprocess.run([sys.executable, os.path.join(HERE, "..", "scripts", "deembed_openEMS.py"), str(folder / "line.s2p")],
                       check=True, capture_output=True)
        results.append(rf.Network(str(folder / "line_deembedded.s2p")))
    assert np.allclose(results[0].s, results[1].s)
    assert not np.allclose(results[0].s, line.s), "the port inductance was taken out"
