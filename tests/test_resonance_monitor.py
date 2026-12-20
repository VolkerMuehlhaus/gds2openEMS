"""Tests for what the resonance estimation reads while openEMS is running (util_resonance_estimation.Monitor).

Run: python -m pytest tests/test_resonance_monitor.py
Needs numpy and pytest. No openEMS run: the test writes the files that openEMS writes.
"""

import json
import os
import sys
import time

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
pytest.importorskip("openEMS")
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))

from gds2openEMS import util_resonance_estimation as estimation  # noqa: E402

T = np.arange(4000) * 2.5e-14
PULSE = np.exp(-((T - 30e-12) / 8e-12) ** 2)
SIGNALS = ("port_ut_1", "port_it_1")


def write(folder, names, x, t):
    for name in names:
        np.savetxt(os.path.join(folder, name), np.column_stack((t, x)), header="t/s\tvalue", comments="% ")


@pytest.fixture
def model(tmp_path):
    (tmp_path / "port_information.json").write_text(json.dumps({"ports": [{"portnumber": 1, "Z0": 50}]}))
    (tmp_path / "sub-1").mkdir()
    return tmp_path


def test_the_excitation_is_read_when_it_is_complete(model, monkeypatch):
    """openEMS writes the excitation before the first timestep, and the monitor may look while it is being written. A
    part of it looked like a pulse that is over."""
    seen = []
    monkeypatch.setattr(estimation, "CHECK_INTERVAL", 0.05)
    monkeypatch.setattr(estimation, "convergence_check",
                        lambda sig, n, te, e, *_: (seen.append(len(te)), (False, 1.0, None))[1])
    folder = str(model / "sub-1")
    write(folder, ["et"], PULSE[:1000], T[:1000])
    monitor = estimation.Monitor(object(), str(model), folder, [1])
    monitor.start()
    time.sleep(0.4)
    write(folder, ["et"], PULSE, T)
    write(folder, SIGNALS, PULSE[::50], T[::50])
    for _ in range(100):
        if seen:
            break
        time.sleep(0.05)
    monitor.finish()
    assert monitor.error is None and seen and set(seen) == {len(T)}


def test_signals_of_an_earlier_run_are_removed(model):
    folder = model / "sub-1"
    write(str(folder), ("et", "ht", *SIGNALS, "e2_port_ut_1"), PULSE, T)
    for name in ("simulation_model.hash", "model.xml", "notes_port_ut_1.txt"):
        (folder / name).write_text("x")
    estimation.remove_results(str(folder))
    assert sorted(os.listdir(folder)) == ["model.xml", "notes_port_ut_1.txt"]
