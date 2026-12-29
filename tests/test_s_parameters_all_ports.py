"""Tests for S-parameters from the waves of all ports (utilities.calculate_Sij).

Run: python -m pytest tests/test_s_parameters_all_ports.py
Needs the openEMS / CSXCAD Python bindings, numpy and pytest. No openEMS run: the signal files of the ports are written
from a network with known S-parameters, whose ports reflect a little when they are not excited, as lumped ports do.
"""

import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
pytest.importorskip("openEMS")
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))

from CSXCAD import ContinuousStructure  # noqa: E402
from openEMS.ports import LumpedPort  # noqa: E402

from gds2openEMS import util_utilities as utilities  # noqa: E402
from gds2openEMS.util_simulation_setup import MultiElementPort, all_simulation_ports, simulation_port  # noqa: E402

F = np.array([1e9, 20e9, 50e9])
S = np.array([[0.2, 0.7, 0.1], [0.7, -0.1, 0.3], [0.1, 0.3, 0.4]])
PORT_REFLECTION = 0.05      # what comes back from a port that is not excited


def simulation_ports(impedances=(50.0, 50.0, 50.0), order=(1, 2, 3), elements=1):
    CSX = ContinuousStructure()
    ports = all_simulation_ports()
    for number in order:
        z0 = impedances[number - 1]
        port = simulation_port(number, 1, z0, 200 + number)
        parts = [LumpedPort(CSX, number, z0 * elements, [0, 0, 0], [1, 1, 1], 'z', 0,
                            **({'PortNamePrefix': f'e{k + 1}_'} if elements > 1 else {})) for k in range(elements)]
        port.set_CSXport(parts[0] if elements == 1 else MultiElementPort(parts, z0))
        ports.add_port(port)
    return ports


def write_results(folder, excited, impedances=(50.0, 50.0, 50.0), elements=1, step=1e-13):
    """The signal files of the simulation that excites one port."""
    t = np.arange(400) * step
    pulse = np.exp(-((t - 8e-12) / 2e-12) ** 2)
    drive = np.zeros(len(S))
    drive[excited - 1] = 1.0
    # into the network: what the port sends, and what it reflects of the wave that comes out
    a = np.linalg.solve(np.eye(len(S)) - PORT_REFLECTION * S, drive)
    b = S @ a
    path = os.path.join(folder, f'sub-{excited}')
    os.makedirs(path, exist_ok=True)
    for n, z0 in enumerate(impedances):
        u, i = (a[n] + b[n]) * z0 ** 0.5 * pulse, (a[n] - b[n]) / z0 ** 0.5 * pulse
        for k in range(elements):
            prefix = f'e{k + 1}_' if elements > 1 else ''
            for name, values in (('ut', u), ('it', i / elements)):
                np.savetxt(os.path.join(path, f'{prefix}port_{name}_{n + 1}'), np.column_stack((t, values)),
                           header='t/s\tvalue', comments='% ')


@pytest.mark.parametrize("impedances, order, elements", [((50.0, 50.0, 50.0), (1, 2, 3), 1),
                                                         ((50.0, 25.0, 100.0), (3, 1, 2), 1),
                                                         ((50.0, 50.0, 50.0), (1, 2, 3), 2)])
def test_waves_that_come_back_from_the_other_ports_are_taken_into_account(tmp_path, impedances, order, elements):
    for excited in (1, 2, 3):
        write_results(tmp_path, excited, impedances, elements)
    ports = simulation_ports(impedances, order, elements)
    for i in (1, 2, 3):
        for j in (1, 2, 3):
            assert np.allclose(utilities.calculate_Sij(i, j, F, str(tmp_path), ports), S[i - 1, j - 1], atol=1e-9)


def test_the_port_objects_have_the_results_of_the_excited_port(tmp_path):
    """Scripts read uf_tot or if_tot of a port after calculate_Sij()."""
    for excited in (1, 2, 3):
        write_results(tmp_path, excited)
    ports = simulation_ports()
    utilities.calculate_Sij(2, 1, F, str(tmp_path), ports)
    port = ports.get_port_by_number(1).CSXport
    after = port.uf_tot
    port.CalcPort(os.path.join(str(tmp_path), 'sub-1'), F, 50.0)
    assert np.array_equal(after, port.uf_tot)


def b_over_a(i, j):
    a = np.linalg.solve(np.eye(len(S)) - PORT_REFLECTION * S, np.eye(len(S))[j - 1])
    return (S @ a)[i - 1] / a[j - 1]


def test_without_a_simulation_for_every_port_the_others_are_taken_as_perfect_loads(tmp_path):
    write_results(tmp_path, 1)
    ports = simulation_ports()
    assert np.allclose(utilities.calculate_Sij(1, 1, F, str(tmp_path), ports), b_over_a(1, 1))
    assert np.allclose(utilities.calculate_Sij(2, 1, F, str(tmp_path), ports), b_over_a(2, 1))
    assert utilities.calculate_Sij(1, 2, F, str(tmp_path), ports) is None


def test_results_of_an_earlier_model_in_the_folder_of_a_port_are_not_mixed_in(tmp_path):
    write_results(tmp_path, 1)
    write_results(tmp_path, 2)
    write_results(tmp_path, 3, step=1.1e-13)
    assert np.allclose(utilities.calculate_Sij(1, 1, F, str(tmp_path), simulation_ports()), b_over_a(1, 1))


def test_new_results_replace_the_ones_in_memory(tmp_path):
    for excited in (1, 2, 3):
        write_results(tmp_path, excited)
    ports = simulation_ports()
    utilities.calculate_Sij(1, 1, F, str(tmp_path), ports)
    for excited in (1, 2, 3):
        write_results(tmp_path, excited, step=0.5e-13)
    assert np.allclose(utilities.calculate_Sij(1, 1, F, str(tmp_path), ports), S[0, 0], atol=1e-9)
    assert np.allclose(utilities.calculate_Sij(1, 1, F[:2], str(tmp_path), ports), S[0, 0], atol=1e-9)
