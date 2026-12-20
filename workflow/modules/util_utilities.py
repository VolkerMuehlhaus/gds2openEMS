########################################################################
#
# Copyright 2025 Volker Muehlhaus and IHP PDK Authors
#
# Licensed under the GNU General Public License, Version 3.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    https://www.gnu.org/licenses/gpl-3.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
########################################################################

import os, tempfile, platform, sys

import numpy as np

from . import util_resonance_estimation as resonance_estimation


# ============================== filename and path  =================================

def get_script_path(filename):
    # Define paths and directories
    script_path = os.path.normcase(os.path.dirname(filename))
    return script_path

def get_basename (filename):
    # get file basename without .gds or .py extension
    basename = os.path.basename(filename).replace('.gds', '')
    basename = basename.replace('.py','')
    return basename

def create_sim_path (script_path, model_basename):
    # set directory for simulation output, create path if it does not exist
    base_path = os.path.join(script_path, 'output')

    # check if we might run into path length issues, leave some margin for nested subdiretories and filenames
    if platform.system() == "Windows" and len(base_path) > 200:
        print('[WARNING] Path length limitation, using temp directory for simulation data')
        base_path =  os.path.join(tempfile.gettempdir(), 'openEMS')

    # try to create data directory
    try: 
        sim_path = os.path.join(base_path, model_basename + '_data')
        if not os.path.exists(sim_path):
            os.makedirs(sim_path, exist_ok=True)
    except:
        print('[WARNING] Could not create simulation data directory ', sim_path)
        print('Now trying to use temp directory for simulation data!\n')
        base_path =  os.path.join(tempfile.gettempdir(), 'openEMS')
        sim_path = os.path.join(base_path, model_basename + '_data')

    return sim_path


def get_excitation_path (sim_path, ports, create=True):
    # get path for one specific port excitation, input is list of excited ports, because sometimes multiple ports are excited together
    # create=False is used for read-only lookups (e.g. calculate_Sij), so that checking whether
    # a port was ever excited does not itself create the folder and mask the "missing" case
    portnumber = ports[0]
    ex_path = os.path.join(sim_path, 'sub-' + str(portnumber))
    if create and not os.path.exists(ex_path):
        os.makedirs(ex_path)
    return ex_path


# ============================== stackup files  =================================

def get_stackup_dir ():
    # folder with the latest IHP stackup files that ship with gds2openEMS
    # (SG13G2_FDTD_300um.xml, SG13G2_FDTD_300um_passicut.xml, SG13CMOS5L_FDTD_300um.xml),
    # None if it is not found
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, 'stackups'),                                 # pip installed package
                  os.path.join(here, '..', '..', 'XML_stackup', 'latest', 'IHP')]  # git clone or editable install
    for candidate in candidates:
        if os.path.isdir(candidate):
            return os.path.normpath(candidate)
    return None


def get_stackup_path (filename=None):
    # full path of a stackup file that ships with gds2openEMS, e.g.
    # XML_filename = utilities.get_stackup_path('SG13G2_FDTD_300um.xml')
    # Without a filename, prints the stackup folder and the available files and returns the folder.
    stackup_dir = get_stackup_dir()
    if filename is None:
        print(f"Stackup folder: {stackup_dir}")
        if stackup_dir is not None:
            for f in sorted(os.listdir(stackup_dir)):
                if f.endswith('.xml'):
                    print(f"  {f}")
        return stackup_dir
    if stackup_dir is not None:
        path = os.path.join(stackup_dir, filename)
        if os.path.isfile(path):
            return path
        available = sorted(f for f in os.listdir(stackup_dir) if f.endswith('.xml'))
    else:
        available = []
    raise FileNotFoundError(f"Stackup file {filename} is not included with gds2openEMS, available files: {available}")

# ========================= S-parameter calculations  =============================

