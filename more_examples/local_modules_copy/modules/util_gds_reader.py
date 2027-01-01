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

# Extract objects from layers in GDSII file

__version__ = "1.5.0"

import gdstk
import numpy as np
import os

from shapely import STRtree, unary_union

from .util_stackup_reader import layer_text, split_layer_id
from shapely.geometry import LineString
from shapely.geometry import Polygon as ShapelyPolygon
from shapely.ops import split
from shapely.validation import make_valid



def _signed_area (points):
  x, y = points[:, 0], points[:, 1]
  return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _hole_free_pieces (shape):
  """The polygons of a shapely geometry, each cut until it has no hole (a vertical cut through every hole)."""
  todo = [g for g in getattr(shape, 'geoms', [shape]) if g.geom_type == 'Polygon' and not g.is_empty]
  done = []
  while todo:
    polygon = todo.pop()
    if not polygon.interiors:
      done.append(polygon)
      continue
    x = polygon.interiors[0].centroid.x
    _, ymin, _, ymax = polygon.bounds
    todo += [g for g in split(polygon, LineString([(x, ymin - 1), (x, ymax + 1)])).geoms if g.area > 0]
  return done


def _with_holes_cut (polygons):
  """A gdstk boolean or offset result, with every hole cut out of its shape. gdstk returns every outline
  counter-clockwise and normally links a hole to its outline (a keyhole polygon), but in some unions of many shapes
  (gdstk 1.0.2) it returns the hole as a separate polygon that only runs clockwise. GDSII has no holes and
  fracture() makes it solid: a cut-out of a metal plane came out filled. Such a result is rebuilt with shapely,
  largest shape first (outlines added, holes cut, so an island inside a hole stays), as polygons without holes.
  The same fix as gds_prepare_for_EM 1.9.1."""
  signed = [_signed_area(p.points) for p in polygons]
  if all(a >= 0 for a in signed):
    return polygons
  region = None
  for p, a in sorted(zip(polygons, signed), key=lambda pa: -abs(pa[1])):
    shape = unary_union([ShapelyPolygon(q.points).buffer(0) for q in p.fracture(max_points=199) if len(q.points) >= 3])
    region = shape if region is None else (region.union(shape) if a > 0 else region.difference(shape))
  return [gdstk.Polygon(np.array(g.exterior.coords[:-1])) for g in _hole_free_pieces(region)]


def _fracture (polygons, max_points=199):
  """Point arrays of gdstk polygons, each fractured into pieces of at most max_points vertices: what gdspy's
  booleans and offsets returned with their max_points (gdspy was used before gdstk). A hole that gdstk returned
  as a separate polygon is cut out first, see _with_holes_cut()."""
  return [q.points for p in _with_holes_cut(polygons) for q in p.fracture(max_points=max_points)]


def select_design_cell (library, cellname=""):
  """The cell to read from a gdstk library: the cell called cellname, else the design cell, the top-level cell with
  the largest bounding box that is not a $$$ cell (KLayout's $$$CONTEXT_INFO$$$), else the first top-level cell.
  The first top-level cell, taken up to gds2openEMS 0.7, depends on the GDS reader's order and is often
  $$$CONTEXT_INFO$$$ for KLayout files. The same rule as gds_prepare_for_EM's design_cell() and gds2palace: keep
  them in sync. Raises ValueError for a file without cells."""
  for cell in library.cells:
    if cellname and cell.name == cellname:
      return cell
  tops = library.top_level()
  if not tops:
    raise ValueError('The GDSII file has no cells.')

  def area (cell):
    box = cell.bounding_box()
    return 0 if box is None else (box[1][0] - box[0][0]) * (box[1][1] - box[0][1])
  candidates = [c for c in tops if isinstance(c, gdstk.Cell) and not c.name.startswith('$$$')]
  return max(candidates, key=area) if candidates else tops[0]


def _polygons_by_spec (polygons):
  """{(layer, datatype): [point arrays]} of gdstk polygons, as gdspy's get_polygons(by_spec=True)"""
  result = {}
  for p in polygons:
    result.setdefault((p.layer, p.datatype), []).append(p.points)
  return result


# Fill factor of a via polygon merged before, e.g. by gds_prepare_for_EM 1.10.0 and newer: a GDS property with the
# value "fill_factor=0.1770" (gds_prepare_for_EM writes it on attribute 1; any attribute is read)
FILL_FACTOR_PREFIX = 'fill_factor='


def stored_fill_factor (polygon):
  """The fill factor stored on a gdstk polygon (fraction of its area that is real via metal), None if it has none."""
  for prop in polygon.properties:
    if len(prop) == 3 and prop[0] == 'S_GDS_PROPERTY':
      value = prop[2].decode(errors='replace') if isinstance(prop[2], bytes) else str(prop[2])
      value = value.rstrip('\0').strip()
      if value.startswith(FILL_FACTOR_PREFIX):
        try:
          return min(1.0, max(0.0, float(value[len(FILL_FACTOR_PREFIX):])))
        except ValueError:
          return None
  return None


def _fill_factors_by_spec (polygons):
  """{(layer, datatype): [stored fill factor or None]}, in the order of _polygons_by_spec()"""
  result = {}
  for p in polygons:
    result.setdefault((p.layer, p.datatype), []).append(stored_fill_factor(p) if p.properties else None)
  return result


# ============= technology specific stuff ===============


# ======================================

class layer_bounding_box:
  """
    bounding box class is used to store xmin, xmax, ymin, ymax for one layer.
    All instances of this are then managed by using all_bounding_box_list.
  """
  def __init__ (self, xmin, xmax, ymin, ymax):
    """Create layer_bounding_box instance for one layer from xmin, xmax, ymin, ymax
    Args:
        xmin (float): coordinate
        xmax (float): coordinate
        ymin (float): coordinate
        ymax (float): coordinate
    """
    self.xmin = xmin
    self.xmax = xmax
    self.ymin = ymin
    self.ymax = ymax

  def update (self, xmin, xmax, ymin, ymax):
    """Update layer_bounding_box instance for one layer from additional polygon data, store new total bounding box
    Args:
        xmin (float): coordinate
        xmax (float): coordinate
        ymin (float): coordinate
        ymax (float): coordinate
    """
    self.xmin = min(xmin, self.xmin)
    self.xmax = max(xmax, self.xmax)
    self.ymin = min(ymin, self.ymin)
    self.ymax = max(ymax, self.ymax)



