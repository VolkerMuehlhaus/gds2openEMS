"""Tests for port numbers: ports are found by their number, in whatever order a script adds them.

Run: python -m pytest tests/test_port_numbers.py
Needs the openEMS / CSXCAD Python bindings (util_simulation_setup imports them), numpy and pytest. No openEMS run.
"""

import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
pytest.importorskip("openEMS")
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))

from gds2openEMS import simulation_setup, utilities  # noqa: E402

# waves at port 1 and port 2 when port 1 or port 2 is excited: {excited port: {port: (incident, reflected)}}
WAVES = {1: {1: (1.0, 0.1), 2: (0.0, 0.8)}, 2: {1: (0.0, 0.7), 2: (1.0, 0.3)}}


class FakePort:
    """The CSXCAD port of one port: gives the waves of the excitation whose folder is read."""

    U_filenames = I_filenames = ()
    u_data = SimpleNamespace(ui_time=[np.array([0.0, 1e-13])])

    def __init__(self, number):
        self.number = number

    def CalcPort(self, path, f, Z0):
        excited = int(os.path.basename(os.path.normpath(path)).split("-")[1])
        incident, reflected = WAVES[excited][self.number]
        self.uf_inc, self.uf_ref = np.full(len(f), incident), np.full(len(f), reflected)


def ports(*numbers):
    found = simulation_setup.all_simulation_ports()
    for number in numbers:
        port = simulation_setup.simulation_port(portnumber=number, voltage=1, port_Z0=50, source_layernum=200 + number,
                                                from_layername="Metal1", to_layername="TopMetal2", direction="z")
        port.set_CSXport(FakePort(number))
        found.add_port(port)
    return found


@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
def test_s_parameters_do_not_depend_on_the_order_of_the_ports(tmp_path, order):
    for number in order:
        (tmp_path / f"sub-{number}").mkdir()
    f = np.array([1e9, 2e9])
    S = [[utilities.calculate_Sij(i, j, f, str(tmp_path), ports(*order))[0] for j in (1, 2)] for i in (1, 2)]
    assert np.allclose(S, [[0.1, 0.7], [0.8, 0.3]])


def test_a_port_is_found_by_its_number():
    assert ports(3, 1).get_port_by_number(3).portnumber == 3
    with pytest.raises(ValueError, match="There is no port 2. Port numbers of this model: 3, 1"):
        ports(3, 1).get_port_by_number(2)


@pytest.mark.parametrize("numbers, right", [((1,), True), ((1, 2), True), ((2, 1), True), ((1, 3), False),
                                            ((2, 3), False), ((1, 1), False), ((0, 1), False)])
def test_numbers_for_a_touchstone_file(numbers, right):
    assert (ports(*numbers).check_port_numbers() is None) == right


def test_runopenems_stops_before_the_simulation(tmp_path, capsys, monkeypatch):
    module = sys.modules[simulation_setup.__name__]
    monkeypatch.setattr(module, "openEMS", lambda **options: pytest.fail("the model was built"))
    settings = dict(fstart=0, fstop=1e9, margin=10, energy_limit=-40, refined_cellsize=1, cells_per_wavelength=20,
                    Boundaries=["PEC"] * 6, simulation_ports=ports(1, 3), materials_list=None, dielectrics_list=None,
                    metals_list=None, allpolygons=None, sim_path=str(tmp_path), model_basename="line")
    with pytest.raises(SystemExit) as end:
        simulation_setup.runOpenEMS([[1], [3]], settings)
    assert end.value.code == 1
    assert "The ports must be numbered 1 to 2" in capsys.readouterr().out


@pytest.mark.parametrize("no_gui", [True, False])
def test_runopenems_passes_no_gui(tmp_path, monkeypatch, no_gui):
    """settings['no_gui'] reaches runSimulation(), which then opens no AppCSXCAD window."""
    module = sys.modules[simulation_setup.__name__]
    calls = []

    class FakeFDTD:
        def __init__(self, **options):
            pass

        def SetGaussExcite(self, *args):
            pass

        def SetBoundaryCond(self, *args):
            pass

    monkeypatch.setattr(module, "openEMS", FakeFDTD)
    monkeypatch.setattr(module, "setupSimulation", lambda *args, **options: None)
    monkeypatch.setattr(module, "runSimulation", lambda *args, **options: calls.append(options.get("no_gui")))
    monkeypatch.setattr(utilities, "calculate_Sij", lambda i, j, f, *args: np.zeros(len(f)))
    monkeypatch.setattr(utilities, "write_snp", lambda *args, **options: None)
    settings = dict(fstart=0, fstop=1e9, margin=10, energy_limit=-40, refined_cellsize=1, cells_per_wavelength=20,
                    Boundaries=["PEC"] * 6, simulation_ports=ports(1, 2), materials_list=SimpleNamespace(eps_max=1),
                    dielectrics_list=None, metals_list=None, allpolygons=None, sim_path=str(tmp_path),
                    model_basename="line", numfreq=3, no_gui=no_gui)
    simulation_setup.runOpenEMS([[1], [2]], settings)
    assert calls == [no_gui, no_gui]
