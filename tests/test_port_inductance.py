"""Tests for the estimated port inductance in scripts/deembed_openEMS.py.

Run: python -m pytest tests/test_port_inductance.py
Needs numpy and pytest. The script runs as soon as it is imported, so the function is taken out of its source.
"""

import ast
import math
import os

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "deembed_openEMS.py")
UNIT = 1e-6


def function_from_script(name):
    with open(SCRIPT, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    namespace = {"math": math}
    exec(compile(tree, SCRIPT, "exec"), namespace)
    return namespace[name]


flat_strip_inductance = function_from_script("flat_strip_inductance")


def strip_by_integration(length, width, n=20000):
    """The same inductance from its definition, uniform current in a strip without thickness: mu0 / (4 pi width^2) times
    the integral of 1/distance over all pairs of points. Along the strip in closed form, across it numerically."""
    edges = width * np.linspace(0, 1, n + 1)**3             # finer where the two filaments are close
    y = (edges[1:] + edges[:-1]) / 2
    pair = 2 * (length * np.arcsinh(length / y) - np.sqrt(length**2 + y**2) + y)
    return 1e-7 * UNIT * np.sum(2 * (width - y) * pair * np.diff(edges)) / width**2


@pytest.mark.parametrize("length, width", [(10, 1), (7.71, 12), (1, 1), (0.64, 4.96), (1, 20), (1.57, 81.1), (0.54, 122.8)])
def test_inductance_of_a_flat_strip(length, width):
    """narrow and wide ports. The formula used until December 2026 gave 5 pH for the last one, the strip has 0.003"""
    assert flat_strip_inductance(length, width, 0, UNIT) == pytest.approx(strip_by_integration(length, width), rel=2e-3)


def test_a_wider_port_has_less_inductance():
    values = [flat_strip_inductance(1, width, 0, UNIT) for width in (0.1, 1, 3, 10, 30, 100, 1000)]
    assert all(b < a for a, b in zip(values, values[1:])) and values[-1] > 0
    # long and narrow: the known limit 2e-7 l (ln(2 l / w) + 1/2)
    assert flat_strip_inductance(100, 1, 0, UNIT) == pytest.approx(2e-7 * 100e-6 * (np.log(200) + 0.5), rel=0.01)
