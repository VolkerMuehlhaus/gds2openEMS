########################################################################
#
# Copyright 2025-2026 Volker Muehlhaus and IHP PDK Authors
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

"""
editor_common.py

The stackup cross-section preview widget (VectorWidget) and its default color/label
helpers, extracted from setupEM's setup_common.py for use by this repo's own,
independent Stackup Editor. setup_common.py is a large module with a
gds2palace/gdspy/scipy/requests-heavy dependency footprint that this editor doesn't
need - this file carries over only the 4 symbols stackupEditor.py actually uses:
VectorWidget, epsilon_to_color, default_stackup_dielectric_label,
default_stackup_metal_label.

VectorWidget draws directly from resolved dielectric_layer/metal_layer/
stackup_material objects (attributes like .zmin/.zmax/.thickness/.name/.material/
.eps/.sigma/.Rs/.type/.is_via/.is_dielectric/.is_sheet/.get_planar_metals_inside()) -
these come from gds2openEMS's own util_stackup_reader.py, whose object model is
identical to gds2palace's in this respect (both readers are, in fact, byte-for-byte
identical copies as of this port - see openems_ihp_sg13g2's util_stackup_reader.py),
so no attribute-name adaptation was needed here.

The one real dependency change: the original used scipy.interpolate.interp1d(kind=
"linear", fill_value="extrapolate") for the z-to-screen-y mapping. gds2openEMS does
not depend on scipy, and pulling it in just for this one bounded linear interpolation
is unwarranted, so _linear_interp_extrapolate() below reimplements exactly that
behavior (piecewise-linear between the two nearest stored points, linear extrapolation
using the nearest two points beyond either end) without adding a new dependency.
"""

import numpy as np
import shiboken6
from PySide6.QtWidgets import (
    QWidget, QFrame, QGraphicsView, QGraphicsScene, QGraphicsItem, QGraphicsRectItem,
    QToolTip, QHBoxLayout, QLabel, QComboBox,
)
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QPolygonF
from PySide6.QtCore import Qt, QRect, QRectF, QPointF, QTimer, Signal

from gds2openEMS import stackup_reader

INVALID_MATERIAL_COLOR = QColor(255, 0, 0, 80)

# Distinct from the regular conductor fill (QColor(230,230,230,90)), the resistor/sheet fill
# (QColor(230,130,130,90)), and INVALID_MATERIAL_COLOR above - a PEC layer is valid, just
# unlike any of those, so it gets its own recognizable "ideal conductor" look.
PEC_MATERIAL_COLOR = QColor(180, 220, 255, 140)

# via-style box default fill for a Type="via" Layer (an actual conductive via) - kept as its
# own named constant so DIELECTRIC_VIA_COLOR below has something explicit to contrast against
VIA_COLOR = QColor(136, 192, 200, 80)

# a Type="dielectric" Layer drawn via the same via-style z_to_y-placed box (e.g. a conformal
# passivation fill shaped around a metal, not an actual conductor) - a warm amber, distinct
# from VIA_COLOR's cool teal, PEC_MATERIAL_COLOR's light blue, and INVALID_MATERIAL_COLOR's
# red, so it reads at a glance as "dielectric fill", not "via"
DIELECTRIC_VIA_COLOR = QColor(230, 200, 130, 100)

# via-style box labels sit near the box's upper end: text baseline this many px below
# the top edge (about one line of the default font)
VIA_LABEL_TOP_OFFSET = 14
LABEL_CHAR_WIDTH = 6.5      # estimated width of one label character in pixels (see compute_stackup_layout)

# a Reference=<metal>-anchored dielectric-fill Layer (see fill_layers_by_ref_metal in
# compute_stackup_layout()) whose real z-range genuinely overlaps another real conductor/
# sheet metal, not just a dielectric slab - a materially different, more serious situation
# than crossing a dielectric boundary (two different materials modeled at the same z), so it
# gets a bold, solid look instead of DIELECTRIC_VIA_COLOR's translucent fill or the
# intrusion overlay's thin dashed outline - unmistakably "something is wrong here"
CONFLICT_FILL_COLOR = QColor(230, 120, 40, 150)
CONFLICT_PEN = QPen(QColor(200, 60, 0), 2)


def _is_pec_material(materialname):
    """True if materialname is the reserved PEC keyword (case-insensitive) - a Layer that
       compute_stackup_layout() below must draw as an ideal conductor even though
       materials_list.get_by_name() deliberately returns None for it (see
       stackup_reader.PEC_MATERIAL_NAME).
    """
    return materialname is not None and materialname.strip().upper() == stackup_reader.PEC_MATERIAL_NAME.upper()


# ---------- STACKUP PREVIEW COLOR/LABEL DEFAULTS (permittivity-based) ------------------

def epsilon_to_color(erel, transparency):
    # Compute raw float components
    red   = 250 - 30 * (erel - 1)
    green = 255 - 20 * (erel - 1) + (20 / erel) + 10 * erel
    blue  = 100 + 15 * erel + (250 / erel)

    # Extra adjustment
    if 3.8 < erel < 4.5:
        red   += 50 * (erel - 3.8)
        green -= 100 * (erel - 3.8)

    # Clamp to range 0–255
    red   = min(max(red,   0), 255)
    green = min(max(green, 0), 255)
    blue  = min(max(blue,  0), 255)

    # Convert to integer RGB
    r = int(round(red))
    g = int(round(green))
    b = int(round(blue))

    return QColor(r, g, b, transparency)


def format_decimals(value, decimals):
    """value with at most this many decimals, trailing zeros dropped: 4.1, 3.95, 2 (not 4.10, 2.00)."""
    text = f'{value:.{decimals}f}'.rstrip('0').rstrip('.')
    return '0' if text == '-0' else text


def format_um(value, decimals=4):
    """A height or distance in µm for the stackup preview: at most 4 decimals, trailing zeros dropped."""
    return format_decimals(value, decimals) + 'µm'


def default_stackup_dielectric_label(dielectric, material):
    material_string = f'εr={format_decimals(material.eps, 2)}'
    if material.sigma > 1e-3:
        material_string = material_string + f' σ={material.sigma:.1f}'
    material_string = material_string + '\n' + format_um(dielectric.thickness)
    return material_string


# the mark of a layer for thermal models only (Type="thermal", stackup format 3.3) in the Stackup Preview
THERMAL_ONLY_MARK = "thermal only"


def default_stackup_metal_label(metal, material, is_sheet):
    if getattr(metal, "is_thermal", False):
        return ""   # no EM value: the drawing marks it THERMAL_ONLY_MARK
    if is_sheet:
        # sheet Rs is given in Ohm (per square) - same mΩ/Ω formatting as below
        if material.Rs < 1:
            return f'Rs={material.Rs*1e3:.1f} mΩ'
        else:
            return f'Rs={material.Rs:.2f} Ω'
    else:
        if (material.sigma > 0) and (metal.thickness > 0):
            Rs = 1 / (material.sigma*metal.thickness*1e-6)
            if Rs < 1:
                return f'Rs={Rs*1e3:.1f} mΩ'
            else:
                return f'Rs={Rs:.2f} Ω'
        else:
            return '? ' + material.type + ' ?'


# ---------- linear interpolation/extrapolation (scipy-free replacement for
#             interp1d(kind="linear", fill_value="extrapolate")) ------------------

class _LinearInterpExtrapolate:
    """Callable piecewise-linear interpolator over sorted (x, y) points, with linear
       extrapolation beyond either end - a drop-in replacement for
       scipy.interpolate.interp1d(x, y, kind="linear", fill_value="extrapolate") for the
       one bounded use VectorWidget needs (mapping a stackup z position to a screen y
       coordinate), so this module has no scipy dependency.
    Args:
        x_sorted (numpy.ndarray): x values, strictly sorted ascending, len >= 2
        y_sorted (numpy.ndarray): corresponding y values, same length as x_sorted
    """

    def __init__(self, x_sorted, y_sorted):
        self.x_sorted = x_sorted
        self.y_sorted = y_sorted

    def __call__(self, x_query):
        x_sorted = self.x_sorted
        y_sorted = self.y_sorted
        if x_query <= x_sorted[0]:
            x0, x1, y0, y1 = x_sorted[0], x_sorted[1], y_sorted[0], y_sorted[1]
        elif x_query >= x_sorted[-1]:
            x0, x1, y0, y1 = x_sorted[-2], x_sorted[-1], y_sorted[-2], y_sorted[-1]
        else:
            idx = int(np.searchsorted(x_sorted, x_query))
            x0, x1, y0, y1 = x_sorted[idx - 1], x_sorted[idx], y_sorted[idx - 1], y_sorted[idx]
        if x1 == x0:
            return y0
        t = (x_query - x0) / (x1 - x0)
        return y0 + t * (y1 - y0)


# ---------- POP UP WINDOW TO SHOW STACKUP ------------------

def _build_dielectric_tooltip(dielectric, overlap_partner_names=None, priority_notes=None):
    tooltip = (
        f"{dielectric.name}\n"
        f"Type: Dielectric\n"
        f"Material: {dielectric.material}\n"
        f"Zmin: {dielectric.zmin:.4f} µm\n"
        f"Zmax: {dielectric.zmax:.4f} µm\n"
        f"Thickness: {dielectric.thickness:.4f} µm"
    )
    if getattr(dielectric, "priority", 0):
        # where dielectrics overlap, the higher Priority wins (stackup reader 1.11.0)
        tooltip += f"\nPriority: {dielectric.priority}"
    if overlap_partner_names:
        # see dielectric_layers_list.find_z_overlap_pairs() / InteractiveRegionItem's
        # always-on red dashed outline - names exactly what this slab conflicts with,
        # so clicking the highlighted shape immediately explains why it's highlighted
        tooltip += "\n⚠ Overlaps: " + ", ".join(overlap_partner_names)
    for note in priority_notes or []:
        # an overlap with another dielectric of different Priority: which one keeps the overlap
        tooltip += "\n" + note
    return tooltip


def _build_layer_tooltip(metal):
    lines = [
        f"{metal.name} (GDSII layer {stackup_reader.layer_text(metal.layernum)})",
        f"Type: {metal.type.capitalize()}",
        f"Material: {metal.material}",
        f"Zmin: {metal.zmin:.4f} µm",
        f"Zmax: {metal.zmax:.4f} µm",
    ]
    if getattr(metal, "is_thermal", False):
        lines.insert(2, "Only in thermal models, EM models leave it out")
    if not metal.is_sheet:
        lines.append(f"Thickness: {metal.thickness:.4f} µm")
        if getattr(metal, "priority", 0):
            # where volumes overlap, the higher Priority wins (stackup reader 1.11.0)
            lines.append(f"Priority: {metal.priority}")
    return "\n".join(lines)


# heights closer than this (µm) are the same height in the stackup preview: what its labels, with 4 decimals,
# would show as a difference of 0 is drawn as 0
Z_SNAP = 5e-5


def _snapped_heights(dielectrics, layers):
    """Heights of dielectrics and layers for drawing, free of rounding noise.

    A height that comes from a chain of References (layer on layer on layer) differs by about 1e-13 µm from the
    same height that comes from the dielectric thicknesses. Without this, a metal that ends at the top of its
    dielectric would count as reaching into the next one. Heights closer than Z_SNAP become one value, the one of
    a dielectric if there is one. The stackup itself is not changed.

    Returns:
        dict: {id(element): (zmin, zmax)}
    """
    boundaries = {z for d in dielectrics for z in (d.zmin, d.zmax)}
    heights = sorted(boundaries | {z for layer in layers for z in (layer.zmin, layer.zmax)})
    snapped = {}
    start = 0
    for n in range(1, len(heights) + 1):
        if n == len(heights) or heights[n] - heights[start] >= Z_SNAP:
            group = heights[start:n]
            value = next((z for z in group if z in boundaries), group[0])
            snapped.update((z, value) for z in group)
            start = n
    return {id(element): (snapped[element.zmin], snapped[element.zmax]) for element in [*dielectrics, *layers]}


class _OutsideRow:
    """Stand-in for a dielectric in compute_stackup_layout(): the rows of the metals on top of the uppermost
    dielectric or below the lowest one. It takes space in the drawing like a dielectric, but is not drawn.

    Args:
        name (str): name of the dielectric next to it, so that the metals start at the same x position
        metals (list of metal_layer): conductors and sheets of these rows, bottom up
    """
    def __init__(self, name, metals):
        self.name = name
        self.metals = metals


def _find_intruded_dielectrics(candidates_above, zmin, zmax, own_top):
    """Classify which dielectric_shape(s) above a metal's own dielectric its real zmax
    reaches into, for drawing the "straddling boundary" overlay - a metal is allowed to
    legitimately extend past its own dielectric's zmax (see
    util_stackup_reader.register_metals_inside()) into any number of dielectrics above it.

    Args:
        candidates_above (list of dict): dielectric_shape entries (see compute_stackup_layout())
            for every dielectric above the metal's own, in bottom-up screen order, already
            chiplet/interposer-scoped (a slice of the same list compute_stackup_layout()
            itself iterates, so scoping is inherited for free).
        zmin, zmax (float): heights of the intruding metal.
        own_top (float): zmax of the dielectric the metal starts in.

    Returns:
        (intruded, truncated): intruded is an ordered list of (dielectric_shape, fraction)
        - fraction=1.0 for a dielectric band zmax fully consumes, a real 0<fraction<=1
        for the final, partially-entered band. truncated is True if zmax reaches past
        even the topmost candidate's zmax (nothing left above to draw into).
    """
    intruded = []
    for shape in candidates_above:
        if zmin >= shape['zmax'] - 1e-6:
            # metal's real material doesn't touch this candidate at all - it already starts
            # past it (e.g. a Reference=<metal>-anchored fill layer whose own real zmin
            # lands further up than its Reference metal's own home dielectric, skipping one
            # or more dielectrics in between entirely) - not "fully consumed", just skipped
            continue
        if zmax <= shape['zmin']:
            return intruded, False
        if zmax >= shape['zmax']:
            intruded.append((shape, 1.0))
            continue
        fraction = (zmax - shape['zmin']) / (shape['zmax'] - shape['zmin'])
        intruded.append((shape, fraction))
        return intruded, False
    # no final (partial) band: cut off if it reaches past everything shown, not if it ends at the top
    return intruded, zmax > max([own_top] + [shape['zmax'] for shape in candidates_above])


