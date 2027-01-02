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


import os
import sys
import copy
import json
import math
import time
import socket
import inspect
import locale
import contextlib
import io

from . import util_utilities as utilities
from . import util_resonance_estimation as _resonance_estimation   # name differs from the runSimulation() option
from . import util_meshlines
from . import util_debye_fit
from .util_stackup_reader import PEC_MATERIAL_NAME, layer_text
from . import util_stackup_reader

from CSXCAD import ContinuousStructure
from CSXCAD import AppCSXCAD_BIN


def _is_pec_material (materialname):
  """True if materialname is the reserved PEC_MATERIAL_NAME (case-insensitive), i.e. a
     Layer Material="..." that should bypass normal materials_list lookup entirely and be
     modeled as a literal ideal conductor (CSX.AddMetal) instead.
  """
  return materialname is not None and materialname.strip().upper() == PEC_MATERIAL_NAME.upper()
from openEMS import openEMS
from openEMS.physical_constants import *

import numpy as np
from collections.abc import MutableMapping

try:
    import shapely.geometry
    import shapely.ops
except ImportError as e:
    raise ImportError(
        "The 'shapely' package is required (used for hole/cutout handling in GDSII polygons) "
        "but is not installed in this Python environment. Install it with: pip install shapely"
    ) from e

# global variable for port metadata information
all_port_information_struct = {}


class simulation_port:
  """
    port object
    for in-plane port, parameter target_layername is specified
    for via port, parameters from_layername and to_layername are specified for the metals above and below   
  """
  
  def __init__ (self, portnumber, voltage, port_Z0, source_layernum, target_layername=None, from_layername=None, to_layername=None, direction='x'):
    self.portnumber = portnumber
    self.source_layernum = source_layernum        # source for port geometry is a GDSII layer, just one port per layer
    self.target_layername = target_layername      # target layer where we create the port, if specified we create in-plane port
    self.from_layername  = from_layername         # layer on one end of via port, used if target_layername is None
    self.to_layername    = to_layername           # layer on other  end of via port
    self.reversed_direction = ('-' in direction)  # detect reversed port direction
    self.direction  = direction.replace('-', '')  # remove sign that before sending to openEMS
    self.direction  = self.direction.replace('+', '')  # just in case users might specify positive sign in direction string
    
    self.port_Z0 = port_Z0
    self.voltage = voltage
    self.CSXport = None

  def set_CSXport (self, CSXport):
    self.CSXport = CSXport  


class MultiElementPort:
  """
  A port made of several elements: several polygons on one port layer, e.g. a terminal spread over several strips.
  Each element is an openEMS lumped port with the resistance N*Z0, so the N elements in parallel terminate the port
  with Z0, and all elements are excited together with the port's voltage. Seen from outside it is one port:
  port voltage = mean of the element voltages, port current = sum of the element currents, incident and reflected
  waves with the reference impedance as in openEMS' Port.CalcPort().
  """

  def __init__ (self, elements, R):
    self.elements = elements
    self.R = R

  def CalcPort (self, sim_path, freq, ref_impedance=None, ref_plane_shift=None, signal_type='pulse'):
    Z_ref = self.R if ref_impedance is None else ref_impedance
    for element in self.elements:
      element.ReadUIData(sim_path, freq, signal_type)
    self.Z_ref  = Z_ref
    self.uf_tot = np.mean([element.uf_tot for element in self.elements], axis=0)
    self.if_tot = np.sum([element.if_tot for element in self.elements], axis=0)
    self.uf_inc = 0.5 * (self.uf_tot + self.if_tot * Z_ref)
    self.if_inc = 0.5 * (self.if_tot + self.uf_tot / Z_ref)
    self.uf_ref = self.uf_tot - self.uf_inc
    self.if_ref = self.if_inc - self.if_tot

  def __str__ (self):
    # string representation 
    mystr = 'Port ' + str(self.portnumber) + ' voltage = ' + str(self.voltage) + ' GDS source layer = ' + str(self.source_layernum) + ' target layer = ' + str(self.target_layername) + ' direction = ' + str(self.direction)
    return mystr
  

class all_simulation_ports:
  """
  all simulation ports object
  """
  
  def __init__ (self):
      self.ports = []
      self.portcount = 0
      self.portlayers = []

  def add_port (self, port):
      self.ports.append(port)
      self.portcount = len(self.ports)
      self.portlayers.append(port.source_layernum)

  def get_port_by_layernumber (self, layernum):  # special GDSII layer for ports only, one port per layer, so we have 1:1 mapping
      found = None
      for port in self.ports:
          if port.source_layernum == layernum:
              found = port
              break
      return found       
  
  def get_port_by_number (self, portnum):
      # by the number of the port, not by its place in the list: a script can add its ports in any order
      for port in self.ports:
          if port.portnumber == portnum:
              return port
      raise ValueError(f'There is no port {portnum}. Port numbers of this model: '
                       + (', '.join(str(port.portnumber) for port in self.ports) or 'none'))

  def check_port_numbers (self):
      # for a Touchstone file, N ports need the numbers 1 to N. Returns the reason if they don't have them, else None
      numbers = sorted(port.portnumber for port in self.ports)
      if numbers == list(range(1, len(numbers) + 1)):
          return None
      return (f'The ports must be numbered 1 to {len(numbers)}, each number once, in any order. '
              f'Port numbers of this model: {", ".join(str(number) for number in numbers)}')

  def get_reference_impedance (self):
      # reference impedance for utilities.write_snp(): one value if all ports use the same, else the list of the
      # port impedances in port number order (write_snp then writes Touchstone 2.0 with a [Reference] line)
      impedances = [port.port_Z0 for port in sorted(self.ports, key=lambda p: p.portnumber)]
      if all(z0 == impedances[0] for z0 in impedances):
          return impedances[0]
      return impedances

  def apply_layernumber_offset (self, offset):
      newportlayers = []    
      for port in self.ports:
          port.source_layernum = port.source_layernum + offset
          newportlayers.append(port.source_layernum)
      self.portlayers = newportlayers        
          

  def all_active_excitations (self):
    """Get all active port excitations, i.e. ports with voltage other than zero
    Returns:
        list of simulation_port: active port instances
    """

    numbers = []
    for port in self.ports:
        if abs(port.voltage) > 1E-6:
            # skip zero voltage ports for excitation
            # append as list, we need that for create_palace() function
            numbers.append([port.portnumber])
    return numbers
  
       
  '''
    openEMS dump types:

    * 0  : for E-field time-domain dump (default)
    * 1  : for H-field time-domain dump
    * 2  : for electric current time-domain dump
    * 3  : for total current density (rot(H)) time-domain dump

    * 10 : for E-field frequency-domain dump
    * 11 : for H-field frequency-domain dump
    * 12 : for electric current frequency-domain dump
    * 13 : for total current density (rot(H)) frequency-domain dump

    * 20 : local SAR frequency-domain dump
    * 21 :  1g averaging SAR frequency-domain dump
    * 22 : 10g averaging SAR frequency-domain dump

    * 29 : raw data needed for SAR calculations (electric field FD, cell volume, conductivity and density)

    openEMS dump modes:

    * 0 : no-interpolation
    * 1 : node-interpolation (default, see warning below)
    * 2 : cell-interpolation (see warning below)

    openEMS file types:

    * 0 : vtk-file  (default)
    * 1 : hdf5-file (easier to read by python, using h5py)
'''



class dump():
  def __init__ (self, name, file_type, dump_type, source_layernum, from_layername, to_layername, offset_top, offset_bottom, sub_sampling):
      self.name = name

      # allow string names for filetype also
      if file_type == 'vtk': 
          file_type=0
      elif file_type == 'hdf5': 
          file_type=1

      if file_type not in [0,1]:
        print('Invalid dump filetype specified for ', name)
        exit(1)

      self.file_type = file_type
      self.source_layernum = source_layernum
      self.from_layername=from_layername
      self.to_layername=to_layername
      self.offset_top = offset_top
      self.offset_bottom = offset_bottom
      self.subsampling = sub_sampling


class time_dump(dump):
  def __init__ (self, name, file_type, dump_type, source_layernum, from_layername, to_layername, offset_top, offset_bottom, sub_sampling):
      super().__init__(name, file_type, dump_type, source_layernum, from_layername, to_layername, offset_top, offset_bottom, sub_sampling)

      # allow string names for dumptype also
      if dump_type == 'E' or dump_type == 'Et': 
          dump_type=0
      elif dump_type == 'H' or dump_type == 'Ht': 
          dump_type=1
      elif dump_type == 'J' or dump_type == 'Jt': 
          dump_type=2
      elif dump_type == 'rotH' or dump_type == 'rotHt': 
          dump_type=3

      self.dump_type = dump_type

      if dump_type not in [0,1,2,3]:
        print('Invalid dumptype specified for time domain dump ', name)
        exit(1)


class frequency_dump(dump):
  def __init__ (self, name, frequency, file_type, dump_type, source_layernum, from_layername='', to_layername='', offset_top=0, offset_bottom=0, sub_sampling=[1,1,1]):
      super().__init__(name, file_type, dump_type, source_layernum, from_layername, to_layername, offset_top, offset_bottom, sub_sampling)
      self.frequency = frequency

      # allow string names for dumptype also
      if dump_type == 'E' or dump_type == 'Ef': 
          dump_type=10
      elif dump_type == 'H' or dump_type == 'Hf': 
          dump_type=11
      elif dump_type == 'J' or dump_type == 'Jf': 
          dump_type=12
      elif dump_type == 'rotH' or dump_type == 'rotHf': 
          dump_type=13

      self.dump_type = dump_type

      if dump_type not in [10,11,12,13]:
        print('Invalid dumptype specified for frequency domain dump ', name)
        exit(1)