def power_wave_ratio (uf_ref_i, uf_inc_j, z0_i, z0_j):
    # S_ij from the voltage waves of two ports, each calculated with its own reference impedance (openEMS
    # Port.CalcPort): S-parameters are ratios of power waves, b_i = uf_ref_i/sqrt(z0_i) and a_j = uf_inc_j/sqrt(z0_j),
    # so S_ij = uf_ref_i/uf_inc_j * sqrt(z0_j/z0_i). The factor is 1 when both ports use the same reference impedance.
    # Without it, a model with different port impedances is not even reciprocal (S21 != S12 for a plain connection).
    return uf_ref_i / uf_inc_j * (z0_j / z0_i) ** 0.5


_waves = {}     # power waves of a port in one simulation, see port_waves()

def port_waves (port, data_path, f):
    # Power waves of one port in one simulation: a into the model, b out of it, at the frequencies f, and the time
    # step of the port signals. Kept in memory until the signal files change, because every element of the S matrix
    # needs the waves of all ports.
    CSX_port = port.CSXport
    files = [os.path.join(data_path, name) for part in getattr(CSX_port, 'elements', [CSX_port])
             for name in part.U_filenames + part.I_filenames]
    state = [(os.stat(name).st_mtime_ns, os.stat(name).st_size) for name in files]     # FileNotFoundError if missing
    key = (os.path.abspath(data_path), tuple(files), port.port_Z0)
    mark = (state, np.asarray(f, dtype=float).tobytes())
    if key not in _waves or _waves[key][0] != mark:
        CSX_port.CalcPort(data_path, f, port.port_Z0)
        time = getattr(CSX_port, 'elements', [CSX_port])[0].u_data.ui_time[0]
        root = port.port_Z0 ** 0.5
        _waves[key] = (mark, (CSX_port.uf_inc / root, CSX_port.uf_ref / root, time[1] - time[0]))
    return _waves[key][1]


def solve_S_matrix (a, b):
    # S matrix from the power waves of all ports in all simulations: a[i, k] and b[i, k] are the waves into and out of
    # the model at port i in simulation k (more dimensions, for the frequencies, can follow). From b = S a.
    # With b_i / a_j alone, the ports that are not excited are taken as perfect loads. They are not: the port has a
    # capacitance in parallel to its resistor, so a little comes back from it (as for the load match of a network
    # analyzer, which is corrected with its switch terms).
    a, b = np.moveaxis(a, (0, 1), (-2, -1)), np.moveaxis(b, (0, 1), (-2, -1))
    return np.moveaxis(b @ np.linalg.inv(a), (-2, -1), (0, 1))


def S_matrix_of_all_ports (f, sim_path, simulation_ports):
    # The S matrix, shape (ports, ports, frequencies) in the order of simulation_ports.ports, with the waves of all
    # ports in all simulations. None if not every port has a simulation of its own, or if the simulations don't belong
    # to one model (another time step): the folder of a port can have results of an earlier model.
    ports = simulation_ports.ports
    a, b, steps = [], [], []
    for excited in ports:
        path = get_excitation_path(sim_path, [excited.portnumber], create=False)
        if not os.path.exists(path):
            return None
        data_path = resonance_estimation.result_path(path) or path
        try:
            waves = [port_waves(port, data_path, f) for port in ports]
        except FileNotFoundError:
            return None
        a.append([w[0] for w in waves])
        b.append([w[1] for w in waves])
        steps.extend(w[2] for w in waves)
    if max(steps) - min(steps) > 1e-6 * max(steps):
        return None
    try:
        return solve_S_matrix(np.swapaxes(np.array(a), 0, 1), np.swapaxes(np.array(b), 0, 1))
    except np.linalg.LinAlgError:       # a port without a signal
        return None