def _resolve_real_position(dielectric_shapes, z_value):
    """Find the dielectric_shape whose real [zmin, zmax) contains z_value, and the exact
    proportional schematic screen-y position within that dielectric's own band - a precise,
    locally-computed position for a specific real z value, using the same per-dielectric
    schematic data _find_intruded_dielectrics already walks, instead of the sparse, globally
    interpolated z_to_y (which can be non-monotonic - see metal_intrudes' own comment in
    compute_stackup_layout() for why). Used to anchor a Reference=<metal>-anchored fill
    layer's overlay at wherever its own real zmin truly lands - which is not necessarily its
    Reference metal's own dielectric (e.g. TM2_above in SG13G2_200um_conformal.xml: its real
    zmin exactly equals TopMetal2's real zmax, which itself already reaches past TopMetal2's
    own dielectric into the one(s) above - TM2_above's own material starts there, not at
    TopMetal2's home dielectric's edge).

    Args:
        dielectric_shapes (list of dict): every dielectric_shape in bottom-up screen order,
            with screen_y/screen_h already set (i.e. called after the main per-dielectric
            loop, same requirement as the deferred intrusion-overlay pass).
        z_value (float): the real z position to resolve.

    Returns:
        (shape, screen_y) - the containing dielectric_shape and the resolved screen-y
        position - or (None, None) if z_value falls below every dielectric_shape's real
        range (there's no legitimate case above the topmost one: that's what
        _find_intruded_dielectrics' own `truncated` flag is for, not this function).
    """
    for shape in dielectric_shapes:
        zmin, zmax = shape['zmin'], shape['zmax']
        if zmin - 1e-6 <= z_value < zmax + 1e-6:
            fraction = (z_value - zmin) / (zmax - zmin) if zmax > zmin else 0.0
            fraction = max(0.0, min(1.0, fraction))
            return shape, shape['screen_y'] + shape['screen_h'] * fraction
    return None, None


def _fill_layer_conflicts_with_metal(fill_layer, target_metal, metals_list, visible_layers):
    """True if fill_layer's real [zmin, zmax) genuinely overlaps some OTHER real conductor/
    sheet metal - a materially different, more serious situation than merely crossing a
    dielectric boundary (two different materials modeled at the same z), worth its own
    distinct visual flag (see CONFLICT_FILL_COLOR/CONFLICT_PEN in compute_stackup_layout()).

    Args:
        fill_layer (metal_layer): the Reference=<metal>-anchored Type="dielectric" layer
            being checked (its own real, resolved .zmin/.zmax).
        target_metal (metal_layer): fill_layer's own Reference target - excluded from the
            check (fill_layer necessarily overlaps the metal it's anchored to; that's normal).
        metals_list (metal_layers_list): every metal in the file, real conductors/sheets and
            fill/via layers alike - filtered here to real conductor/sheet metals only.
        visible_layers (set or None): same chiplet/interposer scoping compute_stackup_layout()
            applies everywhere else - None means no filtering (every metal in scope).

    Returns:
        bool
    """
    for candidate in metals_list.metals:
        if candidate is target_metal or candidate is fill_layer:
            continue
        if not (candidate.is_metal or candidate.is_sheet):
            continue
        if visible_layers is not None and candidate not in visible_layers:
            continue
        if candidate.zmin < fill_layer.zmax - 1e-6 and fill_layer.zmin < candidate.zmax - 1e-6:
            return True
    return False


