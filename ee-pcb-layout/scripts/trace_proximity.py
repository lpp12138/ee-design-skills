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


def pad_interval(direction, span, pad, gap):
    """Clip in local pad coordinates, using mm along the victim from its first endpoint."""
    (x, y), _ = endpoints(direction, span)
    cx, cy = pad["center_mm"]
    x, y = (x-round(cx*1e6))/1e6, (y-round(cy*1e6))/1e6
    theta = math.radians(pad["angle_deg"])
    c, s = math.cos(theta), math.sin(theta)
    x, y = c*x-s*y, s*x+c*y
    u, v = direction
    norm = math.hypot(u, v)
    dx, dy = (c*u-s*v)/norm, (s*u+c*v)/norm
    _, start, end, width = span
    scale = norm*1e6
    length = (end-start)/scale
    corner = pad["corner_mm"]
    a, b = [max(0, size/2-corner) for size in pad["size_mm"]]
    r = corner+gap+width/2
    hits = []
    # Rounded rectangle = two orthogonal strips and four corner disks.
    # The union is convex. Ignore roundoff at tangencies (1e-12 mm).
    for w, h in ((a+r, b), (a, b+r)):
        low, high = 0, length
        for p, d, extent in ((x, dx, w), (y, dy, h)):
            if abs(d) < 1e-15:
                if abs(p) >= extent-1e-12:
                    break
            else:
                left, right = sorted(((-extent-p)/d, (extent-p)/d))
                low, high = max(low, left), min(high, right)
        else:
            if low < high:
                hits.append((low, high))
    for i in (-a, a):
        for j in (-b, b):
            distance = abs((x-i)*dy-(y-j)*dx)
            if distance < r-1e-12:
                center = (i-x)*dx+(j-y)*dy
                half = math.sqrt((r-distance)*(r+distance))
                hits.append((center-half, center+half))
    if hits:
        low = max(0, min(l for l, _ in hits))
        high = min(length, max(h for _, h in hits))
        if high-low > 1e-12:
            return (start if not low else start+Fraction(low*scale),
                    end if high == length else start+Fraction(high*scale), 0)


def proximity(groups, victim, gap, vias=(), pads=()):
    sources = defaultdict(list)
    for (layer, direction), nets in groups.items():
        for net, spans in nets.items():
            if net != victim:
                for span in spans:
                    sources[layer].append((net, endpoints(direction, span), span[3], None))
    for via in vias:
        center = tuple(round(x*1e6) for x in via["center_mm"])
        for layer in via["layers"]:
            sources[layer].append((via["net"], (center, center), via["diameter_mm"], via))
    for pad in pads:
        center = tuple(round(x*1e6) for x in pad["center_mm"])
        for layer in pad["layers"]:
            sources[layer].append((pad["net"], (center, center), pad["radius_mm"]*2, pad))
    trees = {layer: STRtree([bounds(ends, width*5e5) for _, ends, width, _ in items])
             for layer, items in sources.items()}
    for (layer, direction), nets in groups.items():
        if victim not in nets or layer not in trees:
            continue
        overlaps = defaultdict(list)
        by_site = defaultdict(list)
        for span in nets[victim]:
            window = bounds(endpoints(direction, span), (gap+span[3]/2)*1e6+1)
            for index in trees[layer].query(window):
                net, ends, width, site = sources[layer][index]
                if site and "shape" in site:
                    interval = pad_interval(direction, span, site, gap)
                else:
                    radius = (2*Fraction(str(gap))+Fraction(str(span[3]))+Fraction(str(width)))*500000
                    interval = capsule(direction, span, ends, radius)
                if interval:
                    overlaps[net, span[0], None].append(interval)
                    if vias or pads:
                        # All track sources share a key. Any of them prevents exclusive coverage.
                        by_site[span[0], site["id"] if site else None].append(interval)
        yield layer, direction, overlaps, by_site