class all_bounding_box_list:
  """
    stores bounding box instances for multiple layers
    and global bounding box across all layers
  """
  def __init__ (self):
    """_summary_
    """
    self.bounding_boxes = {}
    # initialize values for bounding box calculation
    self.xmin=float('inf')
    self.ymin=float('inf')
    self.xmax=float('-inf')
    self.ymax=float('-inf')

  def update (self, layer, xmin, xmax, ymin, ymax):
    """Update all_bounding_box_list instance with additional polygon data
    Args:
        layer(int): GDSII layer number
        xmin (float): coordinate
        xmax (float): coordinate
        ymin (float): coordinate
        ymax (float): coordinate
    """

    if self.bounding_boxes.get(layer) is not None:
      self.bounding_boxes[layer].update(xmin, xmax, ymin, ymax)
    else:
      self.bounding_boxes[layer] = layer_bounding_box(xmin, xmax, ymin, ymax)
    # also update global values
    self.xmin = min(self.xmin, xmin)   
    self.xmax = max(self.xmax, xmax)   
    self.ymin = min(self.ymin, ymin)   
    self.ymax = max(self.ymax, ymax)   

  def get_layer_bounding_box (self, layer):
    """Return bounding box of one specific layer.     If layer not found, return global bounding box.
    Args:
        layer (int): GDSII layer number
    Returns:
        xmin, xmax, ymin, ymax (float)
    """

    xmin = self.xmin 
    xmax = self.xmax
    ymin = self.ymin
    ymax = self.ymax
    if layer is not None:
      # the stackup reader gives a Boundary layer as text, the boxes are stored by number
      layer = int(layer)
      if self.bounding_boxes.get(layer) is not None:
        bbox = self.bounding_boxes[layer]
        xmin = bbox.xmin 
        xmax = bbox.xmax
        ymin = bbox.ymin
        ymax = bbox.ymax
    return xmin, xmax, ymin, ymax  
  
  def merge (self, another_bounding_box_list):
    """Combine this bounding box with another bounding box from another GDSII import.
    Args:
        another_bounding_box_list (all_bounding_box_list): data from other import, can be discarded after merge 
    """

    # combine this bounding box with another bounding box from another GDSII import
    # combine the dictionaries with per-layer data
    self.bounding_boxes.update (another_bounding_box_list.bounding_boxes)
    # combine the overall total boundary
    self.xmin = min(self.xmin, another_bounding_box_list.xmin)
    self.xmax = max(self.xmax, another_bounding_box_list.xmax)
    self.ymin = min(self.ymin, another_bounding_box_list.ymin)
    self.ymax = max(self.ymax, another_bounding_box_list.ymax)


# ============= polygons ===============

class gds_polygon:
  """
    gds polygon object
  """
  
  def __init__ (self, layernum):
    """Initialize  polygon with empty vertex list, store layer number
    Args:
        layernum (int): GDSII layer number
    """
    self.pts_x = np.array([])
    self.pts_y = np.array([])
    self.pts   = np.array([])
    self.layernum = layernum
    self.is_port = False
    self.is_via = False
    self.fill_factor = 1.0   # via array fill factor, set by compute_via_fill_factors()
    self.CSXpoly = None

  # layernum is a layer id for a stackup layer with a Datatype (util_stackup_reader.layer_id); these two give
  # what it stands for, e.g. for debugging
  @property
  def gds_layer (self):
    """GDS layer number of this polygon's layer."""
    return split_layer_id(self.layernum)[0]

  @property
  def gds_datatype (self):
    """GDS datatype of this polygon's layer if its stackup layer has a Datatype, else None."""
    return split_layer_id(self.layernum)[1]
    
  def add_vertex (self, x,y):
    """Add one point (vertex) to the polygon
    Args:
        x (float): point x
        y (float): point y
    """
    self.pts_x = np.append(self.pts_x, x)
    self.pts_y = np.append(self.pts_y, y)

  def process_pts (self):
    """Process and update all points, update bounding box data fields
    """
    self.pts = [self.pts_x, self.pts_y]
    self.xmin = np.min(self.pts_x)
    self.xmax = np.max(self.pts_x)
    self.ymin = np.min(self.pts_y)
    self.ymax = np.max(self.pts_y)

  def __str__ (self):
    """Create string representation of polygon data, useful for debugging
    Returns:
        string: string representation of polygon data
    """
    # string representation 
    mystr = 'Layer = ' + layer_text(self.layernum) + ', Polygon = ' + str(self.pts) + ', Via = ' + str(self.is_via)
    return mystr