def compute_stackup_layout(materials_list, dielectrics_list, metals_list, width, height,
                            dielectric_color_fn, dielectric_label_fn,
                            metal_label_fn, via_label_suffix_fn,
                            active_chiplet_id=None):
    """Pure layout computation for the stackup cross-section preview - no QPainter/
    widget/scene involved. Returns (draw_calls, interactive_entries):

    draw_calls: an ordered list of (QPainter method name, args) tuples. Replaying them
    in order (see render_stackup_layout()) reproduces exactly what the previous
    QWidget/paintEvent-based VectorWidget drew directly - this function is a mechanical
    move of that drawing code (same loop structure, same schematic layout math: dielectric
    slab height by metal-level count rather than physical thickness, same-zmin metals split
    side by side, linear-interpolated via/drawn-dielectric placement, rotating via x-slots),
    not a re-derivation of it, specifically to avoid subtly changing the visual layout.

    interactive_entries: one {"kind": "dielectric"|"layer", "key": name, "rect": QRectF,
    "ref": dielectric_layer/metal_layer, "tooltip": str, "chiplet_id": str|None} dict per
    dielectric slab, metal, or via box - used to build the transparent hoverable/selectable
    overlay items. "key" is always the element's Name (unique *within one chiplet's shown
    subtree plus the interposer* - not guaranteed unique across different chiplets, which is
    why VectorWidget's selection keying includes "chiplet_id" too), matching what the stackup
    editor's row_elements look up by. "chiplet_id" is None for an interposer-sourced entry,
    else the currently active chiplet's id (see active_chiplet_id below).

    active_chiplet_id (str, optional): which chiplet (dielectrics_list.chiplet_groups.chiplets[i].id)
    to show, for a stackup where detect_chiplet_groups() found more than one chiplet sharing a
    common interposer base - the interposer's own Dielectrics/Layers are always shown in
    addition, regardless of this argument. None picks the first detected chiplet. Ignored
    (as if no chiplets existed) when dielectrics_list.chiplet_groups is missing or has no
    chiplets - the ordinary, non-chiplet case, which renders exactly as before this parameter
    was added.
    """
    draw_calls = []
    interactive_entries = []
    # (xmetal, ymetal, wmetal, text height, name with layer number, name, material label) of each metal and
    # sheet row, and (x, y, w, h) of each box that stands in a via lane (vias, drawn dielectrics, fill
    # layers): the row labels are placed last, clear of the boxes that pass their row
    row_labels = []
    lane_boxes = []
    # (metal, xmetal, wmetal, intruded, truncated, metal_entry) queued by the "last metal"
    # block below when a metal's real zmax pokes past its own dielectric's zmax - drawn only
    # after the main per-dielectric loop below, once every dielectric_shape's screen_y/screen_h
    # is known (see _find_intruded_dielectrics() and the deferred drawing pass after the loop)
    pending_intrusions = []
    # (fill_layer, target_metal) queued by the same "last metal" block for an
    # "extends_beyond" Reference=<metal>-anchored fill layer - resolved into a
    # pending_intrusions-compatible entry at the start of the deferred pass below (not here):
    # unlike a metal's own crossing, the fill layer's own real zmin can land in ANY
    # dielectric_shape, not necessarily the metal's home one, so finding its true anchor
    # needs every dielectric_shape's screen position known first (see _resolve_real_position()),
    # and its x-position uses the same rotating via-slot scheme as every other via-style item,
    # which needs to be resolved together with them, not independently per fill layer
    pending_fill_layers = []

    # chiplet-aware filtering: with no branching detected (the ordinary case) or no
    # chiplet_groups at all (e.g. an in-memory dielectrics_list built by hand rather than via
    # read_substrate()/parse_substrate()), dielectrics_source/visible_layers preserve exactly
    # today's behavior - every dielectric/metal is shown, nothing is filtered.
    chiplet_groups = getattr(dielectrics_list, "chiplet_groups", None)
    dielectrics_source = dielectrics_list.dielectrics
    visible_layers = None   # None = no filtering; a set means "only these metals are visible"
    active_chiplet = None
    if chiplet_groups is not None and chiplet_groups.chiplets:
        active_chiplet = next((c for c in chiplet_groups.chiplets if c.id == active_chiplet_id),
                               chiplet_groups.chiplets[0])
        visible_dielectrics = set(chiplet_groups.interposer_dielectrics) | set(active_chiplet.dielectrics)
        visible_layers = set(chiplet_groups.interposer_layers) | set(active_chiplet.layers)
        dielectrics_source = [d for d in dielectrics_list.dielectrics if d in visible_dielectrics]

    # all heights below come from here
    heights = _snapped_heights(dielectrics_list.dielectrics, metals_list.metals)

    def zlo(element):
        return heights[id(element)][0]

    def zhi(element):
        return heights[id(element)][1]

    # conductors and sheets on top of the uppermost dielectric or below the lowest one get rows of their own
    # there. Below means starting below: such a metal may reach up into the stack.
    rows_below, rows_above = None, None
    outside_ids = set()
    if dielectrics_source:
        lowest = min(dielectrics_source, key=zlo)
        uppermost = max(dielectrics_source, key=zhi)
        bottom, top = zlo(lowest), zhi(uppermost)
        planar = sorted((m for m in metals_list.metals if (m.is_metal or m.is_sheet)
                         and (visible_layers is None or m in visible_layers)), key=zlo)
        below = [m for m in planar if zlo(m) < bottom]
        above = [m for m in planar if zlo(m) >= top]
        outside_ids = {id(m) for m in below + above}
        if below:
            rows_below = _OutsideRow(lowest.name, below)
            heights[id(rows_below)] = (zlo(below[0]), bottom)
        if above:
            rows_above = _OutsideRow(uppermost.name, above)
            heights[id(rows_above)] = (top, max(zhi(m) for m in above))

    def entry_chiplet_id(dielectric_or_metal):
        # None (interposer) unless this element is part of the currently active chiplet's
        # own subtree - deliberately checked by identity against the active chiplet's own
        # lists rather than just "a chiplet exists", so an interposer-sourced entry (shown
        # alongside the active chiplet) still correctly gets None
        if active_chiplet is None:
            return None
        if dielectric_or_metal in active_chiplet.dielectrics or dielectric_or_metal in active_chiplet.layers:
            return active_chiplet.id
        return None

    # dielectrics involved in an unexpected same-scope z-overlap (see
    # dielectric_layers_list.find_z_overlap_pairs()) - drawn with a red dashed outline
    # (InteractiveRegionItem._OVERLAP_PEN) regardless of the current chiplet selection, so
    # the problem is visible without having to switch to whichever chiplet happens to be
    # involved. Keyed by name (not object identity) to match dielectric_or_metal.name
    # elsewhere in this function; overlap_partners_by_name additionally names *which*
    # dielectric(s) it conflicts with, for the tooltip.
    overlap_partners_by_name = {}
    for a, b in dielectrics_list.find_z_overlap_pairs():
        overlap_partners_by_name.setdefault(a.name, []).append(b.name)
        overlap_partners_by_name.setdefault(b.name, []).append(a.name)

    # dielectrics that overlap with a different Priority (an intended overlap, the higher one keeps it, e.g. a
    # die inside mold compound): both show their Priority in the label, and the tooltip names the winner
    priority_notes_by_name = {}
    find_priority_pairs = getattr(dielectrics_list, "find_priority_overlap_pairs", None)
    for winner, loser in (find_priority_pairs() if find_priority_pairs is not None else []):
        priority_notes_by_name.setdefault(winner.name, []).append(
            f"Overlaps {loser.name}: {winner.name} keeps the overlap (higher Priority)")
        priority_notes_by_name.setdefault(loser.name, []).append(
            f"Overlaps {winner.name}: {winner.name} keeps the overlap (higher Priority)")

    # A layer whose zmin is in the z range of two overlapping dielectrics is registered in both
    # (register_metals_inside()). It is drawn once: in the dielectric its Reference chain starts from, else in
    # the one with the highest Priority. With equal Priority (an overlap marked as a problem) it stays in both.
    def _reference_root(metal):
        seen = set()
        name = getattr(metal, "reference", None)
        while name and name not in seen:
            seen.add(name)
            layer = metals_list.getbylayername(name)
            if layer is None:
                return name   # a Dielectric's name
            name = getattr(layer, "reference", None)
        return None

    row_dielectrics = set()     # drawn dielectrics shown in a metal's row (see planar_metals_shown)
    # dielectrics anchored to a metal (Reference = a metal: passivation above or beside it) have their own place
    fill_layer_ids = {id(layer) for layer in metals_list.metals
                      if layer.is_dielectric and layer.reference
                      and metals_list.getbylayername(layer.reference) is not None}
    holders_by_metal = {}
    for dielectric in dielectrics_source:
        for metal in dielectric.metals_inside:
            holders_by_metal.setdefault(id(metal), []).append(dielectric)
    # only the layers of metals_list are drawn: an EM window leaves out the layers for thermal models only,
    # which the dielectrics still hold
    listed_ids = {id(metal) for metal in metals_list.metals}

    def planar_metals_shown(dielectric):
        if isinstance(dielectric, _OutsideRow):
            return dielectric.metals
        shown = []
        for metal in dielectric.get_planar_metals_inside():
            if id(metal) in outside_ids or id(metal) not in listed_ids:
                continue
            holders = holders_by_metal.get(id(metal), [dielectric])
            if len(holders) > 1:
                root = _reference_root(metal)
                if any(holder.name == root for holder in holders):
                    if dielectric.name != root:
                        continue
                elif getattr(dielectric, "priority", 0) < max(getattr(h, "priority", 0) for h in holders):
                    continue
            shown.append(metal)
            # a drawn dielectric with the z range of this metal (e.g. field oxide at the level of Activ) lies
            # beside it, not above or below: it gets a place in the metal's row, not a box in a via lane
            if metal.is_metal:
                for layer in dielectric.metals_inside:
                    if (layer.is_dielectric and layer not in shown and id(layer) not in fill_layer_ids
                            and (visible_layers is None or layer in visible_layers)
                            and abs(zlo(layer) - zlo(metal)) < 0.001 and abs(zhi(layer) - zhi(metal)) < 0.001):
                        shown.append(layer)
                        row_dielectrics.add(layer)
        return shown

    # utility: flip y to have y=0 at bottom
    def flipy(y):
        return height - y

    def setPen(pen):
        draw_calls.append(("setPen", (pen,)))

    def setBrush(brush):
        draw_calls.append(("setBrush", (brush,)))

    def drawRect(x, y, w, h):
        draw_calls.append(("drawRect", (x, y, w, h)))

    def drawLine(x1, y1, x2, y2):
        draw_calls.append(("drawLine", (x1, y1, x2, y2)))

    def drawTextAt(x, y, text):
        draw_calls.append(("drawText", (x, y, text)))

    # utility to draw text with alignment on right side
    def drawText_right(x, y, w, h, text):
        rect = QRect(x, y - h, w, h)
        draw_calls.append(("drawText", (rect, Qt.AlignVCenter | Qt.AlignRight, text)))

    def drawText_left(x, y, w, h, text, clip=True):
        # clip=False: text longer than w (e.g. a wider font on Linux) runs past the box instead of being cut off
        rect = QRect(x, y - h, w, h)
        flags = Qt.AlignVCenter | Qt.AlignLeft | (Qt.TextFlag(0) if clip else Qt.TextDontClip)
        draw_calls.append(("drawText", (rect, flags, text)))

    # other chiplets sharing the active one's branch point (interposer dielectric) -
    # non-empty exactly when there's a sibling chiplet not currently shown, which is
    # when the "something sits beside this" gutter/stub below applies
    sibling_chiplets = []
    if active_chiplet is not None:
        sibling_chiplets = [c for c in chiplet_groups.chiplets
                            if c is not active_chiplet and c.branch_point is active_chiplet.branch_point]

    xmin = int(width * 0.02)
    # sibling-chiplet stub geometry, decided here (not down where it's drawn) since
    # xmax itself needs to leave exactly enough room for it - a fixed size relative
    # to width, not "whatever's left of a separately-chosen gutter", so there's no
    # left-over dead space between the stub and the canvas edge
    STUB_WIDTH = int(width * 0.06)
    STUB_RIGHT_MARGIN = int(width * 0.02)
    # narrow the whole drawing slightly (a touch more on the right) to leave room for
    # the sibling-chiplet stub below - applied globally (not just to the active
    # chiplet's own rows) so every x-coordinate downstream (slab width, metal
    # x-splits, via slots, text placement) stays consistent with no other change
    xmax = int(width - STUB_WIDTH - STUB_RIGHT_MARGIN) if sibling_chiplets else int(width * 0.98)

    ymin = int(height * 0.025)
    ymax = int(height * 0.975)

    penBlack = QPen(Qt.black, 1)
    penGray = QPen(QColor(134, 132, 130))
    penDarkGray = QPen(QColor(53, 50, 47))
    penOverlap = QPen(QColor(220, 0, 0))  # same red as InteractiveRegionItem._OVERLAP_PEN

    # Reference=<metal>-anchored Type="dielectric" fill layers (e.g. conformal passivation
    # sitting directly above/around a real conductor, positioned relative to that metal
    # rather than to any <Dielectric> slab) - classified here so the main loop below can
    # give an "extends_beyond" one its own schematic slot attached to its Reference metal
    # (drawn in the SAME dielectric the metal itself lives in, not wherever
    # register_metals_inside()'s own zmin-containment logic would otherwise place it - e.g.
    # SiO2 for TopMetal2's own TM2_above, not AIR), and draw a "same_range" one (e.g. a
    # side-wall fill spanning the identical z-range as its metal, like TM2_sides) as a
    # companion within the metal's own row - instead of routing either through the generic
    # via/z_to_y placement path below, which is the wrong model for something anchored to a
    # metal rather than to a dielectric boundary.
    _FILL_EPSILON = 1e-6  # same magnitude/reasoning as register_metals_inside()'s _BOUNDARY_EPSILON
    fill_layers_by_ref_metal = {}   # {metal_layer: [(fill_layer, "same_range"|"extends_beyond"), ...]}
    handled_fill_layers = set()     # fill layers actually drawn by the new mechanism below -
    # populated as pass 2 draws them (not here), so a fill layer whose Reference target never
    # ends up in the normal per-dielectric stack (e.g. LBE/BACKSIDEGND, an orphaned backside
    # metal outside every <Dielectric>'s range) is correctly left on the old via/z_to_y path
    for candidate in metals_list.metals:
        if not (candidate.is_dielectric and candidate.reference):
            continue
        if visible_layers is not None and candidate not in visible_layers:
            continue
        target_metal = metals_list.getbylayername(candidate.reference)
        if target_metal is None or not (target_metal.is_metal or target_metal.is_sheet):
            # Reference points at a dielectric (the common, unrelated "Reference=Substrate"
            # backside-AIR pattern used elsewhere, e.g. LBE - deliberately left alone: that
            # pattern routinely spans/encompasses other real metals on purpose, e.g. LBE
            # legitimately overlapping SUBGND, which isn't a conflict to flag), or at another
            # fill/via layer (chained Reference - not observed in this workspace) - leave on
            # the old via/z_to_y path untouched
            continue
        same_range = (abs(zlo(candidate) - zlo(target_metal)) < _FILL_EPSILON
                      and abs(zhi(candidate) - zhi(target_metal)) < _FILL_EPSILON)
        # only if it touches the metal: a layer further up (e.g. LBE, with a Reference to some sheet far below it
        # because the stackup was turned upside down for a flip chip) is not around this metal
        extends_beyond = (zhi(candidate) > zhi(target_metal) + _FILL_EPSILON
                          and zlo(candidate) <= zhi(target_metal) + _FILL_EPSILON)
        if not (same_range or extends_beyond):
            continue  # some other shape (e.g. extends only below the metal) - not handled
                      # yet, leave on the old via/z_to_y path
        fill_layers_by_ref_metal.setdefault(target_metal, []).append(
            (candidate, "same_range" if same_range else "extends_beyond"))

    # get total dielectric parts, where each metal in a dielectric adds one part
    dielectric_shapes = []
    total_parts = 0
    # sorted by resolved zmin, not just reversed file/array order: a Reference-based
    # dielectric's actual position comes from resolving its Reference by name (see
    # dielectric_layers_list.resolve_references()), entirely independent of where it
    # sits in the file - so reordering it there (e.g. Move Up/Down in the Dielectric
    # Stack tab) must not change where it's drawn here, even though it does change
    # dielectrics_list.dielectrics' own array order
    # dielectrics that start at the same height (overlapping ones, e.g. a die inside mold compound): the one
    # that reaches higher is drawn above, as it lies around and above the other
    dielectrics_bottom_up = sorted(dielectrics_source, key=lambda d: (zlo(d), zhi(d)))
    if rows_below is not None:
        dielectrics_bottom_up.insert(0, rows_below)
    if rows_above is not None:
        dielectrics_bottom_up.append(rows_above)
    for dielectric in dielectrics_bottom_up:  # bottom up
        setPen(penBlack)

        metals_inside = planar_metals_shown(dielectric)
        # get number of unique zmin values in that list
        zmin_list = []
        for metal in metals_inside:
            if not zlo(metal) in zmin_list:
                zmin_list.append(zlo(metal))
        metals_count = len(zmin_list)

        # first metal not aligned with dielectric?
        if len(metals_inside) > 0:
            if zlo(metals_inside[0]) > zlo(dielectric):
                metals_count = metals_count + 0.5

        parts = max(1, metals_count)
        dielectric_shape = {}
        dielectric_shape['name'] = dielectric.name
        dielectric_shape['dielectric'] = dielectric
        dielectric_shape['zmin'] = zlo(dielectric)
        dielectric_shape['zmax'] = zhi(dielectric)

        if isinstance(dielectric, _OutsideRow):
            # the topmost metal box needs half a part, the gap above it is only for a metal that ends below
            # the dielectric
            gap_above = dielectric is rows_below and not any(zhi(m) >= zhi(dielectric) for m in metals_inside)
            dielectric_shape['numparts'] = metals_count if gap_above else metals_count - 0.5
            total_parts = total_parts + dielectric_shape['numparts']
            dielectric_shapes.append(dielectric_shape)
            continue

        dielectric_shape['numparts'] = parts

        materialname = dielectric.material
        material = materials_list.get_by_name(materialname)
        if material is not None:
            # dielectric color/label are app-specific (permittivity vs. thermal conductivity)
            dielectric_shape['color'] = dielectric_color_fn(material)
        else:
            # unresolved Material reference (typo, or a transient state while the user is
            # still typing a new value in the editor) - PEC is never valid here (rejected by
            # stackup_writer.validate_stackup()), so this is always a genuine error, unlike
            # the metal/sheet branch below which also has a legitimate PEC case to handle
            dielectric_shape['color'] = INVALID_MATERIAL_COLOR
        dielectric_shape['material'] = material

        total_parts = total_parts + parts
        dielectric_shapes.append(dielectric_shape)

    # calculate height of one dielectric shape
    total_parts = max(total_parts, 1)
    part_height = int((ymax - ymin) / (total_parts))

    y = ymin
    w = xmax - xmin

    # we need to store data for original z position and the displayed y position
    stored_z = np.array([dielectric_shapes[0]['zmin'] if dielectric_shapes else 0])
    stored_y = np.array([ymin])
    # Where a metal lies directly on another one, this height is drawn at two places: the top of the lower box
    # and, with a gap, the bottom of the upper box. stored_y has the lower one, upper_y the upper one: that is
    # where a via that ends at this height has its top.
    upper_y = {}

    def store_height(z, y):
        nonlocal stored_z, stored_y
        if z not in stored_z:
            stored_z = np.append(stored_z, z)
            stored_y = np.append(stored_y, y)
        upper_y[z] = max(y, upper_y.get(z, y))

    for di, dielectric_shape in enumerate(dielectric_shapes):
        h = part_height * dielectric_shape['numparts']
        # stashed for the deferred intrusion-overlay pass below (after this loop), once every
        # dielectric_shape's screen position is known - see _find_intruded_dielectrics()
        dielectric_shape['screen_y'] = y
        dielectric_shape['screen_h'] = h
        dielectric = dielectric_shape['dielectric']
        outside = isinstance(dielectric, _OutsideRow)
        color = dielectric_shape.get('color')
        material = dielectric_shape.get('material')

        if outside:
            h = int(h)
            dielectric_shape['screen_h'] = h
        elif material is not None:
            material_string = dielectric_label_fn(dielectric, material)
            if dielectric.name in priority_notes_by_name:
                material_string += f'\nPriority {getattr(dielectric, "priority", 0)}'
        else:
            material_string = 'INVALID MATERIAL REFERENCE: ' + dielectric.material

        # adaptive left margin for this dielectric's metal boxes/side-labels: the
        # dielectric name is drawn at xmin+5, and the per-metal "distance to
        # boundary" labels below default to starting at xmetal-90 - for a short
        # name (the common case, e.g. "SiO2"/"EPI") that's already well clear of
        # the default xmin+150 metal-box margin, but a longer name (e.g. an
        # auto-generated chiplet dielectric name) can run into that label and
        # visually merge with it, especially in a short slab with few rows where
        # the name's own vertically-centered position lands on the same row as
        # one of those labels. Estimating the name's rendered width and widening
        # the margin only when needed keeps every existing short-name stackup
        # pixel-identical while fixing the long-name case generally, rather than
        # special-casing this one dielectric. A plain character-count estimate
        # (not QFontMetrics) deliberately keeps this function usable with no
        # QApplication/QGuiApplication instance yet constructed - QFontMetrics
        # requires one and otherwise crashes the process outright (not a
        # catchable Python exception).
        name_width = len(dielectric.name) * 7 + 10
        metal_box_left_margin = max(150, name_width + 105)
        extra_margin = metal_box_left_margin - 120

        if not outside:
            setPen(penBlack)
            setBrush(color)
            drawRect(xmin, flipy(y), w, -h)
            interactive_entries.append({
                "kind": "dielectric",
                "key": dielectric.name,
                "rect": QRectF(xmin, flipy(y), w, -h).normalized(),
                "ref": dielectric,
                "tooltip": _build_dielectric_tooltip(dielectric, overlap_partners_by_name.get(dielectric.name),
                                                     priority_notes_by_name.get(dielectric.name)),
                "chiplet_id": entry_chiplet_id(dielectric),
                "has_overlap": dielectric.name in overlap_partners_by_name,
            })
            drawText_left(xmin + 5, flipy(y), w, h, dielectric.name)
            drawText_right(xmin, flipy(y), w - 5, h, material_string)

        if dielectric is not rows_above:   # the end of that row is not a height, its metals store theirs
            store_height(zhi(dielectric), y + h)

        # get metals inside this dielectric
        metals_inside = planar_metals_shown(dielectric)
        # height for one dielectric segment including one metal is part_height
        if len(metals_inside) > 0:

            # there could be multiple metals starting at the same zmin: group them, so
            # that 3 or more of them (e.g. several resistor sheets on top of Activ) can
            # be drawn side by side in equal slots instead of on top of each other.
            # 1 or 2 per zmin keep their original full-width/left-right-half layout.
            same_zmin_slot = []  # (slot index, group size) per metals_inside entry
            group_start = 0
            for n in range(1, len(metals_inside) + 1):
                if n == len(metals_inside) or abs(zlo(metals_inside[n]) - zlo(metals_inside[group_start])) >= 0.001:
                    for i in range(n - group_start):
                        same_zmin_slot.append((i, n - group_start))
                    group_start = n
            crowded_detail_level = {}  # group's first index -> (label detail level, text width)

            # draw planar metals, one after another
            ymetal = y
            for n, metal in enumerate(metals_inside):

                setPen(penBlack)

                # check if metal is aligned with dielectric zmin
                elevation = zlo(metal) - zlo(dielectric)
                if n == 0 and (abs(elevation) > 0.001):
                    # draw some vertical offset, not aligned with dielectric
                    ymetal = ymetal + part_height * 0.5  # slight offset

                # check if next metal is at same zmin
                next_at_same_zmin = False
                previous_at_same_zmin = False
                xmetal = xmin + metal_box_left_margin
                wmetal = w - 200 - extra_margin

                if n < len(metals_inside) - 1:
                    next_metal = metals_inside[n + 1]
                    if abs(zlo(next_metal) - zlo(metal)) < 0.001:
                        next_at_same_zmin = True
                        xmetal = xmin + metal_box_left_margin
                        wmetal = int(w / 2) - 100 - extra_margin
                else:
                    next_metal = None

                # for the "distance to metal above" label below: several metals
                # can share this zmin (e.g. sheet resistors drawn side by side),
                # so skip past all of them to the first one that's actually at a
                # different (higher) zmin - next_metal above is only the very next
                # list entry, which for a same-zmin sibling would wrongly give 0
                next_metal_above = None
                for candidate in metals_inside[n + 1:]:
                    if abs(zlo(candidate) - zlo(metal)) >= 0.001:
                        next_metal_above = candidate
                        break

                if n > 0:
                    previous_metal = metals_inside[n - 1]
                    if abs(zlo(previous_metal) - zlo(metal)) < 0.001:
                        xmetal = xmin + int(w / 2) + 20
                        wmetal = int(w / 2) - 100
                        previous_at_same_zmin = True

                # 3 or more metals at this zmin: equal slots across the span a single
                # full-width box uses, with a small gap between them
                slot_index, slot_count = same_zmin_slot[n]
                crowded = slot_count >= 3
                if crowded:
                    slot_gap = 20
                    span_start = xmin + metal_box_left_margin
                    span = (xmin + w - 80) - span_start
                    wmetal = (span - slot_gap * (slot_count - 1)) / slot_count
                    xmetal = span_start + slot_index * (wmetal + slot_gap)

                # a metal is registered "inside" a dielectric by its zmin alone (see
                # util_stackup_reader.register_metals_inside()) - its zmax can legitimately
                # extend past that dielectric's own zmax into the one(s) above. Determined
                # here, before the box is drawn below (not after, as originally), because an
                # intruding metal's box is now drawn taller (up to its own dielectric's real
                # edge) instead of the usual fixed part_height/2 - "all metals are the same
                # height on screen" is deliberately given up for exactly this case, so this
                # metal's real zmax can be registered in stored_z/stored_y (used by z_to_y,
                # which every via/dielectric-fill layer's placement depends on) at a position
                # consistent with real z-ordering, instead of its old cramped, arbitrary
                # schematic slot position - see the deferred pass after the main loop below,
                # where the true (dielectric-crossing-aware) position actually gets computed
                # and registered, once every dielectric_shape's screen position is known.
                dz = None
                own_dielectric_top = None
                metal_intrudes = False
                if next_metal_above is None:
                    dz = zhi(dielectric) - zhi(metal)
                    own_dielectric_top = dielectric_shape['screen_y'] + dielectric_shape['screen_h']
                    metal_intrudes = dz < 0

                # height of the box of a metal that is not a sheet. A metal that ends at the top of its
                # dielectric is drawn up to that edge, not with a gap above it.
                box_height = part_height / 2
                if dz == 0 and not metal.is_sheet:
                    box_height = own_dielectric_top - ymetal

                material = materials_list.get_by_name(metal.material)
                if metal in row_dielectrics and material is not None:
                    # a drawn dielectric beside a metal of the same z range: a box like the metal's, in the
                    # color of a dielectric box in a via lane
                    height_box = box_height
                    label_string = via_label_suffix_fn(metal, material).strip()
                    override_color = None
                    metal_fill_color = override_color if override_color is not None else DIELECTRIC_VIA_COLOR
                    setBrush(metal_fill_color)
                    drawRect(xmetal, flipy(ymetal), wmetal, -int(height_box))
                elif material is not None:
                    if metal.is_sheet:
                        # sheet metal that is simulated with zero extrusion
                        # (named height_box, not height, to avoid shadowing the
                        # outer "height" parameter that flipy() closes over)
                        height_box = 3
                        label_string = metal_label_fn(metal, material, True)
                    else:
                        # regular extruded metal
                        height_box = box_height
                        label_string = metal_label_fn(metal, material, False)

                    # the box for this metal
                    if material.type.upper() == "CONDUCTOR":
                        metal_fill_color = QColor(230, 230, 230, 90)
                        setBrush(metal_fill_color)
                        drawRect(xmetal, flipy(ymetal), wmetal, -int(height_box))
                    else:
                        metal_fill_color = QColor(230, 130, 130, 90)
                        setBrush(metal_fill_color)
                        drawRect(xmetal, flipy(ymetal), wmetal, -int(height_box))
                elif _is_pec_material(metal.material):
                    # reserved PEC keyword: valid (no <Materials> entry needed/expected -
                    # materials_list.get_by_name() deliberately returns None for it), draw as
                    # an ideal conductor instead of falling into the invalid-reference case below
                    height_box = 3 if metal.is_sheet else box_height
                    metal_fill_color = PEC_MATERIAL_COLOR
                    setBrush(metal_fill_color)
                    drawRect(xmetal, flipy(ymetal), wmetal, -int(height_box))
                    label_string = 'PEC (ideal conductor)'
                else:
                    # material assignment is invalid
                    height_box = box_height
                    metal_fill_color = INVALID_MATERIAL_COLOR
                    setBrush(metal_fill_color)
                    drawRect(xmetal, flipy(ymetal), wmetal, -int(height_box))
                    label_string = 'INVALID MATERIAL REFERENCE: ' + metal.material
                if getattr(metal, "is_thermal", False):
                    # a layer for thermal models only: marked (an EM window doesn't show it at all)
                    label_string = THERMAL_ONLY_MARK + (", " + label_string if label_string else "")

                interactive_entries.append({
                    "kind": "layer",
                    "key": metal.name,
                    "rect": QRectF(xmetal, flipy(ymetal), wmetal, -int(height_box)).normalized(),
                    "ref": metal,
                    "tooltip": _build_layer_tooltip(metal),
                    "chiplet_id": entry_chiplet_id(metal),
                })
                # kept by reference for the deferred intrusion-overlay pass below, which may
                # later union more area into this same dict's "rect" - identity, not a copy
                metal_entry = interactive_entries[-1]

                # same-range Reference=<metal>-anchored fill layer companion(s) (e.g.
                # TM2_sides: side-wall dielectric fill spanning this metal's own exact
                # z-range) - drawn as narrow via-style boxes within this metal's own box
                # rather than a separate schematic row, since they need no extra headroom
                # above. Same rotating 3-slot scheme/width/label placement as every other
                # via-style item in this function (TopVia1/TopVia2/Via1-4/the extends_beyond
                # fill layers below), just scoped to this metal's own x-range instead of the
                # whole column - not a wider single inset, so two or more of these sharing
                # one metal (e.g. side walls on more than one edge) rotate to distinct
                # positions instead of drawing on top of each other. Kept by reference
                # (same_range_entries) so that, further down, if this metal turns out to
                # intrude, each companion also gets queued for the same deferred extension
                # the metal's own box gets - it shares the metal's exact z-range, so it
                # should visually extend exactly as far. Unconditional (not gated on this
                # metal being topmost): a side-wall fill companion can attach to any metal,
                # not just the topmost one.
                same_range_entries = []
                same_pos = 1
                same_w = wmetal / 10
                for fill_layer, kind in fill_layers_by_ref_metal.get(metal, []):
                    if kind != "same_range":
                        continue
                    handled_fill_layers.add(fill_layer)
                    if same_pos == 1:
                        same_x = xmetal + wmetal / 2 - 4 * same_w / 2
                        same_pos = 2
                    elif same_pos == 2:
                        same_x = xmetal + wmetal / 2 - same_w / 2
                        same_pos = 3
                    else:
                        same_x = xmetal + wmetal / 2 + same_w
                        same_pos = 1
                    setBrush(DIELECTRIC_VIA_COLOR)
                    setPen(penBlack)
                    drawRect(same_x, flipy(ymetal), same_w, -int(height_box))
                    interactive_entries.append({
                        "kind": "layer",
                        "key": fill_layer.name,
                        "rect": QRectF(same_x, flipy(ymetal), same_w, -int(height_box)).normalized(),
                        "ref": fill_layer,
                        "tooltip": _build_layer_tooltip(fill_layer),
                        "chiplet_id": entry_chiplet_id(fill_layer),
                    })
                    drawTextAt(same_x + 5, flipy(ymetal + max(height_box - VIA_LABEL_TOP_OFFSET, 5)),
                               fill_layer.name)
                    same_range_entries.append((same_x, same_w, interactive_entries[-1]))

                name_string = f"{metal.name} ({stackup_reader.layer_text(metal.layernum)})"
                if crowded:
                    # narrow slot: give up detail until the text fits - the material
                    # label first, then the layer number, then shorten the name itself.
                    # Decided once for the whole group, so all slots in the row show the
                    # same level of detail. Everything dropped here is still in the hover
                    # tooltip. Width is a character-count estimate, like name_width above
                    # (no QFontMetrics, see there).
                    group_first = n - slot_index
                    if group_first not in crowded_detail_level:
                        def _text_width(text):
                            return len(text) * 6 + 10
                        available = wmetal - 20
                        level = 0  # 0: name, layer number and label; 1: no label; 2: name only
                        for member in metals_inside[group_first:group_first + slot_count]:
                            member_material = materials_list.get_by_name(member.material)
                            if member_material is not None:
                                member_label = metal_label_fn(member, member_material, member.is_sheet)
                            elif _is_pec_material(member.material):
                                member_label = 'PEC (ideal conductor)'
                            else:
                                member_label = 'INVALID MATERIAL REFERENCE: ' + member.material
                            member_name = f"{member.name} ({stackup_reader.layer_text(member.layernum)})"
                            if _text_width(member_name) > available:
                                level = 2
                            elif _text_width(member_name) + _text_width(member_label) > available:
                                level = max(level, 1)
                        crowded_detail_level[group_first] = (level, available)
                    level, available = crowded_detail_level[group_first]
                    if level >= 1:
                        label_string = ""
                    if level == 2:
                        name_string = metal.name
                        max_chars = int((available - 10) / 6)
                        if len(name_string) > max_chars:
                            name_string = name_string[:max(1, max_chars - 1)] + "…"
                # name and material label are drawn at the end, when the via boxes are known:
                # a via that passes this row would cover them (see place_row_labels)
                row_labels.append((xmetal, ymetal, wmetal, part_height / 2, name_string, metal.name, label_string))
                # store the drawing position, because vias will refer to that
                store_height(zlo(metal), ymetal)
                # zmax: registered here immediately at ymetal+height_box for the normal
                # case, same as always - but NOT for an intruding metal, whose zmax gets
                # registered later instead (deferred pass below), at a position consistent
                # with how far it actually reaches, once that's known - registering it here
                # at the old cramped position is exactly the non-monotonicity bug this
                # redesign fixes (a metal deep inside a tall, many-level dielectric could
                # get a lower stored y than a dielectric boundary below it in real z)
                # (a sheet has only one height, stored above)
                if not metal_intrudes and not metal.is_sheet:
                    store_height(zhi(metal), ymetal + height_box)

                # left-side tick lines/thickness text: only for the first slot of a
                # crowded row - for the others, xmetal - 90 lands inside the slot left of it
                draw_side_ticks = not (crowded and slot_index > 0)
                setPen(penGray)
                if draw_side_ticks:
                    drawLine(xmetal - 90, flipy(ymetal), xmetal - 10, flipy(ymetal))
                # draw line at top side of metal
                if draw_side_ticks and not metal.is_sheet:
                    drawLine(xmetal - 90, flipy(ymetal + height_box), xmetal - 10, flipy(ymetal + height_box))
                    heightstring = format_um(metal.thickness)
                    setPen(penDarkGray)
                    drawText_left(xmetal - 90, flipy(ymetal), 78, part_height / 2, heightstring, clip=False)

                if not previous_at_same_zmin:
                    # draw height to metal above
                    if next_metal_above is not None:
                        # signed, not abs(): if this metal's zmax reaches past
                        # next_metal_above's zmin, the two genuinely overlap in z
                        # (e.g. a thick metal placed via Reference/Offset into the
                        # same space as the one "above" it) - shown as a negative
                        # gap in red rather than masked into a false positive gap
                        dz = zlo(next_metal_above) - zhi(metal)
                        heightstring = format_um(dz)
                        setPen(penOverlap if dz < 0 else penGray)
                        # sheet metals draw at height_box=3px, too short to fit this
                        # label without vertical clipping - give the text its own
                        # minimum box height, independent of the drawn box height
                        text_height = max(height_box, 14)
                        drawText_left(xmetal - 90, flipy(ymetal + height_box), 78, text_height, heightstring, clip=False)

                if next_metal_above is None:
                    # topmost metal at this dielectric's highest zmin level - not just the
                    # last list entry, since several metals can share that top zmin side by
                    # side (see next_metal_above's own computation above): each one gets its
                    # own independent check here, so a side-by-side sibling with a taller
                    # zmax than its neighbor is never silently skipped
                    # place text for distance to dielectric boundary

                    setPen(penBlack)
                    # a metal is registered "inside" a dielectric by its zmin alone
                    # (see util_stackup_reader.register_metals_inside()) - its zmax
                    # can legitimately extend past that dielectric's own zmax into
                    # the one(s) above (e.g. TopMetal2 sitting in a thin passivation
                    # slab). Signed, not clamped to 0: a negative value means the
                    # metal actually punches through this boundary into whatever's
                    # above, which is real geometry worth surfacing, not hiding -
                    # shown in red so it reads as "overlap" rather than "gap". (dz/
                    # own_dielectric_top/metal_intrudes already computed above, before
                    # the box itself was drawn - reused here, not recomputed.)
                    intrusion_label = None
                    if not metal_intrudes:
                        if dz > 10:
                            heightstring = format_um(dz, 1)
                        else:
                            heightstring = format_um(dz)
                        setPen(penGray)
                        if draw_side_ticks and dz > 0:
                            drawTextAt(xmetal - 90, flipy(ymetal + height_box + 5), heightstring)
                    else:
                        # intruding case: same signed distance-to-boundary value, but drawn
                        # in the deferred pass instead of here (see pending_intrusions.append
                        # below) - at this point in the loop the extension rect hasn't been
                        # drawn yet, and the deferred pass paints last, so a label placed
                        # here would just get covered by that rect once it's drawn on top.
                        intrusion_label = format_um(dz, 1) if abs(dz) > 10 else format_um(dz)

                    if dz < 0:
                        # queue the metal's own box extension - drawn later, once every
                        # dielectric_shape above has a known screen position (see the
                        # deferred pass after this loop) - deliberately not drawn here: the
                        # dielectric(s) above haven't been painted yet at this point in the
                        # bottom-up loop, so drawing now would just get overdrawn by them.
                        # Solid, same fill/border style as the metal's own box just drawn
                        # above (not a separate translucent/dashed overlay) - one continuous
                        # box, no visual seam: the deferred pass fills this extension without
                        # its own bottom border (see its own comment), so the only visible
                        # outline is the metal's own box's top edge continuing seamlessly
                        # upward, drawn on top of it. own_top_y=ymetal+height_box (the
                        # metal's own box top, already on screen) - not own_dielectric_top:
                        # the extension starts exactly where the visible box already ends.
                        # register_zmax=metal.zmax (last tuple field): tells the deferred
                        # pass to also register this metal's real zmax into stored_z/
                        # stored_y at its true position once known - see metal_intrudes'
                        # own comment above for why the immediate registration was skipped.
                        intruded, truncated = _find_intruded_dielectrics(
                            dielectric_shapes[di + 1:], zlo(metal), zhi(metal), zhi(dielectric))
                        # omit_bottom_border=True: this extension continues a box already
                        # drawn (with its own full border) immediately below in the main
                        # loop above - see the deferred pass's own comment for how the
                        # borders join seamlessly instead of doubling up at that seam
                        # metal_ref=metal (new last field): tells the registration loop just
                        # before the fill-layer resolution pass (further down) to register
                        # this metal's real zmax into stored_z/stored_y at its own actually-
                        # drawn (floored) position, so z_to_y - and any fill layer anchored to
                        # THIS metal, via z_to_y - lands exactly where this metal's own box
                        # visibly ends, not somewhere independently re-resolved.
                        # intrusion_label (deferred_label field): the same signed distance-to-
                        # boundary value the non-intruding case shows inline, drawn instead by
                        # the deferred pass once the extension rect is painted - see its own
                        # comment above for why. The deferred pass already colors it red
                        # whenever intruded/truncated is non-empty, which is always true here.
                        pending_intrusions.append((xmetal, wmetal, metal_fill_color, penBlack, ymetal + height_box,
                                                    own_dielectric_top, intruded, truncated, metal_entry,
                                                    intrusion_label, zhi(metal), True, metal))
                        # same_range companion(s) (e.g. TM2_sides) share this metal's exact
                        # z-range, so they extend exactly as far - same intruded/truncated
                        # walk, no need to recompute, just their own box's own x/width/entry.
                        # metal_ref=None: not itself a lookup key for any fill layer.
                        for same_x, same_w, same_entry in same_range_entries:
                            pending_intrusions.append((same_x, same_w, DIELECTRIC_VIA_COLOR, penBlack,
                                                        ymetal + height_box, own_dielectric_top, intruded, truncated,
                                                        same_entry, None, None, True, None))

                    # Reference=<metal>-anchored fill layers attached to this metal that
                    # extend past its own zmax (e.g. TM2_above: conformal passivation
                    # reaching further up than the metal itself) - none of this real
                    # material actually sits inside THIS dielectric, so it gets no separate
                    # drawn box/schematic slot of its own here. Only lightweight, position-
                    # independent bookkeeping happens now (xmetal/wmetal, the fill layer's
                    # own material color for conflict-vs-normal styling) - the fill layer's
                    # own real zmin can land in ANY dielectric above the metal's own, not
                    # necessarily its home one (e.g. if the metal itself also intrudes, its
                    # real zmax - where the fill layer starts - is already past its own
                    # dielectric's edge), so resolving its true anchor needs every
                    # dielectric_shape's screen position known - deferred to the pass after
                    # the main loop below, same reason the intrusion overlay itself is
                    # deferred (see pending_fill_layers' own comment there).
                    for fill_layer, kind in fill_layers_by_ref_metal.get(metal, []):
                        if kind != "extends_beyond":
                            continue
                        handled_fill_layers.add(fill_layer)
                        # x-position resolved later, in the same rotating via-slot scheme as
                        # every other via-style item (TopVia1/TopVia2/Via1-4/etc. below) -
                        # not computed here (see pending_fill_layers' own comment)
                        pending_fill_layers.append((fill_layer, metal))

                if n == 0 and elevation > 0.001:
                    # metal not aligned with bottom of dielectric, add a label for offset value
                    heightstring = format_um(elevation)
                    setPen(penGray)
                    drawTextAt(xmetal - 90, flipy(ymetal - 10), heightstring)

                if not next_at_same_zmin:
                    # increase screen y for next metal
                    ymetal = ymetal + part_height

        y = y + h

    def _floored_walk(start_top, walk_intruded):
        """Walk the same (dielectric_shape, fraction) pairs _find_intruded_dielectrics()
        returns, applying the same visibility floor the deferred drawing pass below uses,
        and return (final_top, final_shape) - the resulting screen position, and whichever
        dielectric_shape it landed in (None if walk_intruded is empty, i.e. start_top itself
        is already the answer). Factored out so every consumer of "where does this thing's
        floored extent actually end" - the register_zmax loop just below, and the deferred
        drawing pass further down - agrees on the exact same position, instead of each
        recomputing it independently and risking the two disagreeing.
        """
        final_top = start_top
        final_shape = None
        for shape, fraction in walk_intruded:
            visible_fraction = max(fraction, 0.15) if fraction < 1.0 else fraction
            final_top = shape['screen_y'] + shape['screen_h'] * visible_fraction
            final_shape = shape
        return final_top, final_shape

    # every metal that intrudes has already queued its own (floored) extension above, in
    # pending_intrusions - register each one's real zmax now, at the position its own
    # extension box is actually, visibly drawn to (_floored_walk(), the same helper the
    # deferred drawing pass below uses to draw that same box), into stored_z/stored_y - the
    # same real-position lookup table every via already places itself from (see z_to_y,
    # built below and again further down). Not the metal's old cramped schematic position
    # (see metal_intrudes' own comment, above the main loop, for the non-monotonicity bug
    # that caused) and not the true unfloored position either - a small real crossing gets
    # floored to a minimum visible height when drawn, so anything anchored to this z value
    # should land at the box's actual visible edge, not partway inside it.
    for entry in pending_intrusions:
        metal_ref = entry[12]
        if metal_ref is None:
            continue
        register_zmax, own_dielectric_top_i, intruded_i = entry[10], entry[5], entry[6]
        if register_zmax is None or register_zmax in stored_z:
            continue
        final_top_i, _ = _floored_walk(own_dielectric_top_i, intruded_i)
        stored_z = np.append(stored_z, register_zmax)
        stored_y = np.append(stored_y, final_top_i)

    # every metal's own real zmin/zmax is registered in stored_z/stored_y by this point - the
    # non-intruding ones immediately in the main loop above, at their own actually-drawn
    # position; the intruding ones just above, at their own actually-drawn (floored)
    # extension top. Build the z->y interpolator now (see the comment just
    # below; the same mapping gets reused for real vias further down), before resolving fill layers
    # below, so a fill layer anchored to any Reference metal - intruding or not - can look up
    # exactly where that metal's own box was actually, visibly drawn, evaluated from real
    # recorded positions, instead of an independent proportional guess at the fill layer's
    # own zmin (see _resolve_real_position()'s own docstring for why that guess alone isn't
    # reliable: metals share a dielectric's real span in fixed-height schematic slots, not
    # proportionally to their own real z position within it).
    via_labels = []     # (xvia, text baseline y, box width, label, name only), drawn with the row labels
    z_to_y = None
    if len(stored_z) > 2:
        idx = np.argsort(stored_z)
        # linear, not cubic: the z->y mapping is a layout position (screen height
        # per dielectric is set by how many metals are stacked inside it, not by
        # its physical thickness), so slope can change drastically between
        # consecutive stored points - e.g. a thick, metal-free substrate maps to
        # almost no screen height while a thin, via-packed dielectric maps to a
        # lot. A cubic spline through data like that readily overshoots (Runge's
        # phenomenon), and with unbounded extrapolation that overshoot is
        # unbounded - enough to overflow the int coordinates drawRect() needs
        # below. Linear interpolation/extrapolation is bounded by construction.
        z_to_y = _LinearInterpExtrapolate(stored_z[idx], stored_y[idx])

    # resolve each queued fill layer's true anchor now that every dielectric_shape has a
    # known screen position, converting it into a pending_intrusions-compatible entry (same
    # tuple shape, so the single deferred drawing loop below handles both uniformly) - must
    # run before that loop starts, not during it, since it can itself add entries.
    # x-position: same rotating 3-slot scheme as every other via-style item below (not
    # centered under the Reference metal) - an independent counter, cycling only among fill
    # layers resolved here, same slot positions/width as the real via loop uses.
    fill_pos = 1
    fill_via_w = (xmax - xmin) / 10
    for fill_layer, target_metal in pending_fill_layers:
        if fill_pos == 1:
            fill_via_x = (xmax + xmin) / 2 - 4 * fill_via_w / 2
            fill_pos = 2
        elif fill_pos == 2:
            fill_via_x = (xmax + xmin) / 2 - fill_via_w / 2
            fill_pos = 3
        else:
            fill_via_x = (xmax + xmin) / 2 + fill_via_w
            fill_pos = 1

        # start_shape: which dielectric_shape fill_layer.zmin's real value lands in - still
        # needed below regardless of how own_top_y is resolved (own_dielectric_top/start_idx/
        # the "stays within one dielectric" check all key off it), so always resolved this
        # way. own_top_y: z_to_y(fill_layer.zmin) whenever it's available - the same real,
        # evaluated-position lookup every via already places itself from (see z_to_y's own
        # comment above), so a fill layer naturally lands exactly where its Reference metal's
        # own box was actually, visibly drawn, whether that metal intrudes or not, with no
        # separate metal-specific case to keep in sync. Falls back to _resolve_real_position's
        # own local-proportional-within-the-band estimate only in the (rare) edge case where
        # too few points are registered yet to build z_to_y at all.
        start_shape, resolved_y = _resolve_real_position(dielectric_shapes, zlo(fill_layer))
        own_top_y = float(z_to_y(zlo(fill_layer))) if z_to_y is not None else resolved_y
        if start_shape is None:
            # defensive only - fill_layer.zmin is real, resolved data, should always land in
            # some dielectric_shape's range; nothing sensible to draw if it somehow doesn't
            continue
        start_dielectric = start_shape['dielectric']
        start_dielectric_top = start_shape['screen_y'] + start_shape['screen_h']

        if zhi(fill_layer) < zhi(start_dielectric) - 1e-6:
            # stays entirely within the one dielectric its own real zmin already lands in -
            # no further crossing to walk, just a single segment from where it starts to
            # where it ends, both resolved the same precise way. Floored the same way as
            # every other "how far into this band" measurement in this function (see the
            # intruded-band loop in the deferred pass below): a small real thickness (e.g.
            # TM2_above's 1.5um) inside a huge, mostly-empty dielectric (e.g. 200um AIR)
            # would otherwise round down to a sub-pixel, invisible sliver - consistent with
            # every other element that represents a real span within one dielectric band.
            _, real_end = _resolve_real_position(dielectric_shapes, zhi(fill_layer))
            min_height = 0.15 * start_shape['screen_h']
            own_dielectric_top = max(real_end, own_top_y + min_height)
            intruded, truncated = [], False
        else:
            # reaches (or exceeds) the dielectric it starts in - draw a full connector up to
            # that dielectric's own top edge, then walk whatever's above it exactly like a
            # metal's own crossing does
            own_dielectric_top = start_dielectric_top
            start_idx = dielectric_shapes.index(start_shape)
            intruded, truncated = _find_intruded_dielectrics(
                dielectric_shapes[start_idx + 1:], zlo(fill_layer), zhi(fill_layer), zhi(start_dielectric))

        if not intruded and not truncated and own_dielectric_top <= own_top_y:
            # nothing to show - fill_layer's real span is degenerate/empty at this
            # precision (shouldn't normally happen for an "extends_beyond"-classified layer,
            # but stay defensive rather than draw a backwards or zero-height box)
            continue

        has_conflict = _fill_layer_conflicts_with_metal(fill_layer, target_metal, metals_list, visible_layers)
        if has_conflict:
            fill_overlay_color = CONFLICT_FILL_COLOR
            fill_pen = CONFLICT_PEN
        else:
            # solid, same as the fill layer's own normal box style elsewhere in this
            # function (e.g. TM2_sides) - not a separate translucent/dashed overlay style;
            # one continuous, uniformly-styled box, same convention as a metal's own
            # extension (see the deferred pass below for how the seam-free join works)
            fill_overlay_color = DIELECTRIC_VIA_COLOR
            fill_pen = penBlack

        if intruded or truncated:
            # genuinely crosses out of the dielectric it starts in - same "how far past
            # this boundary" meaning as the metal's own label, shown in red (drawn in the
            # deferred pass below, based on this same intruded/truncated test)
            fill_dz = zhi(start_dielectric) - zhi(fill_layer)
            if fill_dz > 10:
                fill_heightstring = format_um(fill_dz, 1)
            else:
                fill_heightstring = format_um(fill_dz)
        else:
            # doesn't cross anything - "clearance to the containing dielectric's own top"
            # would just be however much of that dielectric happens to be left (e.g.
            # ~197µm of empty AIR above a 1.5µm passivation layer) - true, but not a
            # meaningful crossing signal, so show the fill layer's own real thickness
            # instead, a plain informational number either way (gray, not red - nothing
            # to flag here, see the deferred pass below)
            fill_heightstring = format_um(zhi(fill_layer) - zlo(fill_layer))
        fill_label = f"{fill_layer.name}: {fill_heightstring}"

        # placeholder rect at the anchor point - the shared deferred drawing loop below
        # grows it via .united() to the overlay's actual drawn extent once that's known,
        # same as metal_entry does for a metal's own crossing
        interactive_entries.append({
            "kind": "layer",
            "key": fill_layer.name,
            "rect": QRectF(fill_via_x, flipy(own_top_y), fill_via_w, 0).normalized(),
            "ref": fill_layer,
            "tooltip": _build_layer_tooltip(fill_layer),
            "chiplet_id": entry_chiplet_id(fill_layer),
        })
        fill_entry = interactive_entries[-1]

        # omit_bottom_border=False: unlike a metal's own extension, a fill layer has no
        # base box already drawn beneath it in the main loop above (see the pending_fill_layers
        # comment) - this is its entire visual representation, so it needs its own full border
        pending_intrusions.append((fill_via_x, fill_via_w, fill_overlay_color, fill_pen, own_top_y,
                                    own_dielectric_top, intruded, truncated, fill_entry, fill_label, None, False,
                                    None))

    # deferred extension pass: draw each queued item's "straddles the dielectric boundary"
    # extension now that every dielectric_shape above has a known screen position (screen_y/
    # screen_h, stashed earlier in this same loop). Deliberately run only after the main
    # per-dielectric loop above, once every dielectric's own drawRect() is already in
    # draw_calls, so each extension reliably paints on top instead of being covered by the
    # dielectric-above's own rectangle, drawn later in loop order. Purely additive - every
    # intruding metal's register_zmax was already registered into stored_z/stored_y above,
    # before z_to_y was built, so there's nothing left for this loop to register.
    for (xmetal, wmetal, fill_color, border_pen, own_top_y, own_dielectric_top,
         intruded, truncated, metal_entry, deferred_label,
         _register_zmax, omit_bottom_border, _metal_ref) in pending_intrusions:

        # final_top: where the extension's drawn top edge actually lands, walking through
        # however many dielectric bands above own_dielectric_top this item's real extent
        # reaches, floored for visibility (see _floored_walk()'s own docstring - the same
        # helper the register_zmax loop above uses, so a metal's own drawn position and
        # anything anchored to it always agree).
        final_top, _ = _floored_walk(own_dielectric_top, intruded)

        # one single rect, not a separate box per crossed dielectric band: drawing several
        # adjacent bordered rects would leave a visible seam line at every join, even with
        # identical fill/pen, since each one strokes its own edges. omit_bottom_border=True
        # (a metal's own extension, or a same_range companion's) additionally skips its own
        # bottom edge - that seam is already the top edge of the box drawn immediately below
        # it in the main loop above, so the two share one line instead of doubling it; a
        # fill layer's extension (omit_bottom_border=False) has no such base box beneath it
        # and needs its own complete, closed border.
        setBrush(fill_color)
        if omit_bottom_border:
            setPen(Qt.NoPen)
            drawRect(xmetal, flipy(own_top_y), wmetal, -(final_top - own_top_y))
            setPen(border_pen)
            y_bottom, y_top = flipy(own_top_y), flipy(final_top)
            drawLine(xmetal, y_bottom, xmetal, y_top)                    # left
            drawLine(xmetal + wmetal, y_bottom, xmetal + wmetal, y_top)  # right
            drawLine(xmetal, y_top, xmetal + wmetal, y_top)              # top
        else:
            setPen(border_pen)
            drawRect(xmetal, flipy(own_top_y), wmetal, -(final_top - own_top_y))
        overlay_rect = QRectF(xmetal, flipy(own_top_y), wmetal, -(final_top - own_top_y)).normalized()
        metal_entry["rect"] = metal_entry["rect"].united(overlay_rect)
        if not omit_bottom_border:
            lane_boxes.append((xmetal, own_top_y, wmetal, final_top - own_top_y))   # a fill layer in a via lane

        if deferred_label is not None:
            # drawn last (after the extension rect above), not alongside where it was
            # computed - this label is long enough to spill past the xmetal-60 left margin
            # into the extension's own rectangle, so it must paint on top of that fill
            # rather than under it (see the comment where deferred_label was built).
            # +5: same offset from own_top_y as every other "distance" label in this
            # function uses from its own box's top edge (e.g. the non-intruding case's
            # inline label, just above) - no separate offset invented for this one. red
            # only when actually crossing (intruded/truncated non-empty, same test the
            # fill-layer pre-pass above used to choose its own label text) - gray for a
            # fill layer's own plain thickness value (nothing to flag there); an intruding
            # metal's own label is always red here, since intruded/truncated is guaranteed
            # non-empty whenever this entry was queued at all
            setPen(penOverlap if (intruded or truncated) else penGray)
            drawTextAt(xmetal - 90, flipy(own_top_y + 5), deferred_label)

        if truncated:
            # metal.zmax reaches past even the topmost visible dielectric - nothing left to
            # draw into, so mark the cut instead of guessing a height: a few short open dash
            # ticks above the topmost drawn extent, echoing the chiplet sibling stub's "open
            # top = continues beyond view" convention used elsewhere in this function
            tick_y = flipy(final_top)
            cx = xmetal + wmetal / 2
            setPen(border_pen)
            for dx in (-12, 0, 12):
                drawLine(cx + dx, tick_y, cx + dx, tick_y - 8)

    # z_to_y was already built above (before fill layers were resolved) from the complete
    # stored_z/stored_y - nothing appends to either after that point, so it's still current
    # here; reused as-is for the sibling-chiplet stub and every via below, guarded the same
    # way (len(stored_z) > 2, i.e. z_to_y is not None) it always was.
    if z_to_y is not None:
        if sibling_chiplets:
            # visual reminder that another chiplet sits beside the one currently shown,
            # starting at their shared interface (the branch point dielectric's top) -
            # deliberately schematic: a short, empty, open-topped outline in the gutter
            # reserved above (xmax narrowed for this), not a to-scale/detailed rendering
            # of the sibling. Open top (no top line) reads as "truncated - continues
            # beyond view" rather than a small closed box that happens to be there. "+n"
            # (n = other sibling chiplets not currently shown) is the only content inside -
            # no interior geometry, matching the "not in detail" ask.
            STUB_HEIGHT = 56
            stub_x = xmax   # flush against the main column's right edge - reads as
                             # growing out of it, right at the shared boundary line
                             # already drawn there, rather than a disconnected box
            stub_y_bottom = flipy(z_to_y(zhi(active_chiplet.branch_point)))
            stub_y_top = stub_y_bottom - STUB_HEIGHT
            setPen(QPen(penGray.color(), 1, Qt.DashLine))
            setBrush(Qt.NoBrush)
            drawLine(stub_x, stub_y_bottom, stub_x, stub_y_top)                              # left
            drawLine(stub_x + STUB_WIDTH, stub_y_bottom, stub_x + STUB_WIDTH, stub_y_top)     # right
            drawLine(stub_x, stub_y_bottom, stub_x + STUB_WIDTH, stub_y_bottom)               # bottom
            # top edge deliberately omitted - see docstring above

            setPen(penGray)
            text_rect = QRect(int(stub_x), int(stub_y_top), int(STUB_WIDTH), int(STUB_HEIGHT / 2))
            draw_calls.append(("drawText", (text_rect, Qt.AlignCenter, f"+{len(sibling_chiplets)}")))

            # sketched (outline-only, no filled arrowhead) left/right chevrons hinting
            # at the Left/Right keyboard shortcut that steps through chiplets
            # (VectorWidget.keyPressEvent) - purely a discoverability nudge, not
            # clickable itself, so plain open "<"/">" strokes are enough; no need for
            # a filled/solid arrow that would suggest a button.
            setPen(QPen(penGray.color(), 1))
            chevron_cy = stub_y_bottom - 14   # bottom band, clear of the "+n" text above
            chevron_size = 5
            chevron_gap = 8
            left_cx = stub_x + STUB_WIDTH / 2 - chevron_gap
            right_cx = stub_x + STUB_WIDTH / 2 + chevron_gap
            drawLine(left_cx + chevron_size, chevron_cy - chevron_size, left_cx, chevron_cy)
            drawLine(left_cx, chevron_cy, left_cx + chevron_size, chevron_cy + chevron_size)
            drawLine(right_cx - chevron_size, chevron_cy - chevron_size, right_cx, chevron_cy)
            drawLine(right_cx, chevron_cy, right_cx - chevron_size, chevron_cy + chevron_size)

        # next we draw the vias, based on the screen position of metals that we have stored
        # via position alternates between 3 positions along x axis
        pos = 1
        w = (xmax - xmin) / 10

        for metal in metals_list.metals:
            # a Reference=<metal>-anchored dielectric-fill layer already drawn by the new
            # per-dielectric-loop mechanism above (see fill_layers_by_ref_metal/
            # handled_fill_layers) is excluded here - everything else (real vias, and any
            # dielectric-fill layer that mechanism left on the old path, e.g. LBE/
            # BACKSIDEGND) still renders exactly as before
            if metal.is_via or (metal.is_dielectric and metal not in handled_fill_layers):
                if visible_layers is not None and metal not in visible_layers:
                    continue
                if metal in row_dielectrics:
                    continue    # drawn in a metal's row

                material = materials_list.get_by_name(metal.material)
                label_suffix = via_label_suffix_fn(metal, material)

                setBrush(DIELECTRIC_VIA_COLOR if metal.is_dielectric else VIA_COLOR)

                y1 = z_to_y(zlo(metal))
                y2 = upper_y.get(zhi(metal), z_to_y(zhi(metal)))
                # a via/dielectric-fill layer whose z-span falls (even partially) inside a
                # large, otherwise-empty dielectric - e.g. a thin conformal passivation layer
                # poking into a 200um AIR region - interpolates to a near-invisible sliver:
                # that dielectric's own schematic box is a single fixed-height slot regardless
                # of its real thickness (same "big empty slot, tiny real feature" cause as the
                # intrusion-overlay visibility floor above), so a small fraction of it is a
                # small fraction of an already-small pixel budget. Floor at the same 3px
                # minimum already used for zero-extrusion "sheet" metals elsewhere in this
                # function - anchored at y1 (its start), which is unaffected and often exactly
                # correct (e.g. matches a Reference-anchored metal's own real edge), so only
                # the far edge grows when needed.
                h = max(abs(y2 - y1), 3)

                if pos == 1:
                    xvia = (xmax + xmin) / 2 - 4 * w / 2
                    pos = 2
                elif pos == 2:
                    xvia = (xmax + xmin) / 2 - w / 2
                    pos = 3
                else:
                    xvia = (xmax + xmin) / 2 + w
                    pos = 1

                setPen(penBlack)
                drawRect(xvia, flipy(y1), w, -h)
                interactive_entries.append({
                    "kind": "layer",
                    "key": metal.name,
                    "rect": QRectF(xvia, flipy(y1), w, -h).normalized(),
                    "ref": metal,
                    "tooltip": _build_layer_tooltip(metal),
                    "chiplet_id": entry_chiplet_id(metal),
                })
                lane_boxes.append((xvia, float(y1), w, float(h)))
                via_labels.append((xvia, float(y1 + max(h - VIA_LABEL_TOP_OFFSET, 5)), w,
                                   f"{metal.name} ({stackup_reader.layer_text(metal.layernum)})" + label_suffix, metal.name))

    # Labels, last: a via label may run past its box into free space, but not into a metal row or another
    # box; a row label keeps clear of the boxes that pass its row. What is cut here is in the hover tooltip.
    # Text widths are estimates from the character count (no QFontMetrics, see name_width above).
    def text_width(text):
        return len(text) * LABEL_CHAR_WIDTH

    def fit_text(text, available):
        max_chars = int(available / LABEL_CHAR_WIDTH)
        return text if len(text) <= max_chars else text[:max(1, max_chars - 1)] + "…"

    def overlaps(a0, a1, b0, b1, tol=1.0):
        return a0 < b1 - tol and b0 < a1 - tol

    for xvia, baseline, wvia, text, short in via_labels:
        right = xvia + 5 + text_width(text)
        blocked = False
        if right > xvia + wvia:
            # the part of the label right of the box, one text height above the baseline
            for (rx, ry, rw, rh, _, _, _) in row_labels:
                if overlaps(xvia + wvia, right, rx, rx + rw) and overlaps(baseline, baseline + 12, ry, ry + rh):
                    blocked = True
            for (bx, by, bw, bh) in lane_boxes:
                if bx > xvia and overlaps(xvia + wvia, right, bx, bx + bw) and overlaps(baseline, baseline + 12, by, by + bh):
                    blocked = True
        if blocked:
            text = short if text_width(short) <= wvia - 8 else fit_text(short, wvia - 8)
        setPen(penBlack)
        drawTextAt(xvia + 5, flipy(baseline), text)

    for xmetal, ymetal, wmetal, text_h, name_string, short, label_string in row_labels:
        # boxes that pass this row's text band, left to right
        passing = sorted((bx, bx + bw) for (bx, by, bw, bh) in lane_boxes
                         if overlaps(ymetal, ymetal + text_h, by, by + bh, tol=2.0)
                         and overlaps(xmetal, xmetal + wmetal, bx, bx + bw))

        def clear(a0, a1):
            return not any(overlaps(a0 - 2, a1 + 2, b0, b1) for b0, b1 in passing)

        x0 = xmetal + 10
        limit = xmetal + wmetal - 5
        name_x, name_text = x0, name_string
        if passing and not clear(x0, x0 + text_width(name_string)):
            placed = False
            texts = [name_string] if short == name_string else [name_string, short]
            if clear(x0, x0 + text_width(short)):
                name_text, placed = short, True          # without the layer number it ends before the box
            if not placed:
                for _, box_right in passing:             # right of a box, whole
                    start = box_right + 5
                    for candidate in texts:
                        if start + text_width(candidate) <= limit and clear(start, start + text_width(candidate)):
                            name_x, name_text, placed = start, candidate, True
                            break
                    if placed:
                        break
            if not placed:
                before = passing[0][0] - 4 - x0
                after_start = passing[-1][1] + 5
                if before >= 4 * LABEL_CHAR_WIDTH:        # shortened, before the first box
                    name_text = fit_text(short, before)
                elif limit - after_start >= 3 * LABEL_CHAR_WIDTH:    # shortened, right of the last box
                    name_x, name_text = after_start, fit_text(short, limit - after_start)
        setPen(penBlack)
        drawText_left(name_x, flipy(ymetal), wmetal - (name_x - x0), text_h, name_string if name_x == x0 and name_text == name_string else name_text,
                      clip=(name_x == x0 and name_text == name_string))
        if label_string:
            right = xmetal + wmetal - 10
            label_w = text_width(label_string)
            name_end = name_x + text_width(name_text)
            setPen(penGray)
            if not passing or clear(right - label_w, right):
                if not passing or right - label_w > name_end + 6:
                    drawText_right(xmetal, flipy(ymetal), wmetal - 10, text_h, label_string)
            else:
                # left of the box it would lie under, if there is room after the name; else left out
                for box_left, _ in reversed(passing):
                    end = box_left - 5
                    if end < right and end - label_w > name_end + 6 and clear(end - label_w, end):
                        drawText_right(xmetal, flipy(ymetal), end - xmetal, text_h, label_string)
                        break

    return draw_calls, interactive_entries