class all_field_dumps():
  def __init__ (self):
      self.field_dumps = []
      self.dumplayers  = []
      self.count = 0

  def add_dump (self, dump):
      self.field_dumps.append(dump)
      self.count = len(self.field_dumps)
      self.dumplayers.append(dump.source_layernum)

  def add_frequency_dump (self, name, frequency, file_type, dump_type, source_layernum, from_layername='', to_layername='', offset_top=0, offset_bottom=0, sub_sampling=[1,1,1]):
      self.field_dumps.append(frequency_dump(name=name, frequency=frequency, file_type=file_type, dump_type=dump_type, source_layernum=source_layernum, from_layername=from_layername, to_layername=to_layername, offset_top=offset_top, offset_bottom=offset_bottom, sub_sampling=sub_sampling))
      self.count = len(self.field_dumps)      
      self.dumplayers.append(source_layernum)

  def add_time_dump (self, name, file_type, dump_type, source_layernum, from_layername='', to_layername='', offset_top=0, offset_bottom=0, sub_sampling=[1,1,1]):
      self.field_dumps.append(time_dump(name=name, file_type=file_type, dump_type=dump_type, source_layernum=source_layernum, from_layername=from_layername, to_layername=to_layername, offset_top=offset_top, offset_bottom=offset_bottom, sub_sampling=sub_sampling))
      self.count = len(self.field_dumps)      
      self.dumplayers.append(source_layernum)



# ---------------------- keyhole / hole splitting for polygon extrusion --------------------


def _split_holes_from_shapely_polygon (polygon):
  """Recursively cut a shapely Polygon that has one or more interior rings (holes) into
  simple, hole-free polygons of the same total area.

  Each hole is removed by cutting the polygon with a full-width horizontal line through
  the vertical center of that hole's bounding box. Such a line is guaranteed to cross the
  hole's boundary (by the intermediate value theorem) as well as the outer boundary, so the
  hole ring is opened up and distributed onto the two resulting pieces, neither of which
  still encloses that hole. Any piece that still has holes (multiple/nested holes) is
  processed again, so this terminates once every hole has been cut through.

  Args:
      polygon (shapely.geometry.Polygon): candidate polygon, possibly with holes

  Returns:
      list of shapely.geometry.Polygon: simple polygons (no interiors) covering the same area
  """

  if len(polygon.interiors) == 0:
    return [polygon]

  hole = polygon.interiors[0]
  _hxmin, hymin, _hxmax, hymax = hole.bounds
  pxmin, _pymin, pxmax, _pymax = polygon.bounds

  # cut with a horizontal line through the vertical center of the hole, extended well
  # beyond the outer boundary on both sides so it fully crosses the polygon
  cut_y = (hymin + hymax) / 2.0
  margin = max(pxmax - pxmin, 1.0)
  cutline = shapely.geometry.LineString([(pxmin - margin, cut_y), (pxmax + margin, cut_y)])

  pieces = shapely.ops.split(polygon, cutline)

  result = []
  for piece in pieces.geoms:
    if piece.is_empty or piece.area <= 0:
      continue
    if len(piece.interiors) > 0:
      # still has holes (other holes not on this cut line, or nested holes): recurse
      result.extend(_split_holes_from_shapely_polygon(piece))
    else:
      result.append(piece)

  return result


def _get_simple_polygon_points (poly):
  """Resolve one gds_polygon (from util_gds_reader) into the list of [pts_x, pts_y] point
  arrays needed to represent it as one or more simple, hole-free, non-self-intersecting
  polygons of the same total area — the format CSXCAD's AddLinPoly(points=...) expects.

  GDSII boundary elements cannot natively represent a hole, so tools (and our own derived
  layer booleans in util_gds_reader.resolve_derived_layers) encode a hole, or disjoint
  islands from a NOT operation, as a single point sequence that revisits a vertex via a
  zero-width bridge (a "keyhole" polygon). AddLinPoly() expects a simple polygon and does
  not accept that construct, so it is resolved here, immediately before extrusion.

  Args:
      poly (gds_polygon): candidate polygon, possibly self-intersecting or a keyhole polygon

  Returns:
      list of [ndarray, ndarray]: [poly.pts] unchanged if it was already simple, otherwise
      one [pts_x, pts_y] pair per simple, hole-free piece needed to cover the same area.
  """

  if len(poly.pts_x) < 3:
    return [poly.pts]

  coords = list(zip(poly.pts_x.tolist(), poly.pts_y.tolist()))
  shapely_poly = shapely.geometry.Polygon(coords)

  # already simple and hole-free: nothing to do
  if shapely_poly.is_valid and len(shapely_poly.interiors) == 0:
    return [poly.pts]

  # repair self-intersections; for a keyhole point sequence this also correctly
  # reconstructs the hole (or disjoint islands) it was encoding
  repaired = shapely_poly.buffer(0)

  if repaired.is_empty:
    return []

  pieces = list(repaired.geoms) if repaired.geom_type == 'MultiPolygon' else [repaired]

  simple_pieces = []
  for piece in pieces:
    simple_pieces.extend(_split_holes_from_shapely_polygon(piece))

  result = []
  for piece in simple_pieces:
    if piece.is_empty or piece.area <= 0:
      continue
    x, y = piece.exterior.coords.xy
    # exterior.coords repeats the first point at the end, drop it
    result.append([np.array(x[:-1]), np.array(y[:-1])])

  return result if result else [poly.pts]


def _via_fill_factor_suffix (poly, metal, fill_factor_correction):
    # material name suffix for a via polygon with fill factor correction, '' if unscaled
    if fill_factor_correction and metal.is_via:
        fill_factor = round(poly.fill_factor, 2)
        if fill_factor < 1.0:
            return f'_x{fill_factor:.2f}'
    return ''


def _apply_fill_factor_correction (allpolygons, materials_list, metals_list, fill_factor_correction):
    # compute via fill factors once (setupSimulation runs once per excitation), return whether to apply them
    if not fill_factor_correction:
        return False
    if getattr(allpolygons, 'via_fill_factors_computed', False):
        return True
    allpolygons.via_fill_factors_computed = True
    if not allpolygons.via_originals:
        print("Note: settings['fill_factor_correction'] is set, but no via array merging was done (merge_polygon_size=0), all via fill factors are 1.0.")
        return True
    allpolygons.compute_via_fill_factors()

    # summary: polygon count per scaled via material
    scaled = {}
    for poly in allpolygons.polygons:
        for metal in metals_list.getallbylayernumber(poly.layernum) or []:
            if metal.is_sheet or _is_pec_material(metal.material):
                continue
            suffix = _via_fill_factor_suffix(poly, metal, True)
            if suffix:
                scaled[(metal.material, suffix)] = scaled.get((metal.material, suffix), 0) + 1
    print('Via array fill factor correction:')
    for (materialname, suffix), count in sorted(scaled.items()):
        sigma = materials_list.get_by_name(materialname).sigma * float(suffix[2:])
        print(f'  {materialname + suffix}: {count} polygon(s), conductivity = {sigma:.4g} S/m')
    if not scaled:
        print('  all via fill factors are 1.00, nothing to scale')
    return True


# CSXCAD primitive priorities: where primitives overlap, the higher one gives the material. With Priority 0
# everywhere (stackup files without Priority) the values are the ones used before Priority existed.
CSX_PRIORITY_DIELECTRIC = 10          # <Dielectric> boxes
CSX_PRIORITY_DRAWN_DIELECTRIC = 11    # <Layer Type="dielectric">: over the <Dielectric>s, below all metals
CSX_PRIORITY_VIA = 50
CSX_PRIORITY_CONDUCTOR = 200          # also a conductor layer with a dielectric material (e.g. MIM dielectric)
CSX_PRIORITY_PEC_BOTTOM = 255


def _ordered_values (keys, anchors):
    """CSXCAD priorities for sorted (Priority, rank) keys: the anchor keys keep their values, keys below the
    lowest anchor count down from it, keys above the highest anchor count up from it."""
    values = dict(anchors)
    lowest, highest = min(anchors), max(anchors)
    for i, key in enumerate(sorted((k for k in keys if k < lowest), reverse=True)):
        values[key] = anchors[lowest] - 1 - i
    for i, key in enumerate(sorted(k for k in keys if k > highest)):
        values[key] = anchors[highest] + 1 + i
    return values


def csx_priorities (dielectrics_list, metals_list=None):
    """CSXCAD priority of every <Dielectric> and <Layer> by name, from their Priority (stackup reader 1.11.0):
    the higher Priority wins where volumes overlap, equal Priority keeps the built-in order. Dielectrics (the
    <Dielectric>s and drawn dielectric layers) are always below vias and conductors, sheets always at the top
    of the metals. Returns (priority by name, priority of sheets)."""
    def priority (item):
        return getattr(item, 'priority', 0)    # a reader from before Priority existed

    metals = list(metals_list.metals) if metals_list is not None else []
    dielectric_keys = {(priority(d), 0) for d in dielectrics_list.dielectrics}
    dielectric_keys |= {(priority(m), 1) for m in metals if m.is_dielectric and not m.is_sheet}
    metal_keys = {(priority(m), 0 if m.is_via else 1) for m in metals if not (m.is_dielectric or m.is_sheet)}
    dielectric_values = _ordered_values(dielectric_keys, {(0, 0): CSX_PRIORITY_DIELECTRIC,
                                                          (0, 1): CSX_PRIORITY_DRAWN_DIELECTRIC})
    metal_values = _ordered_values(metal_keys, {(0, 0): CSX_PRIORITY_VIA, (0, 1): CSX_PRIORITY_CONDUCTOR})
    sheet_value = max(metal_values.values())
    if (min(dielectric_values.values()) < 0 or max(dielectric_values.values()) >= min(metal_values.values())
            or sheet_value >= CSX_PRIORITY_PEC_BOTTOM):
        print('ERROR: too many different Priority values in the stackup for openEMS: dielectrics need CSXCAD '
              f'priorities {min(dielectric_values.values())}..{max(dielectric_values.values())}, metals '
              f'{min(metal_values.values())}..{sheet_value}; they must fit into 0..{CSX_PRIORITY_PEC_BOTTOM - 1} '
              'with the dielectrics below the metals.')
        exit(1)

    by_name = {d.name: dielectric_values[(priority(d), 0)] for d in dielectrics_list.dielectrics}
    for m in metals:
        if m.is_sheet:
            by_name[m.name] = sheet_value
        elif m.is_dielectric:
            by_name[m.name] = dielectric_values[(priority(m), 1)]
        else:
            by_name[m.name] = metal_values[(priority(m), 0 if m.is_via else 1)]
    return by_name, sheet_value


