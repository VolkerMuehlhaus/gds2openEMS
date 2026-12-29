# Stackup XML Format

This document describes the XML file format read by `util_stackup_reader.read_substrate()`.
It defines the process stackup used to build a 3D simulation model from GDSII: materials,
the dielectric stack, the drawn metal/via layers and their GDSII layer numbers, optional
derived (computed) layers, and optional thermal-conductivity tables.

Reference files in this repo: [`SG13G2_200um.xml`](../XML_stackup/legacy/SG13G2_200um.xml) (basic
stackup) and [`SG13G2_with_resistors_200um.xml`](../more_examples/resistors_sg13g2/SG13G2_with_resistors_200um.xml)
(adds resistor materials and derived-layer examples using `AND`/`OR`/`NOT`).

## Top-level structure

```xml
<?xml version="1.0" encoding="UTF-8" standalone="no" ?>
<Stackup schemaVersion="2.0">
  <Materials>
    ...
  </Materials>
  <ELayers LengthUnit="um">
    <Dielectrics>
      ...
    </Dielectrics>
    <Layers>
      ...
    </Layers>
    <DerivedLayers>       <!-- optional -->
      ...
    </DerivedLayers>
  </ELayers>
  <Tables>                 <!-- optional -->
    ...
  </Tables>
</Stackup>
```

`schemaVersion` doesn't change how the reader parses a file (no attribute's meaning branches
on it) — but `read_substrate()` does print a warning if a file declares a `schemaVersion`
newer than `util_stackup_reader.SUPPORTED_SCHEMA_VERSION` (currently `"4.0"`), since such a
file may use attributes this version of the reader doesn't know about yet.

`<Stackup Simulators="FDTD FEM_EM FEM_thermal">` (`schemaVersion="4.0"`) names the kinds of simulation a stackup is
made for: `FDTD` (openEMS), `FEM_EM` (FEM for EM models: Palace, Elmer) and `FEM_thermal` (FEM for thermal models).
If it doesn't name `FDTD`, `setupSimulation()` prints a warning and builds the model anyway.

## `<Materials>`

One `<Material>` element per material, referenced by name from `<Dielectric>` and `<Layer>`
elements later in the file.

> **Note:** `Density`, `ThermalConductivity`, and `ThermalConductivityTable` are **not used by
> S-parameter simulation**. They are only read when this XML file is used in a thermal
> simulation flow — leaving them at their defaults (or omitting them) has no effect on EM
> simulation results.