class all_polygons_list:
  """
  Class instance holds all polygon data (all polygons with their layer data etc)
  """

  def __init__ (self):
    """Initialize empty list of polygons and empty bounding box dictionary
    """
    self.polygons = []
    self.bounding_box = all_bounding_box_list() # manages bounding box per layer and global
    # {layernum: unmerged via point arrays}, filled for via layers where via array merging ran, or with vias
    # merged before that carry their fill factor
    self.via_originals = {}
    # {layernum: [fill factor of each via in via_originals]}: 1.0 for a real via, < 1 for a via merged before
    self.via_original_weights = {}

  def compute_via_fill_factors (self):
    """Set fill_factor on every polygon of a via layer that went through via array merging,
    from its overlap with the unmerged vias. Polygons on other layers keep fill_factor 1.0.
    """
    unmerged_layers = []
    for layernum, original_vias in self.via_originals.items():
      layer_polys = [poly for poly in self.polygons if poly.layernum == layernum]
      pieces = [np.column_stack((poly.pts_x, poly.pts_y)) for poly in layer_polys]
      weights = self.via_original_weights.get(layernum)
      fill_factors, found_fraction = via_fill_factors(pieces, original_vias, weights)
      stored = weights is not None and any(w < 1.0 for w in weights)
      if stored:
        print(f'Via fill factors on layer {layernum}: from the fill factors stored on vias merged before')
      for poly, fill_factor in zip(layer_polys, fill_factors):
        poly.fill_factor = fill_factor
      # every bit of via area must end up in exactly one merged polygon
      if abs(found_fraction - 1.0) > 0.01:
        print(f'Warning: via fill factors on layer {layernum} account for {100*found_fraction:.1f}% '
              f'of the original via area, expected 100%. Fill factors on this layer may be inaccurate.')
      # nothing merged, every fill factor 1.0: often the vias in the file are already merged
      if not stored and len(layer_polys) == len(original_vias) and all(abs(f - 1.0) < 1e-6 for f in fill_factors):
        unmerged_layers.append(layernum)
    if unmerged_layers:
      print(f'Note: via array merging did not merge any vias on layer(s) {", ".join(str(n) for n in unmerged_layers)}, '
            'all fill factors are 1.0 there. If the vias in this GDSII file are already merged (e.g. by '
            'an older gds_prepare_for_EM or setupEM Tools > Simplify GDS), fill factor correction is not possible: '
            'the original vias are not in the file, and the merged vias are treated as solid metal. '
            'gds_prepare_for_EM 1.10.0 and newer stores the fill factor on each merged via.')

  def print_layers (self, metals_list=None):
    """Print what was read into which layer, for checking a model: per layer the stackup layer name(s), the
    GDS layer (with the datatype of a layer that has one, e.g. 68/20), the layer id used in the code and the
    number of polygons. Layers that are not in the stackup (ports, markers) have no name.
    Args:
        metals_list (metal_layers_list, optional): stackup layers, for the names
    """
    counts = {}
    for poly in self.polygons:
      counts[int(poly.layernum)] = counts.get(int(poly.layernum), 0) + 1
    names = {}
    if metals_list is not None:
      for metal in metals_list.metals:
        names.setdefault(int(metal.layernum), []).append(metal.name)
        counts.setdefault(int(metal.layernum), 0)
    rows = [(', '.join(names.get(number, [])) or '-', layer_text(number), str(number), str(counts[number]))
            for number in sorted(counts, key=lambda n: (split_layer_id(n), n))]
    header = ('Stackup layer', 'GDS layer', 'Layer id', 'Polygons')
    widths = [max(len(row[i]) for row in rows + [header]) for i in range(4)]
    for row in [header] + rows:
      print('  '.join(text.ljust(width) for text, width in zip(row, widths)).rstrip())

  def append (self, poly):
    """Append one instance of gds_polygon
    Args:
        poly (gds_polygon): Data for one single polygon
    """
    # before we append, combine points in polygon from pts_x and pts_y into pts
    poly.process_pts()
    # add polygon to list
    self.polygons.append (poly)

  def add_rectangle (self, x1,y1,x2,y2, layernum, is_port=False, is_via=False):
    """This function adds a rectangle, it can be called in code created manually. Not used in GDSII import.

    Args:
        x1 (float): point 1 x
        y1 (float): point 1 y
        x2 (float): point 2 x
        y2 (float): point 2 y
        layernum (int): layer number assigned to this rectangle
        is_port (bool, optional): Treat as port polygon. Defaults to False.
        is_via (bool, optional): Treat as via polygon. Defaults to False.
    """
    # append simple rectangle to list, this can also be done later, after reading GDSII file
    poly = gds_polygon(layernum)
    poly.add_vertex(x1,y1)
    poly.add_vertex(x1,y2)
    poly.add_vertex(x2,y2)
    poly.add_vertex(x2,y1)
    poly.is_port = is_port
    poly.is_via = is_via
    self.append(poly)

    # need to update min and max here, for gds data that is done after reading file
    self.bounding_box.update (layernum, min(x1,x2), max(x1,x2),min(y1,y2),max(y1,y2))


  def add_polygon (self, xy, layernum, is_port=False, is_via=False):
    """This function adds a polygon, it can be called in code created manually. Not used in GDSII import.
    Polygon data structure must be [[x1,y1],[x2,y2],...[xn,yn]]

    Args:
        xy (list of [x,y]): polygon points
        layernum (int): layer number assigned to this polygon
        is_port (bool, optional): Treat as port polygon. Defaults to False.
        is_via (bool, optional): Treat as via polygon. Defaults to False.
    """
    # append polygon array to list, this can also be done later, after reading GDSII file
    # polygon data structure must be [[x1,y1],[x2,y2],...[xn,yn]]
    xmin=float('inf')
    ymin=float('inf')
    xmax=float('-inf')
    ymax=float('-inf')

    poly = gds_polygon(layernum)
    numpts = len(xy)
    for pt in range(0, numpts):
      pt = xy[pt]
      x = pt[0]
      y = pt[1]
      poly.add_vertex(x,y)
      # need to update min and max here, for gds data that is done after reading file
      xmin = min(xmin, x)
      xmax = max(xmax, x)
      ymin = min(ymin, y)
      ymax = max(ymax, y)      
    # need to update min and max here, for gds data that is done after reading file
    self.bounding_box.update (layernum, xmin, xmax, ymin, ymax)
    self.append(poly)        


  def set_bounding_box (self, xmin,xmax,ymin,ymax):
    """Set the global bounding box, over all evaluated layers, to these values. No checks, force these values.

    Args:
        xmin (float): coordinate
        xmax (float): coordinate
        ymin (float): coordinate
        ymax (float): coordinate
    """
    # global bounding box, over all evaluated layers
    self.bounding_box.xmin = xmin
    self.bounding_box.xmax = xmax
    self.bounding_box.ymin = ymin
    self.bounding_box.ymax = ymax


  def get_layer_bounding_box (self, layer):
    """Return bounding box for specific layer, returns global if layer not found
    Args:
        layer (int): layer number assigned to this polygon
    Returns:
        xmin, xmax, ymin, ymax (float)
    """
    return self.bounding_box.get_layer_bounding_box (layer)


  def get_bounding_box (self):
    """return global bounding box
    Returns:
        xmin, xmax, ymin, ymax (float)
    """
    return self.bounding_box.xmin, self.bounding_box.xmax, self.bounding_box.ymin, self.bounding_box.ymax 
 

  def get_xmin (self):
    # return global bounding box
    return self.bounding_box.xmin

  def get_xmax (self):
    # return global bounding box
    return self.bounding_box.xmax

  def get_ymin (self):
    # return global bounding box
    return self.bounding_box.ymin

  def get_ymax (self):
    # return global bounding box
    return self.bounding_box.ymax
  

  def merge (self, another_polygons_list):
    """merge with another polygon list from another GDSII import
    Args:
        another_polygons_list (all_polygons_list): another polygon list, maybe from another GDSII import
    """
    
    for polygon in another_polygons_list.polygons:
      self.polygons.append(polygon)
    for layernum, original_vias in another_polygons_list.via_originals.items():
      self.via_originals.setdefault(layernum, []).extend(original_vias)
      weights = getattr(another_polygons_list, 'via_original_weights', {}).get(layernum, [1.0] * len(original_vias))
      self.via_original_weights.setdefault(layernum, []).extend(weights)
    # also merge boundary information  
    self.bounding_box.merge(another_polygons_list.bounding_box)          