def compute_topology_overview_layout(dielectrics_list, materials_list, width, height,
                                      dielectric_color_fn, dielectric_label_fn):
    """Pure layout computation for the "topology overview" sketch: the shared/interposer
    dielectrics drawn as one full-width slab stack, with each detected chiplet's own
    dielectrics drawn as an equal-width column placed side by side on top of it - a
    NOT-to-GDS-scale sketch of "small chiplets sitting side by side on a shared dielectric
    base". Deliberately limited to dielectric blocks only (no metal/via boxes, no
    z-interpolation) - see compute_stackup_layout() for that fuller, more fragile rendering
    this is a simplified sibling of, not a variant of.

    Only meaningful for a stackup with 2+ detected chiplets (dielectrics_list.chiplet_groups.
    chiplets) - returns ([], []) otherwise, so a caller that forgets to gate on chiplet count
    gets an empty scene rather than a crash. Real gating is in the UI (see VectorWidget.
    set_topology_mode() / StackupPreviewWindow's topology toggle, which only becomes visible
    at the same 2+ chiplets threshold ChipletSwitcher already uses).

    Returns (draw_calls, interactive_entries) - same contract as compute_stackup_layout()/
    render_stackup_layout(), so this is a drop-in alternative source of draw_calls for
    StackupBackgroundItem, and interactive_entries follow the same {"kind": "dielectric",
    "key", "rect", "ref", "tooltip", "chiplet_id"} shape (kind is always "dielectric" here -
    there is no "layer" kind in this mode) so InteractiveRegionItem/VectorWidget's existing
    click/hover/selection machinery works unchanged.
    """
    chiplet_groups = getattr(dielectrics_list, "chiplet_groups", None)
    if chiplet_groups is None or len(chiplet_groups.chiplets) < 2:
        return [], []

    draw_calls = []
    interactive_entries = []

    # same draw-call-recorder-closure pattern as compute_stackup_layout() (setPen/setBrush/
    # drawRect/drawLine/flipy), duplicated locally rather than factored into a shared helper -
    # keeps compute_stackup_layout() completely untouched, zero regression risk there
    def flipy(y):
        return height - y

    def setPen(pen):
        draw_calls.append(("setPen", (pen,)))

    def setBrush(brush):
        draw_calls.append(("setBrush", (brush,)))

    def drawRect(x, y, w, h):
        draw_calls.append(("drawRect", (x, y, w, h)))

    def drawLine(x1, y1, x2, y2):
        draw_calls.append(("drawLine", (x1, y1, x2, y2)))

    def drawText_center(x, y, w, h, text):
        rect = QRect(int(x), int(y - h), int(w), int(h))
        draw_calls.append(("drawText", (rect, Qt.AlignVCenter | Qt.AlignHCenter, text)))

    penBlack = QPen(Qt.black, 1)
    penDivider = QPen(QColor(134, 132, 130), 1, Qt.DashLine)

    def dielectric_color(dielectric):
        material = materials_list.get_by_name(dielectric.material)
        return dielectric_color_fn(material) if material is not None else INVALID_MATERIAL_COLOR

    # purely cosmetic pseudo-3D extrusion: a right-side face (darker shade) on every slab,
    # and a top face (lighter shade) only on the topmost slab of each "tower" (an
    # interposer stack or one chiplet column) - a top face on every slab would just get
    # overdrawn by the slab stacked directly above it, since there's no gap there to show
    # it in; the right-side face has no such conflict since nothing else is drawn to the
    # right of a slab within its own tower. DEPTH is in pixels, not model units - purely a
    # fixed visual bevel size regardless of zoom/window size.
    DEPTH = 6

    def draw_side_face(x, y, w, h, color):
        top, bottom = (y, y + h) if h >= 0 else (y + h, y)
        right = x + w
        face = QPolygonF([
            QPointF(right, top), QPointF(right, bottom),
            QPointF(right + DEPTH, bottom - DEPTH), QPointF(right + DEPTH, top - DEPTH),
        ])
        setPen(penBlack)
        setBrush(QBrush(color.darker(130)))
        draw_calls.append(("drawPolygon", (face,)))

    def draw_top_face(x, y, w, h, color):
        top = y if h >= 0 else y + h
        face = QPolygonF([
            QPointF(x, top), QPointF(x + w, top),
            QPointF(x + w + DEPTH, top - DEPTH), QPointF(x + DEPTH, top - DEPTH),
        ])
        setPen(penBlack)
        setBrush(QBrush(color.lighter(130)))
        draw_calls.append(("drawPolygon", (face,)))

    interposer = sorted(chiplet_groups.interposer_dielectrics, key=lambda d: d.zmin)
    chiplets = chiplet_groups.chiplets

    xmin = width * 0.02
    xmax = width * 0.98 - DEPTH  # leave room for the side-face extrusion on the right edge
    w_total = xmax - xmin
    n_chiplets = len(chiplets)
    gutter = width * 0.035  # a bit more breathing room between chiplets on the carrier
    col_w = (w_total - gutter * (n_chiplets - 1)) / n_chiplets

    # HEADER_HEIGHT is reserved *above* ymax for the chiplet column header labels (drawn
    # below), not squeezed into the top margin - the header band needs real budget of its
    # own, or it clips against the scene's own top edge (y=0) at typical preview window
    # heights, since the margin alone is only ~2.5% of height. DEPTH is reserved on top of
    # that so each column's top-face extrusion has room too, above the columns but below
    # the header text (see the header draw call below, shifted up by DEPTH to clear it).
    HEADER_HEIGHT = 20
    ymin = height * 0.025
    ymax = height * 0.975 - HEADER_HEIGHT - DEPTH

    # schematic sizing: unlike compute_stackup_layout()'s "1 part per metal level" rule
    # (parts = max(1, metals_count)), no metals are drawn here at all, so every dielectric
    # simply gets 1 part
    base_parts = max(1, len(interposer))
    chiplet_parts = max(1, max(len(chiplet.dielectrics) for chiplet in chiplets))
    total_parts = base_parts + chiplet_parts
    part_height = (ymax - ymin) / total_parts
    base_height = part_height * base_parts
    # every chiplet's column gets the SAME total height (driven by whichever chiplet has the
    # most dielectrics), so all columns reach the same top y and visually "sit side by side" -
    # a chiplet with fewer dielectrics gets a few taller slabs instead of a shorter column
    column_height = part_height * chiplet_parts

    # draw interposer slabs bottom-up, full width - every slab gets a side-face extrusion,
    # but only the topmost one also gets a top face (a lower slab's "top" is immediately
    # covered by the slab stacked on it, so there's no gap there to show one in)
    y = ymin
    for i, dielectric in enumerate(interposer):
        color = dielectric_color(dielectric)
        draw_side_face(xmin, flipy(y), w_total, -part_height, color)
        setPen(penBlack)
        setBrush(color)
        drawRect(xmin, flipy(y), w_total, -part_height)
        if i == len(interposer) - 1:
            draw_top_face(xmin, flipy(y), w_total, -part_height, color)
        interactive_entries.append({
            "kind": "dielectric",
            "key": dielectric.name,
            "rect": QRectF(xmin, flipy(y), w_total, -part_height).normalized(),
            "ref": dielectric,
            "tooltip": _build_dielectric_tooltip(dielectric),
            "chiplet_id": None,
        })
        drawText_center(xmin + 5, flipy(y), w_total - 10, part_height, dielectric.name)
        y += part_height

    setPen(penDivider)
    drawLine(xmin, flipy(y), xmax, flipy(y))

    # draw each chiplet's column, side by side, starting where the interposer stack ends
    for i, chiplet in enumerate(chiplets):
        x = xmin + i * (col_w + gutter)
        chip_dielectrics = sorted(chiplet.dielectrics, key=lambda d: d.zmin)
        col_part_height = column_height / len(chip_dielectrics)

        setPen(penBlack)
        # shifted up by DEPTH so the topmost slab's top-face extrusion (drawn below)
        # doesn't overlap the label text
        drawText_center(x, flipy(y + column_height) - DEPTH, col_w, HEADER_HEIGHT, chiplet.id)

        cy = y
        for j, dielectric in enumerate(chip_dielectrics):
            color = dielectric_color(dielectric)
            draw_side_face(x, flipy(cy), col_w, -col_part_height, color)
            setPen(penBlack)
            setBrush(color)
            drawRect(x, flipy(cy), col_w, -col_part_height)
            if j == len(chip_dielectrics) - 1:
                draw_top_face(x, flipy(cy), col_w, -col_part_height, color)
            interactive_entries.append({
                "kind": "dielectric",
                "key": dielectric.name,
                "rect": QRectF(x, flipy(cy), col_w, -col_part_height).normalized(),
                "ref": dielectric,
                "tooltip": _build_dielectric_tooltip(dielectric),
                "chiplet_id": chiplet.id,
            })
            # narrow columns have no room for the wide slab's left-name/right-material
            # two-sided label - centered name only, material stays available via tooltip
            drawText_center(x + 2, flipy(cy), col_w - 4, col_part_height, dielectric.name)
            cy += col_part_height

    return draw_calls, interactive_entries