def calculate_Sij (i, j, f, sim_path, simulation_ports):
    # S-parameter calculation for one element of the S matrix.
    # If every port was excited in its own simulation, the waves that come back from the other ports are taken into
    # account (solve_S_matrix). Otherwise S_ij = b_i / a_j, as if the other ports were perfect loads.
    # Returns None if port j was never excited - this is the normal case for a port with
    # voltage=0 that a model script left out of its excite_portnumbers, not necessarily an
    # error. Callers must check for None before using the result (see write_snp,
    # calculate_Yij_2port, calculate_Zij_2port, calculate_Zij).
    excitation_path = get_excitation_path (sim_path, [j], create=False)

    if not os.path.exists(excitation_path):
        print(f'[INFO] Port {j} was never run as an excitation (its data folder does not exist) - '
              f'this happens when voltage=0 for that port, it was excluded from '
              f'excite_portnumbers, or its simulation has not been run yet. S{i}{j} is not available.')
        return None

    # with settings['resonance_estimation'], the probe signals extended beyond the end of the openEMS
    # run are in a subfolder, with the same file names as the openEMS data
    data_path = resonance_estimation.result_path(excitation_path) or excitation_path

    try:
        port_i, port_j = simulation_ports.get_port_by_number(i), simulation_ports.get_port_by_number(j)
        S = S_matrix_of_all_ports(f, sim_path, simulation_ports)
        # also with S: scripts can use the results in the port objects afterwards, those of the simulation of port j
        CSX_port_i = port_i.CSXport
        CSX_port_i.CalcPort(data_path, f, port_i.port_Z0)
        if i==j:
            Sij = CSX_port_i.uf_ref  / CSX_port_i.uf_inc
        else:
            CSX_port_j = port_j.CSXport
            CSX_port_j.CalcPort(data_path, f, port_j.port_Z0)
            Sij = power_wave_ratio(CSX_port_i.uf_ref, CSX_port_j.uf_inc, port_i.port_Z0, port_j.port_Z0)

        if S is not None:
            numbers = [port.portnumber for port in simulation_ports.ports]
            return S[numbers.index(i), numbers.index(j)]
        return Sij

    except FileNotFoundError as e:
        # the excitation folder exists but its result data is missing/incomplete - this is a
        # genuine error (e.g. a crashed or still-running simulation), unlike the "never excited"
        # case above which returns None instead of failing here
        print('[ERROR] FileNotFoundError when evaluting S',i,j,'\n', e)
        sys.exit(1)


def calculate_Yij_2port (i, j, f, sim_path, simulation_ports, symmetry=False):
    # Y parameter calculation for 2-port data, returns  one element of the Y matrix, 
    # requires all ports excitations to be simulated because we need full S matrix
    try:
        Z0 = simulation_ports.get_port_by_number(1).port_Z0
        # check if we have the same impedance at both ports
        if Z0 != simulation_ports.get_port_by_number(2).port_Z0:
            print('[ERROR] Y-parameter calculation requires same port impedance on both ports')
            sys.exit(1)

        # get S matrix elements
        s11 = calculate_Sij (1, 1, f, sim_path, simulation_ports)
        s21 = calculate_Sij (2, 1, f, sim_path, simulation_ports)
        if symmetry:
            s22 = s11
            s12 = s21
        else:
            s12 = calculate_Sij (1, 2, f, sim_path, simulation_ports)
            s22 = calculate_Sij (2, 2, f, sim_path, simulation_ports)

        if s11 is None or s21 is None or s12 is None or s22 is None:
            raise ValueError('Cannot compute Y-parameters: one or more ports were never excited '
                              '(voltage=0, excluded from excite_portnumbers, or not yet run).')

        Y0 = 1/Z0

        if (i==1) and (j==1):
            # Y11
            return Y0*((1-s11)*(1+s22)+s12*s21)/((1+s11)*(1+s22)-s12*s21)
        elif (i==1) and (j==2):    
            # Y12
            return Y0*(-2*s12)/((1+s11)*(1+s22)-s12*s21)
        elif (i==2) and (j==1):    
            # Y21
            return Y0*(-2*s21)/((1+s11)*(1+s22)-s12*s21)
        elif (i==2) and (j==2):    
            # Y22
            return Y0*((1+s11)*(1-s22)+s12*s21)/((1+s11)*(1+s22)-s12*s21)
        else:
            print('[ERROR] Invalid parameter requested: Y',i,j)
            sys.exit(1)


    except Exception as e:
        print('[ERROR] Error in Y-parameter calculation:', e)
        sys.exit(1)


        