# ---------------------- via merging option --------------------



def _store_layer_polygons (all_polygons, layerpolygons, target_layer):
  """Convert raw polygon point arrays for one layer into gds_polygon objects,
  append them to all_polygons and update its per-layer bounding box.

  Args:
      all_polygons (all_polygons_list): running result, updated in place
      layerpolygons (list of ndarray): raw polygon point arrays for this layer
      target_layer (int): layer number (offset already applied) to tag these polygons with
  """

  xmin=float('inf')
  ymin=float('inf')
  xmax=float('-inf')
  ymax=float('-inf')

  # Issue warning when very many polygons on layer
  numpoly = len(layerpolygons)
  if numpoly > 200:
    print(f'Layer {layer_text(target_layer)} has {numpoly} polygons')
    print(' ==> Consider via array merging by setting merge_polygon_size > 0')

  # iterate over layer polygons
  for polypoints in layerpolygons:

    numvertices = int(polypoints.size/polypoints.ndim)

    # new polygon, store layer number information
    new_poly = gds_polygon(target_layer)

    # get vertices
    for vertex in range(numvertices):
      x = polypoints[vertex,0]
      y = polypoints[vertex,1]

      new_poly.add_vertex(x,y)

      # update bounding box information
      xmin = min(x,xmin)
      xmax = max(x,xmax)
      ymin = min(y,ymin)
      ymax = max(y,ymax)

    # polygon is complete, process and add to list
    all_polygons.append(new_poly)

  # done with this layer, store bounding box for this layer
  if numpoly > 0:
    all_polygons.bounding_box.update(target_layer, xmin, xmax, ymin, ymax)


def _merge_layer_vias (metal, vias, maxspacing, layer_polygons, islands_cache):
  """Via array merging for the vias of one stackup layer. Merged vias must not connect different metal shapes
  above or below (split_bridging_via_merges).

  Args:
      metal (metal_layer): the via layer in the stackup, with its neighbors above and below
      vias (list of point arrays): its unmerged vias
      maxspacing (float): merge_polygon_size of read_gds
      layer_polygons (function): layer number -> polygons of a metal layer
      islands_cache (dict): metal islands per set of metal layer numbers, updated in place

  Returns:
      list of point arrays: merged vias
  """

  def neighbor_islands (neighbors):
    layernums = tuple(sorted(set(int(n.layernum) for n in neighbors if n.is_metal)))
    if layernums not in islands_cache:
      islands_cache[layernums] = metal_islands([polygon for num in layernums for polygon in layer_polygons(num)])
    return islands_cache[layernums]

  merged, num_split, num_floating = split_bridging_via_merges(
    merge_via_array(vias, maxspacing), vias, neighbor_islands(metal.above), neighbor_islands(metal.below), maxspacing)
  if num_split > 0:
    print(f'Via array merging on {metal.name}: {num_split} merged via region(s) connected '
          'different metal shapes above or below, split by metal connectivity')
  if num_floating > 0:
    print(f'Via array merging on {metal.name}: {num_floating} via(s) without metal above and '
          'below kept unmerged')
  return merged