def render_stackup_layout(draw_calls, painter, width, height):
    """Replays draw_calls (from compute_stackup_layout()) onto painter - the exact
    same QPainter calls the previous paintEvent()-based VectorWidget made directly."""
    painter.fillRect(QRectF(0, 0, width, height), Qt.white)
    painter.setRenderHint(QPainter.Antialiasing)
    for method_name, args in draw_calls:
        getattr(painter, method_name)(*args)


class StackupBackgroundItem(QGraphicsItem):
    """Renders the stackup cross-section preview's static visuals (dielectric slabs,
    metal/via boxes, labels, connector lines) by replaying draw_calls captured by
    compute_stackup_layout(). Kept separate from InteractiveRegionItem so hover/
    selection support never has to re-derive any of that layout math.
    """

    def __init__(self, draw_calls, width, height):
        super().__init__()
        self._draw_calls = draw_calls
        self._width = width
        self._height = height
        self.setZValue(-1)  # stay behind the interactive overlay items

    def boundingRect(self):
        return QRectF(0, 0, self._width, self._height)

    def paint(self, painter, option, widget=None):
        render_stackup_layout(self._draw_calls, painter, self._width, self._height)


class InteractiveRegionItem(QGraphicsRectItem):
    """Transparent overlay for one dielectric slab / metal / via box: gives it a
    click-triggered info flyout and native click-to-select highlighting, without
    StackupBackgroundItem's rendering having to know anything about interactivity.

    The info flyout is shown explicitly from mousePressEvent() (QToolTip.showText()),
    not via setToolTip() - setToolTip() would make Qt show it automatically on mere
    hover, which is deliberately not wanted here: the flyout should only appear when
    a shape is actually clicked.
    """

    _HIGHLIGHT_PEN = QPen(QColor(255, 140, 0), 3)
    # a dielectric whose resolved z-range overlaps another same-scope dielectric (see
    # dielectric_layers_list.find_z_overlap_pairs()) - distinct red/dashed vs. the orange/
    # solid selection highlight so both are visually distinguishable if a slab is both
    # selected and overlapping at once. Always drawn (not just on hover/click), unlike the
    # selection highlight - this needs to be visible without the user doing anything, since
    # it's the primary, contextual signal for what would otherwise only be a status-bar line
    _OVERLAP_PEN = QPen(QColor(220, 0, 0), 2, Qt.DashLine)

    def __init__(self, rect, kind, key, ref, tooltip, chiplet_id=None, has_overlap=False):
        super().__init__(rect)
        self.setPen(Qt.NoPen)
        self.setBrush(Qt.NoBrush)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.info_text = tooltip
        self.kind = kind          # "dielectric" or "layer"
        self.key = key            # element Name, matching row_elements lookup in the editor
        self.ref = ref            # dielectric_layer or metal_layer instance
        # None (interposer) or the active chiplet's id - only used to build VectorWidget's
        # _item_lookup compound key (see _rebuild_scene()), not part of the external
        # elementSelected/select_element(kind, name) contract, which stays plain-name
        self.chiplet_id = chiplet_id
        self.has_overlap = has_overlap

    def paint(self, painter, option, widget=None):
        # unselected/non-overlapping: draw nothing, StackupBackgroundItem already drew the
        # real colors/labels underneath.
        if self.has_overlap:
            painter.setPen(self._OVERLAP_PEN)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.rect())
        # Selected: a highlight outline instead of Qt's default dashed selection rectangle,
        # which would look wrong here - drawn last/on top so it stays visually dominant.
        if self.isSelected():
            painter.setPen(self._HIGHLIGHT_PEN)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.rect())

    def mousePressEvent(self, event):
        super().mousePressEvent(event)  # keeps native click-to-select behavior
        if self.info_text:
            QToolTip.showText(event.screenPos(), self.info_text)


