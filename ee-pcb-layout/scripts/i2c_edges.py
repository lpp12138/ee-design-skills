"""Stream a two-channel scope export and measure complete 30–70% I²C edges."""
import csv
from decimal import Decimal
import math
from pathlib import Path


def _summary(limit):
    return dict(count=0, coarse_count=0, incomplete_count=0, limit_ns=limit,
                fastest_ns=None, fastest_at_s=None, worst_ns=None, at_s=None, max_gap_ns=None, status="unconfirmed")


# NXP UM10204 Table 11 and Figure 38, in ns.
CLOCK_LIMITS = {"standard": (4000, 4700, 10000), "fast": (600, 1300, 2500),
                "fast-plus": (260, 500, 1000)}


class Clock:
    """Accumulate only contiguous, resolved SCL crossings in constant memory."""
    def __init__(self, mode):
        self.rows = {name: dict(limit_ns=limit, minimum_ns=None, at_s=None,
                                count=0, status="unconfirmed")
                     for name, limit in zip(("high", "low", "period"), CLOCK_LIMITS[mode])}
        self.gaps = 0
        self.last_end = self.last_fall = None

    def interrupt(self):
        self.last_end = self.last_fall = None
        self.gaps += 1

    def measure(self, name, start, end):
        row = self.rows[name]
        ns = (end - start) * 1e9
        row["count"] += 1
        if row["minimum_ns"] is None or ns < row["minimum_ns"]:
            row.update(minimum_ns=ns, at_s=start)
            row["status"] = "over" if ns < row["limit_ns"] * (1 - 1e-12) else "within"

    def edge(self, rising, start, end):
        if self.last_end is not None:
            self.measure("low" if rising else "high", self.last_end, start)
        if not rising:
            if self.last_fall is not None:
                self.measure("period", self.last_fall, end)
            self.last_fall = end
        self.last_end = end

    def finish(self):
        if self.gaps:
            for row in self.rows.values():
                if row["status"] == "within":
                    row["status"] = "unconfirmed"
        period = self.rows["period"]["minimum_ns"]
        return dict(self.rows, max_hz=1e9 / period if period else None, interruptions=self.gaps)


class _Line:
    def __init__(self, vdd, tr_ns, tf_ns, clock=None):
        self.clock = clock
        self.low, self.high = 0.3 * vdd, 0.7 * vdd
        self.results = dict(rise=_summary(tr_ns), fall=_summary(tf_ns))
        self.side = None
        self.previous = None
        self.start = None

    def interrupt(self):
        if self.start is not None:
            self.results["rise" if self.side == "low" else "fall"]["incomplete_count"] += 1
        self.start = self.side = self.previous = None
        if self.clock:
            self.clock.interrupt()

    def sample(self, t, v):
        self.event = None
        self.invalid = False
        # Decimal CSV values at exactly 30% or 70% can differ by one float ULP.
        if math.isclose(v, self.low, rel_tol=1e-15):
            v = self.low
        elif math.isclose(v, self.high, rel_tol=1e-15):
            v = self.high
        side = "low" if v <= self.low else "high" if v >= self.high else None
        if self.side is None:
            # The capture may begin between thresholds.
            if side and self.previous is not None:
                self.results["rise" if side == "high" else "fall"]["incomplete_count"] += 1
            self.side = side
        else:
            rising = self.side == "low"
            result = self.results["rise" if rising else "fall"]
            if side == self.side:
                if self.start is not None:
                    result["incomplete_count"] += 1
                    self.invalid = True
                    if self.clock:
                        self.clock.interrupt()
                    self.start = None
            else:
                t0, v0 = self.previous
                gap = (t - t0) * 1e9

                def cross(threshold):
                    return t0 + (t - t0) * ((threshold - v0) / (v - v0))

                if side is None:
                    if self.start is None:
                        self.start = cross(self.low if rising else self.high)
                        self.max_gap = gap
                    else:
                        self.max_gap = max(self.max_gap, gap)
                else:
                    if self.start is None:
                        # Both thresholds in one interval, no interior sample.
                        self.invalid = True
                        result["coarse_count"] += 1
                        if self.clock:
                            self.clock.interrupt()
                    else:
                        end = cross(self.high if rising else self.low)
                        duration = (end - self.start) * 1e9
                        if not math.isfinite(duration) or duration <= 0:
                            raise ValueError("Use relative timestamps resolving threshold crossings")
                        self.event = (rising, self.start, end)
                        if self.clock:
                            self.clock.edge(rising, self.start, end)
                        result["count"] += 1
                        result["max_gap_ns"] = max(result["max_gap_ns"] or 0, self.max_gap, gap)
                        if result["fastest_ns"] is None or duration < result["fastest_ns"]:
                            result.update(fastest_ns=duration, fastest_at_s=self.start)
                        if duration > (result["worst_ns"] or 0):
                            result.update(worst_ns=duration, at_s=self.start)
                    self.side = side
                    self.start = None
        self.previous = t, v

    def finish(self):
        if self.start is not None:
            self.results["rise" if self.side == "low" else "fall"]["incomplete_count"] += 1
        for result in self.results.values():
            if result["count"]:
                worst, limit = result["worst_ns"], result["limit_ns"]
                if worst > limit and not math.isclose(worst, limit, rel_tol=1e-12):
                    result["status"] = "over"
                elif not (result["coarse_count"] or result["incomplete_count"]):
                    result["status"] = "within"
        return self.results