def calculate_Zij_2port (i, j, f, sim_path, simulation_ports, symmetry=False):
    # Z parameter calculation for 2-port data, returns  one element of the Z matrix, 
    # requires all ports excitations to be simulated because we need full S matrix
    try:
        Z0 = simulation_ports.get_port_by_number(1).port_Z0

        # check if we have the same impedance at both ports
        if Z0 != simulation_ports.get_port_by_number(2).port_Z0:
            print('[ERROR] Z-parameter calculation requires same port impedance on both ports')
            sys.exit(1)

        # get S matrix elements
        s11 = calculate_Sij (1, 1, f, sim_path, simulation_ports)
        s21 = calculate_Sij (2, 1, f, sim_path, simulation_ports)
        if symmetry:
            s22 = s11
            s12 = s21
        else:
            s12 = calculate_Sij (1, 2, f, sim_path, simulation_ports)
            s22 = calculate_Sij (2, 2, f, sim_path, simulation_ports)

        if s11 is None or s21 is None or s12 is None or s22 is None:
            raise ValueError('Cannot compute Z-parameters: one or more ports were never excited '
                              '(voltage=0, excluded from excite_portnumbers, or not yet run).')

        if (i==1) and (j==1):
            # Z11
            return Z0*((1+s11)*(1-s22)+s12*s21)/((1-s11)*(1-s22)-s12*s21)
        elif (i==1) and (j==2):    
            # Z12
            return Z0*(2*s12)/((1-s11)*(1-s22)-s12*s21)
        elif (i==2) and (j==1):    
            # Z21
            return Z0*(2*s21)/((1-s11)*(1-s22)-s12*s21)
        elif (i==2) and (j==2):    
            # Z22
            return Z0*((1-s11)*(1+s22)+s12*s21)/((1-s11)*(1-s22)-s12*s21)
        else:
            print('[ERROR] Invalid parameter requested: Z',i,j)
            sys.exit(1)


    except Exception as e:
        print('[ERROR] Error in Z-parameter calculation:', e)
        sys.exit(1)

        
def calculate_Zij(i, j, f, sim_path, simulation_ports):
    import numpy as np
    import sys
    try:
        # -------------------------------------------------------------
        # Determine number of ports
        # -------------------------------------------------------------
        n_ports = simulation_ports.portcount
        if n_ports == 0:
            raise RuntimeError("No ports found.")

        Z0 = simulation_ports.get_port_by_number(1).port_Z0

        for p in range(2, n_ports + 1):
            if simulation_ports.get_port_by_number(p).port_Z0 != Z0:
                raise RuntimeError("All ports must use the same reference impedance.")

        nf = len(f)

        # -------------------------------------------------------------
        # Build S matrix
        # Shape = (ports, ports, frequencies)
        # -------------------------------------------------------------
        S = np.zeros((n_ports, n_ports, nf), dtype=complex)

        for r in range(n_ports):
            for c in range(n_ports):
                Sij = calculate_Sij(
                    r + 1,
                    c + 1,
                    f,
                    sim_path,
                    simulation_ports
                )
                if Sij is None:
                    raise ValueError(
                        f'Cannot compute Z-parameters: port {c + 1} was never excited '
                        '(voltage=0, excluded from excite_portnumbers, or not yet run).'
                    )
                S[r, c, :] = Sij

        # -------------------------------------------------------------
        # Compute requested Zij(f)
        # -------------------------------------------------------------
        Zij = np.zeros(nf, dtype=complex)
        I = np.eye(n_ports, dtype=complex)

        for k in range(nf):
            Sk = S[:, :, k]
            Zk = Z0 * (I + Sk) @ np.linalg.inv(I - Sk)
            Zij[k] = Zk[i-1, j-1]

        return Zij

    except Exception as e:
        print("[ERROR] Error in Z-parameter calculation:", e)
        sys.exit(1)


# =========================== S-parameter output  =================================