def resolve_derived_layers (LPPpolylist, derived_layers, layerlist, purposelist, layer_polygons_gds, layernumber_offset, all_polygons,
                            metals_list=None, merge_polygon_size=0, LPPfillfactors=None, datatypes_read=None):
  """Compute derived layers (boolean operations on other layers) and add requested ones to all_polygons.

  Derived layers are processed in dependency order (a derived layer that uses another derived
  layer as operand is computed after that operand). Operand layers that were not already
  extracted as part of the requested layerlist are pulled from the flattened cell on demand, so
  operands do not need to be requested individually. If a derived layer has a non-zero
  Oversize, the boolean result (or, with a single operand, that operand as-is) is grown
  (positive) or shrunk (negative) by that distance before being cached/stored.

  A derived layer that is a via layer in the stackup (e.g. the vias of a layer that end on a resistor or a MIM
  capacitor plate) gets via array merging and fill factors like a drawn one. It is computed from unmerged vias;
  derived layers that use it as operand get it unmerged.

  Args:
      LPPpolylist (dict): {(layer, datatype): list of ndarray} of the flattened top level cell
      derived_layers (derived_layers_list): derived layer definitions from util_stackup_reader
      layerlist (list of int): layer numbers explicitly requested for output
      purposelist (list of int): GDSII data types (purposes) to be processed
      layer_polygons_gds (dict): {layer_num: list of ndarray} cache of raw polygons per
          layer, already populated for natively-extracted layers, updated in place with results
      layernumber_offset (int): offset applied to GDSII layer numbers, same as in read_gds
      all_polygons (all_polygons_list): running result, updated in place for requested derived layers
      metals_list (metal_layers_list, optional): stackup layers, to find the via layers among the derived ones
      merge_polygon_size (float, optional): via array merging when > 0, same as in read_gds
      LPPfillfactors (dict, optional): {(layer, datatype): fill factors stored on vias merged before}
      datatypes_read (dict, optional): {GDS layer number: datatypes read}, updated in place with the operands' ones
  """

  derived_by_number = {int(derived.layernum): derived for derived in derived_layers.derived_layers}

  def drawn_specs (layernum):
    # (layer, datatype) pairs of a drawn layer. A layer with a Datatype (a layer id, see util_stackup_reader.layer_id)
    # is read from that datatype only
    number, datatype = split_layer_id(layernum)
    datatypes = purposelist if datatype is None else [datatype]
    return [LPP for LPP in LPPpolylist if LPP[0] == number - layernumber_offset and LPP[1] in datatypes]

  def drawn_operands (derived):
    # drawn layers that a derived layer is made from, directly or through other derived layers
    found = set()
    for op in map(int, derived.operands):
      found |= drawn_operands(derived_by_number[op]) if op in derived_by_number else {op}
    return found

  def get_layer_polygons (layernum):
    # already extracted (native layer from main loop, or previously computed derived layer)
    if layernum in layer_polygons_gds:
      return layer_polygons_gds[layernum]

    # not yet extracted: treat as native GDSII layer and pull it on demand
    found_polygons = []
    for LPP in drawn_specs(layernum):
      found_polygons.extend(LPPpolylist[LPP])
      if datatypes_read is not None:
        datatypes_read.setdefault(LPP[0], set()).add(LPP[1])

    layer_polygons_gds[layernum] = found_polygons
    return found_polygons

  def compute (derived, operand):
    # polygons of a derived layer, operand: function layer number -> polygons
    operation = 'not' if derived.operation == 'NOT' else derived.operation.lower()

    operand_polygons = [operand(int(op)) for op in derived.operands]

    # fold operands pairwise: (op1 <operation> op2) <operation> op3 ...
    result = operand_polygons[0]
    for next_operand in operand_polygons[1:]:
      if len(result) == 0 or len(next_operand) == 0:
        # an empty operand (e.g. a layer with no polygons in this cell): apply the boolean
        # identity (gdspy's boolean, used before gdstk, raised IndexError on it)
        if operation == 'and':
          result = []
        elif operation == 'not':
          result = [] if len(result) == 0 else result
        else:  # 'or'
          result = next_operand if len(result) == 0 else result
      else:
        result = _fracture(gdstk.boolean(result, next_operand, operation))

    # optionally grow (positive) or shrink (negative) the outline of the result
    if derived.oversize != 0 and len(result) > 0:
      # shrinking: join first (use_union), see merge_via_array(); growing separate pieces is already right
      result = _fracture(gdstk.offset(result, derived.oversize, join='miter', tolerance=2, precision=0.001,
                                      use_union=derived.oversize < 0))
    return result

  def get_unmerged_polygons (layernum):
    # like get_layer_polygons, with the vias as they were before via array merging
    if layernum in all_polygons.via_originals:
      return all_polygons.via_originals[layernum]
    if layernum in derived_by_number:
      return compute(derived_by_number[layernum], get_unmerged_polygons)
    return get_layer_polygons(layernum)

  ordered = derived_layers.get_ordered()
  for derived in ordered:
    # cache result so later derived layers can use this derived layer as an operand
    layer_polygons_gds[int(derived.layernum)] = compute(derived, get_layer_polygons)

  # only add to output if this derived layer was actually requested. After all of them are computed: the metal next
  # to a via layer, which via array merging looks at, can be a derived layer, too
  islands_cache = {}
  for derived in ordered:
    target_layer = int(derived.layernum)
    if target_layer not in layerlist:
      continue
    result = layer_polygons_gds[target_layer]

    metal = metals_list.getbylayernumber(target_layer) if metals_list is not None else None
    if metal is not None and metal.is_via and len(result) > 0:
      sources = drawn_operands(derived)
      # an operand that is a via layer in the stackup itself is merged already
      if merge_polygon_size > 0 and any(op in all_polygons.via_originals for op in sources):
        result = compute(derived, get_unmerged_polygons)

      # fill factors stored on vias merged before: each via of the derived layer has that of the drawn via it is from
      stored = [LPP for op in sources for LPP in drawn_specs(op)
                if any(f is not None for f in (LPPfillfactors or {}).get(LPP, []))]
      if merge_polygon_size > 0 or stored:
        weights = [1.0] * len(result)
        if stored:
          weights, _ = via_fill_factors(result, [polygon for LPP in stored for polygon in LPPpolylist[LPP]],
                                        [1.0 if f is None else f for LPP in stored for f in LPPfillfactors[LPP]])
        all_polygons.via_originals[target_layer] = result
        all_polygons.via_original_weights[target_layer] = weights
      if merge_polygon_size > 0:
        result = _merge_layer_vias(metal, result, merge_polygon_size, get_layer_polygons, islands_cache)

    _store_layer_polygons(all_polygons, result, target_layer)


