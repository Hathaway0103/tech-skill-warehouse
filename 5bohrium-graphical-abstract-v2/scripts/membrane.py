"""Geometry for rectangular compartment boundaries in editable diagrams."""


def spanning_side(node, region):
    x, y, w, h = node
    left, top, width, height = region
    right, bottom = left + width, top + height
    sides = []
    if top <= y and y + h <= bottom:
        sides.extend(name for name, wall in (("left", left), ("right", right)) if x < wall < x + w)
    if left <= x and x + w <= right:
        sides.extend(name for name, wall in (("top", top), ("bottom", bottom)) if y < wall < y + h)
    if len(sides) != 1:
        raise ValueError("a transmembrane node must straddle one side of its named membrane")
    return sides[0]


def crossings(route, region):
    """Split each segment at wall contacts and detect genuine inside/outside transitions."""
    x, y, w, h = region
    previous = None
    output = []
    for (a, b), (c, d) in zip(route, route[1:]):
        dx, dy = c-a, d-b
        cuts = {0, 1}
        if dx:
            cuts.update(t for wall in (x, x+w) if 0 < (t := (wall-a)/dx) < 1)
        if dy:
            cuts.update(t for wall in (y, y+h) if 0 < (t := (wall-b)/dy) < 1)
        stops = sorted(cuts)
        for start, end in zip(stops, stops[1:]):
            t = (start+end)/2
            px, py = a+t*dx, b+t*dy
            inside = x < px < x+w and y < py < y+h
            if previous is not None and previous != inside:
                output.append((a+start*dx, b+start*dy))
            previous = inside
    return output