| Attribute                 | Required | Default | Description |
|----------------------------|----------|---------|--------------|
| `Name`                     | yes      | —       | Material name, referenced elsewhere as `Material="..."`. |
| `Type`                     | yes      | —       | `Conductor`, `Dielectric`, `Semiconductor`, or `Resistor`. |
| `Permittivity`              | no       | `1`     | Relative permittivity (εr). |
| `DielectricLossTangent`     | no       | `0`     | Loss tangent (tanδ). When nonzero, and `setupSimulation()` is given a simulation frequency range (`settings['fstart']`/`settings['fstop']`, or positional `fstart`/`fstop`), this material is automatically realized as a dispersive (frequency-dependent) wideband Debye material instead of a plain, frequency-independent one — see [Dielectric loss tangent / dispersive materials](#dielectric-loss-tangent--dispersive-materials) below. Without a frequency range, tanδ has no effect (same as before this feature existed). |
| `Conductivity`               | no       | `0`     | Conductivity in S/m. Used for `Conductor`/`Semiconductor` materials. |
| `Rs`                        | no       | `0`     | Sheet resistance in Ω/square. Used for `Resistor` materials (paired with a zero-thickness `Type="sheet"` layer). |
| `TC1`, `TC2`, `TNom`, `TMin`, `TMax` | no | — | Temperature coefficients of `Conductivity` or `Rs` (1/K, 1/K²) with the temperature of the given value and the valid range in °C, as in SPICE (`schemaVersion="4.0"`, stackup reader 1.12.0). `settings['temperature']` (°C) builds the model at that temperature, with a warning outside `TMin`..`TMax`; without it the values are used as they are. See "Temperature coefficients" in gds2palace's `XML_stackup_format.md`. |
| `Density`                   | no       | `1`     | Mass density, used by thermal simulation setup. |
| `ThermalConductivity`        | no       | `0`     | Constant thermal conductivity, used by thermal simulation setup. |
| `ThermalConductivityTable`   | no       | —       | Name of a `<Table>` (see [Tables](#tables-thermal-conductivity) below) to use instead of a constant value, for temperature-dependent conductivity. |
| `ThermalConductivity.xy`, `ThermalConductivity.z`, `ThermalConductivityTable.xy`, `ThermalConductivityTable.z` | no | — | Thermal conductivity per direction: lateral (x, y) and vertical (z), instead of the plain attributes for that direction (`schemaVersion="3.2"`, stackup reader 1.11.0). Read and checked like in gds2palace, so both readers accept the same files; openEMS doesn't use thermal values. See "Direction-dependent thermal conductivity" in gds2palace's `XML_stackup_format.md`. |
| `Color`                     | no       | —       | Hex RGB color (no `#`), used for 3D preview / GUI display. |

> **Built-in default `"AIR"`:** if the file has no `<Material Name="AIR">` entry, one is added
> automatically (`Type="Dielectric" Permittivity="1.0" DielectricLossTangent="0.0"
> Conductivity="0" Color="d0d0d0"` — the same values used across the example stackups in this
> repo), so `Material="AIR"` just works on a `<Dielectric>`/`<Layer>` without declaring it
> explicitly. Defining your own `<Material Name="AIR">` overrides this default.

```xml
<Materials>
  <Material Name="Metal1" Type="Conductor" Permittivity="1" DielectricLossTangent="0"
            Conductivity="21640000.0" Color="39bfff"/>
  <Material Name="SiO2" Type="Dielectric" Permittivity="4.1" DielectricLossTangent="0.0"
            Conductivity="0" Color="fffcad"/>
  <Material Name="Substrate" Type="Semiconductor" Permittivity="11.9" DielectricLossTangent="0"
            Conductivity="2.0" Color="01e0ff"/>
  <Material Name="RSIL" Type="Resistor" Rs="7" Color="d0d0d0"/>
</Materials>
```

### Dielectric loss tangent / dispersive materials

`DielectricLossTangent` is a single, frequency-independent number in the XML, as measured or
specified for the material (datasheets normally quote it this way too, without "measured at"
qualification). A real dielectric's loss is never actually frequency-independent — the
Kramers-Kronig relations require it to vary with frequency — so applying it as-is at every
simulated frequency is itself an approximation, just a much better one than the alternative of
ignoring it.

When `setupSimulation()` is given the simulation's frequency range (`settings['fstart']`/
`settings['fstop']`, or positional `fstart`/`fstop`), any material with
`DielectricLossTangent > 0` is automatically converted into a dispersive `CSPropDebyeMaterial`,
using a causal, multi-pole ("wideband" / Djordjevic-Sarkar-style) Debye fit
(`util_debye_fit.fit_wideband_debye()`) that reproduces the declared `Permittivity` and
`DielectricLossTangent` as closely as causality allows across `[fstart, fstop]`. This is the
standard model for exactly this situation (a single eps_r/tanδ datasheet value that needs to
become a causal broadband material) — a single-pole Debye model only matches the nominal
values at the one frequency it was fitted to and drifts away from them elsewhere in the band; a
Lorentz/Drude model (also available in CSXCAD, as `CSPropLorentzMaterial`) represents a
resonant response, which is physically the wrong mechanism for ordinary dielectric loss
(orientation-polarization relaxation, i.e. Debye).

For a very lossy material simulated across many decades, the fitted real permittivity will
show some roll-off with frequency rather than staying exactly at the nominal `Permittivity`
value — this is the same causality constraint, not a fitting defect, and is bigger the larger
`DielectricLossTangent` is and the wider `[fstart, fstop]` is.

No change to the XML file itself is needed to use this — existing `DielectricLossTangent`
values are picked up automatically. Without a frequency range passed to `setupSimulation()`,
behavior is unchanged from before this feature existed: tanδ has no effect, and a one-time
`NOTE:` is printed per affected material. See
[`more_examples/loss_tangent/`](../more_examples/loss_tangent/)
for a worked example comparing simulated results, with and without this feature, against the
closed-form textbook microstrip attenuation formula.

## `<ELayers>`

Container for the dielectric stack and drawn layers. `LengthUnit` sets the unit for all
`Thickness`/`Zmin`/`Zmax`/`Offset`/`Oversize` values in this section (typically `"um"`).

### `<Dielectrics>`

Defines the vertical dielectric stack, independent of GDSII — these layers exist everywhere
and are not drawn as polygons. Order in the file is **top to bottom**. Three ways to position
a `<Dielectric>`, in the order they take priority:

1. **Absolute** — both `Zmin` and `Zmax` given (no `Reference`).
2. **Reference-relative** — `Reference` given (see below).
3. **Implicit stacking** (the default/legacy behavior) — neither of the above: z-positions are
   computed automatically by stacking `Thickness` values from the top down
   (`calculate_zpositions()` walks the list in reverse).

| Attribute       | Required | Default | Description |
|-----------------|----------|---------|--------------|
| `Name`          | yes      | —       | Dielectric name. Must be unique across `<Dielectrics>`. |
| `Material`      | yes      | —       | References a `<Material>` by name. |
| `Thickness`     | yes*     | —       | Layer thickness. Used to auto-stack this dielectric relative to its neighbors, or (with `Reference`) to size it from the reference edge. |
| `Zmin`/`Zmax`   | no       | —       | Absolute z-position instead of `Thickness` (both required together); or, with `Reference` set, offsets from the reference edge (both optional there — see below). |
| `Reference`     | no       | —       | Name of another `<Dielectric>` to position this one relative to. |
| `ReferenceEdge` | no       | `Top`   | `Top` or `Bottom` (case-insensitive). Only meaningful with `Reference` set. |
| `Boundary`      | no       | —       | GDSII layer number that defines this dielectric's finite (x,y) extent in the model. Optional — omit for a dielectric that simply fills the whole simulation domain. |
| `Datatype` (on `<Layer>` and `<Operand>`), `BoundaryDatatype` | no | — | The GDS datatype a layer is read from (`schemaVersion="3.2"`, stackup reader 1.11.0), whatever datatype list `read_gds()` gets; two layers can then share one GDS layer number. See "Datatype" in gds2palace's `XML_stackup_format.md`. |
| `Priority`      | no       | `0`     | Where volumes overlap, the higher Priority keeps the overlap (`schemaVersion="3.2"`, stackup reader 1.11.0), also on `<Layer>`. Dielectrics among themselves, vias and conductors among themselves; metals always win over dielectrics. It sets the CSXCAD priority: with Priority 0 everywhere the values used before (`<Dielectric>` 10, via 50, conductor 200); a drawn dielectric layer gets 11 (before 200). Overlapping `<Dielectric>`s with the same Priority print a warning. See "Priority: overlapping volumes" in gds2palace's `XML_stackup_format.md`. |

\* `Thickness` is required unless `Zmin`/`Zmax` are both given (absolute mode), or `Zmax` is
given (`Reference` mode).

```xml
<Dielectrics>
  <Dielectric Name="AIR" Material="AIR" Thickness="200.0000" />
  <Dielectric Name="Passive" Material="Passive" Thickness="0.4000" />
  <Dielectric Name="SiO2" Material="SiO2" Thickness="15.7303" />
  <Dielectric Name="EPI" Material="EPI" Thickness="3.7500" />
  <Dielectric Name="Substrate" Material="Substrate" Thickness="180.0000" />
</Dielectrics>
```

With an explicit boundary layer instead of the full domain:

```xml
<Dielectric Name="Package" Material="MoldCompound" Thickness="500" Boundary="299"/>
```

The model script must read the boundary layers from the layout: give `read_gds()` the argument
`gds_boundary_layers=dielectrics_list.get_boundary_layers()`. The dielectric then takes the
bounding box of the shapes on that layer, without `margin`. If no shapes were read on the layer,
the dielectric gets the size of the whole model and a warning is printed (gds2openEMS 0.8.1 and
newer; before, `Boundary` had no effect). A chip of an assembly (a dielectric and what stands on it by
`Reference`) that is not in the layout at all is left out of the model instead, if another chip is in
its place.

#### Reference-relative positioning (Dielectrics)

Like `<Layer>`'s `Reference` (below), but Dielectrics keep `Thickness` as their primary size
instead of requiring both `Zmin`/`Zmax`: `Zmin` defaults to `0` (start right at the reference
edge — the common case) and `Zmax` defaults to `Zmin + Thickness`. Either can still be given
explicitly to override — e.g. a small designed gap before this dielectric starts.

```xml
<Dielectric Name="SiO2" Material="SiO2" Thickness="15.7303"
            Reference="EPI" ReferenceEdge="Top" />
<!-- equivalent to Zmin="0" Zmax="15.7303" offset from EPI's top edge -->
```

`Reference` on a Dielectric can only target another `<Dielectric>` — never a `<Layer>` (Layers
are resolved after Dielectrics, so the reverse would be a circular pipeline dependency).

**Implicit stacking, made explicit internally:** the reader auto-assigns an in-memory
`Reference` (to the nearest dielectric below it in file order that is *also* using implicit
stacking, `ReferenceEdge="Top"`) to every dielectric that has neither an explicit `Reference`
nor an absolute position — this is purely descriptive (it does not change the computed
z-position, and by default it is **not** written back into the XML file). It lets other code
treat every dielectric's positioning uniformly through `.reference`/`.reference_edge`, and lets
the Stackup Editor's Dielectrics tab show a live Reference-style relationship even for
old-style, purely `Thickness`-stacked files. The Stackup Editor offers, once per file per
editing session at Save time, to write these auto-assigned references into the XML — declining
leaves the file exactly as implicit as before (same resulting z-positions either way).

Note one legacy quirk this auto-assignment deliberately preserves: an absolute-position or
explicit-`Reference` dielectric sitting between two implicit ones is transparent to implicit
stacking — implicit dielectrics keep stacking against each other as if it weren't there, not
against its own `Zmax`. Mixing absolute/Reference dielectrics with implicit ones is uncommon;
if you rely on one sitting directly beneath an implicit dielectric, give that implicit
dielectric an explicit `Reference` instead of relying on file order.

### `<Layers>`

Drawn layers: metals, vias, sheet resistors, and dielectric "bricks" that are read from
specific GDSII layer numbers instead of being implied by the dielectric stack.

An optional `<Substrate Offset="..."/>` element shifts the z-position of every `<Layer>` by
a fixed amount (used e.g. to place the drawn stack on top of a backside/substrate region
that is itself modeled with negative z). A negative `Offset` shifts the layers down
(stackup reader 1.10.0 and newer; before, it was ignored).

| Attribute | Required | Default | Description |
|-----------|----------|---------|--------------|
| `Name`    | yes      | —       | Layer name, used for lookups (`getbylayername`) and in port definitions (`from_layername`/`to_layername` etc. elsewhere in the pipeline). Must be unique across `<Layers>`, and must not collide with a `<Dielectric>` name (see `Reference` below). |
| `Type`    | yes      | —       | `conductor`, `via`, `dielectric`, `sheet`, or `thermal` (see below). |
| `Material`| yes      | —       | References a `<Material>` by name, or the reserved keyword `"PEC"` (see below). |
| `Zmin`    | yes      | —       | Bottom z-position — absolute, or an offset from `Reference`'s edge if `Reference` is set (see below). |
| `Zmax`    | yes      | —       | Top z-position, same absolute-vs-offset rule as `Zmin`. Equal to `Zmin` forces `Type` to `sheet` regardless of the stated `Type`; the numbers are compared, so `Zmin="0.4" Zmax="0.40"` is a sheet too (stackup reader 1.10.0 and newer). A `thermal` layer is the exception: it stops with an error. |
| `Layer`   | yes      | —       | GDSII layer number. Also used as the target layer number for a [derived layer](#derivedlayers-boolean-operations-on-layers), in which case its geometry does not need to exist directly in the GDSII file. |
| `Reference` | no     | —       | Name of another `<Dielectric>` or `<Layer>` to position this layer relative to. When set, `Zmin`/`Zmax` are reinterpreted as offsets from the resolved reference edge instead of absolute z (positive = up). Dielectric and Layer names share one namespace for this lookup, so a name must not exist as both. |
| `ReferenceEdge` | no | `Top`   | `Top` or `Bottom` (case-insensitive). Only meaningful with `Reference` set. For a `<Dielectric>` target: its top/bottom z. For a `<Layer>` target: its `Zmax`/`Zmin`. |

Layer `Type` meanings:
- **`conductor`** — a normal metal layer with thickness (`Zmax > Zmin`).
- **`via`** — a vertical connection between two conductor layers; eligible for via-array
  merging (`merge_polygon_size` in `read_gds()`).
- **`dielectric`** — a drawn (GDSII-sourced) dielectric region, as opposed to the implicit
  stack in `<Dielectrics>`.
- **`sheet`** — zero-thickness layer (`Zmin == Zmax`), typically paired with a `Resistor`
  material for sheet-resistance elements.
- **`thermal`** — a layer for thermal models only (`schemaVersion="4.0"`, stackup reader 1.12.0), for example a
  thin film resistor's body that takes a heat source in gds2palace's Elmer thermal models, while the same GDS layer is
  a resistive sheet for EM. openEMS models always leave it out: `read_substrate()` doesn't return it in `metals_list`,
  so it is neither read from the GDSII file nor built, also where shapes are drawn. The Stackup Editor shows it. It
  is read and checked like in gds2palace, so both readers accept the same files; see "Thermal-only layers" in
  gds2palace's `XML_stackup_format.md`.

> **Reserved keyword `Material="PEC"`:** valid on a `conductor`, `via`, or `sheet` layer with no
> matching `<Material>` entry at all — it bypasses the `<Materials>` list entirely and is
> modeled as a literal ideal conductor (`CSX.AddMetal(...)`), for the polygon/volume itself in
> all three cases — openEMS is FDTD, so unlike an FEM solver it has no "domain vs. boundary"
> distinction that would make a PEC via any less exact than a PEC sheet or metal.

```xml
<Layers>
  <Substrate Offset="183.75"/>
  <Layer Name="Metal1" Type="conductor" Zmin="1.0400" Zmax="1.4600" Material="Metal1" Layer="8" />
  <Layer Name="Via1"   Type="via"       Zmin="1.4600" Zmax="2.0000" Material="Via1"   Layer="19" />
  <Layer Name="LBE"    Type="dielectric" Zmin="-183.75" Zmax="0"    Material="AIR"    Layer="157" />
  <Layer Name="RSIL"   Type="sheet"     Zmin="0.4"     Zmax="0.4"   Material="RSIL"   Layer="314"/>
</Layers>
```

#### Reference-relative positioning (Layers)

Instead of an absolute z-position, a `<Layer>` can position itself relative to the top or
bottom edge of a named `<Dielectric>` or another `<Layer>`, by setting `Reference`
(+ optional `ReferenceEdge`, default `Top`). `Zmin`/`Zmax` are then offsets from that edge
(positive = up), not absolute z — the layer may lie fully inside, fully outside, or straddle
the reference's own z-range. This avoids hand-recomputing every dependent `<Layer>`'s z-position
whenever a `<Dielectric Thickness="...">` changes; a `<Layer>` can itself be a `Reference`
target for another `<Layer>`, chaining any number of levels deep (resolved in dependency order,
regardless of file order).

```xml
<Layer Name="Metal1" Type="conductor" Material="Metal1" Layer="8"
       Reference="Passive" ReferenceEdge="Top" Zmin="-0.5" Zmax="-0.1" />

<Layer Name="Via1" Type="via" Material="Via1" Layer="19"
       Reference="Metal1" ReferenceEdge="Top" Zmin="0" Zmax="0.54" />
```

Two rules apply:

- **Shared namespace**: `Reference` is looked up against `<Dielectric>` names and `<Layer>`
  names together, so a name must not exist as both. Two `<Layer>`s with the same `Name` stop
  the reader with an error (stackup reader 1.10.0 and newer).
- **Mutual exclusivity with `<Substrate Offset="...">`**: a file must not mix
  `Reference`-based `<Layer>` positioning with a nonzero `<Substrate Offset="...">` — it would
  be ambiguous whether the offset applies before or after reference resolution. Use `Reference`
  to point at a backside dielectric's edge directly instead of using `Offset`.

`Reference` is orthogonal to [`<DerivedLayers>`](#derivedlayers-boolean-operations-on-layers) —
a derived layer's own `<Layer>` entry (the one giving it a Z-position/material) can use
`Reference` like any other layer.

### `<DerivedLayers>` (boolean operations on layers)

Defines new layer numbers whose geometry is *computed* from other layers (boolean
operations and/or resizing) instead of being read directly from GDSII — e.g. an overlap
between two drawn layers, used here to derive resistor geometry from poly/implant/contact
layers. Full reference, including chaining and self-touching polygon handling, is in
[`derived_layers.md`](derived_layers.md); summary:

- Give the derived layer's target `Layer` number a normal `<Layer>` entry too (as above),
  so it gets a Z-position/material and is included in `metals_list.getlayernumbers()`.
- `Operation` is one of `AND`, `OR`, `XOR`, `NOT` (≥2 `<Operand>` children, folded pairwise
  in order — order matters for `NOT`), or `SIZE` (exactly 1 operand, requires non-zero
  `Oversize`, pure resize with no boolean op).
- `Oversize` (optional, any operation) grows (positive) or shrinks (negative) the result by
  a fixed distance in layout units, applied after the boolean step.
- An `<Operand Layer="...">` can reference a native GDSII layer number or another derived
  layer's number; dependencies are resolved automatically regardless of definition order.

```xml
<DerivedLayers>
  <!-- layer 240 = layer 134 (TopMetal2) AND layer 126 (TopMetal1) -->
  <DerivedLayer Name="TM1_TM2_Overlap" Layer="240" Operation="AND">
    <Operand Layer="134"/>
    <Operand Layer="126"/>
  </DerivedLayer>

  <!-- layer 241 = layer 134 minus layer 126 -->
  <DerivedLayer Name="TM2_minus_TM1" Layer="241" Operation="NOT">
    <Operand Layer="134"/>
    <Operand Layer="126"/>
  </DerivedLayer>

  <!-- layer 242 = layer 126, grown by 2 units on every side, no boolean op -->
  <DerivedLayer Name="TM1_grown" Layer="242" Operation="SIZE" Oversize="2">
    <Operand Layer="126"/>
  </DerivedLayer>
</DerivedLayers>
```

Three or more operands are allowed for `AND`/`OR`/`XOR`, folded left to right — used here to
intersect three layers into one resistor recognition layer:

```xml
<DerivedLayer Name="Rhigh_or_Rppd" Layer="311" Operation="AND">
  <Operand Layer="28"/>
  <Operand Layer="14"/>
  <Operand Layer="310"/>  <!-- 310 is itself a derived layer, resolved first -->
</DerivedLayer>
```

## `<Tables>` (thermal conductivity)

Optional, sibling of `<Materials>` and `<ELayers>` directly under `<Stackup>`. Defines named
temperature/value lookup tables for materials whose thermal conductivity depends on
temperature (referenced from `<Material ThermalConductivityTable="...">` instead of a
constant `ThermalConductivity`).

```xml
<Tables>
  <Table Name="Si_k_vs_T">
    <Point Temperature="250" Value="170"/>
    <Point Temperature="300" Value="148"/>
    <Point Temperature="350" Value="130"/>
  </Table>
</Tables>
```

```xml
<Material Name="Substrate" Type="Semiconductor" Permittivity="11.9" Conductivity="2.0"
          ThermalConductivityTable="Si_k_vs_T" Color="01e0ff"/>
```

The reader sorts the `<Point>`s by `Temperature` (stackup reader 1.10.0 and newer), so their
order in the file doesn't matter. Two points at the same temperature stop the reader with an
error.

`<Table TemperatureUnit="C">` gives the point temperatures in °C (`schemaVersion="4.0"`, stackup
reader 1.12.0); a table without it, or with `TemperatureUnit="K"`, is in kelvin, as all tables were
before. The reader converts the points to kelvin. openEMS doesn't use the tables; see "Tables" in
gds2palace's `XML_stackup_format.md`.

## What `read_substrate()` returns

```python
materials_list, dielectrics_list, metals_list = stackup_reader.read_substrate(XML_filename)
```

- `materials_list` — all `<Material>` entries (`stackup_materials_list`).
- `dielectrics_list` — all `<Dielectric>` entries, with z-positions resolved
  (`dielectric_layers_list`).
- `metals_list` — all `<Layer>` entries, sorted by z with above/below neighbors resolved
  (`metal_layers_list`). `metals_list.getlayernumbers()` is the layer list normally passed to
  `gds_reader.read_gds()`.
- `metals_list.derived_layers` — parsed `<DerivedLayers>` entries (empty if the XML has none).
  Not a separate return value, so this signature stays compatible with older 3-value call
  sites; `read_gds()` picks it up automatically from `metals_list` if not passed explicitly.
