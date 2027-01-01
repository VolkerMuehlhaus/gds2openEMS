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


# Read XML file with SG13G2 stackup

# File history: 
# Initial version 20 Nov 2024  Volker Muehlhaus 
# Added support for sheet resistance 07 Oct 2025 Volker Muehlhaus 
# Added docstrings 
# 20 Nov 2025: added functionality to get relative positions between metals
# 10 Aug 2026: added derived layer option
# 10 Aug 2026: added Oversize option for derived layers (grow/shrink outline)
# 15 Aug 2026: added Reference/ReferenceEdge option for reference-relative Layer positioning
# 15 Aug 2026: added Reference/ReferenceEdge option for reference-relative Dielectric positioning
# 15 Aug 2026: fixed register_metals_inside() to register a metal by its zmin alone, so a
#              metal whose zmax overflows past its own dielectric (e.g. via Reference) is
#              still registered somewhere instead of silently dropped from metals_inside
# 15 Aug 2026: added a schemaVersion check - prints a warning (does not abort) when a
#              stackup file declares a schemaVersion newer than SUPPORTED_SCHEMA_VERSION
# 16 Aug 2026: fixed register_metals_inside() to compare zmin/zmax with a small epsilon
#              tolerance, so floating-point noise between two independently-accumulated
#              z values that represent the same physical boundary can no longer misassign
#              a boundary-sitting metal (zero real overlap) to the dielectric below it
# 18 Aug 2026: added <Variables>/<Variable> and "="-prefixed expression support, usable in
#              any attribute value anywhere in the file (Materials, Dielectrics, Layers,
#              Substrate, DerivedLayers, Tables) - see doc/XML_stackup_format section
#              "<Variables>"; bumped schema to "3.1"
# 18 Aug 2026: added variable_overrides parameter to read_substrate()/parse_substrate(), so
#              an external caller (e.g. a parametric sweep script) can override a <Variable>'s
#              value without editing the XML file - see variables_list.apply_overrides()
# 18 Aug 2026: made the "variables" argument optional (default None -> empty variables_list)
#              on stackup_material/dielectric_layer/metal_layer/derived_layer/thermal_table,
#              so a caller built before <Variables> existed (e.g. setupEM's stackup_editor.py,
#              which constructs these directly rather than via parse_substrate()) keeps working
#              unchanged for ordinary files, instead of every call raising TypeError outright
# 12 Sep 2026: added a built-in default "AIR" material (Permittivity=1.0, matching the
#              convention already used across example stackup files) so a <Dielectric>/<Layer>
#              can reference Material="AIR" without a <Material Name="AIR"> entry in the file;
#              an explicit user-defined <Material Name="AIR"> still overrides it
# 12 Sep 2026: added the reserved "PEC" material name - Layer Material="PEC" is now valid on
#              conductor/via/sheet layers without any matching <Materials> entry; see
#              addGeometry_to_CSX() in util_simulation_setup.py for where the reserved name is
#              resolved into a literal ideal-conductor CSX.AddMetal(...) construct
# 18 Sep 2026: added dielectric_layers_list.find_missing_chiplet_boundaries()/
#              find_missing_chiplet_boundary_warnings(): once a stackup branches into
#              multiple chiplets, an explicit Boundary= is needed on both the shared branch
#              point and each chiplet's own root Dielectric - unlike a single-chiplet stackup,
#              there's no longer a single "whole GDS extent" fallback that means anything for
#              either side of the branch
# 22 Nov 2026: 1.10.0: a Layer with equal Zmin and Zmax becomes a sheet when the numbers are equal,
#              also if written differently ("0.4" and "0.40"); a negative <Substrate Offset> shifts the
#              Layers down instead of being ignored; Table points are sorted by temperature, two points
#              at the same temperature stop with an error; two Layers with the same Name stop with an
#              error (Reference and target layer lookups use the name). Same fixes as gds2palace's reader.
# 25 Nov 2026: 1.11.0: direction-dependent thermal conductivity: ThermalConductivity.xy / .z and
#              ThermalConductivityTable.xy / .z override the plain attributes for the lateral (x, y) and
#              vertical (z) direction (stackup_material.thermal_xyz); other direction suffixes stop with
#              an error; Priority on <Dielectric> and <Layer> (resolve_priority(), .priority): where
#              volumes overlap, the higher one wins; Min/Max/Step/List/Description on <Variable>:
#              allowed values, checked for the file's values and overrides
#              (variables_list.check_allowed_values()); Datatype on <Layer> and <Operand>,
#              BoundaryDatatype on <Dielectric>: such a layer is read from that GDS datatype and gets a
#              layer id that holds number and datatype (layer_id(), split_layer_id(), layer_text(),
#              metal_layer.gds_layernum / .datatype, metal_layers_list.get_layer_datatypes()); schema "3.2". Same as gds2palace's reader; openEMS
#              doesn't use thermal values.
# 26 Nov 2026: 1.11.1: read_substrate() warns about attributes and elements it does not know (a
#              misspelled Datatype or Priority was ignored without a message) and names the closest
#              known one (check_unknown_names(), KNOWN_ATTRIBUTES);
#              dielectric_layers_list.find_priority_overlap_pairs() for the Stackup Preview. Same as gds2palace's reader.
# 21 Dec 2026: 1.12.0: Type="thermal" on <Layer> (schema "4.0"): a layer that exists only in thermal models,
#              a body like a conductor there (metal_layer.is_thermal, and is_metal too); EM models leave it
#              out (metal_layers_list.without_thermal_layers()). It is no neighbor above or below of another
#              layer. Its Zmax must be above its Zmin, and its material needs a thermal conductivity.
#              Same as gds2palace's reader; openEMS models always leave such a layer out.
#              Also schema "4.0": temperature coefficients TC1/TC2 with TNom/TMin/TMax (degC) on Conductor and
#              Resistor materials (stackup_material.sigma_at()/Rs_at(), stackup_materials_list.at_temperature());
#              Simulators="FDTD FEM_EM FEM_thermal" on <Stackup>: the kinds of simulation the stackup is
#              made for (metals_list.simulators, simulator_note()).
#              TemperatureUnit="C" or "K" on <Table> (schema "4.0"): the unit of its <Point Temperature>; without
#              it kelvin, as before. thermal_table.points are always in kelvin.
# 1 Jan 2027:  1.12.1: "MOM" (method of moments) is a known kind of simulation in Simulators="..." on <Stackup>.

__version__ = "1.12.1"

import copy
import os
import math
import ast
import operator
import difflib
import xml.etree.ElementTree

# Highest <Stackup schemaVersion="..."> this reader understands. schemaVersion is otherwise
# informational only (nothing here branches on it) - this is used solely to warn when a file
# was written by a newer gds2palace than the one doing the reading, since such a file may use
# attributes this version of the reader doesn't know about yet. Bump this whenever a schema
# change actually needs a newer reader to be interpreted correctly (e.g. Reference/
# ReferenceEdge bumped the format to "3.0"; <Variables>/"=" expressions bumped it to "3.1";
# direction-dependent thermal conductivity (.xy/.z attributes) bumped it to "3.2"; thermal-only layers,
# Type="thermal", temperature coefficients and Simulators bumped it to "4.0").
SUPPORTED_SCHEMA_VERSION = "4.0"

# Reserved Layer Material="..." name for an ideal conductor. Recognized case-insensitively
# directly on metal_layer.material by util_simulation_setup.py, bypassing
# stackup_materials_list.get_by_name() entirely - it is valid on a conductor/via/sheet layer
# with no matching <Material> entry in <Materials> at all.
PEC_MATERIAL_NAME = "PEC"

# Built-in default properties for the reserved "AIR" dielectric material, used by
# parse_substrate() below only when the file doesn't define its own <Material Name="AIR">.
# Matches the convention already used consistently across existing example stackup files.
DEFAULT_AIR_MATERIAL_ATTRIBUTES = {
    "Name": "AIR",
    "Type": "Dielectric",
    "Permittivity": "1.0",
    "DielectricLossTangent": "0.0",
    "Conductivity": "0",
    "Color": "d0d0d0",
}


def _parse_schema_version (version_string):
  """Parse a schemaVersion string like "3.0" into a tuple of ints for numeric comparison
     (plain string comparison would wrongly rank "10.0" below "9.0").
  Args:
      version_string (string): e.g. "3.0", or None/malformed
  Returns:
      tuple of int, or None if version_string isn't a dotted-number version
  """
  if not version_string:
    return None
  try:
    return tuple(int(part) for part in version_string.split("."))
  except ValueError:
    return None


def check_schema_version (substrate_root):
  """Warn (print only, does not raise/exit) if substrate_root's schemaVersion is newer than
     SUPPORTED_SCHEMA_VERSION - such a file may have been written with a newer gds2palace
     and could use attributes this reader doesn't understand yet. Silently does nothing if
     schemaVersion is missing or doesn't parse as a dotted-number version.
  Args:
      substrate_root (xml.etree.ElementTree.Element): root <Stackup> element
  """
  file_version = substrate_root.get("schemaVersion")
  file_tuple = _parse_schema_version(file_version)
  supported_tuple = _parse_schema_version(SUPPORTED_SCHEMA_VERSION)
  if file_tuple is not None and supported_tuple is not None and file_tuple > supported_tuple:
    print(f'WARNING: This stackup file has schemaVersion="{file_version}", newer than '
          f'schemaVersion="{SUPPORTED_SCHEMA_VERSION}" supported by this version of '
          f'gds2palace (util_stackup_reader.py {__version__}). It may use attributes this '
          f'reader does not understand yet - consider upgrading gds2palace.')

# The attributes this reader knows, per element. Anything else in a file is not used: check_unknown_names()
# warns about it. Attributes with a direction suffix (ThermalConductivity.z) are checked by
# check_directional_attrs(). Keep this in step with what the classes below read.
KNOWN_ATTRIBUTES = {
    "Stackup": ("schemaVersion", "Simulators"),
    "Variables": (),
    "Variable": ("Name", "Value", "Type", "Min", "Max", "Step", "List", "Description"),
    "Materials": (),
    "Material": ("Name", "Type", "Permittivity", "DielectricLossTangent", "Conductivity", "Rs", "Density", "Color",
                 "ThermalConductivity", "ThermalConductivityTable", "TC1", "TC2", "TNom", "TMin", "TMax"),
    "Tables": (),
    "Table": ("Name", "TemperatureUnit"),
    "Point": ("Temperature", "Value"),
    "ELayers": ("LengthUnit",),
    "Dielectrics": (),
    "Dielectric": ("Name", "Material", "Thickness", "Zmin", "Zmax", "Reference", "ReferenceEdge", "Boundary",
                   "BoundaryDatatype", "Priority"),
    "Layers": (),
    "Substrate": ("Offset",),
    "Layer": ("Name", "Type", "Material", "Layer", "Datatype", "Zmin", "Zmax", "Reference", "ReferenceEdge",
              "Priority"),
    "DerivedLayers": (),
    "DerivedLayer": ("Name", "Layer", "Operation", "Oversize"),
    "Operand": ("Layer", "Datatype"),
}


def find_unknown_names (substrate_root):
  """Attributes and elements of a stackup tree that this reader does not use, e.g. a misspelled
     DataType="20" (the attribute is Datatype), which would be ignored without notice.
  Args:
      substrate_root (xml.etree.ElementTree.Element): root <Stackup> element
  Returns:
      list of string: one message per unknown attribute or element, empty if there is none
  """
  def closest(name, known):
    by_lower = {k.lower(): k for k in known}
    if name.lower() in by_lower:
      return by_lower[name.lower()]
    match = difflib.get_close_matches(name.lower(), list(by_lower), n=1, cutoff=0.7)
    return by_lower[match[0]] if match else None

  messages = []
  for element in substrate_root.iter():
    tag = element.tag
    if not isinstance(tag, str):
      continue  # a comment
    label = f'<{tag} Name="{element.get("Name")}">' if element.get("Name") is not None else f'<{tag}>'
    if tag not in KNOWN_ATTRIBUTES:
      hint = closest(tag, KNOWN_ATTRIBUTES)
      messages.append(f'element <{tag}> is not known and is ignored'
                      + (f'. Did you mean <{hint}>?' if hint else ''))
      continue
    known = KNOWN_ATTRIBUTES[tag]
    for key in element.attrib:
      if key in known or (tag == "Material" and "." in key):
        continue
      hint = closest(key, known)
      messages.append(f'{label}: attribute {key} is not known and is ignored'
                      + (f'. Did you mean {hint}?' if hint else ''))
  return messages


# the kinds of simulation a stackup can name in <Stackup Simulators="..."> (schemaVersion 4.0), with the words
# a message uses for them: FDTD (openEMS), FEM for EM models (Palace, Elmer), MoM (method of moments, planar EM
# solvers of other tools), FEM for thermal models (Elmer)
KNOWN_SIMULATORS = {"FDTD": "FDTD", "FEM_EM": "FEM (EM)", "MOM": "MoM", "FEM_thermal": "FEM (thermal)"}
# the kind of simulation of each simulator, for simulator_note()
SIMULATOR_KINDS = {"openems": "FDTD", "palace": "FEM_EM", "elmer": "FEM_EM", "elmer_thermal": "FEM_thermal"}


def _simulator_kind (name):
  """FDTD, FEM_EM, MOM or FEM_thermal for one of these (any case) or a simulator of SIMULATOR_KINDS, else None."""
  for kind in KNOWN_SIMULATORS:
    if name.lower() == kind.lower():
      return kind
  return SIMULATOR_KINDS.get(name.lower())


def read_simulators (substrate_root):
  """The kinds of simulation the stackup is made for, from <Stackup Simulators="FDTD FEM_EM FEM_thermal"> (separated
     by spaces or commas, any case), spelled as in KNOWN_SIMULATORS, or None if it names none. Prints a warning for
     an unknown name and keeps it as written."""
  raw = substrate_root.get("Simulators")
  if raw is None or not raw.strip():
    return None
  names = []
  for name in raw.replace(",", " ").split():
    kind = next((k for k in KNOWN_SIMULATORS if k.lower() == name.lower()), None)
    if kind is None:
      print(f'WARNING: stackup file, <Stackup Simulators="{raw}">: unknown kind of simulation "{name}" (known: '
            f'{", ".join(KNOWN_SIMULATORS)})')
    names.append(kind or name)
  return names


