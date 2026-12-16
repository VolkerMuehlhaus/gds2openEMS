"""openEMS model of a MIM capacitor and of its four calibration lines. See README.md in this folder.

Usage: python mim_openems.py [rfcmim | cmim_2u3] [options]      python mim_openems.py --help shows the options
Then:  python calibrate.py with the same name and options      (removes the ports and feed lines, writes results/*.s2p)"""
import argparse, os, time
import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
STACKUPS = {'shipped': 'SG13G2_FDTD_300um.xml',              # copy of the stackup that comes with gds2openEMS
            'modified': 'SG13G2_FDTD_modified.xml',          # MIM plate as resistive sheet, Vmim vias as separate layer
            '40nm': 'SG13G2_FDTD_MIM_40nm_check.xml'}        # real dielectric thickness, only for the check in this study


def arguments(doc):
    p = argparse.ArgumentParser(description=doc.split('\n')[0], formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument('capacitor', nargs='?', default='rfcmim', choices=('rfcmim', 'cmim_2u3'), help='large or small capacitor')
    p.add_argument('--cell', type=float, default=0.25, help='refined_cellsize in um')
    p.add_argument('--stackup', default='shipped', choices=STACKUPS)
    p.add_argument('--energy', type=float, default=-100, help='energy_limit in dB')
    p.add_argument('--no-resonance', action='store_true', help='without resonance estimation: run until energy_limit is reached')
    p.add_argument('--engine', default='gpu', help="settings['engine'], e.g. gpu or multithreaded")
    p.add_argument('--mesh-only', action='store_true', help='only print the size of the mesh')
    a = p.parse_args()
    a.tag = f'{a.stackup}_{round(1000 * a.cell)}nm' + (f'_{-a.energy:.0f}dB' if a.no_resonance else '')
    return a


def simulate(a, part):
    """part: 'cap', or a calibration line such as 'line_Metal5_2L'"""
    from openEMS import openEMS
    from gds2openEMS import stackup_reader, gds_reader, simulation_setup, utilities
    name = a.capacitor if part == 'cap' else f'{a.capacitor}_{part}'
    metal1, metal2 = ('TopMetal1', 'Metal5') if part == 'cap' else (part.split('_')[1],) * 2
    excitations = [[1], [2]] if part == 'cap' else [[1]]             # the lines are symmetric, so one port is enough
    model_basename = f'{name}_{a.tag}'
    os.chdir(here)
    sim_path = utilities.create_sim_path(here, model_basename)       # output/<model>_data

    settings = {}
    settings['unit'] = 1e-6
    settings['margin'] = 20                                          # um
    settings['fstart'] = 0
    settings['fstop'] = 100e9
    settings['numfreq'] = 1001
    settings['refined_cellsize'] = a.cell                            # um, cells at metal edges
    settings['cells_per_wavelength'] = 20
    settings['energy_limit'] = a.energy                              # dB
    settings['resonance_estimation'] = not a.no_resonance            # stop openEMS when the extrapolated result has converged
    settings['Boundaries'] = ['PEC'] * 6
    settings['merge_polygon_size'] = 2.0                             # um, via arrays become one block
    settings['fill_factor_correction'] = True                        # with the conductivity of the real via area
    settings['engine'] = a.engine
    settings['no_gui'] = True
    settings['preview_only'] = False

    # via ports from the Metal1 ground to the feed lines
    ports = simulation_setup.all_simulation_ports()
    for number, layer, metal in ((1, 201, metal1), (2, 202, metal2)):
        ports.add_port(simulation_setup.simulation_port(portnumber=number, voltage=1, port_Z0=50, source_layernum=layer,
                                                        from_layername='Metal1', to_layername=metal, direction='z'))

    materials_list, dielectrics_list, metals_list = stackup_reader.read_substrate(os.path.join(here, STACKUPS[a.stackup]))
    layernumbers = metals_list.getlayernumbers()
    layernumbers.extend(ports.portlayers)
    allpolygons = gds_reader.read_gds(os.path.join(here, ('rfcmim_boxwall' if name == 'rfcmim' else name) + '.gds'), layernumbers,
                                      purposelist=[0], metals_list=metals_list, merge_polygon_size=settings['merge_polygon_size'])

    FDTD = openEMS(EndCriteria=10 ** (settings['energy_limit'] / 10), NrTS=20000000)
    FDTD.SetGaussExcite(settings['fstop'] / 2, settings['fstop'] / 2)
    FDTD.SetBoundaryCond(settings['Boundaries'])
    settings.update(simulation_ports=ports, materials_list=materials_list, dielectrics_list=dielectrics_list,
                    metals_list=metals_list, layernumbers=layernumbers, allpolygons=allpolygons,
                    sim_path=sim_path, model_basename=model_basename)
    start = time.time()
    for excite in excitations:
        settings['excite_portnumbers'] = excite
        simulation_setup.setupSimulation(FDTD=FDTD, settings=settings)
        x, y, z = (np.array(FDTD.GetCSX().GetGrid().GetLines(d)) for d in 'xyz')
        if a.mesh_only:
            print(f'{name}: {len(x)} x {len(y)} x {len(z)} lines, {(len(x) - 1) * (len(y) - 1) * (len(z) - 1) / 1e3:.0f} k cells, '
                  f'smallest cell {np.diff(x).min():.3f} x {np.diff(y).min():.3f} x {np.diff(z).min():.3f} um')
            return x, y, z
        simulation_setup.runSimulation(FDTD=FDTD, settings=settings)
    seconds = time.time() - start
    print(f'{model_basename}: TOTAL TIME {seconds:.0f} s', flush=True)

    f = np.linspace(settings['fstart'], settings['fstop'], settings['numfreq'])
    S = np.empty((len(f), 2, 2), complex)
    for i in (1, 2):
        for [j] in excitations:
            S[:, i - 1, j - 1] = utilities.calculate_Sij(i, j, f, sim_path, ports)
    if part != 'cap':
        S[:, 0, 1], S[:, 1, 1] = S[:, 1, 0], S[:, 0, 0]
    np.savez(os.path.join(here, 'output', model_basename + '.npz'), f=f, S=S, x=x, y=y, z=z, seconds=seconds)


if __name__ == '__main__':
    a = arguments(__doc__)
    for part in ['cap'] + ([] if a.mesh_only else [f'line_{metal}_{length}' for metal in ('TopMetal1', 'Metal5') for length in ('L', '2L')]):
        simulate(a, part)