def _warn_equal_priority_overlaps (boxes):
    """boxes: (name, priority, (xmin, ymin, zmin, xmax, ymax, zmax)) of the <Dielectric> boxes. Two that overlap with
    the same Priority have no defined winner in CSXCAD."""
    tolerance = 1e-6
    for i, (name_a, priority_a, a) in enumerate(boxes):
        for name_b, priority_b, b in boxes[i + 1:]:
            if priority_a == priority_b and all(min(a[k + 3], b[k + 3]) - max(a[k], b[k]) > tolerance for k in range(3)):
                print(f'WARNING: Dielectrics "{name_a}" and "{name_b}" overlap and have the same Priority '
                      f'({priority_a}): which one fills the overlap is not defined. Give one of them a higher Priority.')


def _has_loss_tangent (material):
    # metals and resistors have their loss from the conductivity; a loss tangent there only costs run time
    return material is not None and material.tand > 0 and material.type not in ('CONDUCTOR', 'RESISTOR')


def _add_material (CSX, name, material, sigma, tand_band=None):
    """CSXCAD material `name` for a stackup material, with conductivity `sigma` (S/m).

    A DielectricLossTangent > 0 is included as a sum of Debye terms, fitted to Permittivity and loss tangent in the
    band tand_band=(fstart, fstop) in Hz (util_debye_fit)."""
    if not _has_loss_tangent(material):
        return CSX.AddMaterial(name, kappa=sigma, epsilon=material.eps)

    from CSXCAD.CSProperties import CSPropDebyeMaterial

    eps_inf, poles = util_debye_fit.fit_wideband_debye(material.eps, material.tand, *(tand_band or (None, None)))
    CSX_material = CSPropDebyeMaterial(CSX.GetParameterSet(), order=len(poles), epsilon=eps_inf, kappa=sigma)
    CSX_material.SetName(name)
    for order, (delta_eps, relax_time) in enumerate(poles):
        CSX_material.SetDispersiveMaterialProperty(order, eps_delta=delta_eps, eps_relax=relax_time)
    CSX.AddProperty(CSX_material)
    return CSX_material


def _loss_tangent_note (materials_list, dielectrics_list, metals_list, allpolygons):
    """One line for the log about the materials of this model with a loss tangent, None without any."""
    names = [d.material for d in dielectrics_list.dielectrics]
    if metals_list is not None:
        for layernum in dict.fromkeys(poly.layernum for poly in allpolygons.polygons):
            names += [metal.material for metal in metals_list.getallbylayernumber(layernum) or []]
    lossy = [name for name in dict.fromkeys(names) if _has_loss_tangent(materials_list.get_by_name(name))]
    if not lossy:
        return None
    return (f"Loss tangent included: {', '.join(lossy)}. This is slow with the standard engine of openEMS, "
            "use settings['engine'] = 'gpu' or 'cpu'.")


def addGeometry_to_CSX (CSX, excite_portnumbers,simulation_ports,FDTD, materials_list, dielectrics_list, metals_list, allpolygons, fill_factor_correction=False, tand_band=None):
# Add polygons   

    # hold CSX material definitions, but only for stackup materials that are actually used
    CSX_materials_list = {}
    # CSXCAD priority per layer name, from Priority in the stackup (see csx_priorities())
    priority_by_name, _ = csx_priorities(dielectrics_list, metals_list)

    # add geometries on metal and via layers
    for poly in allpolygons.polygons:
        # each poly knows its layer number
        # get material name for poly, by using metal information from stackup
        # special case MIM: we can have two different materials (metal and dielectric) coming from same source layer

        all_assigned = metals_list.getallbylayernumber (poly.layernum)
        if all_assigned != None:
            # resolve keyhole/self-intersecting polygons (holes, or disjoint islands from a
            # derived-layer NOT) into simple, hole-free pieces once per polygon, since a layer
            # can map to more than one material (e.g. MIM metal + dielectric)
            point_sets = _get_simple_polygon_points(poly)
            for metal in all_assigned:
                materialname = metal.material
                
                # check for stackup defintions that are not compatible with this workflow
                if not metal.is_sheet:
                    # merged via arrays: separate material with conductivity scaled by the via fill factor
                    suffix = '' if _is_pec_material(materialname) else _via_fill_factor_suffix(poly, metal, fill_factor_correction)
                    if suffix:
                        fill_factor = float(suffix[2:])
                        materialname = materialname + suffix

                    # check for openEMS CSX material object that belongs to this material name
                    if materialname in CSX_materials_list.keys():
                        # already in list, was used before
                        CSX_material = CSX_materials_list[materialname]
                    elif _is_pec_material(materialname):
                        # reserved "PEC" name: literal ideal-conductor volume, no <Materials>
                        # entry needed or consulted at all
                        CSX_material = CSX.AddMetal(materialname)
                        CSX_materials_list.update({materialname: CSX_material})
                    else:
                        # create CSX material, was not used before
                        if suffix:
                            material = materials_list.get_by_name(metal.material)
                            CSX_material = _add_material(CSX, materialname, material, material.sigma*fill_factor, tand_band)
                        else:
                            material = materials_list.get_by_name(materialname)
                            CSX_material = _add_material(CSX, material.name, material, material.sigma, tand_band)
                        CSX_materials_list.update({materialname: CSX_material})
                        # set color for IHP layers, if available, so that we see that color in AppCSXCAD 3D view
                        if material.color:   # None without a Color attribute
                            CSX_material.SetColor('#' + material.color, 255)  # transparency value 255 = solid

                    # add Polygon to CSX
                    # remember value for optional easyMesh meshing algorithm, which works on CSX polygons rather than our GDS polygons
                    # vias and metals have different priorities (50 and 200 without Priority in the stackup), also because
                    # easyMesh evaluates that to prioritize closely spaced edges
                    for points in point_sets:
                        p = CSX_material.AddLinPoly(priority=priority_by_name[metal.name], points=points, norm_dir ='z', elevation=metal.zmin, length=metal.thickness)
                        poly.CSXpoly = p

                else:
                    print('Sheet material assigned to layer', metal.name)
                    # create a unique material defintion for this layer

                    # get thickness of layer definition
                    thickness = metal.zmax - metal.zmin # should always be zero for sheet

                    if _is_pec_material(materialname):
                        # reserved "PEC" name: literal ideal-conductor sheet, no <Materials>
                        # entry needed or consulted at all
                        CSX_material = CSX.AddMetal(metal.name + '_' + PEC_MATERIAL_NAME)
                        CSX_materials_list.update({materialname: CSX_material})
                    else:
                        # get material type
                        material = materials_list.get_by_name(materialname)

                        if material.type == 'RESISTOR' and material.Rs>0 :
                            # define conducting sheet with sigma calculated from material Rs value and thickness from layer
                            if thickness==0:
                                # thickness not specified in stackup
                                thickness=1e-6 # assume 1 micron for loss calculation, we then calculate Sigma to obtain desired Rs
                            sigma = 1/(thickness*material.Rs)
                            CSX_material = CSX.AddConductingSheet(metal.name + '_' + material.name, conductivity=sigma, thickness=thickness)
                            CSX_materials_list.update({material.name: CSX_material})
                        else:
                            print('WARNING: Invalid material assigned to layer ', metal.name)
                            print(str(material))
                            print('=====> MATERIAL IS REPLACED BY PEC (PERFECT CONDUCTOR) <=====')
                            CSX_material = CSX.AddMetal('PEC_' + material.name)
                            CSX_materials_list.update({material.name: CSX_material})

                    # add Polygon to CSX but no thickness
                    # remember value for MA meshing algorithm, which works on CSX polygons rather than our GDS polygons
                    for points in point_sets:
                        p = CSX_material.AddLinPoly(priority=priority_by_name[metal.name], points=points, norm_dir ='z', elevation=metal.zmin, length=0)
                        poly.CSXpoly = p

                
    return CSX, CSX_materials_list                    


def get_margins (margin):
    """get margins at xmin,xmax,ymin,ymax from user specified data (single value or list)

    Args:
        margin (float or list): single value for equal margings or list for xmin,xmax,ymin,ymax
        Return value: margin at xmin,xmax,ymin,ymax
    """
    # air_around can be specified as single value or array, check what we have here
    if isinstance(margin, list):
        if len(margin)==4:
            margin_xmin = margin[0]
            margin_xmax = margin[1]
            margin_ymin = margin[2]
            margin_ymax = margin[3]
        else:
            print('Error: expected margin to be a single value or a list of 4 values:')
            print('[margin_xmin, margin_xmax, margin_ymin, margin_ymax]')
            print('but instead we have this: ', str(margin))    
            exit(1)
    else:
        # all the same
        margin_xmin = margin_xmax = margin_ymin = margin_ymax = margin

    return margin_xmin, margin_xmax, margin_ymin, margin_ymax

    

def dielectric_box_xy (dielectric, allpolygons, margin):
    """
    Size of a dielectric in the xy plane. A dielectric with an outline (Boundary in the stackup) that is drawn in the
    layout has exactly the size of that outline. All others get the size of the layout plus the dielectric oversize.

    :param dielectric: dielectric layer from stackup reader
    :param allpolygons: from gds reader
    :param margin: (margin_xmin, margin_xmax, margin_ymin, margin_ymax)
    :return: x1, y1, x2, y2
    """
    if outline_is_drawn(dielectric, allpolygons):
        xmin, xmax, ymin, ymax = allpolygons.bounding_box.get_layer_bounding_box(int(dielectric.gdsboundary))
        return xmin, ymin, xmax, ymax
    xmin, xmax, ymin, ymax = allpolygons.get_bounding_box()
    return xmin - margin[0], ymin - margin[2], xmax + margin[1], ymax + margin[3]


def outline_is_drawn (dielectric, allpolygons):
    """True if the dielectric has an outline (Boundary in the stackup) and the layout has shapes on that layer."""
    return dielectric.gdsboundary is not None and int(dielectric.gdsboundary) in allpolygons.bounding_box.bounding_boxes