def simulator_note (metals_list, simulator):
  """A warning text if the stackup names the kinds of simulation it is made for and the one of this model is not
     among them, else None. Only a warning: the designer chooses the stackup.
  Args:
      metals_list (metal_layers_list): from read_substrate()
      simulator (string): "FDTD", "FEM_EM", "MOM" or "FEM_thermal", or a simulator: "openems", "palace",
          "elmer", "elmer_thermal"
  """
  names = getattr(metals_list, "simulators", None)
  kind = _simulator_kind(simulator)
  if not names or kind is None or kind in names:
    return None
  made_for = ", ".join(KNOWN_SIMULATORS.get(name, name) for name in names)
  return (f'WARNING: the stackup is made for {made_for}, not for {KNOWN_SIMULATORS[kind]} models: results may be '
          'wrong or the model may not mesh')


def check_unknown_names (substrate_root):
  """Print a warning for each attribute or element that this reader does not use (find_unknown_names()).
     Does not stop: a file may carry extra attributes of another tool."""
  for message in find_unknown_names(substrate_root):
    print('WARNING: stackup file, ' + message)


def _make_comment_preserving_parser():
  """XML parser that keeps <!-- comments --> as Comment nodes in the tree, instead of
     silently dropping them (the default xml.etree behavior). Needed so that editors
     which load, edit, and save a stackup file back to disk don't lose comments that
     live inside sections they don't touch (e.g. DerivedLayers).
  """
  target = xml.etree.ElementTree.TreeBuilder(insert_comments=True)
  return xml.etree.ElementTree.XMLParser(target=target)


# -------------------- "=" expression evaluation ---------------------------
#
# Any attribute value starting with "=" is a restricted-arithmetic expression, evaluated
# against already-resolved <Variables> (see the "variables"/"variables_list" classes below).
# A bare variable reference is just the trivial one-token case of an expression (e.g. "=w").
# This grammar deliberately supports only +,-,*,/,**, unary +/-, parentheses, numeric and
# string literals, and bare names - no function calls, string concatenation, comparisons,
# subscripts, or attribute access - so ast.parse()+a restricted node visitor is a safe
# evaluator, never Python's own eval()/exec().

_ALLOWED_BINOPS = {
  ast.Add: operator.add,
  ast.Sub: operator.sub,
  ast.Mult: operator.mul,
  ast.Div: operator.truediv,
  ast.Pow: operator.pow,
}

_ALLOWED_UNARYOPS = {
  ast.UAdd: operator.pos,
  ast.USub: operator.neg,
}


class _ExpressionError (Exception):
  """A "="-expression is not syntactically valid, or uses syntax outside the restricted
     grammar (e.g. a function call), or mixes a string-typed variable into arithmetic.
     Callers catch this to add file/attribute context before print+exit(1).
  """
  pass


class _UndefinedVariableError (Exception):
  """A "="-expression's ast.Name node isn't in the values dict passed to evaluation. Raised
     both for a genuinely undefined variable name and (during variables_list.resolve_all()'s
     dependency worklist) for a variable that exists but isn't resolved yet - the two cases
     are told apart by the caller, which knows which names actually exist.
  """
  def __init__ (self, name):
    super().__init__(name)
    self.name = name


def _expression_names (expr_str):
  """Parse a "="-expression's body (leading "=" already stripped) and return the set of bare
     identifier names it references, without evaluating it. Used by variable dependency
     resolution to check readiness before actually evaluating.
  Args:
      expr_str (string): expression text, leading "=" already stripped
  Returns:
      set of string: variable names referenced in the expression
  Raises:
      _ExpressionError: if expr_str is not syntactically a valid expression
  """
  try:
    tree = ast.parse(expr_str, mode="eval")
  except SyntaxError as e:
    raise _ExpressionError(str(e))
  return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def _eval_expression_ast (node, values):
  """Recursively evaluate one ast node under the restricted expression grammar.
  Args:
      node (ast.AST): node to evaluate
      values (dict): variable name -> already-resolved value (float or str)
  Returns:
      float or str
  Raises:
      _ExpressionError: disallowed syntax, or a string value used in arithmetic
      _UndefinedVariableError: a Name node not present in `values`
  """
  if isinstance(node, ast.Expression):
    return _eval_expression_ast(node.body, values)
  if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str)):
    return node.value
  if isinstance(node, ast.Name):
    if node.id not in values:
      raise _UndefinedVariableError(node.id)
    return values[node.id]
  if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
    left = _eval_expression_ast(node.left, values)
    right = _eval_expression_ast(node.right, values)
    if isinstance(left, str) or isinstance(right, str):
      raise _ExpressionError('a string-typed variable cannot be used in arithmetic')
    return _ALLOWED_BINOPS[type(node.op)](left, right)
  if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
    operand = _eval_expression_ast(node.operand, values)
    if isinstance(operand, str):
      raise _ExpressionError('a string-typed variable cannot be used in arithmetic')
    return _ALLOWED_UNARYOPS[type(node.op)](operand)
  raise _ExpressionError('unsupported syntax (only +,-,*,/,**, unary +/-, parentheses, '
                          'numbers, strings, and variable names are allowed)')


def _eval_expression (expr_str, values):
  """Evaluate a "="-expression's body (leading "=" already stripped) against a dict of
     already-resolved variable values.
  Args:
      expr_str (string): expression text
      values (dict): variable name -> value (float or str)
  Returns:
      float or str: the expression result
  Raises:
      _ExpressionError, _UndefinedVariableError
  """
  try:
    tree = ast.parse(expr_str, mode="eval")
  except SyntaxError as e:
    raise _ExpressionError(str(e))
  return _eval_expression_ast(tree, values)


def _infer_literal_value (raw_value):
  """Infer number vs. string for a plain (non-"=") Variable Value: parses as float -> number,
     otherwise string. Mirrors how every other numeric attribute in this file is parsed
     (bare float()), just without assuming success.
  Args:
      raw_value (string): raw Value attribute text
  Returns:
      float or str
  """
  try:
    return float(raw_value)
  except (TypeError, ValueError):
    return raw_value


def _same_number (a, b):
  """True if two attribute values are equal: as numbers when both are numbers ("0.4" and "0.40"),
     else as text (e.g. both absent)."""
  if a is None or b is None:
    return a == b
  try:
    return float(a) == float(b)
  except (TypeError, ValueError):
    return a == b


def resolve_attr (data, key, default, variables):
  """Return an attribute's value: `default` if the attribute is absent, the raw string
     unchanged if it's a plain literal, or the result of evaluating a "="-prefixed expression
     against `variables` if present. This is the single choke point every attribute value in
     the stackup file passes through, so "=" expressions work uniformly everywhere (Materials,
     Dielectrics, Layers, Substrate, DerivedLayers, Tables) without each call site needing its
     own logic. A numeric expression result is returned as its str() so every existing
     float(...) call site keeps working unchanged; a string result (a plain literal without
     "=", or a string-typed variable) is returned as-is.
  Args:
      data (xml.etree.ElementTree.Element): source of the raw attribute
      key (string): attribute name
      default: value to return if the attribute is absent
      variables (variables_list): fully-resolved variables to evaluate expressions against
  Returns:
      string, or `default` unchanged if the attribute is absent
  """
  raw = data.get(key)
  if raw is None:
    return default
  if not (isinstance(raw, str) and raw.startswith("=")):
    return raw
  try:
    result = _eval_expression(raw[1:], variables.as_dict())
  except _UndefinedVariableError as e:
    print('ERROR: attribute ', key, '="', raw, '" references undefined variable "', e.name, '"')
    exit(1)
  except _ExpressionError as e:
    print('ERROR: attribute ', key, '="', raw, '" is an invalid expression: ', str(e))
    exit(1)
  return str(result) if isinstance(result, (int, float)) else result


def resolve_int_attr (data, key, variables):
  """Like resolve_attr(), but for GDSII layer-number attributes (<Layer Layer="...">,
     <DerivedLayer Layer="...">, <Operand Layer="...">, <Dielectric Boundary="...">): the
     resolved value must be an integer-valued number - an expression may legitimately produce
     e.g. 126.0 from variable arithmetic (fine), but a genuinely fractional result is an error,
     not a silent truncation. Returns the value as a plain integer string, so existing
     int(...)/string-equality call sites are unaffected whether the attribute was a literal or
     an expression.
  Args:
      data (xml.etree.ElementTree.Element): source of the raw attribute
      key (string): attribute name
      variables (variables_list): fully-resolved variables to evaluate expressions against
  Returns:
      string: the layer number as a plain integer string, or None if the attribute is absent
  """
  resolved = resolve_attr(data, key, None, variables)
  if resolved is None:
    return None
  try:
    numeric_value = float(resolved)
  except (TypeError, ValueError):
    print('ERROR: attribute ', key, '="', resolved, '" must be a GDSII layer number (integer)')
    exit(1)
  if numeric_value != int(numeric_value):
    print('ERROR: attribute ', key, '="', resolved, '" evaluates to ', numeric_value,
          ', which is not a whole number - GDSII layer numbers must be integers')
    exit(1)
  return str(int(numeric_value))


# -------------------- GDS layer with a datatype ---------------------------

# A stackup layer is identified by one number everywhere (polygons, ports, derived layers). A layer with a
# Datatype (schemaVersion 3.2) gets a layer id that holds both and can be read as it is: a leading 1, five
# digits for the GDS layer number and five digits for the datatype, e.g. 68/20 -> 10006800020
# (1 | 00068 | 00020). A layer without Datatype keeps its GDS layer number as its id, so nothing changes for
# stackups without Datatype. GDS layer numbers and datatypes are below 65536; a chiplet's layer offset keeps
# the layer number below 100000.
LAYER_ID_BASE = 10**10
LAYER_ID_FACTOR = 10**5


def layer_id (number, datatype=None):
  """Layer id of a GDS layer number and an optional datatype (see LAYER_ID_BASE)."""
  number = int(number)
  if datatype is None:
    return number
  return LAYER_ID_BASE + number * LAYER_ID_FACTOR + int(datatype)


def split_layer_id (layer_id_value):
  """(GDS layer number, datatype or None) of a layer id."""
  value = int(layer_id_value)
  if value < LAYER_ID_BASE:
    return value, None
  return (value - LAYER_ID_BASE) // LAYER_ID_FACTOR, value % LAYER_ID_FACTOR


def layer_text (layer_id_value):
  """A layer id as text: "126", or "68/20" with a datatype."""
  number, datatype = split_layer_id(layer_id_value)
  return str(number) if datatype is None else f"{number}/{datatype}"


def resolve_layer_id (data, key, datatype_key, variables):
  """Layer id from a layer number attribute and its optional datatype attribute, as text like
     resolve_int_attr(); None if the layer number attribute is absent."""
  number = resolve_int_attr(data, key, variables)
  datatype = resolve_int_attr(data, datatype_key, variables)
  if number is None:
    if datatype is not None:
      print(f'ERROR: "{data.get("Name")}": {datatype_key} needs {key}')
      exit(1)
    return None
  if datatype is None:
    return number
  if not 0 <= int(datatype) < LAYER_ID_FACTOR or not 0 <= int(number) < LAYER_ID_FACTOR:
    print(f'ERROR: "{data.get("Name")}": {key}="{number}" {datatype_key}="{datatype}" is not a valid GDS layer/datatype')
    exit(1)
  return str(layer_id(number, datatype))


def resolve_priority (data, variables):
  """Priority of a <Dielectric> or <Layer> (attribute "Priority"): where two volumes overlap, the one with the
     higher priority keeps the overlap. A whole number, negative allowed, default 0. It only orders volumes of
     the same kind (dielectrics among themselves, conductors and vias among themselves): conductors and vias
     always win over dielectrics. Equal priorities keep the built-in order (a drawn dielectric layer over a
     <Dielectric>, a conductor over a via)."""
  resolved = resolve_attr(data, "Priority", None, variables)
  if resolved is None or str(resolved).strip() == "":
    return 0
  try:
    value = float(resolved)
  except (TypeError, ValueError):
    print(f'ERROR: "{data.get("Name")}": Priority="{resolved}" must be a whole number')
    exit(1)
  if value != int(value):
    print(f'ERROR: "{data.get("Name")}": Priority="{resolved}" must be a whole number')
    exit(1)
  return int(value)


# -------------------- direction-dependent material properties ---------------------------

# A <Material> property can differ between the lateral directions (x and y, the layout plane)
# and the vertical direction (z, normal to the wafer): "<Property>.xy" and "<Property>.z" override
# the plain "<Property>", which stays the value for all directions (and the only one an older
# reader sees). Supported so far only for thermal conductivity, constant or table.
DIRECTION_SUFFIXES = ("xy", "z")
DIRECTIONAL_MATERIAL_ATTRIBUTES = ("ThermalConductivity", "ThermalConductivityTable")


class thermal_conductivity_spec:
  """Thermal conductivity in one direction: a constant `value` (W/m/K), or the name of a <Table>
     (`table_name`, with the parsed `table` set by parse_substrate()). Exactly one of the two is used:
     table_name "" means the constant."""

  def __init__ (self, value=0.0, table_name=""):
    self.value = value
    self.table_name = table_name
    self.table = None

  def is_table (self):
    return self.table_name != ""

  def same_as (self, other):
    if self.is_table() or other.is_table():
      return self.table_name == other.table_name
    return self.value == other.value

  def __str__ (self):
    return f'table {self.table_name}' if self.is_table() else f'{self.value:g}'


