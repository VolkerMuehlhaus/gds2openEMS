"""Remove the ports and feed lines from the openEMS result of a MIM capacitor and write results/<name>_deembedded.s2p.

Usage: python calibrate.py, with the same capacitor name and options as for mim_openems.py (which runs first)

Method: double delay. From two lines of length L and 2 L with the same port: T_L^-1 T_2L T_L^-1 contains only the two ports,
back to back. Each port is a shunt admittance and a series impedance. Without the ports, the line of length L gives the feed
line, scaled to its length. All matrices are ABCD matrices, one for each frequency. Needs numpy and scikit-rf, not openEMS."""
import os
import numpy as np
import skrf as rf
from mim_openems import arguments, here

LENGTHS = {'rfcmim': (80, 35), 'cmim_2u3': (20, 10)}       # um: calibration line L, feed line from port to capacitor
inv = np.linalg.inv


def load(name):                                            # without the point at 0 Hz
    d = np.load(os.path.join(here, 'output', name + '.npz'))
    return d['f'][1:], rf.s2a(d['S'][1:], 50), float(d['seconds'])


def swap(T):                                               # the same network seen from the other side
    return inv(T) * np.array([[1, -1], [-1, 1]])


def port_and_feed(capacitor, metal, tag):
    """ABCD matrix of one port with its feed line, from the two calibration lines"""
    line, feed = LENGTHS[capacitor]
    (_, T1, _), (_, T2, _) = (load(f'{capacitor}_line_{metal}_{length}_{tag}') for length in ('L', '2L'))
    M = T1 @ inv(T2) @ T1                                  # inverse of port + mirrored port
    Z, half = M[:, 0, 1] / 2, M[:, 1, 0] / 2
    Y = half
    for _ in range(20):
        Y = half - Y * Z * Y
    port = np.empty_like(T1)                               # shunt Y, then series Z
    port[:, 0, 0], port[:, 0, 1], port[:, 1, 0], port[:, 1, 1] = 1, Z, Y, 1 + Y * Z
    w, V = np.linalg.eig(inv(port) @ T1 @ inv(swap(port)))
    return port @ V @ (np.exp(np.log(w) * feed / line)[..., None] * inv(V))


def calibrated(capacitor, tag):
    f, T, _ = load(f'{capacitor}_{tag}')
    T = inv(port_and_feed(capacitor, 'TopMetal1', tag)) @ T @ inv(swap(port_and_feed(capacitor, 'Metal5', tag)))
    s = rf.a2s(T, 50)
    return rf.Network(f=f, f_unit='Hz', s=(s + s.swapaxes(1, 2)) / 2, z0=50, name=f'{capacitor}_{tag}_deembedded')


def series_element(n):
    """series C (fF) and series R (ohm) of the pi circuit"""
    z = -1 / n.y[:, 1, 0]
    return -1e15 / (2 * np.pi * n.f * z.imag), z.real


def c_without_inductance(n, fmax=30e9):
    """C (fF) and L (pH) of the series element: X = w L - 1 / (w C), fitted from 1 GHz to fmax"""
    k = (n.f >= 1e9) & (n.f <= fmax)
    w, X = 2 * np.pi * n.f[k], (-1 / n.y[k, 1, 0]).imag
    L, S = np.linalg.lstsq(np.c_[w * 1e-12, -1e12 / w] / abs(X)[:, None], np.sign(X), rcond=None)[0]
    return 1e3 / S, L


if __name__ == '__main__':
    a = arguments(__doc__)
    n = calibrated(a.capacitor, a.tag)
    os.makedirs(os.path.join(here, 'results'), exist_ok=True)
    n.write_touchstone(dir=os.path.join(here, 'results'), format_spec_A='{:.9g}', format_spec_B='{:.9g}')
    C, R = series_element(n)
    print(f'{n.name}: C {c_without_inductance(n)[0]:.4g} fF, R ' + ', '.join(f'{R[np.argmin(abs(n.f - x))]:.3f} ohm at {x / 1e9:g} GHz' for x in (5.4e9, 10e9, 18e9)))
