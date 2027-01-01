"""Intersect a victim centerline with round-ended clearance regions in integer board coordinates."""
from collections import defaultdict
from fractions import Fraction
import math

from shapely import STRtree, box


def endpoints(direction, span):
    u, v = direction
    offset, a, b, _ = span
    n = u*u+v*v
    return [((u*q-v*offset)//n, (v*q+u*offset)//n) for q in (a, b)]


def bounds(points, margin):
    (x, y), (s, t) = points
    return box(min(x, s)-margin, min(y, t)-margin, max(x, s)+margin, max(y, t)+margin)


def capsule(direction, victim, source, radius_nm):
    # In these coordinates the victim lies on y=0. Lengths scale by sqrt(n).
    u, v = direction
    n = u*u+v*v
    offset, a, b, _ = victim
    r2 = radius_nm**2*n
    ends = [(u*x+v*y, u*y-v*x-offset) for x, y in source]
    spans = []
    for x, y in ends:
        if y*y < r2:
            half = Fraction(math.sqrt(r2-y*y))
            spans.append((x-half, x+half))
    (x, y), (s, t) = ends
    dx, dy = s-x, t-y
    # A perpendicular foot belongs to the source if its longitudinal projection
    # lies between the endpoints. For vertical sources that test is constant.
    if dx:
        lo, hi = sorted((x+Fraction(y*dy, dx), s+Fraction(t*dy, dx)))
    elif dy and min(y, t) <= 0 <= max(y, t):
        lo, hi = a, b
    else:
        lo = hi = a
    if dy:
        center = x-Fraction(y*dx, dy)
        half = Fraction(math.sqrt(r2*(dx*dx+dy*dy)))/abs(dy)
        lo, hi = max(lo, center-half), min(hi, center+half)
    elif y*y >= r2:
        lo = hi
    if lo < hi:
        spans.append((lo, hi))
    # The capsule is convex, so its intersection with the line is one interval.
    if spans:
        start = max(a, min(l for l, _ in spans))
        stop = min(b, max(h for _, h in spans))
        if start < stop:
            return start, stop, 0


def proximity(groups, victim, gap, vias=()):
    sources = defaultdict(list)
    for (layer, direction), nets in groups.items():
        for net, spans in nets.items():
            if net != victim:
                for span in spans:
                    sources[layer].append((net, endpoints(direction, span), span[3]))
    for via in vias:
        center = tuple(round(x*1e6) for x in via["center_mm"])
        for layer in via["layers"]:
            sources[layer].append((via["net"], (center, center), via["diameter_mm"]))
    trees = {layer: STRtree([bounds(ends, width*5e5) for _, ends, width in items])
             for layer, items in sources.items()}
    for (layer, direction), nets in groups.items():
        if victim not in nets or layer not in trees:
            continue
        overlaps = defaultdict(list)
        for span in nets[victim]:
            window = bounds(endpoints(direction, span), (gap+span[3]/2)*1e6+1)
            for index in trees[layer].query(window):
                net, ends, width = sources[layer][index]
                radius = (2*Fraction(str(gap))+Fraction(str(span[3]))+Fraction(str(width)))*500000
                interval = capsule(direction, span, ends, radius)
                if interval:
                    overlaps[net, span[0], None].append(interval)
        yield layer, direction, overlaps