def check_directional_attrs (data, material_name):
  """Stop with an error if a <Material> has a direction suffix this reader doesn't support:
     another suffix than .xy/.z, or a suffix on another property than thermal conductivity.
     Without this check such an attribute would be ignored without notice."""
  for key in data.attrib:
    if "." not in key:
      continue
    base, suffix = key.rsplit(".", 1)
    if base not in DIRECTIONAL_MATERIAL_ATTRIBUTES:
      print(f'ERROR: Material "{material_name}": attribute {key} is not supported. Direction-dependent '
            f'values are supported only for {" and ".join(DIRECTIONAL_MATERIAL_ATTRIBUTES)}.')
      exit(1)
    if suffix not in DIRECTION_SUFFIXES:
      print(f'ERROR: Material "{material_name}": attribute {key} is not supported. Use {base}.xy '
            f'(lateral, x and y) or {base}.z (vertical).')
      exit(1)


def _present (data, key):
  """True if the attribute exists and isn't empty."""
  raw = data.get(key)
  return raw is not None and raw.strip() != ""


def resolve_thermal_conductivity_xyz (data, material_name, variables):
  """Thermal conductivity of a <Material> in x, y and z, as three thermal_conductivity_spec.
     The most specific attribute wins: ThermalConductivity.z / ThermalConductivityTable.z for z
     (.xy for x and y), else the plain ThermalConductivityTable, else the plain ThermalConductivity
     (default 0). A constant and a table for the same direction stop with an error; for the plain
     attributes the table wins, as before direction-dependent values existed."""
  base_table = resolve_attr(data, "ThermalConductivityTable", "", variables)
  if base_table:
    base = thermal_conductivity_spec(table_name=base_table)
  else:
    base = thermal_conductivity_spec(value=float(resolve_attr(data, "ThermalConductivity", 0, variables)))

  specs = {}
  for suffix in DIRECTION_SUFFIXES:
    value_key = f"ThermalConductivity.{suffix}"
    table_key = f"ThermalConductivityTable.{suffix}"
    has_value, has_table = _present(data, value_key), _present(data, table_key)
    if has_value and has_table:
      print(f'ERROR: Material "{material_name}" has both {value_key} and {table_key}: '
            f'give either a constant or a table for this direction.')
      exit(1)
    if has_table:
      specs[suffix] = thermal_conductivity_spec(table_name=resolve_attr(data, table_key, "", variables))
    elif has_value:
      specs[suffix] = thermal_conductivity_spec(value=float(resolve_attr(data, value_key, 0, variables)))
    else:
      specs[suffix] = base
  return (specs["xy"], specs["xy"], specs["z"])


# -------------------- variables ---------------------------

class variable:
  """
    named value (number or string; a plain literal, or a "="-prefixed expression that may
    reference other variables) that any other attribute in the stackup file can refer to.
  """

  def __init__ (self, data):
    """create variable object from XML data line

    Args:
        data (xml.etree.ElementTree.Element): "Variable" XML element, required attributes
          "Name" and "Value"; optional "Type" ("number" or "string"). For a plain-literal
          Value, an explicit Type controls parsing (Type="string" keeps a numeric-looking
          literal as text instead of inferring it as a number); if omitted, Type is inferred
          by trying to parse Value as a number. A "Value" starting with "=" is an expression,
          resolved later by resolve() once every variable it depends on is itself resolved -
          there Type cannot override the computed result's type, so it is only validated
          against it (a mismatch is an error). Plain literals have no dependency on other
          variables, so they're resolvable immediately.
    """
    self.name = data.get("Name")
    self.raw_value = data.get("Value")

    type_attr = data.get("Type")
    self.declared_type = type_attr.lower() if type_attr is not None else None
    if self.declared_type not in (None, "number", "string"):
      print('ERROR: Variable ', self.name, ' has invalid Type="', type_attr, '", must be number or string')
      exit(1)

    self.value = None      # set once resolved: float or str
    self.resolved = False
    self.overridden = False   # set True by apply_override(), for __str__/debugging

    # allowed values (schemaVersion 3.2), checked by variables_list.check_allowed_values() once all
    # variables are resolved: Min/Max (numbers or "=" expressions) or List ("a;b;c"), Step for
    # spin boxes and sweeps only (not enforced), Description as help text
    def optional(key):
      raw = data.get(key)
      return raw.strip() if raw is not None and raw.strip() != "" else None
    self.min_raw, self.max_raw, self.step_raw = optional("Min"), optional("Max"), optional("Step")
    list_raw = optional("List")
    self.list_values = [o.strip() for o in list_raw.split(";") if o.strip()] if list_raw else []
    self.description = data.get("Description") or ""
    self.minimum = self.maximum = self.step = None   # resolved numbers, set by the check
    if self.list_values and (self.min_raw is not None or self.max_raw is not None):
      print(f'ERROR: Variable "{self.name}" has both List and Min/Max: give a list or a range, not both')
      exit(1)
    self.is_expression = isinstance(self.raw_value, str) and self.raw_value.startswith("=")

    if not self.is_expression:
      # plain literal: resolvable immediately, no dependency on other variables. Explicit
      # Type controls parsing here (not just validates), since a literal's textual form is
      # inherently ambiguous - "123" could be meant as either a number or a string, and
      # Type="string" is precisely how to force the latter.
      if self.declared_type == "string":
        self.value = self.raw_value
      elif self.declared_type == "number":
        try:
          self.value = float(self.raw_value)
        except (TypeError, ValueError):
          print('ERROR: Variable ', self.name, ' declared Type="number" but Value="', self.raw_value, '" does not parse as a number')
          exit(1)
      else:
        self.value = _infer_literal_value(self.raw_value)
      self.resolved = True


  def _check_declared_type (self):
    """If Type was given explicitly, validate it against the actual evaluated type of an
       expression-valued self.value; ERROR/exit(1) on mismatch. Only meaningful for
       expressions - a literal's Type already controlled parsing in __init__, so it can never
       mismatch by the time this would apply to one.
    """
    actual_type = "number" if isinstance(self.value, float) else "string"
    if self.declared_type is not None and self.declared_type != actual_type:
      print('ERROR: Variable ', self.name, ' declared Type="', self.declared_type,
            '" but Value evaluates to a ', actual_type)
      exit(1)


  def resolve (self, variables_list_):
    """Resolve an expression-valued variable using already-resolved variables. No-op if
       already resolved (plain literals are resolved in __init__).
    Args:
        variables_list_ (variables_list): variables to look up by name inside the expression
    """
    if self.resolved:
      return
    try:
      self.value = _eval_expression(self.raw_value[1:], variables_list_.as_dict())
    except _UndefinedVariableError as e:
      # defensive: variables_list.resolve_all() is expected to only call resolve() once every
      # variable this one's expression references is itself already resolved
      print('ERROR: Variable ', self.name, ' references variable "', e.name, '" which is not yet resolved')
      exit(1)
    except _ExpressionError as e:
      print('ERROR: Variable ', self.name, ' has an invalid expression: ', str(e))
      exit(1)
    self._check_declared_type()
    self.resolved = True


  def apply_override (self, new_value):
    """Replace this variable's resolved value with an externally supplied override (e.g. from
       a parametric sweep script). Takes effect immediately, before resolve_all() runs - no
       expression parsing or dependency resolution needed, since the override IS the final
       value. Bypasses whatever the XML itself declared for this variable (a literal or a
       "="-expression, doesn't matter which). self.declared_type (if the XML gave one) is
       still validated against it.
    Args:
        new_value: override value - a plain float/int for a numeric variable, or a str for a
          string-typed one
    """
    self.value = new_value if isinstance(new_value, str) else float(new_value)
    self.resolved = True
    self.overridden = True
    self._check_declared_type()


  def allowed_values_text (self):
    """The allowed values as text, e.g. "25 .. 750, step 5", "min 0" or "one of 200, 300, 750"; "" without limits.
       Min/Max/Step as numbers once check_allowed_values() has run, else as written."""
    if self.list_values:
      return "one of " + ", ".join(self.list_values)
    def shown(number, raw):
      return f"{number:g}" if number is not None else (raw if raw is not None else "")
    if self.min_raw is not None and self.max_raw is not None:
      text = f"{shown(self.minimum, self.min_raw)} .. {shown(self.maximum, self.max_raw)}"
    elif self.min_raw is not None:
      text = f"min {shown(self.minimum, self.min_raw)}"
    elif self.max_raw is not None:
      text = f"max {shown(self.maximum, self.max_raw)}"
    else:
      text = ""
    if self.step_raw is not None:
      text += (", " if text else "") + f"step {shown(self.step, self.step_raw)}"
    return text


  def __str__ (self):
    """String representation of variable, useful for debugging
    Returns:
        string: String representation of variable
    """
    overridden_suffix = ' (overridden)' if self.overridden else ''
    return '      Variable Name=' + self.name + ' Value=' + str(self.value) + overridden_suffix



class variables_list:
  """
    list of variable objects, with dependency resolution ("=" expressions may reference
    other variables regardless of declaration order) and lookup by name.
  """

  def __init__ (self):
    """Create empty list
    """
    self.variables = []

  def append (self, var):
    """Append one variable
    Args:
        var (variable): variable to add
    """
    self.variables.append(var)

  def get_by_name (self, name_to_find):
    """find variable object from name
    Args:
        name_to_find (string): Name as specified in XML data line
    Returns:
        variable: the variable with that name, or None
    """
    for var in self.variables:
      if var.name == name_to_find:
        return var
    return None

  def as_dict (self):
    """Values of every resolved variable, for evaluating "=" expressions elsewhere in the
       stackup file. Only meaningful after resolve_all() has run.
    Returns:
        dict: variable name -> float or str
    """
    return {var.name: var.value for var in self.variables if var.resolved}

  def apply_overrides (self, overrides):
    """Apply externally supplied variable-value overrides (e.g. from a parametric sweep
       script), before resolve_all() runs. Every override key must name a <Variable> already
       defined in the file - ERROR/exit(1) on an unknown name, so a typo in the override dict
       is caught immediately instead of silently doing nothing or defining an unused variable.
    Args:
        overrides (dict): variable name -> plain override value (float/int/str) - see
          variable.apply_override()
    """
    if not overrides:
      return
    for name, new_value in overrides.items():
      var = self.get_by_name(name)
      if var is None:
        print('ERROR: variable_overrides references variable "', name, '" which is not defined in this stackup file')
        exit(1)
      var.apply_override(new_value)


  def resolve_all (self):
    """Resolve every variable's value, in dependency order (repeat until no progress) - same
       approach as metal_layers_list.resolve_references()/derived_layers_list.get_ordered().
       An expression referencing a name that is never defined as a Variable is a hard error
       reported immediately (not left to fall out as "circular"); a name that exists but isn't
       resolved yet just defers this variable to a later pass. Any variable already resolved
       via apply_override() beforehand is skipped here (see the "not var.resolved" filter
       below), so an override transparently short-circuits whatever the XML itself declared.
    """
    remaining = [var for var in self.variables if not var.resolved]

    while remaining:
      progress = False
      still_remaining = []

      for var in remaining:
        try:
          needed = _expression_names(var.raw_value[1:])
        except _ExpressionError as e:
          print('ERROR: Variable ', var.name, ' has an invalid expression: ', str(e))
          exit(1)

        missing = [name for name in needed if self.get_by_name(name) is None]
        if missing:
          print('ERROR: Variable ', var.name, ' references undefined variable(s): ', missing)
          exit(1)

        pending = [name for name in needed if not self.get_by_name(name).resolved]
        if not pending:
          var.resolve(self)
          progress = True
        else:
          still_remaining.append(var)

      if not progress:
        unresolved_names = [var.name for var in still_remaining]
        print('ERROR: Circular reference among Variables: ', unresolved_names)
        exit(1)

      remaining = still_remaining


  def check_allowed_values (self):
    """Check every variable's resolved value (from the file or an override) against its Min/Max or
       List: ERROR/exit(1) outside them. Min/Max may be "=" expressions of other variables. Run after
       resolve_all(). Step must be positive but is not enforced on the value."""
    values = self.as_dict()

    def number(var, key, raw):
      try:
        result = _eval_expression(raw[1:], values) if raw.startswith("=") else float(raw)
      except (_ExpressionError, _UndefinedVariableError, ValueError) as e:
        print(f'ERROR: Variable "{var.name}": {key}="{raw}" is not a number or a valid expression ({e})')
        exit(1)
      if not isinstance(result, (int, float)):
        print(f'ERROR: Variable "{var.name}": {key}="{raw}" must be a number')
        exit(1)
      return float(result)

    for var in self.variables:
      shown = f'{var.value:g}' if isinstance(var.value, float) else f'"{var.value}"'
      source = "the override " if var.overridden else ""
      if var.list_values:
        if isinstance(var.value, float):
          try:
            allowed = [float(o) for o in var.list_values]
          except ValueError:
            print(f'ERROR: Variable "{var.name}": List="{";".join(var.list_values)}" must be numbers, like its value')
            exit(1)
          ok = any(abs(var.value - a) <= 1e-12 * max(1.0, abs(a)) for a in allowed)
        else:
          ok = var.value in var.list_values
        if not ok:
          print(f'ERROR: Variable "{var.name}": {source}{shown} is not allowed, it must be one of '
                f'{", ".join(var.list_values)}')
          exit(1)
      if var.min_raw is not None or var.max_raw is not None or var.step_raw is not None:
        if not isinstance(var.value, float):
          print(f'ERROR: Variable "{var.name}": Min, Max and Step need a number, its value is {shown}')
          exit(1)
        var.minimum = number(var, "Min", var.min_raw) if var.min_raw is not None else None
        var.maximum = number(var, "Max", var.max_raw) if var.max_raw is not None else None
        var.step = number(var, "Step", var.step_raw) if var.step_raw is not None else None
        if var.step is not None and var.step <= 0:
          print(f'ERROR: Variable "{var.name}": Step="{var.step_raw}" must be positive')
          exit(1)
        below = var.minimum is not None and var.value < var.minimum
        above = var.maximum is not None and var.value > var.maximum
        if below or above:
          if var.minimum is not None and var.maximum is not None:
            limit = f"outside its allowed range {var.minimum:g} .. {var.maximum:g}"
          elif below:
            limit = f"below its minimum {var.minimum:g}"
          else:
            limit = f"above its maximum {var.maximum:g}"
          print(f'ERROR: Variable "{var.name}": {source}{shown} is {limit}')
          exit(1)


