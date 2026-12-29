"""Layouts for this study: the small MIM capacitor with feed lines, and the calibration lines of both capacitors (length L and
2 L, with the cross section of the feed lines). The large capacitor rfcmim_boxwall.gds is not made here. Needs gdstk."""
import os
import gdstk
here = os.path.dirname(os.path.abspath(__file__))
METAL1, VMIM, MIM, METAL5, TOPMETAL1 = 8, 129, 36, 67, 126


def write(name, rectangles, ports):
    lib = gdstk.Library()
    cell = lib.new_cell('TOP')
    for layer, (x1, y1, x2, y2) in rectangles:
        cell.add(gdstk.rectangle((x1, y1), (x2, y2), layer=layer))
    for layer, (x, y1, y2) in ports:                                  # via port: a line
        cell.add(gdstk.Polygon([(x, y1), (x, y2), (x, y2), (x, y1)], layer=layer))
    lib.write_gds(os.path.join(here, name + '.gds'))


def lines(name, L, ground, feeds):
    for metal, layer, (y1, y2) in feeds:
        for tag, length in (('L', L), ('2L', 2 * L)):
            write(f'{name}_line_{metal}_{tag}', [(METAL1, (0, ground[0], length, ground[1])), (layer, (0, y1, length, y2))],
                  [(201, (0, y1, y2)), (202, (length, y1, y2))])


# large capacitor: feed lines of rfcmim_boxwall.gds, 10 um wide
lines('rfcmim', 80, (-12.19, 50.44), (('TopMetal1', TOPMETAL1, (13.85, 23.85)), ('Metal5', METAL5, (13.85, 23.85))))

# small capacitor, 2.3 x 2.3 um with one via, 10 um feed lines from the edges of the Metal5 plate (x = -0.935 and 2.565)
X1, X2 = -0.935 - 10, 2.565 + 10
write('cmim_2u3', [(METAL1, (X1, -1.06, X2, 4.58)), (METAL5, (-0.935, 0.01, X2, 3.51)), (MIM, (-0.335, 0.61, 1.965, 2.91)),
                   (VMIM, (0.605, 1.55, 1.025, 1.97)), (TOPMETAL1, (X1, 0.94, 1.635, 2.58))],
      [(201, (X1, 0.94, 2.58)), (202, (X2, 0.01, 3.51))])
lines('cmim_2u3', 20, (-1.06, 4.58), (('TopMetal1', TOPMETAL1, (0.94, 2.58)), ('Metal5', METAL5, (0.01, 3.51))))