def write_snp (Smatrix,f, filename, z0=50):
    # Smatrix input must np.array[s11] or np.array[[s11,s21],[s12,s22]], more ports are also supported
    # z0: the reference impedance, one value for all ports, or one per port (as from
    # simulation_ports.get_reference_impedance() when the ports differ). With one value the file is Touchstone 1.0;
    # with different values per port it is Touchstone 2.0 with a [Reference] line, since Touchstone 1.0 has only one
    # reference impedance. The S-parameters must refer to each port's own impedance (calculate_Sij does that).

    matrixsize = len(Smatrix)
    numfreq = len(f)
    if matrixsize == 1 and getattr(Smatrix, 'ndim', 0) == 3:
        Smatrix = Smatrix[0]        # one port as a matrix [port, port, frequency], the same as np.array([s11])

    # calculate_Sij() leaves a matrix entry as None if that port was never excited (voltage=0,
    # excluded from excite_portnumbers, or not yet run). Writing that into a Touchstone file
    # would silently produce a corrupt/incomplete result, so check for it up front and fail
    # clearly instead.
    missing = set()
    if matrixsize == 1:
        if any(Smatrix[0, index] is None for index in range(numfreq)):
            missing.add('S11')
    else:
        for j in range(0, matrixsize):
            for i in range(0, matrixsize):
                if any(Smatrix[i, j, index] is None for index in range(numfreq)):
                    missing.add(f'S{i+1}{j+1}')
    if missing:
        raise ValueError(
            'Cannot write Touchstone file: the following S-parameter(s) were never computed - '
            + ', '.join(sorted(missing)) +
            '. This happens when a port was never excited (voltage=0, excluded from '
            'excite_portnumbers, or its simulation has not been run yet). Exclude that port, '
            'or make sure it is actually excited, before writing the .sNp file.'
        )

    print('Creating  S-parameter file')

    if isinstance(z0, (list, tuple)) or getattr(z0, 'ndim', 0) > 0:
        references = [float(value) for value in z0]
        if len(references) != matrixsize:
            raise ValueError(f'write_snp: {len(references)} reference impedances for {matrixsize} ports')
        mixed = any(value != references[0] for value in references)
        z0 = references[0]
    else:
        mixed = False

    with open(filename, 'w') as snp_file:
        if mixed:
            snp_file.write('[Version] 2.0\n')
        snp_file.write(f'#   Hz   S  RI   R   {z0:g}\n')
        if mixed:
            snp_file.write(f'[Number of Ports] {matrixsize}\n')
            if matrixsize == 2:
                snp_file.write('[Two-Port Data Order] 21_12\n')
            snp_file.write(f'[Number of Frequencies] {numfreq}\n')
            snp_file.write('[Reference] ' + ' '.join(f'{value:g}' for value in references) + '\n')
            snp_file.write('[Network Data]\n')
        snp_file.write('!\n')

        # address elements as Sij
        for index in range(0, numfreq):
            freq = f[index]
            line = f"{freq:.6e}"

            if matrixsize==1:
                #1-port data
                line = line + f" {Smatrix[0,index].real:.6e} {Smatrix[0,index].imag:.6e}"
            elif matrixsize==2:
                # 2-port data: one line in the order S11 S21 S12 S22 (Touchstone special case)
                for j in range(0,matrixsize):
                    for i in range(0,matrixsize):
                        line = line + f" {Smatrix[i, j, index].real:.6e} {Smatrix[i, j, index].imag:.6e}"
            else:
                # 3 ports and more: matrix row-wise (S11 S12 S13 ...), each row on a new line, and
                # at most 4 pairs per line, as required by the Touchstone 1.x format
                rows = []
                for i in range(0,matrixsize):
                    pairs = [f" {Smatrix[i, j, index].real:.6e} {Smatrix[i, j, index].imag:.6e}" for j in range(0,matrixsize)]
                    rows += [''.join(pairs[k:k+4]) for k in range(0, matrixsize, 4)]
                line = line + ('\n' + ' ' * len(line)).join(rows)

            snp_file.write(line + '\n')
        if mixed:
            snp_file.write('[End]\n')