# -------------------- material types ---------------------------

class stackup_material:
  """
    stackup material object, can be dielectric or metal with conductivity or sheet with Ohm/square
  """
    
  def __init__ (self, data, variables=None):
    """create stackup material object from XML data line

    Args:
        data (string): line from XML data, required parameters are "Name" and "Type" strings. Optional: "Permittivity","DielectricLossTangent","Conductivity","Rs","Color"
        variables (variables_list, optional): fully-resolved <Variables>, for resolving any
          "="-prefixed expression among this material's attributes. Defaults to an empty
          variables_list if omitted - fine for a file with no expressions; a caller that omits
          this for a file that does use one gets a clear _UndefinedVariableError-driven message
          instead of this constructor raising TypeError outright.
    """
    if variables is None:
      variables = variables_list()


    self.name = resolve_attr(data, "Name", None, variables)
    self.type = resolve_attr(data, "Type", None, variables).upper()

    self.eps   = float(resolve_attr(data, "Permittivity", 1, variables))
    self.tand  = float(resolve_attr(data, "DielectricLossTangent", 0, variables))
    self.sigma = float(resolve_attr(data, "Conductivity", 0, variables))
    self.Rs    = float(resolve_attr(data, "Rs", 0, variables))
    self.read_temperature_coefficients(data, variables)
    self.density = float(resolve_attr(data, "Density", 1, variables))
    self.color = resolve_attr(data, "Color", None, variables)  # no default here, will be handled later

    self.thermalcond = float(resolve_attr(data, "ThermalConductivity", 0, variables))
    self.thermaltablename = resolve_attr(data, "ThermalConductivityTable", "", variables)
    self.thermaltable = None

    # per direction (x, y, z), from the .xy/.z attributes or the plain ones above; the tables
    # are linked by parse_substrate()
    check_directional_attrs(data, self.name)
    self.thermal_xyz = resolve_thermal_conductivity_xyz(data, self.name, variables)


  def read_temperature_coefficients (self, data, variables):
    """TC1 (1/K), TC2 (1/K^2), TNom, TMin, TMax (degC) of a Conductor or Resistor material (schemaVersion 4.0), as
       in SPICE: R(T) = R(TNom) * (1 + TC1*(T-TNom) + TC2*(T-TNom)^2), so Rs scales with that factor and
       Conductivity with its inverse. With TC1 or TC2, TNom, TMin and TMax are required: the valid range of the
       data. Without them, the values don't depend on temperature."""
    given = [key for key in ("TC1", "TC2", "TNom", "TMin", "TMax") if _present(data, key)]
    self.tc1 = float(resolve_attr(data, "TC1", 0, variables))
    self.tc2 = float(resolve_attr(data, "TC2", 0, variables))
    self.tnom = self.tmin = self.tmax = None
    self.has_temperature_coefficients = bool(given)
    if not given:
      return
    if not ({"TC1", "TC2"} & set(given)):
      print(f'ERROR: Material "{self.name}": {", ".join(given)} without TC1 or TC2')
      exit(1)
    missing = [key for key in ("TNom", "TMin", "TMax") if key not in given]
    if missing:
      print(f'ERROR: Material "{self.name}": temperature coefficients need TNom, TMin and TMax (degC, the valid '
            f'range of the data); missing: {", ".join(missing)}')
      exit(1)
    if self.type not in ("CONDUCTOR", "RESISTOR"):
      print(f'ERROR: Material "{self.name}": temperature coefficients are supported on Conductor and Resistor '
            f'materials only, not on Type="{self.type.capitalize()}"')
      exit(1)
    self.tnom = float(resolve_attr(data, "TNom", None, variables))
    self.tmin = float(resolve_attr(data, "TMin", None, variables))
    self.tmax = float(resolve_attr(data, "TMax", None, variables))
    if not (self.tmin < self.tmax and self.tmin <= self.tnom <= self.tmax):
      print(f'ERROR: Material "{self.name}": TMin={self.tmin:g} < TMax={self.tmax:g} is required, with TNom='
            f'{self.tnom:g} between them')
      exit(1)
    for limit in (self.tmin, self.tmax):
      if self.temperature_factor(limit) <= 0:
        print(f'ERROR: Material "{self.name}": TC1/TC2 give a resistance of 0 or below at {limit:g} degC')
        exit(1)


  def temperature_factor (self, temperature):
    """R(T) / R(TNom) at the temperature in degC: 1 + TC1*dT + TC2*dT^2, 1 without temperature coefficients."""
    if not self.has_temperature_coefficients:
      return 1.0
    dt = float(temperature) - self.tnom
    return 1.0 + self.tc1 * dt + self.tc2 * dt * dt


  def sigma_at (self, temperature):
    """Conductivity at the temperature in degC (S/m)."""
    return self.sigma / self.temperature_factor(temperature)


  def Rs_at (self, temperature):
    """Sheet resistance at the temperature in degC (Ohm)."""
    return self.Rs * self.temperature_factor(temperature)


  def outside_valid_range (self, temperature):
    """True if the material has temperature coefficients and the temperature (degC) is outside TMin..TMax."""
    return self.has_temperature_coefficients and not (self.tmin <= float(temperature) <= self.tmax)


  def thermal_is_directional (self):
    """True if the thermal conductivity differs between directions."""
    x, y, z = self.thermal_xyz
    return not (x.same_as(y) and x.same_as(z))


  def thermal_description (self):
    """Short text of the thermal conductivity, e.g. "1.4", "table Si_k" or "xy 0.9, z 0.3"."""
    x, _, z = self.thermal_xyz
    if self.thermal_is_directional():
      return f'xy {x}, z {z}'
    return str(z)


  def __str__ (self):
    """String representation of stackup_material, useful for debugging

    Returns:
        string: String representation of stackup_material
    """
    # string representation 
    mystr = '      Material Name=' + self.name + ' Type=' + self.type +' Permittivity=' + str(self.eps) + ' DielectricLossTangent=' +  str(self.tand) + ' Conductivity=' +  str(self.sigma) + ' ThermalConductivity=' +  str(self.thermalcond)  + ' Color = ' + self.color
    return mystr



class stackup_materials_list:
  """
    structure with list of stackup material objects (.materials) and value of maximum permittivy (.eps_max)
  """

  def __init__ (self):
    """Create empty structure. 
    """
    self.materials = []      # list with material objects
    self.eps_max   = 0
    
  def append (self, material):
    """Append one material
    Args:
        material (stackup_material): material to add
    """

    # append material
    self.materials.append (material)
    # set maximum permittivity in model
    self.eps_max = max(self.eps_max, material.eps)
  

  def get_by_name (self, materialname):
    """find material object from materialname
    Args:
        materialname (string): Name as specified in XML data line
    Returns:
        stackup_material: the material with that name
    """
  
    # find material object from materialname
    found = None
    for material in self.materials:
      if material.name.upper() == materialname.upper():
        found = material
    return found    


  def at_temperature (self, temperature):
    """The materials at the temperature in degC: copies of the materials with temperature coefficients, with
       Conductivity and Rs at that temperature; the others unchanged. The list itself if no material has
       temperature coefficients. Prints which materials changed, and a warning for a temperature outside the
       valid range of a material's data (the value is extrapolated then).
    Args:
        temperature (float): model temperature in degC
    Returns:
        stackup_materials_list
    """
    if not any(material.has_temperature_coefficients for material in self.materials):
      return self
    result = stackup_materials_list()
    changed, outside = [], []
    for material in self.materials:
      if material.has_temperature_coefficients:
        copied = copy.copy(material)
        copied.sigma = material.sigma_at(temperature)
        copied.Rs = material.Rs_at(temperature)
        changed.append(material.name)
        if material.outside_valid_range(temperature):
          outside.append(f'{material.name} ({material.tmin:g} to {material.tmax:g} degC)')
        material = copied
      result.append(material)
    print(f'Temperature {float(temperature):g} degC: conductivity and Rs from the temperature coefficients of '
          f'{", ".join(changed)}')
    if outside:
      print(f'WARNING: temperature {float(temperature):g} degC is outside the valid range of the temperature '
            f'coefficients of {", ".join(outside)}; the values are extrapolated')
    return result


# -------------------- dielectrics ---------------------------

class dielectric_layer:
  """
    dielectric layer object. Holds information on stackup layers that are always there, without drawing them explicitely in GDSII
  """
    
  def __init__ (self, data, variables=None):
    """create stackup layer object (usually dielectric or semiconductor) from XML data line

    Args:
        data (string): line from XML data, required parameters: "Name","Material", and one of
          "Thickness"/"Zmax" (see below); optional parameter "Boundary" for bounding layer number.
          Optional "Reference"/"ReferenceEdge": if "Reference" names another Dielectric, "Zmin"
          (default 0) and "Zmax" (default Zmin+Thickness) are offsets from that Dielectric's edge
          instead of absolute z, resolved later by resolve().
        variables (variables_list, optional): fully-resolved <Variables>, for resolving any
          "="-prefixed expression among this dielectric's attributes. Defaults to an empty
          variables_list if omitted - see stackup_material.__init__ for why.
    """
    if variables is None:
      variables = variables_list()
    self.name = resolve_attr(data, "Name", None, variables)
    self.material = resolve_attr(data, "Material", None, variables)

    self.reference = resolve_attr(data, "Reference", None, variables) or None
    self.reference_edge = resolve_attr(data, "ReferenceEdge", "Top", variables)
    # set True by dielectric_layers_list._assign_implicit_references() for a dielectric that had
    # no explicit Reference in the XML but got one auto-derived from implicit Thickness-stacking
    self.reference_is_auto = False

    zmin_attr = resolve_attr(data, "Zmin", None, variables)
    zmax_attr = resolve_attr(data, "Zmax", None, variables)
    thickness_attr = resolve_attr(data, "Thickness", None, variables)

    if self.reference:
      # Reference set: Zmin/Zmax (if given) are offsets from the reference edge. Unlike <Layer>,
      # both aren't required - Dielectrics keep Thickness as their primary size: Zmin defaults to
      # 0 (start right at the reference edge, the common case) and Zmax defaults to Zmin+Thickness.
      self.offset_zmin = float(zmin_attr) if zmin_attr is not None else 0.0
      if zmax_attr is not None:
        self.offset_zmax = float(zmax_attr)
      elif thickness_attr is not None:
        self.offset_zmax = self.offset_zmin + float(thickness_attr)
      else:
        print('ERROR: Dielectric ', self.name, ' has Reference set but neither Zmax nor Thickness to size it')
        exit(1)
      self.zmin = None
      self.zmax = None
      self.thickness = None  # set once resolved
      self.absolute_zpos = False
      self.resolved = False
    elif not (zmin_attr is None or zmax_attr is None):
      # we have a valid absolute position, use that instead of stacking everything one after another
      self.zmin = float(zmin_attr)
      self.zmax = float(zmax_attr)
      self.thickness = self.zmax - self.zmin
      self.absolute_zpos = True
      self.resolved = True
    else:
      # No Reference and no absolute zmin/zmax: position results from stacking dielectric by
      # order in file, using their thickness values - either directly (z Position set later by
      # calculate_zpositions()), or via a Reference auto-assigned to the dielectric below it
      # (see _assign_implicit_references()), resolved the same way as an explicit Reference.
      self.zmin = None
      self.zmax = None
      self.thickness  = float(thickness_attr)
      self.absolute_zpos = False
      self.resolved = False
      # offsets for resolve(): used as-is if _assign_implicit_references() later gives this
      # dielectric a Reference; if it stays the anchor (Reference stays None), resolve()
      # applies these against a base of 0, i.e. zmin=0, zmax=Thickness - same as legacy
      self.offset_zmin = 0.0
      self.offset_zmax = self.thickness

    self.is_top = False
    self.is_bottom = False
    # optional entry in stackup file; a layer id with BoundaryDatatype (see layer_id())
    self.gdsboundary = resolve_layer_id(data, "Boundary", "BoundaryDatatype", variables)
    self.priority = resolve_priority(data, variables)  # where dielectrics overlap, the higher one wins

    self.metals_inside = [] # metals that are located inside this dielectric, set by function

  def resolve (self, dielectrics_list):
    """Resolve a Reference-based (explicit or auto-assigned) dielectric's zmin/zmax from an
       offset into an absolute z position. No-op if already resolved (absolute-position
       dielectrics are resolved in __init__). A dielectric with no Reference at all (the anchor
       of an implicit stacking run) resolves against z=0, matching the legacy behavior of
       dielectric_layers_list.calculate_zpositions() before Reference existed.
    Args:
        dielectrics_list (dielectric_layers_list): dielectrics to search for a Reference match
    """
    if self.resolved:
      return

    if self.reference is None:
      base = 0.0
    else:
      target = dielectrics_list.get_by_name(self.reference)
      if target is None:
        print('ERROR: Dielectric ', self.name, ' has Reference="', self.reference, '" which matches no Dielectric')
        exit(1)

      edge = (self.reference_edge or "Top").upper()
      if edge not in ("TOP", "BOTTOM"):
        print('ERROR: Dielectric ', self.name, ' has invalid ReferenceEdge="', self.reference_edge, '", must be Top or Bottom')
        exit(1)

      if not target.resolved:
        # defensive: caller (dielectric_layers_list.resolve_references) is expected to only
        # call resolve() once a Reference target is already resolved
        print('ERROR: Dielectric ', self.name, ' references Dielectric "', self.reference, '" which is not yet resolved')
        exit(1)
      base = target.zmax if edge == "TOP" else target.zmin

    self.zmin = base + self.offset_zmin
    self.zmax = base + self.offset_zmax
    self.thickness = self.zmax - self.zmin
    self.resolved = True


  def get_planar_metals_inside (self):
    """evaluates metals_inside list and returns only items that are conductor or sheet (no via, not dielectric via)
    Returns:
        list of metal_layer: metals that are conductor or sheet
    """
    planar_metals = []
    for metal in self.metals_inside:
      if metal.is_metal or metal.is_sheet:
        planar_metals.append(metal)
    return planar_metals


  def __str__ (self):
    """String representation of dielectric_layer, useful for debugging
    Returns:
        string: String representation of stackup_material
    """
    enclosed_metal_names = []
    for metal in self.metals_inside:
      enclosed_metal_names.append(metal.name)

    mystr = '      Dielectric Name=' + self.name + ' Material=' + self.material +' Thickness=' \
            + str(self.thickness) + ' Zmin=' +  str(self.zmin) + ' Zmax=' +  str(self.zmax) \
            + ' Metals inside: ' + str(enclosed_metal_names)
            
    return mystr