def merge_via_array (polygons, maxspacing):
  """Used internally on raw polygon point arrays, does not work on our own all_polygons_list class!

  Args:
      polygons (_type_): LPPpolylist data
      maxspacing (float): offset for oversize/undersize of polygons during via array merge

  Returns:
      _type_: LPPpolylist data
  """

  # Via array merging consists of 3 steps: oversize, merge, undersize
  # Value for oversize depends on via layer
  # Oversized vias touch if each via is oversized by half spacing
  
  offset = maxspacing/2 + 0.01
  
  # The shrink joins its input first (use_union): a merged shape with holes is a keyhole polygon (a zero-width slit
  # from the outline to each hole), and fracturing at 199 vertices splits a large one into pieces with shared
  # edges. Shrunk polygon by polygon, a slit widens and a shared edge opens, each cutting a strip out of the via:
  # a ring of vias came out cut open (gds2openEMS up to 0.7). Results are fractured at 199 vertices.
  grown = _fracture(gdstk.offset([np.asarray(p) for p in polygons], offset, join='miter', tolerance=2, precision=0.001))
  merged = _fracture(gdstk.boolean(grown, [], "or"))
  return _fracture(gdstk.offset(merged, -offset, join='miter', tolerance=2, precision=0.001, use_union=True))


def _shapely_polygons (geom):
  """List of the polygons in a shapely geometry (Polygon, MultiPolygon or GeometryCollection)"""
  if geom.is_empty:
    return []
  if geom.geom_type == 'Polygon':
    return [geom] if geom.area > 0 else []
  polygons = []
  for part in getattr(geom, 'geoms', []):
    polygons.extend(_shapely_polygons(part))
  return polygons


def metal_islands (polygons):
  """Connected metal shapes ("islands") of the given polygons, after merging touching/overlapping ones

  Args:
      polygons (list of point arrays): metal polygons, one or more layers

  Returns:
      list of shapely Polygon
  """
  shapes = [make_valid(ShapelyPolygon(p)) for p in polygons if len(p) >= 3]
  if not shapes:
    return []
  return _shapely_polygons(unary_union(shapes))


def _best_island (shape, islands, tree):
  """Index of the island with the largest overlap area with shape, None if no overlap"""
  best_index = None
  best_area = 0.0
  for i in tree.query(shape, predicate='intersects'):
    area = islands[i].intersection(shape).area
    if area > best_area:
      best_index, best_area = int(i), area
  return best_index


def _to_points (polygon):
  """shapely Polygon -> list of point arrays, holes cut out with gdstk (keyholes)"""
  exterior = np.array(polygon.exterior.coords[:-1])
  if not polygon.interiors:
    return [exterior]
  holes = [np.array(ring.coords[:-1]) for ring in polygon.interiors]
  return _fracture(gdstk.boolean([exterior], holes, "not"))


def split_bridging_via_merges (merged, original_vias, above_islands, below_islands, maxspacing):
  """Via array merging must not connect different metal shapes: closely spaced via arrays that
  connect different metal shapes above or below would merge into one via and short them.

  Every connected region of the merged vias that overlaps more than one metal island above or
  below is built again: its vias are grouped by the (island above, island below) pair they land
  on, each group is merged on its own (same maxspacing), and the result is clipped to the overlap
  of that island pair. Vias with metal on one side only (e.g. contacts on a layer that the stackup
  doesn't have) are grouped by the island on that side, so they merge as they do next to no other
  array. Vias with no metal on either side are kept unmerged.
  All other regions keep their merged polygons unchanged.

  Args:
      merged (list of point arrays): result of merge_via_array()
      original_vias (list of point arrays): unmerged vias
      above_islands, below_islands (list of shapely Polygon): from metal_islands(), empty list if
        this side is not known (then it is not used for grouping)
      maxspacing (float): same as merge_via_array()

  Returns:
      list of point arrays: merged vias
      int: number of merged via regions that were split
      int: number of vias kept unmerged (no metal above and none below)
  """
  if not merged or (not above_islands and not below_islands):
    return merged, 0, 0

  above_tree = STRtree(above_islands) if above_islands else None
  below_tree = STRtree(below_islands) if below_islands else None

  def count_islands (shape, islands, tree):
    if tree is None:
      return 0
    return sum(1 for i in tree.query(shape, predicate='intersects') if islands[i].intersection(shape).area > 1e-9)

  # connected regions of the merged vias (merge_via_array may fracture one region into several polygons)
  pieces = [make_valid(ShapelyPolygon(p)) for p in merged]
  regions = _shapely_polygons(unary_union(pieces))
  bridging = [region for region in regions
              if count_islands(region, above_islands, above_tree) > 1 or count_islands(region, below_islands, below_tree) > 1]
  if not bridging:
    return merged, 0, 0
  bridging_tree = STRtree(bridging)

  # keep the merged polygons of all regions that do not bridge metal shapes
  result = [pts for pts, piece in zip(merged, pieces)
            if not any(bridging[i].intersection(piece).area > 1e-9 for i in bridging_tree.query(piece, predicate='intersects'))]

  # vias of the bridging regions, grouped by metal island pair (-1: this side is not known)
  groups = {}
  unmatched = 0
  for via_pts in original_vias:
    if len(via_pts) < 3:
      continue
    via = make_valid(ShapelyPolygon(via_pts))
    if len(bridging_tree.query(via.representative_point(), predicate='intersects')) == 0:
      continue  # merged into a region that is kept as it is
    above = _best_island(via, above_islands, above_tree) if above_tree is not None else -1
    below = _best_island(via, below_islands, below_tree) if below_tree is not None else -1
    if above is None and below is None:
      result.append(via_pts)  # floating via: keep unmerged
      unmatched += 1
    else:
      # metal on one side only: grouped by that side's island (-1 on the other, as for a side not known)
      groups.setdefault((-1 if above is None else above, -1 if below is None else below), []).append(via_pts)

  for (above, below), vias in groups.items():
    clip = above_islands[above] if above >= 0 else below_islands[below]
    if above >= 0 and below >= 0:
      clip = clip.intersection(below_islands[below])
    clip_points = [pts for poly in _shapely_polygons(clip) for pts in _to_points(poly)]
    if not clip_points:
      continue
    result.extend(_fracture(gdstk.boolean(merge_via_array(vias, maxspacing), clip_points, "and")))

  return result, len(bridging), unmatched