class Coverage:
    """Audit all adjacent timestamps, including stable plateaus, in one pass."""
    def __init__(self, limit_ns):
        if not math.isfinite(limit_ns) or limit_ns <= 0:
            raise ValueError("Expected a positive finite sample gap limit in ns")
        self.limit = Decimal(str(limit_ns))
        self.last = self.maximum = None
        self.report = dict(limit_ns=limit_ns, gaps=0, samples=0, first_gap=None, worst=None)

    def sample(self, timestamp, line):
        now = Decimal(timestamp)
        last, self.last = self.last, now
        self.report["samples"] += 1
        if last is None:
            return False
        gap = (now - last) * 10**9
        if self.maximum is None or gap > self.maximum:
            self.maximum = gap
            self.report["worst"] = dict(start_s=float(last), end_s=float(now),
                                        gap_ns=float(gap), end_line=line)
        if gap <= self.limit:
            return False
        if not self.report["gaps"]:
            self.report["first_gap"] = self.report["worst"]
        self.report["gaps"] += 1
        return True


def analyze(path, vdd, tr_ns, tf_ns, clock=None, coverage=None, setup=None, hold=None, decoder=None):
    """Return scl/sda results by direction. Only resolved edges contribute to count."""
    if not all(math.isfinite(x) and x > 0 for x in (vdd, tr_ns, tf_ns)):
        raise ValueError("Supply voltage and rise/fall limits must be finite and positive")
    scl, sda = _Line(vdd, tr_ns, tf_ns, clock), _Line(vdd, tr_ns, tf_ns)
    monitors = [item for item in (setup, hold, decoder) if item is not None]
    keys = ("time_s", "scl_v", "sda_v")
    last = None
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not all((rows.fieldnames or []).count(k) == 1 for k in keys):
            raise ValueError("Expected unique CSV columns time_s,scl_v,sda_v")
        count = 0
        for row in rows:
            try:
                t, clock_v, data = (float(row[k]) for k in keys)
                if not all(map(math.isfinite, (t, clock_v, data))):
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Line {rows.line_num}: expected finite time and voltage") from exc
            if last is not None and (t <= last or not math.isfinite((t - last) * 1e9)):
                raise ValueError(f"Line {rows.line_num}: expected increasing times with finite gaps")
            if coverage and coverage.sample(row["time_s"], rows.line_num):
                scl.interrupt()
                sda.interrupt()
                for monitor in monitors:
                    monitor.interrupt()
            scl.sample(t, clock_v)
            sda.sample(t, data)
            for monitor in monitors:
                monitor.sample(t, scl, sda)
            last = t
            count += 1
    if count < 2:
        raise ValueError("Expected at least two scope samples")
    return dict(scl=scl.finish(), sda=sda.finish())