class dielectric_layers_list:
  """
    list that holds all dielectric layer objects
  """

  def __init__ (self):
    """Initialize empty list
    """
    self.dielectrics = []      # list with dielectric objects
    self.chiplet_groups = None  # set by detect_chiplet_groups(), via parse_substrate()

  def append (self, dielectric, materials_list ):
    """Append one dielectric to the list

    Args:
        dielectric (dielectric_layer): the dielectric that is appended
        materials_list (_type_): not used
    """

    self.dielectrics.append (dielectric)


  def _assign_implicit_references (self):
    """For a dielectric with no explicit Reference and no absolute position (pure Thickness-only
       stacking), auto-assign Reference = the nearest dielectric below it in file order that is
       ALSO pure-Thickness-only, ReferenceEdge="Top" - reproducing exactly what the legacy
       accumulate-by-file-order algorithm computed, just expressed as an explicit Reference chain.

       Deliberately preserves that legacy algorithm's quirk: an absolute-position or
       explicit-Reference dielectric in between is transparent to this chain (skipped over, not
       used as a stacking basis) - a pure-implicit dielectric right after one of those still
       chains to the nearest pure-implicit dielectric further below, not to the one immediately
       adjacent in the file. The very first pure-implicit dielectric encountered (nothing
       pure-implicit below it) stays anchored with no Reference at all (resolve() treats that
       as z=0), same as the legacy algorithm's starting point.
    """
    last_pure_implicit = None
    for dielectric in reversed(self.dielectrics):
      is_absolute = dielectric.absolute_zpos
      has_explicit_reference = dielectric.reference is not None
      if not is_absolute and not has_explicit_reference:
        if last_pure_implicit is not None:
          dielectric.reference = last_pure_implicit.name
          dielectric.reference_edge = "Top"
          dielectric.reference_is_auto = True
        last_pure_implicit = dielectric
      # absolute or explicit-Reference dielectrics don't affect last_pure_implicit - they're
      # transparent to this tracking, exactly like the legacy accumulator skipped them


  def resolve_references (self):
    """Resolve every dielectric's zmin/zmax: absolute-position ones are already resolved at
       construction; the rest (Reference-based, explicit or auto-assigned) are resolved in
       dependency order, modeled on metal_layers_list.resolve_references() for Layers.
    """
    remaining = [dielectric for dielectric in self.dielectrics if not dielectric.resolved]

    while remaining:
      progress = False
      still_remaining = []

      for dielectric in remaining:
        target = self.get_by_name(dielectric.reference) if dielectric.reference is not None else None
        # ready to resolve once there's no Reference at all (the z=0 anchor case), or the
        # Reference names a dielectric that is itself already resolved; an unresolvable name is
        # also "ready" here so resolve() reports the precise error immediately instead of stalling
        if dielectric.reference is None or target is None or target.resolved:
          dielectric.resolve(self)
          progress = True
        else:
          still_remaining.append(dielectric)

      if not progress:
        unresolved_names = [dielectric.name for dielectric in still_remaining]
        print('ERROR: Circular or unresolvable Reference in Dielectrics: ', unresolved_names)
        exit(1)

      remaining = still_remaining


  def calculate_zpositions (self):
    """dielectrics in XML are in reverse order, so we need to build position upside down.
       Resolves every dielectric's zmin/zmax via _assign_implicit_references() +
       resolve_references() - kept as one method (same name/signature as before Reference
       existed) since it's called from several places that don't need to know both steps happen.
    """
    self._assign_implicit_references()
    self.resolve_references()


  def get_by_name (self, name_to_find):  
    """find material object from materialname
    Args:
        name_to_find (string): name of material to find
    Returns:
        dielectric_layer: dielectric with that name, otherwise None
    """

    found = None
    for dielectric in self.dielectrics:
      if dielectric.name.upper() ==  name_to_find.upper():
        found = dielectric
    return found    


  def get_boundary_layers (self):
    """For substrates where Boundary is specified in dielectric layers, return a list of those layers. This is required for the next step, GDSII reader, which needs to know the layers to read. 
    Returns:
        list of int: list of layer numbers specified as boundary
    """
    
    boundary_layer_list = []
    for dielectric in self.dielectrics:
      if dielectric.gdsboundary is not None:
        value = int(dielectric.gdsboundary)
        if value not in boundary_layer_list:
          boundary_layer_list.append(value) 
    return boundary_layer_list
  

  def register_metals_inside (self, metals_list, groups=None):
    """iterates over dielectrics and metals, sets metals_inside property for each dielectric
       with the list of metals that originate inside it - i.e. whichever single dielectric's
       [zmin, zmax) range contains the metal's own zmin, regardless of where its zmax ends
       up. A metal is deliberately not required to fit fully inside one dielectric: Reference
       positioning (or just an unusual absolute Zmin/Zmax) can legitimately push a metal's
       zmax past the dielectric it starts in and into the next one(s) above - it still needs
       to be registered exactly once (with the dielectric it starts in), not silently dropped
       everywhere. Membership by zmin alone also naturally covers a metal that exactly fills
       its dielectric's whole height (no separate exact-match case needed).

       _BOUNDARY_EPSILON shifts both comparisons inward by a tiny amount: a metal's zmin and
       a dielectric's zmin/zmax can both represent the exact same physical boundary point yet
       differ by float noise on the order of 1e-13 - one computed via cumulative Thickness
       summation down the dielectric stack, the other via a Layer's own Zmin plus a Substrate
       Offset, two unrelated accumulation paths. Comparing them with a bare "<"/">=" lets that
       noise decide, unpredictably, whether a boundary-sitting metal (zero actual overlap)
       gets misassigned to the dielectric below instead of the one above it actually starts
       in. 1e-6 (1 nanometre) is far larger than that noise and far smaller than any real
       stackup dimension in this schema (micron-scale), so it only ever affects true
       boundary coincidences, never a metal that's genuinely, non-trivially inside a
       dielectric.

       Matching is tried in three tiers per metal, falling through only when a tier finds
       nothing:
         1. a dielectric in the metal's own scope (same chiplet, or both interposer) whose
            range genuinely contains it (the exclusive-zmax test above).
         2. failing that, a dielectric in the metal's own scope whose zmax exactly coincides
            with the metal's zmin (within _BOUNDARY_EPSILON) - the ordinary
            Reference="..." ReferenceEdge="Top" Zmin="0" pattern places a metal exactly on
            top of its reference dielectric, which tier 1 deliberately excludes (see above);
            without this tier, such a metal has nothing in its own scope to register into and
            falls through to tier 3, where a *broader* dielectric that also happens to span
            that z (typically a shared interposer AIR region sitting above every chiplet)
            claims it instead - harmless in a single-chiplet file (there's only one such
            dielectric, and it's the visually correct place to draw the metal), but wrong in
            a multi-chiplet one: a shared/interposer dielectric is drawn in every chiplet's
            view, so a metal that chiplet-scoping otherwise correctly attributes to one
            chiplet would visibly appear in every sibling chiplet's view too.
         3. the original, unscoped fallback: any dielectric whose scope is merely *compatible*
            (see _same_chiplet_scope()) and whose range contains the metal. This is also the
            only tier reachable at all when groups=None, since every dielectric/metal then
            maps to the same (None) group - tiers 1-2 already cover that case exactly as
            before with no behavior change.

       groups (chiplet_groups, optional): if given, tiers 1-2 prefer keeping a metal inside
       its own chiplet's dielectrics before falling back to a merely scope-compatible one -
       see _same_chiplet_scope(). None (the default) preserves the original unscoped behavior
       exactly (tier 1 alone covers every dielectric, same as before).
    Args:
        metals_list (metal_layers_list): metals read from stackup
        groups (chiplet_groups, optional): chiplet grouping from detect_chiplet_groups()
    """
    _BOUNDARY_EPSILON = 1e-6
    dielectric_group_id = _group_id_map(groups, "dielectrics") if groups is not None else {}
    metal_group_id = _group_id_map(groups, "layers") if groups is not None else {}

    for dielectric in self.dielectrics:
      dielectric.metals_inside = []

    for metal in metals_list.metals:
      mgroup = metal_group_id.get(metal)

      own_containing = [d for d in self.dielectrics
                         if dielectric_group_id.get(d) == mgroup
                         and metal.zmin >= d.zmin - _BOUNDARY_EPSILON
                         and metal.zmin < d.zmax - _BOUNDARY_EPSILON]
      if own_containing:
        candidates = own_containing
      else:
        own_boundary = [d for d in self.dielectrics
                         if dielectric_group_id.get(d) == mgroup
                         and abs(metal.zmin - d.zmax) < _BOUNDARY_EPSILON]
        if own_boundary:
          candidates = own_boundary
        else:
          candidates = [d for d in self.dielectrics
                        if _same_chiplet_scope(dielectric_group_id.get(d), mgroup)
                        and metal.zmin >= d.zmin - _BOUNDARY_EPSILON
                        and metal.zmin < d.zmax - _BOUNDARY_EPSILON]

      for dielectric in candidates:
        dielectric.metals_inside.append(metal)


  _Z_OVERLAP_EPSILON = 1e-6  # same magnitude/reasoning as register_metals_inside()'s _BOUNDARY_EPSILON

  def find_z_overlap_pairs (self):
    """Returns (dielectric_a, dielectric_b) pairs, both in the exact same scope (both
       interposer, or both the identical chiplet), whose resolved z-ranges genuinely
       overlap. Deliberately uses exact scope equality here, not _same_chiplet_scope()'s
       "compatible" notion: an interposer dielectric (e.g. a filler/AIR region spanning the
       whole domain) is *expected* to overlap every chiplet's own dielectrics - that's the
       normal, intentional relationship between the shared base and each chiplet's carve-out,
       not an error - so interposer-vs-chiplet pairs must be excluded here just as much as
       chiplet-vs-different-chiplet pairs. Only two dielectrics that are both meant to
       describe the *same* single column (both interposer, or both the same chiplet's own
       subtree) can never legitimately overlap, unless they have different Priority (then the
       higher one wins, an intended overlap). Call only after chiplet_groups has been set
       (i.e. after detect_chiplet_groups() has run). Backs both find_z_overlaps() (text
       warnings) and the Stackup Preview's per-slab overlap outline
       (compute_stackup_layout()/InteractiveRegionItem in editor_common.py).
    """
    group_id = _group_id_map(self.chiplet_groups, "dielectrics") if self.chiplet_groups is not None else {}
    pairs = []
    for i, a in enumerate(self.dielectrics):
      for b in self.dielectrics[i + 1:]:
        if group_id.get(a) != group_id.get(b):
          continue
        if a.priority != b.priority:
          continue  # an intended overlap: the higher Priority wins
        overlap = min(a.zmax, b.zmax) - max(a.zmin, b.zmin)
        if overlap > self._Z_OVERLAP_EPSILON:
          pairs.append((a, b))
    return pairs


  def find_priority_overlap_pairs (self):
    """Returns (winner, loser) pairs of dielectrics in the same scope whose resolved z-ranges
       overlap and whose Priority differs: an intended overlap, in which the one with the higher
       Priority keeps the overlap. The counterpart of find_z_overlap_pairs(), which returns the
       overlaps with equal Priority (no winner). For the Stackup Preview. Call only after
       chiplet_groups has been set.
    """
    group_id = _group_id_map(self.chiplet_groups, "dielectrics") if self.chiplet_groups is not None else {}
    pairs = []
    for i, a in enumerate(self.dielectrics):
      for b in self.dielectrics[i + 1:]:
        if group_id.get(a) != group_id.get(b) or a.priority == b.priority:
          continue
        overlap = min(a.zmax, b.zmax) - max(a.zmin, b.zmin)
        if overlap > self._Z_OVERLAP_EPSILON:
          pairs.append((a, b) if a.priority > b.priority else (b, a))
    return pairs


  def find_z_overlaps (self):
    """Human-readable warning strings, one per pair from find_z_overlap_pairs().
    Returns:
        list of str: one warning per overlapping dielectric pair, empty if none
    """
    return [f"Dielectric '{a.name}' (z={a.zmin:.4f}..{a.zmax:.4f}) overlaps "
            f"'{b.name}' (z={b.zmin:.4f}..{b.zmax:.4f})"
            for a, b in self.find_z_overlap_pairs()]


  def find_missing_chiplet_boundaries (self):
    """Returns the dielectric_layer objects that need a Boundary= GDS layer number but don't
       have one: each detected chiplet's branch point (the shared interposer Dielectric it
       references) and each chiplet's own root Dielectric (the one with
       Reference=<branch_point.name>). In a single-chiplet/non-chiplet stackup, Boundary is
       genuinely optional (the GDSII reader can fall back to the whole GDS extent), but once a
       stackup branches into multiple chiplets sharing one interposer, an explicit Boundary is
       needed on both sides of the branch to know which polygons belong to the shared base and
       which belong to each chiplet - there's no longer a single "whole GDS extent" that means
       anything. A branch point referenced by 2+ chiplets is only checked once (same underlying
       Dielectric object). Call only after chiplet_groups has been set (i.e. after
       detect_chiplet_groups() has run).
    Returns:
        list of dielectric_layer: branch points/chiplet roots missing Boundary=, empty if none
        or if this stackup has no detected chiplets
    """
    if self.chiplet_groups is None:
      return []
    missing = []
    seen_branch_points = set()
    for group in self.chiplet_groups.chiplets:
      branch_point = group.branch_point
      if id(branch_point) not in seen_branch_points:
        seen_branch_points.add(id(branch_point))
        if branch_point.gdsboundary is None:
          missing.append(branch_point)
      if group.root.gdsboundary is None:
        missing.append(group.root)
    return missing


  def find_missing_chiplet_boundary_warnings (self):
    """Human-readable warning strings, one per element from find_missing_chiplet_boundaries().
    Returns:
        list of str: one warning per Dielectric missing a required Boundary=, empty if none
    """
    return [f"Dielectric '{d.name}' has no Boundary= layer number - required once a stackup "
            f"branches into chiplets, to compute the correct bounding box for each region"
            for d in self.find_missing_chiplet_boundaries()]


  def detect_chiplet_groups (self, metals_list):
    """Detect a multi-chiplet stackup purely from the Reference graph: a "branch point" is
       any Dielectric that is the Reference target of 2 or more other Dielectrics - each such
       referencing Dielectric is treated as the root of one chiplet's subtree (everything
       transitively reached by following Reference chains forward from that root, plus any
       Layer whose own Reference chain resolves back into that subtree). Everything NOT in
       any chiplet subtree is "interposer" - the shared base, always shown/always in scope.

       This is read-only bookkeeping over already-resolved data (called after
       resolve_references() on both dielectrics and metals) - it does not change parsing or
       resolution itself. Added for setupEM/setupThermal's chiplet-aware Stackup Preview
       (VectorWidget/compute_stackup_layout() in setup_common.py) - this openEMS copy has the
       analogous editor_common.py/stackupEditor.py.

       No new XML syntax: a Dielectric/Layer with no Reference at all is unambiguously
       interposer (it's the legacy implicit-stacking anchor, or an absolute-position element -
       either way there's nothing to resolve, so it can't be part of a chiplet subtree). A
       Layer referencing an interposer Dielectric directly resolves to "interposer" (None)
       with no special-casing needed - only a Layer whose Reference chain actually leads back
       to a chiplet root ends up assigned to that chiplet.

       A file with no branch points at all (the common, non-chiplet case) returns the "no
       chiplets" shape immediately: interposer_dielectrics/interposer_layers = everything,
       chiplets = [] - this is what makes every consumer of chiplet_groups degrade to exactly
       today's unscoped behavior on an ordinary file (see _same_chiplet_scope()).
    Args:
        metals_list (metal_layers_list): metals read from stackup (already Reference-resolved)
    Returns:
        chiplet_groups: the detected grouping
    """
    reverse_refs = {}   # dielectric_layer -> list of dielectric_layer that Reference it
    for dielectric in self.dielectrics:
      if dielectric.reference is not None:
        target = self.get_by_name(dielectric.reference)
        reverse_refs.setdefault(target, []).append(dielectric)

    branch_points = {target: refs for target, refs in reverse_refs.items() if len(refs) >= 2}

    groups = chiplet_groups()
    if not branch_points:
      groups.interposer_dielectrics = list(self.dielectrics)
      groups.interposer_layers = list(metals_list.metals)
      return groups

    dielectric_to_group = {}
    for target, referrers in branch_points.items():
      for root in referrers:
        group = chiplet_group(root, target)
        groups.chiplets.append(group)
        stack = [root]
        while stack:
          node = stack.pop()
          if dielectric_to_group.get(node) is group:
            continue
          dielectric_to_group[node] = group
          group.dielectrics.append(node)
          stack.extend(reverse_refs.get(node, []))

    groups.interposer_dielectrics = [d for d in self.dielectrics if d not in dielectric_to_group]

    layer_by_name = {metal.name: metal for metal in metals_list.metals}

    def resolve_layer_group (layer):
      # a Layer's own Reference can point at a Dielectric (resolve via the graph built
      # above) or at another Layer (recurse); no Reference at all is unambiguously
      # interposer - see docstring above
      if layer.reference is None:
        return None
      target_dielectric = self.get_by_name(layer.reference)
      if target_dielectric is not None:
        return dielectric_to_group.get(target_dielectric)
      target_layer = layer_by_name.get(layer.reference)
      return resolve_layer_group(target_layer) if target_layer is not None else None

    for metal in metals_list.metals:
      group = resolve_layer_group(metal)
      if group is None:
        groups.interposer_layers.append(metal)
      else:
        group.layers.append(metal)

    return groups