def via_fill_factors (pieces, original_vias, weights=None):
  """Fill factor of each merged via polygon: the fraction of its area covered by the original,
  unmerged vias (1.0 for a single unmerged via, < 1 where merging filled the gaps between vias).

  Args:
      pieces (list of point arrays): merged via polygons, [[x1,y1],[x2,y2],...] each
      original_vias (list of point arrays): unmerged via polygons of the same layer
      weights (list of float, optional): fill factor of each original via, < 1 for a via that was merged
          before (its stored fill factor); its area counts with that weight. None: all 1.0

  Returns:
      list of float: fill factor per piece
      float: fraction of the original via area found inside the pieces, 1.0 if nothing was lost
  """

  # Area intersection instead of a point-in-polygon test: stays correct for vias lying exactly
  # on the merged outline, vias split across pieces by max_points fracturing, and duplicate or
  # overlapping vias (unary_union counts shared area once, so the result never exceeds 1).
  originals = [make_valid(ShapelyPolygon(p)) for p in original_vias]
  weights = np.ones(len(originals)) if weights is None else np.asarray(weights, dtype=float)
  tree = STRtree(originals)
  fill_factors = []
  covered_total = 0.0
  for piece_pts in pieces:
    piece = make_valid(ShapelyPolygon(piece_pts))  # keyhole rings can be invalid
    if piece.area <= 1e-9:
      fill_factors.append(1.0)
      continue
    nearby = tree.query(piece, predicate='intersects')
    if len(nearby) == 0:
      # not a merge result (e.g. added by script after reading GDSII): solid via, not empty
      fill_factors.append(1.0)
      continue
    # per weight: overlapping vias of one weight count once
    covered = sum(weight * unary_union([originals[i] for i in nearby if weights[i] == weight]).intersection(piece).area
                  for weight in np.unique(weights[nearby]))
    covered_total += covered
    fill_factors.append(min(1.0, covered / piece.area))

  via_area = sum(weight * unary_union([o for o, w in zip(originals, weights) if w == weight]).area
                 for weight in np.unique(weights))
  return fill_factors, (covered_total / via_area if via_area > 0 else 1.0)



# ----------- read GDSII file, return openEMS polygon list object -----------