def dielectrics_in_layout (dielectrics_list, metals_list, allpolygons):
    """
    The dielectrics of the model, without those of chips that are not in the layout. A stackup with several chips can be
    used for a layout that shows only some of them. Without this, the dielectrics of the missing chip would get the size
    of the whole model, as their outlines (Boundary in the stackup) are missing, and fill the place of the others.

    A chip is what stands on one dielectric (Reference in the stackup). It is left out if none of its outlines and none
    of its layers are drawn, and if it is in the place of another dielectric: at the same height, with the same Priority.

    :param dielectrics_list: from stackup reader, not changed
    :param metals_list: from stackup reader
    :param allpolygons: from gds reader
    :return: (dielectrics_list for the model, list of lines to print)
    """
    dielectrics = dielectrics_list.dielectrics
    by_name = {element.name: element for element in metals_list.metals}
    by_name.update({dielectric.name: dielectric for dielectric in dielectrics})
    missing = {d.name for d in dielectrics if d.gdsboundary is not None and not outline_is_drawn(d, allpolygons)}

    def below (element):
        # names of the dielectric or layer itself and of everything it stands on
        names = []
        while element is not None and element.name not in names:
            names.append(element.name)
            element = by_name.get(element.reference)
        return names

    def same_place (a, b):
        return min(a.zmax, b.zmax) - max(a.zmin, b.zmin) > 1e-6 and getattr(a, 'priority', 0) == getattr(b, 'priority', 0)

    left_out, lines = set(), []
    for root in dielectrics:
        target = by_name.get(root.reference)
        if root.name not in missing or root.name in left_out or target is None or target.name in missing:
            continue
        chip = [d for d in dielectrics if root.name in below(d)]
        chip_names = {d.name for d in chip}
        layers = [m for m in metals_list.metals if root.name in below(m)]
        layers += [m for d in chip for m in getattr(d, 'metals_inside', [])]
        if (chip_names <= missing
                and not any(int(m.layernum) in allpolygons.bounding_box.bounding_boxes for m in layers)
                and any(same_place(d, other) for d in chip for other in dielectrics if other.name not in chip_names)):
            left_out |= chip_names
            names = ', '.join(d.name for d in chip)
            numbers = ', '.join(dict.fromkeys(layer_text(int(d.gdsboundary)) for d in chip))
            lines.append(f'Not in this layout, left out of the model: {names} (nothing is drawn on outline layer {numbers})')

    if not left_out:
        return dielectrics_list, lines

    result = copy.copy(dielectrics_list)
    result.dielectrics = [copy.copy(d) for d in dielectrics if d.name not in left_out]
    for d in result.dielectrics:
        d.is_top, d.is_bottom = False, False
    max(result.dielectrics, key=lambda d: d.zmax).is_top = True
    min(result.dielectrics, key=lambda d: d.zmin).is_bottom = True
    return result, lines


def addDielectrics_to_CSX (CSX, CSX_materials_list,  materials_list, dielectrics_list, allpolygons, margin, addPEC, metals_list=None, tand_band=None):
# Add dielectric layers (these extend through simulation area and have no polygons in GDSII)
# metals_list: for the CSXCAD priorities (csx_priorities()), only needed with Priority in the stackup

    # margin defined by user can be single value or list, get that now
    margin_xmin, margin_xmax, margin_ymin, margin_ymax= get_margins (margin)
    priority_by_name, _ = csx_priorities(dielectrics_list, metals_list)
    boxes = []

    for dielectric in dielectrics_list.dielectrics:
        # get CSX material object for this dielectric layers material name
        materialname = dielectric.name
        material = materials_list.get_by_name(dielectric.material)
        if material is None:
            print('ERROR: Material ', materialname, 'for dielectric layer ', dielectric.name, ' is not defined in stackup file. ')
            exit(1)
        
        if materialname in CSX_materials_list.keys():
            # create new material per layer, so that we can enable/disable them in appCSXCAD when used more than once
            materialname = materialname + '_1'
            
        # create CSX material
        CSX_material = _add_material(CSX, materialname, material, material.sigma, tand_band)
        CSX_materials_list.update({materialname: CSX_material})
        # set color for IHP layers, if available
        if material.color:   # None without a Color attribute
            CSX_material.SetColor('#' + material.color, 20)  # transparency value 20, very transparent

        # now that we have a CSX material, add the dielectric body (substrate, oxide etc)
        if dielectric.gdsboundary is not None and not outline_is_drawn(dielectric, allpolygons):
            print(f'WARNING: Dielectric "{dielectric.name}": no shapes were read on its Boundary layer '
                  f'{layer_text(int(dielectric.gdsboundary))}, so it gets the size of the whole model. Draw its outline on '
                  f'that layer and give read_gds() gds_boundary_layers=dielectrics_list.get_boundary_layers().')
        x1, y1, x2, y2 = dielectric_box_xy(dielectric, allpolygons, (margin_xmin, margin_xmax, margin_ymin, margin_ymax))
        start = [x1, y1, dielectric.zmin]
        stop = [x2, y2, dielectric.zmax]
        CSX_material.AddBox(priority=priority_by_name[dielectric.name], start=start, stop=stop)
        boxes.append((dielectric.name, getattr(dielectric, 'priority', 0), tuple(start + stop)))

    _warn_equal_priority_overlaps(boxes)

    # Optional: add a layer of PEC with zero thickness below stackup
    # This is useful if we have air layer around for absorbing boundaries (antenna simulation)
    if addPEC:
        bbox_xmin, bbox_xmax, bbox_ymin, bbox_ymax = allpolygons.get_bounding_box()
        PEC = CSX.AddMetal( 'PEC_bottom' )
        PEC.SetColor("#ffffff", 50) 
        PEC.AddBox(priority=CSX_PRIORITY_PEC_BOTTOM, start=[bbox_xmin - margin_xmin, bbox_ymin - margin_ymin, 0], stop=[bbox_xmax + margin_xmax, bbox_ymax + margin_ymax, 0])

    return CSX, CSX_materials_list  