class chiplet_group:
  """One detected chiplet: the transitive subtree of Dielectrics/Layers rooted at a single
     Dielectric that references a shared "branch point" (interposer) Dielectric - see
     dielectric_layers_list.detect_chiplet_groups().
  """

  def __init__ (self, root, branch_point):
    """Args:
        root (dielectric_layer): this chiplet's root Dielectric (the one with
          Reference=<branch_point.name>)
        branch_point (dielectric_layer): the shared interposer Dielectric this chiplet (and
          at least one sibling chiplet) references
    """
    self.root = root
    self.branch_point = branch_point
    self.id = root.name    # stable id used for the Stackup Preview's chiplet switcher/selection
    self.dielectrics = []   # dielectric_layer, this chiplet's transitive subtree
    self.layers = []        # metal_layer, this chiplet's transitive subtree


class chiplet_groups:
  """Result of dielectric_layers_list.detect_chiplet_groups(): the shared interposer plus
     zero or more detected chiplets. `chiplets == []` means no branching was detected (an
     ordinary, non-chiplet stackup) - every consumer of this class treats that as "no
     grouping in effect", preserving today's behavior exactly (see _same_chiplet_scope()).
  """

  def __init__ (self):
    self.interposer_dielectrics = []   # dielectric_layer, not part of any chiplet subtree
    self.interposer_layers = []        # metal_layer, not part of any chiplet subtree
    self.chiplets = []                 # list of chiplet_group, in file order of their root


def _group_id_map (groups, attr):
  """{element: chiplet_group.id} for every element in every chiplet's `attr` list
     ("dielectrics" or "layers") - elements not in the map (interposer elements) are treated
     as group id None by callers via dict.get(). Helper for sort_and_evaluate()/
     register_metals_inside()'s chiplet-scoping.
  """
  mapping = {}
  for group in groups.chiplets:
    for element in getattr(group, attr):
      mapping[element] = group.id
  return mapping


def _same_chiplet_scope (group_id_a, group_id_b):
  """True if two elements' chiplet-group ids (None = interposer, else a chiplet_group.id) may
     be compared/linked together: interposer<->anything and chiplet-X<->chiplet-X are allowed,
     only chiplet-X<->chiplet-Y (different chiplets) is forbidden. Without a groups argument
     (the default everywhere), both ids are always None here, so this is always True - the
     original, unscoped behavior.
  """
  return group_id_a is None or group_id_b is None or group_id_a == group_id_b


# -------------------- conductor layers (metal and via) ---------------------------

class metal_layer:
  """
    drawing layer object ( name metal_layer is misleading, this drawn layer that uses material from the XML materials section)
  """
    
  def __init__ (self, data, variables=None):
    """create metal layer object (planar metal, via, sheet or dielectric) from XML data line

    Args:
        data (string): line from XML data, required parameters: "Name","Layer","Type","Material","Zmin","Zmax".
          Optional "Reference"/"ReferenceEdge": if "Reference" names another Dielectric or Layer, "Zmin"/"Zmax"
          are interpreted as offsets from that layer's edge instead of absolute z, resolved later by resolve().
        variables (variables_list, optional): fully-resolved <Variables>, for resolving any
          "="-prefixed expression among this layer's attributes. Defaults to an empty
          variables_list if omitted - see stackup_material.__init__ for why.
       """
    if variables is None:
      variables = variables_list()
    self.name = resolve_attr(data, "Name", None, variables)
    # layernum identifies the layer everywhere. With a Datatype it is a layer id that holds both (see
    # layer_id()); gds_layernum and datatype are what is read from the layout
    self.gds_layernum = resolve_int_attr(data, "Layer", variables)
    datatype = resolve_int_attr(data, "Datatype", variables)
    self.datatype = int(datatype) if datatype is not None else None
    self.layernum = resolve_layer_id(data, "Layer", "Datatype", variables)
    self.type = resolve_attr(data, "Type", None, variables).upper()
    self.material = resolve_attr(data, "Material", None, variables)

    self.reference = resolve_attr(data, "Reference", None, variables) or None
    self.reference_edge = resolve_attr(data, "ReferenceEdge", "Top", variables)
    # where volumes overlap, the higher one wins: dielectric layers among themselves and with the
    # <Dielectrics>, conductors and vias among themselves; no effect on a sheet
    self.priority = resolve_priority(data, variables)

    zmin_attr = resolve_attr(data, "Zmin", None, variables)
    zmax_attr = resolve_attr(data, "Zmax", None, variables)
    # force to sheet if zero thickness (resolved-value compare, same convention whether Zmin/Zmax are absolute or offsets);
    # compare the numbers, so "0.4" and "0.40" are equal too. Not a thermal-only layer, which is always a volume:
    # _finalize_type_flags() stops it
    if _same_number(zmin_attr, zmax_attr) and self.type != "THERMAL":
      self.type = "SHEET"

    self.is_used = False

    # Metals directly above and below, this is set by metal_layers_list.sort_and_evaluate()
    self.above = []
    self.below = []

    if self.reference:
      # Zmin/Zmax are offsets from the resolved Reference edge; actual zmin/zmax are set by resolve()
      self.offset_zmin = float(zmin_attr)
      self.offset_zmax = float(zmax_attr)
      self.zmin = None
      self.zmax = None
      self.resolved = False
    else:
      self.zmin = float(zmin_attr)
      self.zmax = float(zmax_attr)
      self.resolved = True
      self._finalize_type_flags()


  def _finalize_type_flags (self):
    """Set thickness and is_via/is_metal/is_dielectric/is_sheet/is_thermal from self.type, and check sheet and
       thermal layer consistency.
       Requires self.zmin/self.zmax to already be concrete floats. Called from __init__ directly for
       absolute-position layers, or from resolve() once a Reference-based layer's offsets are resolved.
    """
    if self.type == "SHEET" and not self.zmin==self.zmax:
      print('ERROR: Layer ', self.name, ' is defined as sheet layer, but zmax is different from zmin. This is not valid!')
      exit(1)
    if self.type == "THERMAL" and not self.zmax > self.zmin:
      print(f'ERROR: Layer {self.name} has Type="thermal", which is a volume: its Zmax must be above its Zmin.')
      exit(1)

    self.thickness = self.zmax-self.zmin
    self.is_via = (self.type=="VIA")
    # a thermal-only layer (Type="thermal") is a body like a conductor in thermal models, and EM models leave it
    # out (metal_layers_list.without_thermal_layers()), so it is also is_metal
    self.is_thermal = (self.type=="THERMAL")
    self.is_metal = (self.type=="CONDUCTOR") or self.is_thermal
    self.is_dielectric = (self.type=="DIELECTRIC")
    self.is_sheet = (self.type=="SHEET")


  def resolve (self, dielectrics_list, metals_list):
    """Resolve a Reference-based layer's zmin/zmax from an offset into an absolute z position.
       No-op if already resolved (including non-Reference layers, which are resolved in __init__).
    Args:
        dielectrics_list (dielectric_layers_list): dielectrics to search for a Reference match
        metals_list (metal_layers_list): metals to search for a Reference match
    """
    if self.resolved:
      return

    target_dielectric = dielectrics_list.get_by_name(self.reference)
    target_metal = metals_list.getbylayername(self.reference)

    if target_dielectric is not None and target_metal is not None:
      print('ERROR: Layer ', self.name, ' has Reference="', self.reference, '" which is ambiguous - matches both a Dielectric and a Layer')
      exit(1)
    if target_dielectric is None and target_metal is None:
      print('ERROR: Layer ', self.name, ' has Reference="', self.reference, '" which matches no Dielectric or Layer')
      exit(1)

    edge = (self.reference_edge or "Top").upper()
    if edge not in ("TOP", "BOTTOM"):
      print('ERROR: Layer ', self.name, ' has invalid ReferenceEdge="', self.reference_edge, '", must be Top or Bottom')
      exit(1)

    if target_dielectric is not None:
      base = target_dielectric.zmax if edge == "TOP" else target_dielectric.zmin
    else:
      if not target_metal.resolved:
        # defensive: caller (metal_layers_list.resolve_references) is expected to only call
        # resolve() once a Layer reference target is already resolved
        print('ERROR: Layer ', self.name, ' references Layer "', self.reference, '" which is not yet resolved')
        exit(1)
      base = target_metal.zmax if edge == "TOP" else target_metal.zmin

    self.zmin = base + self.offset_zmin
    self.zmax = base + self.offset_zmax
    self._finalize_type_flags()
    self.resolved = True


  def __str__ (self):
    """String representation of dielectric_layer, useful for debugging
    Returns:
        string: String representation of stackup_material
    """

    # convert list of layers above and below to layer names
    below_names = []
    for layer in self.below:
      below_names.append(layer.name)

    above_names = []
    for layer in self.above:
      above_names.append(layer.name)


    mystr = '      Metal Name=' + self.name + ' Layer=' + self.layernum  + \
            ' Type=' + self.type + ' Material=' + self.material + \
            ' Zmin=' +  str(self.zmin) + ' Zmax=' +  str(self.zmax) + \
            ' below=' + str(below_names) + ' above=' + str(above_names)
    
    return mystr
  