def read_gds(filename, layerlist, purposelist=None, metals_list=None, preprocess=False, merge_polygon_size=0, mirror=False, offset_x=0, offset_y=0, gds_boundary_layers=[], layernumber_offset=0, cellname="", derived_layers=None):
  """
  Read GDSII file and return polygon list object.

  Args:
      filename (str): Input filename.
      layerlist (list of int): List of layer numbers to be processed.
      purposelist (list of int, optional): GDSII datatypes to read, for the layers without a Datatype in the
          stackup and for port / marker layers. Defaults to [0]. A stackup layer with a Datatype is read from
          that datatype, whatever this list says.
      metals_list (metal_layers_list): Instance of class `metal_layers_list` defined in `util_stackup_reader`.
      preprocess (bool, optional): Enable GDSII geometry preprocessing. Defaults to False.
      merge_polygon_size (float, optional): Enable via array merging when value is > 0.
      mirror (bool, optional): Mirror the geometry about the y-axis. Defaults to False.
      offset_x (float, optional): Geometry offset in x direction. Defaults to 0.
      offset_y (float, optional): Geometry offset in y direction. Defaults to 0.
      gds_boundary_layers (list of int, optional): List of extra layers to evaluate for finite dielectric size. Defaults to [].
      layernumber_offset (int, optional): Optional offset applied to GDSII layer numbers to avoid duplicates when reading multiple files. Defaults to 0.
      derived_layers (derived_layers_list, optional): Derived layer definitions (boolean operations on
          other layers) from `util_stackup_reader`. Defaults to None, in which case metals_list.derived_layers
          is used if present (set automatically by read_substrate() when the XML has a DerivedLayers section).

  Returns:
      all_polygons_list: All polygon information data.
  """

  if derived_layers is None:
    derived_layers = getattr(metals_list, 'derived_layers', None)
  if purposelist is None:
    purposelist = [0]

  if os.path.isfile(filename):
    print('Reading GDSII input file:', filename)
  
    input_library = gdstk.read_gds(filename)

    if preprocess: 
      # obsolete, cutouts are handles safely downstream after flattening
      print('Ignoring obsolete pre-processing setting, no longer required')

    # the cell named cellname, otherwise the design cell (largest top-level cell, not $$$CONTEXT_INFO$$$)
    cell = select_design_cell(input_library, cellname)
    
    all_polygons = all_polygons_list()

    # the file, cell and transform the polygons come from: a thermal model finds the thermal map next to the GDS
    # file, and its coordinates hold only without mirror, offset or layer number offset
    all_polygons.gds_source = {'filename': filename, 'cellname': cell.name, 'mirror': mirror,
                               'offset_x': offset_x, 'offset_y': offset_y,
                               'layernumber_offset': layernumber_offset}

    # cache of raw polygon arrays per layer number (offset applied), used to compute derived layers
    layer_polygons_gds = {}

    # metal islands per set of metal layer numbers, for via array merging (each metal is next to two via layers)
    metal_islands_cache = {}

    # {GDS layer number: datatypes read}, for the note about datatypes that were not read
    datatypes_read = {}

    # flatten hierarchy below this cell, paths as polygons
    flat_polygons = cell.get_polygons(include_paths=True)

    # optional mirror and translation of entire cell
    for poly in flat_polygons:
      if mirror:
        # optional mirror
        poly.mirror((0, 0), (0, 1))
      if (offset_x != 0) or (offset_y != 0):
        # optional translation after mirror
        poly.translate(offset_x, offset_y)

    # polygons per layer-purpose pair, and the fill factors stored on vias merged before
    LPPpolylist = _polygons_by_spec(flat_polygons)
    LPPfillfactors = _fill_factors_by_spec(flat_polygons)


    def drawn_polygons (layernum):
      # polygons of one layer as drawn, for the metals next to a via layer
      number, datatype = split_layer_id(layernum)
      return [polygon for purp in (purposelist if datatype is None else [datatype])
              for polygon in LPPpolylist.get((number - layernumber_offset, purp), [])]

    # iterate over XML technology metal layers and (optional) dielectric layer boundary spec
    # each GDS layer number once: several stackup layers can use one GDS layer (e.g. MIM and MIM_DK on 36),
    # and every polygon read is given to all of them later (getallbylayernumber); reading the layer again
    # would put each polygon into the model twice. A new list: the caller's layerlist is not changed.
    extended_layer_list = list(dict.fromkeys(list(layerlist) + list(gds_boundary_layers)))

    for layer_to_extract in extended_layer_list:
      
      # print ("Evaluating layer ", str(layer_to_extract))

      # get layers used in cell
      used_layers = {layer for (layer, purpose) in LPPpolylist}

      # Note on layer numbers:
      # Used layer is the layer base number, layer_to_extract has the layer number offset from XML
      # For this file, the layernumber_offset applies ALWAYS

      # check if layer-to-extract is used in cell 
      # a stackup layer with a Datatype has a layer id that holds number and datatype (see
      # util_stackup_reader.layer_id): it is read from that datatype only, all others from purposelist
      layer_number, layer_datatype = split_layer_id(layer_to_extract)
      layer_to_extract_gds = layer_number - layernumber_offset
      layer_datatypes = purposelist if layer_datatype is None else [layer_datatype]
      if (layer_to_extract_gds in used_layers):  # use base layer number here to match GDSII
              
        # iterate over layer-purpose pairs
        for LPP in LPPpolylist:
          layer = LPP[0]   
          purpose = LPP[1]
          
          # now get polygons for this one layer-purpose-pair
          if (layer==layer_to_extract_gds) and (purpose in layer_datatypes):
            layerpolygons = LPPpolylist[(layer, purpose)]
            datatypes_read.setdefault(layer, set()).add(purpose)

            # optional via array merging, only for via layers
            metal = metals_list.getbylayernumber(layer_to_extract) if metals_list is not None else None # this is the layer number with offset, to match XML stackup
            if metal != None:
              stored = LPPfillfactors[(layer, purpose)]
              if metal.is_via and (merge_polygon_size > 0 or any(f is not None for f in stored)):
                # keep the unmerged vias and the fill factors stored on vias merged before, for the optional
                # fill factor correction in simulation setup
                all_polygons.via_originals.setdefault(layer_to_extract, []).extend(layerpolygons)
                all_polygons.via_original_weights.setdefault(layer_to_extract, []).extend(
                  1.0 if f is None else f for f in stored)
              if (merge_polygon_size>0) and metal.is_via:
                layerpolygons = _merge_layer_vias(metal, layerpolygons, merge_polygon_size, drawn_polygons, metal_islands_cache)

            # cache raw polygons for this layer (all its datatypes), so derived layers can use it as an operand
            layer_polygons_gds[layer_to_extract] = layer_polygons_gds.get(layer_to_extract, []) + list(layerpolygons)

            _store_layer_polygons(all_polygons, layerpolygons, layer_to_extract)

    # ----------- derived layers: boolean operations on other layers -----------
    if derived_layers is not None and len(derived_layers.derived_layers) > 0:
      resolve_derived_layers(LPPpolylist, derived_layers, layerlist, purposelist, layer_polygons_gds, layernumber_offset, all_polygons,
                             metals_list, merge_polygon_size, LPPfillfactors, datatypes_read)

    # shapes of a stackup layer's number on datatypes that were not read: say so, a wrong datatype is easy to miss
    if metals_list is not None:
      for number in sorted({split_layer_id(n)[0] - layernumber_offset for n in metals_list.getlayernumbers()}):
        read = datatypes_read.get(number, set())
        skipped = sorted(dt for (layer, dt) in LPPpolylist if layer == number and dt not in read)
        if skipped:
          names = ', '.join(sorted({m.name for m in metals_list.metals
                                    if split_layer_id(m.layernum)[0] - layernumber_offset == number}))
          read_text = ', '.join(f'{number}/{dt}' for dt in sorted(read)) or 'nothing'
          skipped_text = ', '.join(f'{number}/{dt} ({len(LPPpolylist[(number, dt)])} polygons)' for dt in skipped)
          print(f'Note: GDS layer {number} ({names}): read {read_text}; in the file but not read: {skipped_text}')

    '''
    # Re-evaluate bounding box if we have a bounding box specified in GDS file and evaluation is requested
    if gds_boundary is not None:
      spec = gds_boundary.split(":")
      boundary_layer = int(spec[0])
      if len(spec)>1:
        # user has specified purpose explicitely
        boundary_purpose_list = [int(spec[1])]
      else:  
        # use global purpose list
        boundary_purpose_list = purposelist

      # get layers used in cell
      used_layers = cell.get_layers()

      # check if layer-to-extract is used in cell 
      if (boundary_layer in used_layers):
        # reset previous bounding box and start all over again
        xmin=float('inf')
        ymin=float('inf')
        xmax=float('-inf')
        ymax=float('-inf')
              
        # iterate over layer-purpose pairs (by_spec=true)
        # do not descend into cell references (depth=0)
        LPPpolylist = cell.get_polygons(by_spec=True, depth=0)
        for LPP in LPPpolylist:
          layer = LPP[0]
          purpose = LPP[1]
          
          # now get polygons for this one layer-purpose-pair
          if (layer==boundary_layer) and (purpose in boundary_purpose_list):
            layerpolygons = LPPpolylist[(layer, purpose)]
           
            # iterate over layer polygons
            for polypoints in layerpolygons:
              numvertices = int(polypoints.size/polypoints.ndim)

              # get vertices
              for vertex in range(numvertices):
                x = polypoints[vertex,0]
                y = polypoints[vertex,1]
                
                # update bounding box information
                if x<xmin: xmin=x
                if x>xmax: xmax=x
                if y<ymin: ymin=y
                if y>ymax: ymax=y
    '''


    # all_polygons.set_bounding_box (xmin,xmax,ymin,ymax)
    
    # done!
    return all_polygons
  
  else:
    print('GDSII input file not found: ', filename)
    exit()
 