class VectorWidget(QGraphicsView):
    """This widget draws the stackup preview, and supports hovering a shape for a
    tooltip and clicking a shape to select it (see elementSelected/select_element).

    The color/label logic for dielectrics and metals is injected as callables
    instead of being hardcoded here, so a host application can customize it
    (e.g. a permittivity-based preview vs. a thermal-conductivity-based one):

        dielectric_color_fn(material) -> QColor
        dielectric_label_fn(dielectric, material) -> str
        metal_label_fn(metal, material, is_sheet) -> str
        via_label_suffix_fn(metal, material) -> str
    """

    # emitted when a shape is clicked/selected in the preview: (kind, key), where
    # kind is "dielectric" or "layer" and key is the element's Name
    elementSelected = Signal(str, str)

    def __init__(self, materials_list, dielectrics_list, metals_list,
                 dielectric_color_fn, dielectric_label_fn,
                 metal_label_fn, via_label_suffix_fn):
        super().__init__()
        self.materials_list = materials_list
        self.dielectrics_list = dielectrics_list
        self.metals_list = metals_list
        self.dielectric_color_fn = dielectric_color_fn
        self.dielectric_label_fn = dielectric_label_fn
        self.metal_label_fn = metal_label_fn
        self.via_label_suffix_fn = via_label_suffix_fn

        self.setRenderHint(QPainter.Antialiasing)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        # StrongFocus (not the QGraphicsView default of NoFocus/ClickFocus ambiguity
        # across styles) so a click into the view reliably grabs keyboard focus - needed
        # for keyPressEvent()'s Left/Right chiplet-switching below to ever fire
        self.setFocusPolicy(Qt.StrongFocus)

        self._item_lookup = {}         # (kind, chiplet_id, key) -> InteractiveRegionItem
        self._item_by_kind_name = {}   # (kind, key) -> InteractiveRegionItem, for select_element()
        # which chiplet to show, for a stackup with more than one detected (see
        # compute_stackup_layout()'s active_chiplet_id) - None means "let
        # compute_stackup_layout() pick the first one", not "no chiplets"; irrelevant
        # (ignored) for an ordinary, non-chiplet stackup
        self._active_chiplet_id = None
        # True shows the simplified "topology overview" sketch (compute_topology_overview_
        # layout()) instead of the normal detailed cross-section (compute_stackup_layout())
        # - see set_topology_mode()
        self._topology_mode = False
        # True only while _rebuild_scene() is restoring a previous selection
        # programmatically (see below) - distinguishes that from a genuine user click, so
        # _on_scene_selection_changed()'s "clicking a chiplet in topology mode switches to
        # it" behavior doesn't misfire just because a chiplet-owned item happened to carry
        # its selection over into a freshly-entered topology view
        self._restoring_selection = False
        # True while the drawing no longer matches the data being edited (e.g. the
        # Stackup Editor's file is invalid and the last good drawing is kept) - see
        # set_stale()/drawForeground()
        self._stale = False
        # set via set_chiplet_switcher() by whoever constructs this widget, once its
        # own ChipletSwitcher exists too - lets Left/Right (see keyPressEvent below)
        # drive the same single source of truth (the switcher's combo index) as
        # clicking the combo directly does, instead of a second, separately-tracked
        # "current chiplet" that could drift out of sync with the combo's own display
        self._chiplet_switcher = None
        scene = QGraphicsScene(self)
        self.setScene(scene)
        scene.selectionChanged.connect(self._on_scene_selection_changed)

        self._rebuild_scene()

    def refresh(self, materials_list, dielectrics_list, metals_list):
        """Replaces the stackup data and rebuilds the scene - the refresh entry point
        used by the editor every time the underlying XML changes (replaces the old
        "mutate materials_list/dielectrics_list/metals_list then call .update()"
        pattern, since there's no per-shape geometry to mutate in place anymore).
        """
        self.materials_list = materials_list
        self.dielectrics_list = dielectrics_list
        self.metals_list = metals_list
        self._rebuild_scene()

    def set_active_chiplet(self, chiplet_id):
        """Switches which chiplet is shown (called by a ChipletSwitcher combo box) and
        rebuilds the scene. A no-op-safe call on a stackup with 0 or 1 chiplets - it just
        gets ignored by compute_stackup_layout(), same as any other chiplet_id would be
        for such a file.
        """
        self._active_chiplet_id = chiplet_id
        self._rebuild_scene()

    def set_chiplet_switcher(self, chiplet_switcher):
        """Links this widget to its ChipletSwitcher combo box, so Left/Right (see
        keyPressEvent()) can step it - called once by whichever window constructs both
        (see StackupEditorWindow), right after building the switcher itself with this
        widget's set_active_chiplet as its callback.
        """
        self._chiplet_switcher = chiplet_switcher

    def set_topology_mode(self, enabled):
        """Switches between the normal cross-section preview and the "topology overview"
        sketch (see compute_topology_overview_layout()) and rebuilds the scene - called by
        ChipletSwitcher when its "Topology Overview" entry (always item 0) is selected/
        deselected.
        """
        self._topology_mode = bool(enabled)
        self._rebuild_scene()

    def set_stale(self, stale):
        """Marks the drawing as out of date (True) or current (False). A stale
        drawing stays visible but is dimmed and struck through by a thin red
        diagonal line, so it isn't mistaken for the current state - used by the
        Stackup Editor while its file is invalid and only the last good drawing
        can be shown.
        """
        stale = bool(stale)
        if stale != self._stale:
            self._stale = stale
            self.viewport().update()

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        if not self._stale:
            return
        # drawn here rather than as a scene item: _rebuild_scene() clears the
        # scene on every resize/chiplet switch, the view's foreground survives it.
        # Viewport coordinates, so the line always spans the whole visible pane.
        painter.save()
        painter.resetTransform()
        viewport_rect = self.viewport().rect()
        painter.fillRect(viewport_rect, QColor(255, 255, 255, 120))
        pen = QPen(QColor(210, 0, 0))
        pen.setWidthF(2)
        painter.setPen(pen)
        painter.drawLine(QPointF(viewport_rect.left(), viewport_rect.bottom()),
                         QPointF(viewport_rect.right(), viewport_rect.top()))
        painter.restore()

    def keyPressEvent(self, event):
        if self._chiplet_switcher is not None and event.key() in (Qt.Key_Left, Qt.Key_Right):
            # steps through the switcher's combo - "Topology Overview" plus every real
            # chiplet, in that order - as one unified list
            self._chiplet_switcher.step(-1 if event.key() == Qt.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def _rebuild_scene(self):
        # keep whatever was selected (by identity of (kind, chiplet_id, key), not by
        # item, since every item is recreated below) selected across the rebuild, so an
        # edit to the currently-selected layer doesn't make its preview highlight
        # vanish. Using the chiplet_id-qualified triple (not just (kind, key)) means a
        # selection made in one chiplet is deliberately NOT restored after switching to
        # a different chiplet - even if both happen to have a same-named element -
        # since re-selecting "the same name in a different, unrelated chiplet" would be
        # surprising, not helpful.
        previously_selected = self._selected_key()

        # compute_stackup_layout() is computed directly against the viewport's actual
        # pixel size (matching what the old paintEvent()-based widget did with
        # self.width()/self.height()), not a fixed logical canvas scaled to fit via
        # fitInView() - text is drawn at a plain, unscaled font size, and scaling a
        # smaller fixed canvas up/down to fit the actual (usually smaller) preview
        # window would have shrunk that text along with the boxes. Rebuilding the
        # layout on every resize (see resizeEvent below) costs a bit more than just
        # re-scaling a cached scene, but keeps text legible at any window size.
        width = max(self.viewport().width(), 1)
        height = max(self.viewport().height(), 1)

        scene = self.scene()
        scene.clear()
        self._item_lookup = {}
        self._item_by_kind_name = {}

        if self._topology_mode:
            draw_calls, interactive_entries = compute_topology_overview_layout(
                self.dielectrics_list, self.materials_list, width, height,
                self.dielectric_color_fn, self.dielectric_label_fn)
        else:
            draw_calls, interactive_entries = compute_stackup_layout(
                self.materials_list, self.dielectrics_list, self.metals_list,
                width, height,
                self.dielectric_color_fn, self.dielectric_label_fn,
                self.metal_label_fn, self.via_label_suffix_fn,
                active_chiplet_id=self._active_chiplet_id)

        scene.addItem(StackupBackgroundItem(draw_calls, width, height))

        for entry in interactive_entries:
            item = InteractiveRegionItem(entry["rect"], entry["kind"], entry["key"],
                                          entry["ref"], entry["tooltip"], entry["chiplet_id"],
                                          has_overlap=entry.get("has_overlap", False))
            scene.addItem(item)
            self._item_lookup[(entry["kind"], entry["chiplet_id"], entry["key"])] = item
            self._item_by_kind_name[(entry["kind"], entry["key"])] = item

        scene.setSceneRect(0, 0, width, height)

        if previously_selected is not None and previously_selected in self._item_lookup:
            self._restoring_selection = True
            try:
                self._item_lookup[previously_selected].setSelected(True)
            finally:
                self._restoring_selection = False

    def _selected_key(self):
        for triple, item in self._item_lookup.items():
            if item.isSelected():
                return triple
        return None

    def _on_scene_selection_changed(self):
        selected = self.scene().selectedItems()
        if not selected:
            # clicking empty background clears selection - dismiss any flyout left
            # showing from the previously-selected shape rather than stranding it
            QToolTip.hideText()
            return
        item = selected[0]
        kind, key, chiplet_id = item.kind, item.key, item.chiplet_id
        if self._restoring_selection:
            # _rebuild_scene() is merely restoring whatever was already selected before
            # the rebuild - not a fresh user click - so this must not re-fire
            # elementSelected: a listener like StackupEditorWindow._on_preview_element_
            # selected() switches the editor's active tab to Dielectrics/Layers on every
            # emission, which would otherwise happen after *any* unrelated edit anywhere
            # in the editor (e.g. adding a Variable) as long as some shape was ever
            # selected in the preview earlier - yanking the user back out of whichever
            # tab they're actually working in. Nor does it qualify for the topology-mode
            # click-switch behavior below, for the same reason.
            return
        if (self._topology_mode and chiplet_id is not None
                and self._chiplet_switcher is not None):
            # clicking a chiplet's own slab in the topology overview switches straight to
            # that chiplet's detail view (dropdown included), instead of just selecting it
            # in place (the _restoring_selection case above already excludes a
            # programmatic selection-carryover from triggering this - e.g. a chiplet-owned
            # item selected just before switching into topology mode, and also present
            # there, would otherwise immediately bounce back out of the topology view the
            # user just chose). Deferred via QTimer.singleShot(0, ...): this handler is running
            # from inside the very item/scene the switch is about to tear down (switching
            # mode rebuilds the scene), so acting immediately would touch already-deleted
            # Qt objects once control returns to InteractiveRegionItem.mouseReleaseEvent()'s
            # own remaining code. elementSelected still ends up emitted for cross-window
            # sync once the deferred re-select below runs, via the normal (non-topology)
            # path this same handler takes for that new selection.
            QTimer.singleShot(0, self._deferred_switch_to_chiplet(chiplet_id, kind, key))
            return
        self.elementSelected.emit(kind, key)

    def _deferred_switch_to_chiplet(self, chiplet_id, kind, key):
        """Returns a zero-arg callable for QTimer.singleShot(0, ...) (see
        _on_scene_selection_changed()): switches out of topology mode into chiplet_id's
        detail view via the ChipletSwitcher (so its combo reflects the change too), then
        re-selects the same (kind, key) element there, carrying the highlight across the
        mode switch. No-ops safely if this widget was destroyed (window closed) before the
        deferred call fires.
        """
        def run():
            if not shiboken6.isValid(self):
                return
            self._chiplet_switcher.set_current_chiplet(chiplet_id)
            self.select_element(kind, key)
        return run

    def select_element(self, kind, name):
        """Selects/highlights the shape for (kind, name) - kind is "dielectric" or
        "layer". Called by the editor when a table row is selected, to keep the
        preview in sync with the table (also reached from a cross-window click in the
        Layout Preview - see _forward_stackup_selection_to_layout_preview()'s reverse
        direction). A no-op if that shape is already the sole selection, so this
        doesn't bounce back into elementSelected/the editor's own selection-changed
        handling.

        The Dielectrics/Layers tables list every element in the file regardless of
        chiplet, so (kind, name) may refer to an element that belongs to a chiplet
        other than the one currently shown - in that case, switch to the chiplet that
        actually contains it first (via the attached ChipletSwitcher, so its combo box
        stays the single source of truth - see ChipletSwitcher.set_current_chiplet()),
        then select it there.
        """
        item = self._item_by_kind_name.get((kind, name))
        if item is None:
            owning_chiplet_id = self._find_owning_chiplet_id(kind, name)
            if owning_chiplet_id is not None and owning_chiplet_id != self._active_chiplet_id:
                if self._chiplet_switcher is not None:
                    self._chiplet_switcher.set_current_chiplet(owning_chiplet_id)
                else:
                    self.set_active_chiplet(owning_chiplet_id)
                item = self._item_by_kind_name.get((kind, name))
        if self.scene().selectedItems() == ([item] if item is not None else []):
            return
        self.scene().clearSelection()
        if item is not None:
            item.setSelected(True)

    def _find_owning_chiplet_id(self, kind, name):
        """Which chiplet's subtree (kind, name) belongs to, or None if it's an
        interposer element (always shown, no switch needed) or doesn't exist at all -
        used by select_element() to jump to the right chiplet before selecting.
        """
        chiplet_groups = getattr(self.dielectrics_list, "chiplet_groups", None)
        if chiplet_groups is None:
            return None
        attr = "dielectrics" if kind == "dielectric" else "layers"
        for chiplet in chiplet_groups.chiplets:
            if any(element.name == name for element in getattr(chiplet, attr)):
                return chiplet.id
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rebuild_scene()


class ChipletSwitcher(QWidget):
    """Combo box + "Chiplet N of M" label for picking which chiplet a Stackup Preview
    shows in detail, for a stackup where dielectric_layers_list.detect_chiplet_groups()
    found more than one chiplet sharing a common interposer base (see
    util_stackup_reader.py). "Topology Overview" (see compute_topology_overview_layout())
    is listed as the combo's first entry, alongside the real chiplets, rather than as a
    separate control - selecting it shows every chiplet at once instead of one in detail.
    Hidden entirely (never even shown) when there are 0 or 1 chiplet groups, since neither
    per-chiplet detail switching nor a topology overview is meaningful then.
    """

    TOPOLOGY_LABEL = "Topology Overview"
    # unique per-class sentinel (not a chiplet id, which is always a real dielectric name)
    # marking "Topology Overview is/was the selection" - see set_groups()
    _TOPOLOGY = object()

    def __init__(self, on_chiplet_changed, on_topology_changed):
        """Args:
            on_chiplet_changed (callable): called with a chiplet id (str) whenever a real
              chiplet is selected - wire this straight to a VectorWidget's
              set_active_chiplet().
            on_topology_changed (callable): called with True when "Topology Overview" is
              selected, and False whenever switching away from it to a real chiplet - wire
              this straight to a VectorWidget's set_topology_mode().
        """
        super().__init__()
        self._on_chiplet_changed = on_chiplet_changed
        self._on_topology_changed = on_topology_changed
        self._chiplet_ids = []  # real chiplet ids only - combo index 0 is always Topology
                                 # Overview, so combo index i>=1 maps to _chiplet_ids[i-1]

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel("")
        layout.addWidget(self.label)
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self._on_index_changed)
        layout.addWidget(self.combo, 1)
        self.setVisible(False)

    def set_groups(self, groups):
        """Call whenever the stackup is (re)loaded - groups is a stackup's
        dielectrics_list.chiplet_groups (may be None, or have zero/one chiplets, in which
        case this stays/becomes hidden and does nothing else).

        In the Stackup Editor this runs after every single edit (see _refresh_preview()),
        not just an actual file (re)load - so it keeps showing whichever selection was
        already active - a chiplet by id, or Topology Overview - if it's still valid in the
        new grouping, rather than always snapping back to the first chiplet and disorienting
        the user mid-edit. A genuinely fresh start (no previous selection at all - opening/
        creating a multi-chiplet file for the first time in this widget) instead leads with
        Topology Overview, so the viewer sees the whole picture before drilling into any one
        chiplet. Falls back to the first real chiplet (not Topology Overview) when the
        previously-active chiplet no longer exists (e.g. renamed/removed), or when Topology
        Overview was active but chiplets just dropped below 2 (no longer a meaningful choice
        - matches Topology Overview effectively "closing" the same way this whole combo
        already hides itself in that case).
        """
        chiplets = groups.chiplets if groups is not None else []
        new_ids = [chiplet.id for chiplet in chiplets]

        old_index = self.combo.currentIndex()
        if self._chiplet_ids and old_index == 0:
            previous = self._TOPOLOGY
        elif self._chiplet_ids and 1 <= old_index <= len(self._chiplet_ids):
            previous = self._chiplet_ids[old_index - 1]
        else:
            previous = None

        self._chiplet_ids = new_ids

        if previous is self._TOPOLOGY and len(self._chiplet_ids) >= 2:
            index = 0
        elif previous in self._chiplet_ids:
            index = self._chiplet_ids.index(previous) + 1
        elif previous is None and len(self._chiplet_ids) >= 2:
            # a genuinely fresh start (no previous selection at all - e.g. this file was
            # just opened/created) leads with Topology Overview, so the viewer sees the
            # whole multi-chiplet picture before drilling into any one chiplet's detail.
            # Deliberately distinct from the next branch below: a previous selection that
            # existed but became invalid mid-edit (e.g. the active chiplet was just
            # renamed/removed) still falls back to a real chiplet, not Topology Overview -
            # jumping to a whole different view mode as a side effect of an unrelated edit
            # would be more surprising than helpful there.
            index = 0
        else:
            index = 1 if self._chiplet_ids else 0

        # setCurrentIndex() is also kept inside the signals-blocked region (not just
        # clear()/addItems()) - whether it actually changes anything is unpredictable
        # (Qt only emits when the resulting index differs from whatever clear()/
        # addItems() already left it at), so relying on it to reach _on_index_changed()
        # would sometimes fire the update and sometimes silently not; the explicit calls
        # below every time this method runs are the one reliable path instead.
        self.combo.blockSignals(True)
        self.combo.clear()
        if self._chiplet_ids:
            self.combo.addItem(self.TOPOLOGY_LABEL)
            self.combo.addItems(self._chiplet_ids)
            self.combo.setCurrentIndex(index)
        self.combo.blockSignals(False)

        self.setVisible(len(chiplets) > 1)
        if chiplets:
            self._update_label(index, len(chiplets))
            self._fire(index)
        elif previous is self._TOPOLOGY:
            # no chiplets left at all (not just fewer than 2) - there's no real chiplet
            # entry left to fire _fire() with, but we still owe VectorWidget an explicit
            # exit from Topology Overview, or it would stay stuck showing a sketch for a
            # chiplet grouping that no longer exists
            self._on_topology_changed(False)

    def _on_index_changed(self, index):
        if index < 0 or index > len(self._chiplet_ids):
            return
        self._update_label(index, len(self._chiplet_ids))
        self._fire(index)

    def _fire(self, index):
        if index == 0:
            self._on_topology_changed(True)
        else:
            self._on_topology_changed(False)
            self._on_chiplet_changed(self._chiplet_ids[index - 1])

    def _update_label(self, index, total):
        if index == 0:
            self.label.setText(f"{self.TOPOLOGY_LABEL} ({total} chiplets):")
        else:
            self.label.setText(f"Chiplet {index} of {total}:")

    def step(self, direction):
        """Moves the combo box by one entry (Topology Overview counts as one), wrapping
        around at either end - called by VectorWidget.keyPressEvent() for Left(-1)/
        Right(+1). Goes through setCurrentIndex() (not a direct call to the on_*_changed
        callbacks), so this stays the single source of truth: the combo's own display
        always matches what's actually shown, however the switch was triggered. A no-op
        with 0-1 chiplets, same as the combo being hidden then.
        """
        if len(self._chiplet_ids) < 2:
            return
        total_items = len(self._chiplet_ids) + 1  # +1 for the Topology Overview entry
        new_index = (self.combo.currentIndex() + direction) % total_items
        self.combo.setCurrentIndex(new_index)

    def set_current_chiplet(self, chiplet_id):
        """Programmatically switches to a specific real chiplet by id (never to Topology
        Overview) - called by VectorWidget.select_element() when a selection made
        elsewhere (a table row, or a cross-window click from the Layout Preview) refers to
        an element that isn't part of the currently active chiplet, or is part of one while
        Topology Overview is active. Goes through setCurrentIndex(), same
        single-source-of-truth reasoning as step(). A no-op if chiplet_id isn't a currently
        known chiplet.
        """
        if chiplet_id not in self._chiplet_ids:
            return
        self.combo.setCurrentIndex(self._chiplet_ids.index(chiplet_id) + 1)