class metal_layers_list:
  """
    list of drawn layer objects (metal, via, dielectric brick)
  """


  def __init__ (self):
    """Initialize emptry list
    """
    self.metals = []      # list with conductor objects
    self.lowest = None    # metal with smallest zmin value
    self.highest = None   # metal with largest zmax value
    self.orphan_layers = []  # list with layers that have no direct neighbor above or below
    self.derived_layers = derived_layers_list()  # empty by default, populated by read_substrate() if XML has a DerivedLayers section
    self.simulators = None    # simulators the stackup names in <Stackup Simulators="...">, None if it names none

  def append (self, metal):
    """Append one metal layer (drawn layer)
    Args:
        metal (metal_layer): metal layer to be added to list
    """
    self.metals.append (metal)

  
  def getbylayernumber (self, number_to_find):
    """Find metal layer by layer number, returns first match
    Args:
        number_to_find (int): layer number to find
    Returns:
        metal_layer: metal layer with that layer number
    """
    
    found = None
    for metal in self.metals:
      if metal.layernum == str(number_to_find):
        found = metal
        break 
    return found  


  def getallbylayernumber (self, number_to_find):
    """returns all metals by layer number as list, finds multiple metals mapped to same number
    Args:
        number_to_find (int): layer number to find
    Returns:
        list: list of metal_layer with that layer number, None if not found
    """
         
    found = []
    for metal in self.metals:
      if metal.layernum == str(number_to_find):
          found.append(metal)
    if found==[]:
      found = None
    return found  


  def without_thermal_layers (self):
    """The layers of an EM model: a list like this one without the thermal-only layers (Type="thermal"). The
       layer objects are the same. Thermal-only layers are no neighbors of other layers (sort_and_evaluate()), so
       above, below and the orphan layers stay right.
    Returns:
        metal_layers_list: this list itself if it has no thermal-only layer, else a new list
    """
    if not any(getattr(metal, "is_thermal", False) for metal in self.metals):
      return self
    em = metal_layers_list()
    em.metals = [metal for metal in self.metals if not getattr(metal, "is_thermal", False)]
    em.lowest = em.metals[0] if em.metals else None
    em.highest = em.metals[-1] if em.metals else None
    em.orphan_layers = [layer for layer in self.orphan_layers if not getattr(layer, "is_thermal", False)]
    em.derived_layers = self.derived_layers
    em.simulators = self.simulators
    return em


  def getallplanarmetals (self):
    """returns all metals (conductor or sheet) as list, skip vias and dielectric vias
    Returns:
        list: list of metal_layer 
    """
         
    found = []
    for metal in self.metals:
      if metal.is_metal or metal.is_sheet:
          found.append(metal)
    return found  


  def getbylayername (self, name_to_find):
    """Find metal layer by layer number, returns first match
    Args:
        name_to_find (string): layer name to find
    Returns:
        metal_layer: metal layer with that layer name
    """

    found = None
    for metal in self.metals:
      if metal.name == str(name_to_find):
        found = metal
        break 
    return found  


  def getlayernumbers (self):
    """list of all metal and via layer numbers in technology
    Returns:
        list of int: all layer numbers in technology file
    """

    layernumbers = []
    for metal in self.metals:
      layernumbers.append(int(metal.layernum))
    return layernumbers 


  def get_layer_datatypes (self):
    """GDS layer number and datatype of every stackup layer: {layer name: (number, datatype or None)}.
       None: the layer has no Datatype and is read from the datatypes given to read_gds()."""
    return {metal.name: split_layer_id(metal.layernum) for metal in self.metals}


  def has_references (self):
    """List of names of layers that use Reference-based (offset) positioning.
    Returns:
        list of string: names of layers where .reference is set
    """
    return [metal.name for metal in self.metals if metal.reference]


  def resolve_references (self, dielectrics_list):
    """Resolve all Reference-based layers' offsets into absolute zmin/zmax, in dependency order
       (a Layer can reference another Layer, which must be resolved first). Modeled on
       derived_layers_list.get_ordered(): repeat until no more progress can be made; any layers
       still unresolved at that point are part of a circular or unresolvable Reference chain.
    Args:
        dielectrics_list (dielectric_layers_list): dielectrics, used as possible Reference targets
    """
    remaining = [metal for metal in self.metals if not metal.resolved]

    while remaining:
      progress = False
      still_remaining = []

      for metal in remaining:
        target_dielectric = dielectrics_list.get_by_name(metal.reference)
        target_metal = self.getbylayername(metal.reference)
        # ready to resolve once the reference names a Dielectric (always resolvable), or a Layer
        # that is itself already resolved; an unresolvable/ambiguous name is also "ready" here so
        # that metal.resolve() reports the precise error immediately instead of stalling this loop
        if target_dielectric is not None or target_metal is None or target_metal.resolved:
          metal.resolve(dielectrics_list, self)
          progress = True
        else:
          still_remaining.append(metal)

      if not progress:
        unresolved_names = [metal.name for metal in still_remaining]
        print('ERROR: Circular or unresolvable Reference in Layers: ', unresolved_names)
        exit(1)

      remaining = still_remaining


  def add_offset (self, offset):
    """Add offset in z position to all metal layers, used to add stackup height for final z position
    Args:
        offset (float): z offset in project units
    """
    for metal in self.metals:
      metal.zmin = metal.zmin + offset
      metal.zmax = metal.zmax + offset


  def sort_and_evaluate(self, groups=None):
    """After reading all metals, sort them by position and detect the neighbors above/below
       This is set in each metal as .above and .below list

       groups (chiplet_groups, optional): if given, two layers are only linked as
       above/below when they're in the same "scope" (both interposer, or both the same
       chiplet) - see _same_chiplet_scope(). Without this z-range comparison alone can't
       tell two different chiplets' same-height layers apart from real vertical neighbors,
       since both chiplets typically start from the same interposer base. None (the
       default) preserves the original unscoped behavior exactly.
    """
    if not self.metals:
      # nothing to evaluate for a stackup with no Layers yet (e.g. a brand-new,
      # not-yet-populated stackup in the editor) - leave lowest/highest/
      # orphan_layers at their __init__ defaults instead of indexing into an
      # empty list
      return

    # sort the list by zmin of each metal
    self.metals.sort(key=lambda metal: metal.zmin)
    # metal with lowest zmin value
    self.lowest = self.metals[0]
    self.highest = self.metals[-1]

    # delta for comparison, i.e. what is considered equal
    delta = 1e-5

    layer_group_id = _group_id_map(groups, "layers") if groups is not None else {}

    # Build above/below relationships efficiently. A thermal-only layer (Type="thermal") is no neighbor: it is not
    # in EM models, and in thermal models a body that touches or overlaps another one simply conducts heat into it
    for i, layer in enumerate(self.metals):
        if getattr(layer, "is_thermal", False):
            continue
        gid = layer_group_id.get(layer)
        # Layers above: all layers with zmin >= current zmax
        for other in self.metals[i+1:]:
            if getattr(other, "is_thermal", False):
                continue
            if abs(other.zmin - layer.zmax) < delta and _same_chiplet_scope(gid, layer_group_id.get(other)):
                layer.above.append(other)
        # Layers below: all layers with zmax <= current zmin
        for other in self.metals[:i]:
            if getattr(other, "is_thermal", False):
                continue
            if abs(other.zmax - layer.zmin) < delta and _same_chiplet_scope(gid, layer_group_id.get(other)):
                layer.below.append(other)

    # Identify orphan layers (no above or below)
    self.orphan_layers = [layer for layer in self.metals if not layer.above and not layer.below and not getattr(layer, "is_thermal", False)]


# -------------------- derived layers (boolean operations on other layers) ---------------------------

class derived_layer:
  """
    derived layer object, defines a new layer number that is computed via boolean operation
    on other layers (native GDSII layers or other derived layers), instead of being read
    directly from GDSII. Optionally, the result can be grown or shrunk by a fixed distance
    (Oversize). Operation "SIZE" takes a single operand and applies only the Oversize, with
    no boolean operation.
  """

  VALID_OPERATIONS = ("AND", "OR", "XOR", "NOT", "SIZE")

  def __init__ (self, data, variables=None):
    """create derived layer object from XML data line

    Args:
        data (xml.etree.ElementTree.Element): "DerivedLayer" XML element, required attributes
          "Name", "Layer", "Operation" ; optional attribute "Oversize" (grow outline by this
          distance in layout units, negative value shrinks); child "Operand" elements with
          "Layer" attribute, in order. For "NOT", first operand minus all following operands.
          Order does not matter for "AND", "OR", "XOR". "SIZE" takes exactly one operand and
          requires a non-zero Oversize; it just resizes that operand onto the new layer number.
        variables (variables_list, optional): fully-resolved <Variables>, for resolving any
          "="-prefixed expression among this derived layer's (and its Operands') attributes.
          Defaults to an empty variables_list if omitted - see stackup_material.__init__ for why.
    """
    if variables is None:
      variables = variables_list()
    self.name = resolve_attr(data, "Name", None, variables)
    self.layernum = resolve_int_attr(data, "Layer", variables)

    operation = resolve_attr(data, "Operation", None, variables)
    self.operation = operation.upper() if operation is not None else None
    if self.operation not in self.VALID_OPERATIONS:
      print('ERROR: Derived layer ', self.name, ' has invalid Operation "', operation, '". Must be one of ', self.VALID_OPERATIONS)
      exit(1)

    oversize = resolve_attr(data, "Oversize", None, variables)
    self.oversize = float(oversize) if oversize is not None else 0.0

    self.operands = []
    for operand in data.findall("Operand"):
      # a layer id with Datatype: that datatype of the layout, whatever the caller's datatype list says
      self.operands.append(resolve_layer_id(operand, "Layer", "Datatype", variables))

    if self.operation == "SIZE":
      if len(self.operands) != 1:
        print('ERROR: Derived layer ', self.name, ' has Operation="SIZE", which needs exactly 1 Operand entry, found ', len(self.operands))
        exit(1)
      if self.oversize == 0:
        print('ERROR: Derived layer ', self.name, ' has Operation="SIZE", which needs a non-zero Oversize value')
        exit(1)
    elif len(self.operands) < 2:
      print('ERROR: Derived layer ', self.name, ' needs at least 2 Operand entries, found ', len(self.operands))
      exit(1)


  def __str__ (self):
    """String representation of derived_layer, useful for debugging
    Returns:
        string: String representation of derived_layer
    """
    mystr = '      DerivedLayer Name=' + self.name + ' Layer=' + self.layernum + \
            ' Operation=' + self.operation + ' Operands=' + str(self.operands) + \
            ' Oversize=' + str(self.oversize)
    return mystr



class derived_layers_list:
  """
    list of derived layer objects. Operands of a derived layer can be native GDSII layers
    or other derived layers, so this class also provides dependency resolution (topological
    sort) to determine a safe processing order.
  """

  def __init__ (self):
    """Initialize empty list
    """
    self.derived_layers = []

  def append (self, derived):
    """Append one derived layer
    Args:
        derived (derived_layer): derived layer to add to list
    """
    self.derived_layers.append (derived)


  def getbylayernumber (self, number_to_find):
    """Find derived layer by layer number
    Args:
        number_to_find (int): layer number to find
    Returns:
        derived_layer: derived layer with that layer number, None if not found
    """
    found = None
    for derived in self.derived_layers:
      if derived.layernum == str(number_to_find):
        found = derived
        break
    return found


  def getlayernumbers (self):
    """list of all derived layer numbers
    Returns:
        list of int: all derived layer numbers
    """
    layernumbers = []
    for derived in self.derived_layers:
      layernumbers.append(int(derived.layernum))
    return layernumbers


  def get_ordered (self):
    """Resolve dependencies between derived layers (a derived layer can use another derived
       layer as operand) and return the list sorted so that a derived layer never appears
       before the derived layers it depends on. Native GDSII layer operands are not
       dependencies here, since they need no prior computation.
    Returns:
        list of derived_layer: topologically sorted derived layers
    Raises:
        SystemExit: if a circular or otherwise unresolvable dependency is detected
    """

    resolved = []
    resolved_layernums = set()
    remaining = list(self.derived_layers)

    while remaining:
      progress = False
      still_remaining = []

      for derived in remaining:
        # dependencies are operands that are themselves derived layers (not native GDSII layers)
        dependencies = [op for op in derived.operands if self.getbylayernumber(op) is not None]
        if all(dep in resolved_layernums for dep in dependencies):
          resolved.append(derived)
          resolved_layernums.add(derived.layernum)
          progress = True
        else:
          still_remaining.append(derived)

      if not progress:
        unresolved_names = [derived.name for derived in still_remaining]
        print('ERROR: Circular or unresolved dependency in DerivedLayers: ', unresolved_names)
        exit(1)

      remaining = still_remaining

    return resolved


# ----------- thermal tables -----------------

# TemperatureUnit of a <Table> (schemaVersion 4.0) -> offset to kelvin. Without TemperatureUnit, kelvin: tables
# written before the attribute existed keep their meaning.
TABLE_TEMPERATURE_UNITS = {"K": 0.0, "C": 273.15}


class thermal_table:
    """A <Table> of thermal conductivity over temperature. points: (temperature in kelvin, value), ascending;
       temperature_unit: the unit of the file's <Point Temperature>, "K" or "C"."""
    def __init__(self, xml_data, variables=None):
        if variables is None:
            variables = variables_list()
        self.name = resolve_attr(xml_data, "Name", None, variables)
        self.points = []

        unit = (xml_data.get("TemperatureUnit") or "K").strip().upper()
        if unit not in TABLE_TEMPERATURE_UNITS:
            print(f'ERROR: <Table Name="{self.name}" TemperatureUnit="{xml_data.get("TemperatureUnit")}">: '
                  f'use "C" (degC) or "K" (kelvin, also without TemperatureUnit)')
            exit(1)
        self.temperature_unit = unit
        offset = TABLE_TEMPERATURE_UNITS[unit]

        file_temperatures = []
        for point in xml_data.iter("Point"):
            T = float(resolve_attr(point, "Temperature", None, variables))
            k = float(resolve_attr(point, "Value", None, variables))
            file_temperatures.append(T)
            self.points.append((T + offset, k))

        # a table is interpolated between neighbouring points, so they must be in ascending temperature
        self.points.sort(key=lambda p: p[0])
        repeated = sorted({T for T in file_temperatures if file_temperatures.count(T) > 1})
        if repeated:
            print('ERROR: <Table Name="', self.name, '"> has more than one <Point> at Temperature ', repeated)
            exit(1)


