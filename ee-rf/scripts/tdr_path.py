"""Map round-trip TDR sample times to bounded distances on a piecewise path."""
from bisect import bisect_left, bisect_right
import csv
import math

import numpy as np

HALF_C = 149.896229  # mm/ns, one-way distance per round-trip ns at VF=1


class PathModel:
    def __init__(self, file, vf, zero_error_ps):
        if not 0 <= zero_error_ps < math.inf:
            raise ValueError("Expected finite nonnegative reference-plane error in ps")
        self.error = zero_error_ps / 1000
        self.vf = vf
        self.segments = []
        self.mm = [0.]
        self.fast = [0.]
        self.slow = [0.]
        self.typical = [0.]
        if file is None:
            if vf is None or not 0 < vf <= 1:
                raise ValueError("Supply --path-csv or --vf in (0,1] for distance bounds")
            return
        names = set()
        with file.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                name = (row.get("segment") or "").strip()
                if not name or name in names:
                    raise ValueError("Expected unique nonempty path segment names")
                names.add(name)
                length, low, high = (float(row[k]) for k in ("length_mm", "vf_min", "vf_max"))
                if not 0 < length < math.inf or not 0 < low <= high <= 1:
                    raise ValueError("Need positive length and 0 < vf_min <= vf_max <= 1")
                self.segments.append(dict(segment=name, length_mm=length, vf_min=low, vf_max=high))
                for axis, increment in ((self.mm, length), (self.fast, length/HALF_C/high),
                                        (self.slow, length/HALF_C/low),
                                        (self.typical, length/HALF_C/((low+high)/2))):
                    value = axis[-1] + increment
                    if not axis[-1] < value < math.inf:
                        raise ValueError("Unrepresentable path length or travel time")
                    axis.append(value)
        if not self.segments:
            raise ValueError("Empty path CSV")
        self.mm, self.fast, self.slow, self.typical = map(
            np.asarray, (self.mm, self.fast, self.slow, self.typical))

    def distance(self, t, axis):
        if t < 0:
            return None
        if self.vf is not None:
            return t*HALF_C*self.vf
        if t > axis[-1]:
            return None
        return float(np.interp(t, axis, self.mm))

    def locate(self, ns):
        low = self.distance(ns-self.error, self.slow)
        high = self.distance(ns+self.error, self.fast)
        first = max(0, bisect_left(self.slow, ns-self.error)-1)
        stop = bisect_right(self.fast, ns+self.error)
        possible = [s["segment"] for s in self.segments[first:stop]]
        flags = []
        if low is None:
            flags.append("before_reference" if ns < self.error else "past_end")
        if high is None and "past_end" not in flags:
            flags.append("past_end")
        status = ("partial" if flags else "boundary" if len(possible) > 1 else "located")
        return dict(mm=self.distance(ns, self.typical), min_mm=low, max_mm=high,
                    segments=possible, flags=flags, status=status)

    def columns(self, times):
        def project(t, axis):
            if self.vf is None:
                return np.interp(t, axis, self.mm, left=np.nan, right=np.nan)
            return np.where(t < 0, np.nan, t*HALF_C*self.vf)
        return [[None if np.isnan(x) else float(x) for x in values] for values in (
            project(times, self.typical), project(times-self.error, self.slow),
            project(times+self.error, self.fast))]