def port_element_groups(boxes):
    """Elements of one port from the bounding boxes (xmin, xmax, ymin, ymax) of the polygons on its port layer:
    lists of box indices, boxes that touch or overlap (also through others) are one element. In the order of the
    first box of each element."""
    parent = list(range(len(boxes)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (ax0, ax1, ay0, ay1) in enumerate(boxes):
        for j in range(i + 1, len(boxes)):
            bx0, bx1, by0, by1 = boxes[j]
            if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
                parent[root(j)] = root(i)
    groups = {}
    for i in range(len(boxes)):
        groups.setdefault(root(i), []).append(i)
    return sorted(groups.values(), key=lambda members: members[0])


def addPorts_to_CSX (CSX, excite_portnumbers,simulation_ports,FDTD, materials_list, dielectrics_list, metals_list, allpolygons):
# Add polygons   

    # hold CSX material definitions, but only for stackup materials that are actually used
    CSX_materials_list = {}

    # data structure that we write to Palace output directory with information about port Z0 and port dimensions
    all_port_information = []

    # several polygons on one port layer are the elements of one port (MultiElementPort); polygons that touch are
    # one element, with their common bounding box (two lumped ports on a shared edge would both act on it)
    port_polys = {}
    for poly in allpolygons.polygons:
        if metals_list.getbylayernumber(poly.layernum) is None and simulation_ports.get_port_by_layernumber(poly.layernum) is not None:
            port_polys.setdefault(poly.layernum, []).append(poly)
    element_count = {}   # port layer -> number of elements
    element_box = {}     # id(poly) -> bounding box of its element, for the first polygon of each element
    merged_away = set()  # id(poly) of the other polygons of an element
    for layernum, polys in port_polys.items():
        groups = port_element_groups([(p.xmin, p.xmax, p.ymin, p.ymax) for p in polys])
        element_count[layernum] = len(groups)
        for members in groups:
            element_box[id(polys[members[0]])] = (min(polys[m].xmin for m in members), max(polys[m].xmax for m in members),
                                                   min(polys[m].ymin for m in members), max(polys[m].ymax for m in members))
            merged_away.update(id(polys[m]) for m in members[1:])
        if len(groups) < len(polys):
            print(f'Port layer {layernum}: {len(polys)} polygons, touching ones combined into {len(groups)} element(s)')
    port_elements = {}   # port number -> [element lumped ports]

    # add geometries on metal and via layers
    for poly in allpolygons.polygons:
        # each poly knows its layer number
        # get material name for poly, by using metal information from stackup
        metal = metals_list.getbylayernumber (poly.layernum)
        if metal == None: # this layer does not exist in XML stackup
            # found a layer that is not defined in stackup from XML, check if used for ports

            # find port definition for this GDSII source layer number
            port = simulation_ports.get_port_by_layernumber(poly.layernum)
            if port is not None:
                # mark polygon for special handling in meshing
                poly.is_port = True 
                if id(poly) in merged_away:
                    continue     # part of an element made from touching polygons, created with the first of them

                # information for port metadata file
                port_information_data = {}
                port_information_data['portnumber'] = port.portnumber
                port_information_data['Z0'] = port.port_Z0
                port_information_data['direction'] = port.direction.upper()


                portnum = port.portnumber
                port_direction = port.direction.lower()
                port_Z0 = port.port_Z0
                if portnum in excite_portnumbers: # list of excited ports, this can be more than one port number for GSG with composite ports
                    voltage = port.voltage        # only apply source voltage to ports that are excited in this simulation run
                else:
                    voltage = 0                   # passive port in this simulation run
                # polygon, or the bounding box of an element made from touching polygons
                bx_min, bx_max, by_min, by_max = element_box.get(id(poly), (poly.xmin, poly.xmax, poly.ymin, poly.ymax))
                if port.reversed_direction and port.target_layername != None:
                    # in-plane port: polarity from the start/stop order along x or y
                    # (a via port is reversed in z below, openEMS takes the sign from stop - start)
                    xmin = bx_max
                    xmax = bx_min
                    ymin = by_max
                    ymax = by_min
                else:        
                    xmin = bx_min
                    xmax = bx_max
                    ymin = by_min
                    ymax = by_max
                
                # port z coordinates are different between in-plane ports and via ports
                if port.target_layername != None:
                    # in-plane port   
                    port_metal = metals_list.getbylayername(port.target_layername)
                    zmin = port_metal.zmin
                    zmax = port_metal.zmax

                    # size from the box, not from xmin/xmax: those are swapped for -x and -y,
                    # and a negative size gave a negative port inductance in deembed_openEMS.py
                    if 'X' in port.direction.upper():
                        length = bx_max-bx_min
                        width  = by_max-by_min
                    else:    
                        length = by_max-by_min
                        width  = bx_max-bx_min
                    port_information_data['length'] = length                           
                    port_information_data['width']  = width      

                else:
                    # via port 
                    if port.from_layername == 'GND': # special case bottom of simulation box
                        zmin_from = 0
                        zmax_from = 0
                    else:
                        from_metal = metals_list.getbylayername(port.from_layername)
                        if from_metal==None:
                            print('[ERROR] Invalid layer ' , port.from_layername, ' in port definition, not found in XML stackup file!')
                            sys.exit(1)                             
                        zmin_from  = from_metal.zmin
                        zmax_from  = from_metal.zmax
                    
                    if port.to_layername == 'GND': # special case bottom of simulation box
                        zmin_to = 0
                        zmax_to = 0
                    else:
                        to_metal   = metals_list.getbylayername(port.to_layername)
                        if to_metal==None:
                            print('[ERROR] Invalid layer ' , port.to_layername, ' in port definition, not found in XML stackup file!')
                            sys.exit(1)                             
                        zmin_to    = to_metal.zmin
                        zmax_to    = to_metal.zmax
                    
                    # if necessary, swap from and to position
                    if zmin_from < zmin_to:
                        # from layer is lower layer
                        zmin = zmax_from
                        zmax = zmin_to
                    else:    
                        # to layer is lower layer
                        zmin = zmax_to
                        zmax = zmin_from

                    # for port metadata of via ports, check if port is wider in x or y direction
                    size_x = xmax - xmin
                    size_y = ymax - ymin 
                    if size_y > size_x:
                        width = size_y
                    else: 
                        width = size_x

                    # for via port, length is size in z direction
                    length = zmax-zmin
                    port_information_data['length'] = length                            
                    port_information_data['width']  = width      

                port_information_data['xmin'] = xmin                           
                port_information_data['xmax'] = xmax      
                port_information_data['ymin'] = ymin                           
                port_information_data['ymax'] = ymax      
                port_information_data['zmin'] = zmin                           
                port_information_data['zmax'] = zmax      

                all_port_information.append(port_information_data)


                # via port with '-z': from the upper to the lower metal, the opposite polarity of 'z'
                zstart, zstop = (zmax, zmin) if (port.reversed_direction and port.target_layername == None) else (zmin, zmax)
                n_elements = element_count.get(poly.layernum, 1)
                if n_elements == 1:
                    CSX_port = FDTD.AddLumpedPort(portnum, port_Z0, [xmin, ymin, zstart], [xmax, ymax, zstop], port_direction, voltage, priority=150)
                    # store CSX_port in the port object, for evaluation later
                    port.set_CSXport(CSX_port)
                else:
                    # one element of a multielement port: N*Z0, so the N elements in parallel give Z0; own probe names
                    elements = port_elements.setdefault(portnum, [])
                    port_information_data['element'] = len(elements) + 1
                    element = FDTD.AddLumpedPort(portnum, port_Z0 * n_elements, [xmin, ymin, zstart], [xmax, ymax, zstop], port_direction,
                                                 voltage, priority=150, PortNamePrefix=f'e{len(elements) + 1}_')
                    elements.append(element)
                    port.set_CSXport(MultiElementPort(elements, port_Z0))
                    
        # store port metadata for use by external de-embedding algorithm
        all_port_information_struct['ports'] = all_port_information

    return CSX



def addMesh_to_CSX (CSX, allpolygons, dielectrics_list, metals_list, refined_cellsize, max_cellsize, margin, air_around, unit, z_mesh_function, xy_mesh_function, primitives_mesh_setup=None, properties_mesh_setup=None, settings=None):
# Add mesh using default method
    mesh = CSX.GetGrid()
    mesh.SetDeltaUnit(unit)

    # meshing of dielectrics and metals
    no_z_mesh_list = [] # exclude from meshing, specify stackup layer name here

    if z_mesh_function is not None:
        # not used when using easyMesh module, which does xyz meshing all togerther in one call
        mesh = z_mesh_function (mesh, dielectrics_list, metals_list, refined_cellsize, max_cellsize, air_around, no_z_mesh_list)

    # mesh using easyMesh module requires extra parameters
    if xy_mesh_function==util_meshlines.create_xy_using_easyMesh:
        mesh = xy_mesh_function (CSX, dielectrics_list, metals_list, refined_cellsize, max_cellsize, air_around, no_z_mesh_list, primitives_mesh_setup, properties_mesh_setup, settings)
    else:
        mesh = xy_mesh_function (mesh, allpolygons, margin, air_around, refined_cellsize, max_cellsize)
        # every port needs a mesh line inside it in x and y, or it excites nothing
        mesh, _ = util_meshlines.add_port_mesh_lines(mesh, allpolygons)

    return mesh


BOX_SIDES = ('xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax')   # the order in settings['Boundaries'] and ['air_around']


def _pml_cells (boundary):
    """Number of absorbing mesh cells of a boundary as openEMS takes it: 8 for 'PML_8' and for 3, else 0."""
    if isinstance(boundary, str):
        size = boundary.upper().removeprefix('PML_')
        return int(size) if size.isdigit() and size != boundary else 0
    return 8 if boundary == 3 else 0


def _is_air (material):
    return (material is not None and material.type.upper() == 'DIELECTRIC' and material.eps == 1
            and not material.sigma and not material.tand)


def pml_notes (mesh, boundaries, allpolygons, materials_list, dielectrics_list, metals_list, margin, max_cellsize, unit):
    """
    Are the absorbing cells of PML boundaries outside of the chip? openEMS takes them from the mesh: the outermost 8
    cells at a side with 'PML_8'. Nothing keeps them out of the layout, and there the simulation can become unstable: a
    line with 10 um margin (run_line_full2port.py has 50 um) gained energy without end.

    :param mesh: the finished mesh
    :param boundaries: six boundaries as in settings['Boundaries'], or None if they are not known
    :param max_cellsize: largest mesh cell, in geometry units
    :return: list of lines to print: a warning for sides where the cells reach into the layout, a note for sides where
             they are outside of the layout, but not all of them in air
    """
    if boundaries is None or len(boundaries) != 6:
        return []
    cells = [_pml_cells(boundary) for boundary in boundaries]
    used = [metal for metal in metals_list.metals if metal.is_used]
    if not any(cells) or not used:
        return []

    # size of the layout and of the chip (layout and dielectrics other than air), in the order of BOX_SIDES
    layout = [*allpolygons.get_bounding_box(), min(metal.zmin for metal in used), max(metal.zmax for metal in used)]
    chip = list(layout)
    for dielectric in dielectrics_list.dielectrics:
        if not _is_air(materials_list.get_by_name(dielectric.material)):
            x1, y1, x2, y2 = dielectric_box_xy(dielectric, allpolygons, get_margins(margin))
            size = (x1, x2, y1, y2, dielectric.zmin, dielectric.zmax)
            chip = [(max if side % 2 else min)(chip[side], size[side]) for side in range(6)]

    in_layout, in_chip = [], []
    for side, count in enumerate(cells):
        if not count:
            continue
        lines = mesh.GetLines('xyz'[side//2], do_sort=True)
        count = min(count, len(lines) - 1)
        # how far the inner end of the absorbing cells is inside of the layout or the chip
        inner, sign = (lines[-1 - count], -1) if side % 2 else (lines[count], 1)
        for edge, found in ((layout[side], in_layout), (chip[side], in_chip)):
            if sign*(inner - edge) > 1e-3:
                found.append((side, sign*(inner - edge)))
                break

    def text (found):
        return ', '.join(f'{BOX_SIDES[side]} ({depth*unit*1e6:.1f} um)' for side, depth in found)

    def enough (found):
        air = math.ceil(max(cells[side] for side, _ in found)*max_cellsize)
        return f"settings['air_around'] = {air} at these sides is always enough"

    notes = []
    if in_layout:
        notes.append('[WARNING] The absorbing cells of the PML boundary reach into the layout, the simulation can be '
                     f'unstable and never end, or give wrong results: {text(in_layout)}. Add air around the '
                     f'model: {enough(in_layout)}.')
    if in_chip:
        notes.append('Note: the absorbing cells of the PML boundary are not all in air, they reach into the dielectrics '
                     f'of the chip: {text(in_chip)}. For a chip in air, {enough(in_chip)}.')
    return notes


def addFielddumps_to_CSX (FDTD, CSX, all_field_dumps, allpolygons, metals_list):
# Add field dumps for time and frequency domain and nf2ff, if any
    if all_field_dumps.count > 0:
        for field_dump in all_field_dumps.field_dumps:
            if isinstance(field_dump, time_dump):
                Dump = CSX.AddDump(field_dump.name, 
                                     file_type=field_dump.file_type, 
                                     dump_type=field_dump.dump_type, 
                                     sub_sampling=field_dump.subsampling)

            elif isinstance(field_dump, frequency_dump):
                Dump = CSX.AddDump(field_dump.name, 
                                     file_type=field_dump.file_type, 
                                     dump_type=field_dump.dump_type, 
                                     frequency=field_dump.frequency, 
                                     sub_sampling=field_dump.subsampling)

            # add dump box
            if allpolygons.bounding_box.bounding_boxes.get(field_dump.source_layernum) is None:
                # get_layer_bounding_box() falls back to the global bounding box for a layer without polygons
                print(f"WARNING: no polygons on layer {field_dump.source_layernum} for field dump '{field_dump.name}', "
                      f"dump box uses the bounding box of the entire layout instead. "
                      f"Add layernumbers.extend(field_dumps.dumplayers) before read_gds().")
            xmin, xmax, ymin, ymax  = allpolygons.get_layer_bounding_box(field_dump.source_layernum)
            zmin = metals_list.getbylayername(field_dump.from_layername).zmin + field_dump.offset_bottom
            zmax = metals_list.getbylayername(field_dump.to_layername).zmax + field_dump.offset_top
            Dump.AddBox([xmin,ymin,zmin], [xmax,ymax,zmax])
    

class CaseInsensitiveSettings (MutableMapping):
    # view on the user's settings dict with case-insensitive key lookup: settings['numthreads']
    # is found when the code asks for settings['numThreads']. Writes go to the user's dict, under the
    # spelling already used there. If a key is set in several spellings, the exact spelling wins.
    _reported = set()

    def __init__ (self, settings):
        self.settings = settings.settings if isinstance(settings, CaseInsensitiveSettings) else settings

    def _find (self, key):
        if not isinstance(key, str):
            return key
        matches = [k for k in self.settings if isinstance(k, str) and k.lower() == key.lower()]
        if not matches:
            return key
        found = key if key in matches else matches[0]
        others = [k for k in matches if k != found]
        report = (key, tuple(matches))
        if report not in CaseInsensitiveSettings._reported:
            CaseInsensitiveSettings._reported.add(report)
            if found != key:
                print(f"Note: settings['{found}'] is used as settings['{key}']")
            for other in others:
                try:
                    differ = bool(self.settings[other] != self.settings[found])
                except Exception:
                    differ = self.settings[other] is not self.settings[found]
                if differ:
                    print(f"WARNING: settings['{found}'] and settings['{other}'] are both set, with different values. "
                          f"Using settings['{found}'] = {self.settings[found]!r}")
        return found

    def __getitem__ (self, key):
        return self.settings[self._find(key)]

    def __setitem__ (self, key, value):
        self.settings[self._find(key)] = value

    def __delitem__ (self, key):
        del self.settings[self._find(key)]

    def __iter__ (self):
        return iter(self.settings)

    def __len__ (self):
        return len(self.settings)


_printed_once = set()   # messages that are the same for every port excitation of a model run


def _print_once (message):
    # Model scripts call setupSimulation() and runSimulation() once per port excitation; messages that
    # don't change between excitations are only printed the first time
    if message not in _printed_once:
        _printed_once.add(message)
        print(message)


def _openEMS_has_gpu_engine ():
    # openEMS with the GPU engine (built from master after v0.37.0) documents engine='gpu' in Run().
    # Older releases, v0.37.0 included, have no GPU engine and silently ignore an unknown --engine
    # value: the simulation then runs on the CPU without an error. None if it can't be told.
    doc = getattr(openEMS.Run, '__doc__', None)
    if not doc:
        return None
    return "'gpu'" in doc


def _openEMS_has_gpu_device_option ():
    # openEMS with the gpu_device option documents it in Run(). Older ones, v0.37.0 included, stop
    # with an unknown-option error if it is passed. None if it can't be told.
    doc = getattr(openEMS.Run, '__doc__', None)
    if not doc:
        return None
    return 'gpu_device' in doc


def _openEMS_reads_engine_variable ():
    # openEMS that takes the engine from the environment variable OPENEMS_ENGINE documents it in
    # Run(). Older ones, v0.37.0 and the first builds with the GPU engine, ignore the variable.
    # None if it can't be told.
    doc = getattr(openEMS.Run, '__doc__', None)
    if not doc:
        return None
    return 'OPENEMS_ENGINE' in doc


def _check_engine (engine, source="settings['engine']"):
    if engine and str(engine).lower().startswith('gpu'):
        if _openEMS_has_gpu_engine() is False:
            _print_once(f"[WARNING] {source} = '{engine}': the installed openEMS has no GPU engine. "
                        "It ignores this setting and runs on the CPU. The GPU engine needs openEMS built "
                        "from its current source code, see 'Running on the GPU' in the user's guide.")


def _engine_options (engine, gpu_device):
    # openEMS Run() options for the engine, and the engine for the log file (None: openEMS default).
    # Without settings['engine'], openEMS after v0.37.0 takes the engine from the environment
    # variable OPENEMS_ENGINE, if set.
    options = {}
    used_engine = None
    if engine:
        options['engine'] = engine
        used_engine = engine
        _check_engine(engine)
    elif os.environ.get('OPENEMS_ENGINE'):
        if _openEMS_reads_engine_variable() is False:
            _print_once(f"[WARNING] OPENEMS_ENGINE = '{os.environ['OPENEMS_ENGINE']}': the installed openEMS "
                        "doesn't read this environment variable and runs its default engine. Use "
                        "settings['engine'] instead.")
        else:
            used_engine = os.environ['OPENEMS_ENGINE'] + ' (from OPENEMS_ENGINE)'
            _check_engine(os.environ['OPENEMS_ENGINE'], 'OPENEMS_ENGINE')
    if gpu_device is not None:
        if _openEMS_has_gpu_device_option() is False:
            _print_once(f"[WARNING] settings['gpu_device'] = {gpu_device}: the installed openEMS has no "
                        "gpu_device option, the setting is ignored. It needs openEMS built from its "
                        "current source code, see 'Running on the GPU' in the user's guide.")
        else:
            options['gpu_device'] = int(gpu_device)
            if used_engine:
                used_engine += f', gpu_device={int(gpu_device)}'
    return options, used_engine


def _case_insensitive (settings):
    # settings[] keys are case-insensitive, see CaseInsensitiveSettings
    return None if settings is None else CaseInsensitiveSettings(settings)


def setupSimulation (excite_portnumbers=None,
                     simulation_ports=None, 
                     FDTD=None, 
                     materials_list=None, 
                     dielectrics_list=None, 
                     metals_list=None, 
                     allpolygons=None, 
                     max_cellsize=None, 
                     refined_cellsize=None, 
                     margin=None, 
                     unit=None, 
                     z_mesh_function=util_meshlines.create_z_mesh, 
                     xy_mesh_function=util_meshlines.create_xy_mesh_from_polygons, 
                     air_around=0, 
                     field_dumps=False,
                     settings=None,
                     fill_factor_correction=False,
                     fstart=None,
                     fstop=None,
                     boundaries=None):

    # This is the unction for model creation because we need to create and run separate CSX
    # for each excitation. For S11,S21 we only need to excite port 1, but for S22,S12
    # we need to excite port 2. This requires separate CSX with different port settings.

    # This function can be called in two ways: 
    # 1) by all those positional parameters or 
    # 2) by passing just FDTD and settings dictionary, where everything is inside the settings dict

    settings = _case_insensitive(settings)

    if dielectrics_list is None:
        if settings is not None:
            _print_once('Getting simulation settings from "settings" dictionary')
            # This is option 2, everything is inside the settings dict and we need to get it from there
            excite_portnumbers = settings['excite_portnumbers']
            simulation_ports   = settings['simulation_ports']
            materials_list     = settings['materials_list']
            dielectrics_list   = settings['dielectrics_list']
            metals_list        = settings['metals_list']
            allpolygons        = settings['allpolygons']
            refined_cellsize   = settings['refined_cellsize']
            margin             = settings['margin']
            unit               = settings['unit']
            z_mesh_function    = settings.get('z_mesh_function',util_meshlines.create_z_mesh) 
            xy_mesh_function   = settings.get('xy_mesh_function', util_meshlines.create_xy_mesh_from_polygons)
            air_around         = settings.get('air_around', 0)
            field_dumps        = settings.get('field_dumps', False)

            # calculate maximum cellsize from wavelength in dielectric
            fstop = settings.get('fstop',None)
            unit  = settings.get('unit',None)
            cpw   = settings.get('cells_per_wavelength',None)
            if (fstop is not None) and (unit is not None) and (cpw is not None):
                wavelength_air = 3e8/fstop / unit
                max_cellsize = (wavelength_air)/(np.sqrt(materials_list.eps_max)*cpw) 
            else:
                max_cellsize       = settings.get('max_cellsize',None)
                if max_cellsize is None:
                    print('If fstop, units and cells_per_wavelength are not included in settings, you must specify max_cellsize value')
                    exit(1)                    

        else:
            print('If positional parameters are not defined in setupSimulation, you must provide valid "settings" dictionary instead')                
            exit(1)

        if FDTD is None:
            print('FDTD must be passed to setupSimulation as named parameter, i.e. "FDTD=FDTD" in parameters')                
            exit(1)


    CSX = ContinuousStructure()
    FDTD.SetCSX(CSX)

    # check if easyMesh is enabled
    if settings is not None:
        if settings.get('easyMesh', False):
            # load easyMesh module
            try: 
                from easyMesh import enhance_csx_for_auto_mesh, enhance_FDTD_for_auto_mesh
                # configure easyMesh
                primitives_mesh_setup = {}
                properties_mesh_setup = {}
                CSX = enhance_csx_for_auto_mesh(CSX, primitives_mesh_setup)
                FDTD = enhance_FDTD_for_auto_mesh(FDTD, primitives_mesh_setup)        
                xy_mesh_function=util_meshlines.create_xy_using_easyMesh
                z_mesh_function=None
            except ImportError:
                # easymesh module not found
                print("\n\nERROR: could not load Python module easyMesh, available at https://github.com/MustafaAlchalabi/easyMesh4openEMS")    
                print("==> settings['easyMesh']=True is ignored until you install that module!\n\n")
                settings['easyMesh']=False

    # the kinds of simulation the stackup names (Simulators="FDTD FEM_EM FEM_thermal"): a warning only, the
    # designer chooses the stackup
    if metals_list is not None:
        note = util_stackup_reader.simulator_note(metals_list, 'FDTD')
        if note:
            _print_once(note)
    # temperature coefficients of conductivity and Rs (stackup format 4.0) at settings['temperature'] (degC);
    # without it, the values of the stackup are used as they are
    temperature = settings.get('temperature') if settings is not None else None
    if temperature is not None and materials_list is not None:
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            print(f"ERROR: settings['temperature'] = {temperature!r} must be a number (degC)")
            exit(1)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            materials_list = materials_list.at_temperature(temperature)
        for line in printed.getvalue().splitlines():
            _print_once(line)

    # scale via conductivity by the fill factor of merged via arrays
    if settings is not None:
        fill_factor_correction = fill_factor_correction or settings.get('fill_factor_correction', False)
    fill_factor_correction = _apply_fill_factor_correction(allpolygons, materials_list, metals_list, fill_factor_correction)

    # leave out the chips of the stackup that are not in this layout
    if metals_list is not None:
        dielectrics_list, lines = dielectrics_in_layout(dielectrics_list, metals_list, allpolygons)
        for line in lines:
            _print_once(line)

    # loss tangent of dielectrics: fitted over the frequency range of the model
    if settings is not None:
        fstart, fstop = settings.get('fstart', fstart), settings.get('fstop', fstop)
    tand_band = (fstart, fstop)
    if materials_list is not None:
        note = _loss_tangent_note(materials_list, dielectrics_list, metals_list, allpolygons)
        if note:
            _print_once(note)

    # add geometries and return list of used materials
    CSX, CSX_materials_list = addGeometry_to_CSX (CSX, excite_portnumbers,simulation_ports,FDTD, materials_list, dielectrics_list, metals_list, allpolygons, fill_factor_correction, tand_band=tand_band)
    CSX, CSX_materials_list = addDielectrics_to_CSX (CSX, CSX_materials_list,  materials_list, dielectrics_list, allpolygons, margin, addPEC=False, metals_list=metals_list, tand_band=tand_band)

    # add ports, return CSX and port metadata for saving to JSON
    CSX = addPorts_to_CSX (CSX, excite_portnumbers,simulation_ports,FDTD, materials_list, dielectrics_list, metals_list, allpolygons)

    # add units and model name to port information metadata
    all_port_information_struct['unit'] = unit
    
    # check which layers are actually used, this information is required for meshing in z direction
    # mark if polygon is a via
    if metals_list is not None: 
      for poly in allpolygons.polygons:
        layernum = poly.layernum
        metal = metals_list.getbylayernumber(layernum)

        if metal is not None:
            metal.is_used = True
            # set polygon via property, used later for meshing
            poly.is_via = metal.is_via

    # add mesh
    easyMesh = False
    if settings is not None:
        easyMesh = settings.get('easyMesh', False)
    if easyMesh:        
        mesh = addMesh_to_CSX (CSX, allpolygons, dielectrics_list, metals_list, refined_cellsize, max_cellsize, margin, air_around, unit, z_mesh_function, xy_mesh_function, primitives_mesh_setup=primitives_mesh_setup, properties_mesh_setup=properties_mesh_setup, settings=settings )
    else:    
        mesh = addMesh_to_CSX (CSX, allpolygons, dielectrics_list, metals_list, refined_cellsize, max_cellsize, margin, air_around, unit, z_mesh_function, xy_mesh_function)


    if field_dumps is not False:
        addFielddumps_to_CSX (FDTD, CSX, field_dumps, allpolygons, metals_list)

    # display mesh information (line count and smallest mesh cells), once per model: the mesh is created
    # again for every port excitation, but is the same
    meshinfo = util_meshlines.get_mesh_information(mesh)
    _print_once(meshinfo)

    # PML boundaries absorb in the outermost mesh cells: these must be outside of the layout
    if settings is not None:
        boundaries = settings.get('Boundaries', boundaries)
    if boundaries is not None and metals_list is not None:
        for note in pml_notes(mesh, boundaries, allpolygons, materials_list, dielectrics_list, metals_list, margin,
                              max_cellsize, unit):
            _print_once(note)

    return FDTD


@contextlib.contextmanager
def _c_number_format ():
  # openEMS and CSXCAD write the numbers of their XML files in the C library's number format (locale).
  # A program that has set the locale from the environment, as Qt does from LANG, then gets decimal
  # commas (endCriteria="0,0001" with LANG=de_DE), which the openEMS binary does not read as the number,
  # and the CSX hash changes. Written with the C number format, then the previous one is set again.
  previous = locale.setlocale(locale.LC_NUMERIC)
  locale.setlocale(locale.LC_NUMERIC, 'C')
  try:
    yield
  finally:
    locale.setlocale(locale.LC_NUMERIC, previous)


def _write_model_xml (FDTD, CSX, filename, excitation_path, run_options):
    # The complete openEMS model, FDTD setup (excitation, end criteria, boundaries) and CSX, as the
    # openEMS binary reads it: FDTD.Write2XML, openEMS v0.37.0 and newer. Older versions only write
    # the CSX (geometry, mesh, ports), which AppCSXCAD shows but the openEMS binary can't run.
    # Engine, GPU device, thread count and verbosity are command line options of openEMS, never part
    # of the file: the printed command has those of run_options, the options of FDTD.Run()
    if hasattr(FDTD, 'Write2XML'):
        with _c_number_format():
            written = FDTD.Write2XML(filename)
        if written:
            command = f'openEMS {os.path.basename(filename)}'
            for key, option in (('engine', '--engine'), ('gpu_device', '--gpu-device'),
                                ('numThreads', '--numThreads'), ('verbose', '--verbose')):
                if run_options.get(key):   # numThreads 0: automatic, the openEMS default
                    command += f' {option}={run_options[key]}'
            print(f'openEMS command line: cd "{excitation_path}" && {command}')
            return
        # incomplete setup (no excitation): openEMS reports the missing part
        print(f'[WARNING] openEMS could not write the complete model to {filename}, writing the geometry only')
    else:
        _print_once('[INFO] This openEMS writes the geometry, mesh and ports to the model file, but not the FDTD setup: '
                    'running the model file from the command line needs openEMS v0.37.0 or newer')
    with _c_number_format():
        CSX.Write2XML(filename)


def _hash_of_CSX (CSX, excitation_path):
    # hash of the CSX file (geometry, mesh, ports) alone, as before the model file held the FDTD setup
    # too: results simulated with an earlier version keep their hash. The FDTD setup comes from the
    # model script, whose hash is part of the model hash.
    CSX_file = os.path.join(excitation_path, 'hash_CSX.xml')
    with _c_number_format():
        CSX.Write2XML(CSX_file)
    try:
        return calculate_sha256_of_file(CSX_file)
    finally:
        os.remove(CSX_file)


def runSimulation (excite_portnumbers=None,
                   FDTD=None, 
                   sim_path=None, 
                   model_basename=None, 
                   preview_only=None, 
                   postprocess_only=None, 
                   force_simulation=False,
                   no_gui = False,
                   numThreads=None,
                   resonance_estimation=False,
                   engine=None,
                   gpu_device=None,
                   settings=None):
    # This function runs the actual simulation in openEMS

    # This function can be called in two ways: 
    # 1) by all those positional parameters or 
    # 2) by passing just FDTD and settings dictionary, where everything is inside the settings dict

    settings = _case_insensitive(settings)

    if excite_portnumbers is None:
        if settings is not None:
            _print_once('Getting simulation settings from "settings" dictionary')
            # This is option 2, everything is inside the settings dict and we need to get it from there
            excite_portnumbers = settings['excite_portnumbers']
            sim_path           = settings['sim_path']
            model_basename     = settings['model_basename']
            preview_only       = settings.get('preview_only',False)
            postprocess_only   = settings.get('postprocess_only','')
            force_simulation   = settings.get('force_simulation', False)
            no_gui             = settings.get('no_gui', False)
            numThreads         = settings.get('numThreads', 0)
            resonance_estimation = settings.get('resonance_estimation', False)
            engine             = settings.get('engine', None)
            gpu_device         = settings.get('gpu_device', None)
        else:
            print('If positional parameters are not defined in setupSimulation, you must provide valid "settings" dictionary instead')                
            exit(1)

        if FDTD is None:
            print('FDTD must be passed to setupSimulation as named parameter, i.e. "FDTD=FDTD" in parameters')                
            exit(1)

    # If no_gui is enabled, always start simulation even if preview_only is True
    # and force re-simulation, even if results already exist
    if no_gui:
        preview_only = False
        postprocess_only = False

    # numThreads is optional, setting this to 0 will use automatic thread detection in openEMS solver
    if numThreads is None:
        numThreads = 0

    # engine is optional: 'gpu' for the GPU engine of openEMS, 'cpu' for its new CPU engine.
    # The value is passed to openEMS as it is. If not set, the engine option is not passed
    # and openEMS uses its default (the multithreaded SSE engine).
    # gpu_device is optional: the GPU of the GPU engine (default: the best device).
    # verbose 1: openEMS prints the model statistics (cells, memory, timestep) and, for the GPU
    # engine, the list of GPU devices, about 30 lines per excitation
    run_options = {'numThreads': numThreads, 'verbose': 1}
    engine_options, used_engine = _engine_options(engine, gpu_device)
    run_options.update(engine_options)
       

    # Write JSON with port information to simulation data directory, used for external de-embedding
    # This might be called multiple times if there are multiple excitations, but never mind ...
    port_information_file = os.path.join(sim_path, 'port_information.json')
    _print_once('Creating port information metadata file ' + port_information_file)
    all_port_information_struct['name'] = model_basename 
    with open(port_information_file, 'w', encoding='utf-8') as f:
        json.dump(all_port_information_struct, f, ensure_ascii=False, indent=4)
    f.close()


    excitation_path = utilities.get_excitation_path (sim_path, excite_portnumbers)

    if not postprocess_only:
        # write the model file: the complete openEMS model (FDTD setup + CSX), which the openEMS
        # binary can run from the command line
        CSX_file = os.path.join(excitation_path, model_basename + '.xml')
        CSX = FDTD.GetCSX()
        _write_model_xml(FDTD, CSX, CSX_file, excitation_path, run_options)

        # Check if we can read a hash file from the result folder
        existing_data_hash = get_hash_from_data_folder(excitation_path)

        # Create hash of newly created CSX file and of the calling model script (only the part of
        # it up to and including the runSimulation() call), we will store that to result folder when
        # simulation is finished. This will enable checking for pre-existing data of the exact same
        # model. The calling script is included because settings like numThreads or EndCriteria are
        # only ever passed to the solver at runtime and never end up in the CSX file, so a CSX-only
        # hash would miss changes to them. Only hashing up to the call (not the whole file) means
        # editing your own post-processing/plotting code below that call still doesn't force a
        # re-solve.
        caller_frame = inspect.stack()[1]
        CSX_hash = _hash_of_CSX(CSX, excitation_path)
        script_hash = calculate_script_hash_up_to_line(caller_frame.filename, caller_frame.lineno)
        model_hash = calculate_combined_hash([CSX_hash, script_hash])
        model_changed = (existing_data_hash != model_hash) or force_simulation

        # preview model - shown whenever requested (i.e. not no_gui), regardless of whether the
        # model hash matches a previous run. Only the FDTD solve itself is skipped below when
        # the model is unchanged - the preview always reflects the current model.
        if 1 in excite_portnumbers and not no_gui:  # only for first port excitation
            print('Starting AppCSXCAD 3D viewer with file: \n', CSX_file)
            print('Close AppCSXCAD to continue or press <Ctrl>-C to abort')

            # for Linux, send warnings and errors to nowhere, so that we don't trash console with vtk warnings
            if os.name == 'posix':
                suffix = ' 2>/dev/null'
            else:
                suffix = ''

            ret = os.system(AppCSXCAD_BIN + ' "{}"'.format(CSX_file) + suffix)
            if ret != 0:
                print('[ERROR] AppCSXCAD failed to launch. Exit code: ', ret)
                sys.exit(1)

        if not preview_only:  # start simulation
            if model_changed:
                # Hash is different or not found, or simulation is forced
                print('Starting FDTD simulation for excitation ', str(excite_portnumbers))
                # extended signals from an earlier run would otherwise be used for the new data
                _resonance_estimation.remove_results(excitation_path)
                monitor = None
                if resonance_estimation:
                    # stops openEMS once the extrapolated S-parameters have converged, see util_resonance_estimation
                    if hasattr(FDTD, 'SetAbort'):
                        FDTD.SetAbort(False)   # same FDTD object for all excitations: reset an earlier stop
                    with open(CSX_file, 'r') as f:
                        has_dumps = '<DumpBox' in f.read()
                    if has_dumps:
                        # field dumps and nf2ff collect their data during the run: stopping early would
                        # truncate them, so only the port signals are extended after the run
                        print('[resonance_estimation] Model has field dumps or nf2ff: openEMS runs to its '
                              'energy limit, only the port signals are extended afterwards')
                    else:
                        monitor = _resonance_estimation.Monitor(FDTD, sim_path, excitation_path, excite_portnumbers)
                        monitor.start()
                try:
                    start = time.perf_counter()
                    # Python buffers its output when it is not a terminal (e.g. in a log window), openEMS
                    # does not: flush, so that the messages appear in the right order
                    sys.stdout.flush()
                    error_code = FDTD.Run(excitation_path, **run_options)  # BE CAREFUL WITH COMMAND LINE OPTIONS HERE! Some openEMS releases will fail for repeated runs with multiple excitations.
                    end = time.perf_counter()
                    # FDTD.Run() doesn't raise an exception if the setup fails (e.g. no usable GPU device
                    # for engine='gpu'), it returns the error code: stop here instead of reporting success
                    if error_code:
                        print(f'[ERROR] openEMS setup failed for excitation {excite_portnumbers}, error code {error_code}, see the openEMS messages above')
                        sys.exit(1)
                    if resonance_estimation:
                        if monitor is not None:
                            monitor.finish()
                        abort_file = os.path.join(excitation_path, 'ABORT')
                        if os.path.exists(abort_file):
                            os.remove(abort_file)
                        _resonance_estimation.finalize(sim_path, excitation_path, excite_portnumbers, monitor)
                    run_time_seconds = int(end-start)

                    print('FDTD simulation completed successfully for excitation ', str(excite_portnumbers), flush=True)
                    # Now that simulation created output data, write the hash of the underlying model. This will help to identify existing data for this model.
                    write_hash_to_data_folder(excitation_path, model_hash)
                except AssertionError as e:
                    print('[ERROR] AssertionError during FDTD simulation: ', e)
                    sys.exit(1)

                # write some timing and thread count information to log file
                logfile_name = os.path.join(excitation_path, 'time_information.txt')
                logfile = open(logfile_name, "w")
                if numThreads==0:
                    logfile.write('Simulation using automatic thread count set by solver\n')
                else:
                    logfile.write(f'Simulation enforcing numThreads={numThreads} in model file\n')
                if used_engine:
                    logfile.write(f'Simulation using openEMS engine={used_engine}\n')
                computer_name = socket.gethostname()
                logfile.write(f'Host name: {computer_name} \n')
                logfile.write(f'openEMS solve time for this excitation: {run_time_seconds} seconds\n')
                logfile.close()
            else:
                print('Data for this model already exists, skipping simulation!')
                print('To force re-simulation, add parameter "force_simulation=True" to the runSimulation() call.')

    return excitation_path


def runOpenEMS (excite_ports, settings):
    # This is the all-in-one simulation function that creates openEMS model and runs all ports, on eafter another

    settings = _case_insensitive(settings)

    # get settings from simulation model
    preview_only = settings.get('preview_only', False)
    postprocess_only = settings.get('postprocess_only', False)


    if not postprocess_only:
        unit    = settings.get('unit', 1e-6) # unit defaults to micron
        margin  = settings['margin']   # oversize of dielectric layers relative to drawing

        fstart  = settings['fstart']
        fstop   = settings['fstop']
        numfreq = settings.get('numfreq', 401)

        
        energy_limit = settings['energy_limit']
        refined_cellsize = settings['refined_cellsize']
        cells_per_wavelength = settings['cells_per_wavelength']
        Boundaries = settings['Boundaries']

        simulation_ports = settings['simulation_ports'] 
        materials_list = settings['materials_list']
        dielectrics_list = settings['dielectrics_list'] 
        metals_list = settings['metals_list'] 
        allpolygons = settings['allpolygons'] 

        sim_path = settings['sim_path'] 
        model_basename = settings['model_basename'] 

        numThreads = settings.get('numThreads', 0)

        # before the simulation, not when the S-parameters are written after it
        wrong_numbers = simulation_ports.check_port_numbers()
        if wrong_numbers:
            print('[ERROR]', wrong_numbers)
            sys.exit(1)

        # calculate wavelength and max_cellsize in project units
        wavelength_air = 3e8/fstop / unit
        max_cellsize = (wavelength_air)/(np.sqrt(materials_list.eps_max)*cells_per_wavelength) 

        # define excitation and stop criteria and boundaries
        FDTD = openEMS(EndCriteria=np.exp(energy_limit/10 * np.log(10)))
        FDTD.SetGaussExcite( (fstart+fstop)/2, (fstop-fstart)/2 )
        FDTD.SetBoundaryCond( Boundaries )

        for port in simulation_ports.ports:
            setupSimulation   ([port.portnumber], 
                                simulation_ports, 
                                FDTD, 
                                materials_list, 
                                dielectrics_list, 
                                metals_list, 
                                allpolygons, 
                                max_cellsize, 
                                refined_cellsize, 
                                margin, 
                                unit, 
                                xy_mesh_function=util_meshlines.create_xy_mesh_from_polygons,
                                air_around=settings.get('air_around', 0),
                                fill_factor_correction=settings.get('fill_factor_correction', False),
                                fstart=fstart,
                                fstop=fstop,
                                boundaries=Boundaries)
            
            runSimulation  ([port.portnumber], 
                                FDTD, 
                                sim_path, 
                                model_basename, 
                                preview_only, 
                                False,
                                no_gui = settings.get('no_gui', False),
                                numThreads = numThreads,
                                resonance_estimation = settings.get('resonance_estimation', False),
                                engine = settings.get('engine', None),
                                gpu_device = settings.get('gpu_device', None))        
    

        # Initialize an empty matrix for S-parameters
        num_ports = simulation_ports.portcount
        s_params = np.empty((num_ports, num_ports, numfreq), dtype=object)

        # Define frequency resolution. Due to FFT from Empire time domain results, 
        # this is postprocessing and we can change it again at any time.
        f = np.linspace(fstart, fstop, numfreq)

        # Populate the S-parameter matrix with simulation results
        for i in range(1, num_ports + 1):
            for j in range(1, num_ports + 1):
                s_params[i-1, j-1] = utilities.calculate_Sij(i, j, f, sim_path, simulation_ports)

        # Write to Touchstone *.snp file
        snp_name = os.path.join(sim_path, model_basename + '.s' + str(num_ports) + 'p')
        utilities.write_snp(s_params, f, snp_name, z0=simulation_ports.get_reference_impedance())

        print('Created S-parameter output file at ', snp_name)




# Utility functions for hash file.
# By creating and storing a hash of the CSX file and of the calling model script (up to the
# runSimulation() call) to the result folder when simulation is finished, we can identify
# pre-existing data of the exact same model. In this case, we can skip simulation.

def calculate_sha256_of_file(filename):
    import hashlib
    sha256_hash = hashlib.sha256()
    with open(filename, 'rb') as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)

    return sha256_hash.hexdigest()

def calculate_script_hash_up_to_line(filename, upto_line):
    # SHA-256 of a script's content from its start through upto_line (1-indexed, inclusive) only.
    # Used to fold the calling model script into the change-detection hash without also reacting to
    # edits further down in that same file (e.g. post-processing/plotting code that runs after the
    # runSimulation() call and can't affect the model itself). Missing files are hashed as empty,
    # so a hash is still produced even if the caller can't be identified (e.g. an interactive session).
    import hashlib
    sha256_hash = hashlib.sha256()
    if filename and os.path.isfile(filename):
        with open(filename, 'rb') as f:
            for line_number, line in enumerate(f, start=1):
                if line_number > upto_line:
                    break
                sha256_hash.update(line)

    return sha256_hash.hexdigest()

def calculate_combined_hash(hash_values):
    # Combine several hex-digest strings into a single hash, so that a mismatch in any of them
    # changes the result.
    import hashlib
    combined_hash = hashlib.sha256()
    for value in hash_values:
        if value:
            combined_hash.update(value.encode('utf-8'))

    return combined_hash.hexdigest()

def write_hash_to_data_folder (excitation_path, hash_value):
    filename = os.path.join(excitation_path, 'simulation_model.hash')
    hashfile = open(filename, 'w')
    hashfile.write(str(hash_value))
    hashfile.close() 

def get_hash_from_data_folder (excitation_path):
    filename = os.path.join(excitation_path, 'simulation_model.hash')
    hashvalue = ''
    if os.path.isfile(filename):
        hashfile = open(filename, "r")
        hashvalue = hashfile.read()
        hashfile.close()
    return hashvalue