class thermal_tables_list(list):
    def get(self, name):
        for table in self:
            if table.name == name:
                return table
        return None


# ----------- parse substrate file, get materials from list created before -----------

GENERATOR_COMMENT_PREFIX = "Created/modified using the XML Stackup Editor in"
DESCRIPTION_COMMENT_PREFIX = "File description:"
_HEADER_SEPARATOR_TEXT = "=" * 60
# duplicated (not imported) from util_stackup_writer.py deliberately: that module
# is specific to the interactive XML editor, while this reader module is used by
# the whole gds2palace pipeline and is meant to stay independent of it. Two formats
# are recognized: the current one (generator stamp, separator, one comment per
# description line with nothing prepended, closing separator) and the older one
# (generator stamp, separator, a single comment prefixed with
# DESCRIPTION_COMMENT_PREFIX holding the whole possibly-multi-line description) that
# util_stackup_writer.py itself still reads for backward compatibility with files
# saved before the format changed.


def read_file_description (XML_filename):
  """
  Read the free-text file description previously stamped by the XML Stackup Editor
  (see util_stackup_writer.stamp_header_comments), if any. Cheap standalone lookup
  that does not build the full materials/dielectrics/metals object model.
  Args:
      XML_filename (string): filename of XML technology file
  Returns:
      string: the description text, or "" if the file has none / is missing / fails to parse
  """
  if not XML_filename or not os.path.isfile(XML_filename):
    return ""

  try:
    root = xml.etree.ElementTree.parse(XML_filename, parser=_make_comment_preserving_parser()).getroot()
  except xml.etree.ElementTree.ParseError:
    return ""

  children = list(root)
  if (len(children) >= 2
      and children[0].tag is xml.etree.ElementTree.Comment
      and (children[0].text or "").strip().startswith(GENERATOR_COMMENT_PREFIX)
      and children[1].tag is xml.etree.ElementTree.Comment
      and (children[1].text or "").strip() == _HEADER_SEPARATOR_TEXT):
    lines = []
    for child in children[2:]:
      if child.tag is not xml.etree.ElementTree.Comment:
        break
      text = (child.text or "").strip()
      if text == _HEADER_SEPARATOR_TEXT:
        return "\n".join(lines)
      lines.append(text)
    # no closing separator found - not a well-formed current-format block, fall
    # through to the legacy single-comment lookup below

  for child in root:
    if child.tag is xml.etree.ElementTree.Comment:
      text = (child.text or "").strip()
      if text.startswith(DESCRIPTION_COMMENT_PREFIX):
        return text[len(DESCRIPTION_COMMENT_PREFIX):].strip()
  return ""


def read_substrate (XML_filename, variable_overrides=None):
  """
  Read XML substrate and return materials_list, dielectrics_list, metals_list.
  Derived layer definitions (if any) are attached as metals_list.derived_layers,
  so this return signature stays backward compatible with existing 3-value unpacking.
  Args:
      XML_filename (string): filename of XML technology file
      variable_overrides (dict, optional): variable name -> plain override value
        (float/int/str), applied to this file's <Variables> before anything else is resolved -
        e.g. from a parametric sweep script. See variables_list.apply_overrides(). None (the
        default) applies no overrides, leaving every variable exactly as the XML declares it.
  """

  if os.path.isfile(XML_filename):
    # print('Reading XML stackup  file:', XML_filename)

    # data source is *.subst XML file; comment-preserving parser so that callers who
    # keep the parsed tree around for editing (e.g. a GUI editor) don't lose comments
    substrate_tree = xml.etree.ElementTree.parse(XML_filename, parser=_make_comment_preserving_parser())
    substrate_root = substrate_tree.getroot()

    # checked here (once per file load) rather than inside parse_substrate() itself, which
    # is also called repeatedly for in-memory live-preview re-derivation (e.g. by a GUI
    # editor on every edit) - that would otherwise reprint the same warning constantly
    check_schema_version(substrate_root)
    check_unknown_names(substrate_root)

    # openEMS models never have thermal-only layers (Type="thermal", schema 4.0): they are left out here,
    # because model scripts use metals_list directly (layer numbers for read_gds(), geometry, mesh lines).
    # The Stackup Editor calls parse_substrate() and still shows them.
    materials_list, dielectrics_list, metals_list = parse_substrate(substrate_root, variable_overrides)
    return materials_list, dielectrics_list, metals_list.without_thermal_layers()

  else:
    print('XML stackup file not found: ', XML_filename)
    exit(1)


def parse_substrate (substrate_root, variable_overrides=None):
  """
  Build materials_list, dielectrics_list, metals_list from an already-parsed XML
  <Stackup> root element. This is the part of read_substrate() that doesn't touch
  disk, split out so callers that already hold a parsed/edited tree in memory (e.g.
  a GUI editor re-deriving a live preview after an edit) can re-run it without a
  round trip through the filesystem.
  Args:
      substrate_root (xml.etree.ElementTree.Element): root element of a stackup XML tree
      variable_overrides (dict, optional): see read_substrate()
  """

  # get variables from XML first (if present) - every other attribute in the file may
  # reference one via a "="-prefixed expression, so these must be fully resolved before
  # anything else below is parsed. Overrides are applied before resolve_all() so dependency
  # resolution sees them from the start - an overridden variable is marked resolved
  # immediately, so any formula variable built on top of it (overridden or not) picks up the
  # override value in the same single resolution pass.
  variables = variables_list()
  for data in substrate_root.iter("Variable"):
      variables.append (variable(data))
  variables.apply_overrides(variable_overrides)
  variables.resolve_all()
  variables.check_allowed_values()   # Min/Max/List, also for overrides

  # get materials  from  XML
  materials_list = stackup_materials_list() # initialize empty list
  for data in  substrate_root.iter("Material"):
      materials_list.append (stackup_material(data, variables))

  # provide "AIR" as a built-in default dielectric material (e.g. for an air-gap Dielectric/
  # Layer) if the file doesn't define its own <Material Name="AIR"> - runs after the loop
  # above, so a user-defined AIR (in any case) already resolves via get_by_name() and wins
  if materials_list.get_by_name("AIR") is None:
      default_air_data = xml.etree.ElementTree.Element("Material", DEFAULT_AIR_MATERIAL_ATTRIBUTES)
      materials_list.append (stackup_material(default_air_data, variables))

  # get dielectric layers from  XML
  dielectrics_list = dielectric_layers_list() # initialize empty list
  for data in  substrate_root.iter("Dielectric"):
      dielectrics_list.append (dielectric_layer(data, variables), materials_list)

  # get optional thermal tables from XML
  thermal_tables = thermal_tables_list()
  tables = substrate_root.find("Tables")
  if tables is not None:
      for data in tables.findall("Table"):
          thermal_tables.append(thermal_table(data, variables))

  # iterate over materials to check if they refer to a thermal table
  for material in materials_list.materials:
    if material.thermaltablename != "":
      material.thermaltable = thermal_tables.get(material.thermaltablename)
    else:
      material.thermaltable = None
    for spec in material.thermal_xyz:
      if spec.is_table():
        spec.table = thermal_tables.get(spec.table_name)

  # calculate z positions in dielectric layers, after reading all of them
  dielectrics_list.calculate_zpositions()

  # mark top and bottom, order from XML is top material first
  if len(dielectrics_list.dielectrics) > 0:
    zmin_overall = math.inf
    zmax_overall = -math.inf
    lowest = None
    highest = None

    for dielectric in dielectrics_list.dielectrics:
      if dielectric.zmin < zmin_overall:
        zmin_overall = dielectric.zmin
        lowest = dielectric
      if dielectric.zmax > zmax_overall:
        zmax_overall = dielectric.zmax
        highest = dielectric

    if highest is not None:
      highest.is_top = True
    if lowest is not None:
      lowest.is_bottom = True

  # get metal layers (metals + vias) from XML
  metals_list = metal_layers_list() # initialize empty list
  for data in  substrate_root.iter("Layer"):
      metals_list.append (metal_layer(data, variables))

  # layers are found by name (Reference, port and target layers), so a name must be unique
  layer_names = [metal.name for metal in metals_list.metals if metal.name is not None]
  repeated_names = sorted({name for name in layer_names if layer_names.count(name) > 1})
  if repeated_names:
    print('ERROR: more than one <Layer> with the same Name in stackup file: ', repeated_names)
    exit(1)

  # resolve Reference-based layers (offsets from a Dielectric or another Layer edge) into absolute zmin/zmax
  metals_list.resolve_references(dielectrics_list)

  # a thermal-only layer is a body in thermal models: its material needs a thermal conductivity
  for metal in metals_list.metals:
    if metal.is_thermal and str(metal.material).upper() != PEC_MATERIAL_NAME:
      material = materials_list.get_by_name(metal.material)
      if material is None:
        print(f'ERROR: Layer {metal.name} has Type="thermal" and Material="{metal.material}", which is not in '
              '<Materials>.')
        exit(1)
      if not any(spec.is_table() or spec.value > 0 for spec in material.thermal_xyz):
        print(f'ERROR: Layer {metal.name} has Type="thermal", but its material {material.name} has no thermal '
              'conductivity. Give the material a ThermalConductivity or a ThermalConductivityTable.')
        exit(1)

  # detect a multi-chiplet stackup (interposer + side-by-side chiplet dies) purely from the
  # Reference graph - see dielectric_layers_list.detect_chiplet_groups(). Attached to
  # dielectrics_list rather than added as a new return value, same convention as
  # metals_list.derived_layers above, so existing 3-value unpacking keeps working.
  chiplet_group_info = dielectrics_list.detect_chiplet_groups(metals_list)
  dielectrics_list.chiplet_groups = chiplet_group_info

  # sort metals by zmin and detect their neighbors above/below - chiplet-scoped, so two
  # different chiplets' same-height layers are never mistaken for real vertical neighbors
  metals_list.sort_and_evaluate(chiplet_group_info)

  # get derived layers (boolean operations on other layers) from XML, if present
  # attached to metals_list instead of added as a new return value, so that existing
  # code doing "materials_list, dielectrics_list, metals_list = read_substrate(...)" keeps working
  derived_layers_section = substrate_root.find(".//DerivedLayers")
  if derived_layers_section is not None:
    for data in derived_layers_section.findall("DerivedLayer"):
      metals_list.derived_layers.append (derived_layer(data, variables))

  # Datatype and derived layers: a derived layer is computed, nothing is read from the layout for it
  derived_numbers = set(metals_list.derived_layers.getlayernumbers())
  for metal in metals_list.metals:
    if metal.datatype is not None and int(metal.gds_layernum) in derived_numbers:
      print(f'ERROR: Layer "{metal.name}" has a Datatype, but its layer number {metal.gds_layernum} is a derived '
            'layer: remove the Datatype')
      exit(1)
  for derived in metals_list.derived_layers.derived_layers:
    for operand in derived.operands:
      number, datatype = split_layer_id(operand)
      if datatype is not None and number in derived_numbers:
        print(f'ERROR: DerivedLayer "{derived.name}": the Operand with Layer="{number}" is a derived layer '
              'and can have no Datatype')
        exit(1)

  # get substrate offset, required for v2 stackup file version
  offset = 0
  for data in substrate_root.iter("Substrate"):
      assert data!=None
      offset = float(resolve_attr(data, "Offset", 0, variables))
  if offset != 0:
    referenced_layers = metals_list.has_references()
    if referenced_layers:
      print('ERROR: <Substrate Offset="..."> cannot be combined with Reference-based Layer positioning. Layers using Reference: ', referenced_layers)
      exit(1)
    metals_list.add_offset(offset)

  # register metals with the enclosing dielectrics - chiplet-scoped, same reasoning as
  # sort_and_evaluate() above
  dielectrics_list.register_metals_inside (metals_list, chiplet_group_info)

  metals_list.simulators = read_simulators(substrate_root)

  return materials_list, dielectrics_list, metals_list


# =======================================================================================
# Test code when running as standalone script
# =======================================================================================

if __name__ == "__main__":

  XML_filename = "SG13G2_200um.xml"
  materials_list, dielectrics_list, metals_list = read_substrate (XML_filename)
  derived_layers = metals_list.derived_layers

  for material in materials_list.materials:
    print(material)

  for dielectric in dielectrics_list.dielectrics:
    print(dielectric)

  for metal in metals_list.metals:
    print(metal)

  print('__________________________________________')

  # test finding a layer by layer number
  metal = metals_list.getbylayernumber (134)
  print('Layer 134 name => ', metal.name)

  print('Layer 134 thickness => ', metals_list.getbylayernumber (134).thickness)
  print('Test if Layer 134 is a via layer => ', metals_list.getbylayernumber(134).is_via)

  # test finding a layer by name
  metal = metals_list.getbylayername ("TopMetal1")
  print('TopMetal1 layer number => ', metal.layernum)

  # find orphaned layers that have no neighbor above or below
  orphan_names = []
  for layer in metals_list.orphan_layers:
    orphan_names.append(layer.name)
  print('Orphaned layers: ', orphan_names)  

  # get all planar metals in stackup (no via, no dielectric via)
  planar_metal_names = []
  for metal in metals_list.getallplanarmetals():
    planar_metal_names.append(metal.name)
  print('Planar metals: ', planar_metal_names)  

  # get all planar metals inside a dielectric
  DK = dielectrics_list.get_by_name('SiO2')
  if DK is not None:
    names = []
    metals = DK.get_planar_metals_inside()
    for metal in metals:
      names.append(metal.name)
    print('Planar metals inside ', DK.name, ': ', names)

  print('__________________________________________')

  for derived in derived_layers.derived_layers:
    print(derived)

  # test finding a derived layer by layer number
  derived = derived_layers.getbylayernumber (240)
  if derived is not None:
    print('Layer 240 name => ', derived.name)
    print('Layer 240 operation => ', derived.operation)
    print('Layer 240 operands => ', derived.operands)

  # dependency-resolved processing order (derived layers built from other derived layers come last)
  processing_order = [derived.name for derived in derived_layers.get_ordered()]
  print('Derived layer processing order: ', processing_order)
