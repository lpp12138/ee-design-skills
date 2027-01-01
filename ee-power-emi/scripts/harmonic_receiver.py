"""Compare per-bin receiver settings with a declared rescan profile."""
from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation
import json

FIELDS = ("detector", "rbw_hz", "filter", "dwell_ms", "plane", "status")


def profile(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal, parse_int=Decimal)
    if not isinstance(config, dict) or "bands" not in config:
        return validate(config)
    if set(config) != {"bands"} or not isinstance(config["bands"], list) or not config["bands"]:
        raise ValueError("Expected a nonempty receiver bands array")
    previous = None
    for band in config["bands"]:
        if not isinstance(band, dict) or set(band) != {"start_hz", "stop_hz", "settings"}:
            raise ValueError("Each band needs start_hz, stop_hz and settings")
        start, stop = band["start_hz"], band["stop_hz"]
        if (not all(isinstance(x, Decimal) and x.is_finite() for x in (start, stop))
                or not 0 <= start < stop or (previous is not None and start < previous)):
            raise ValueError("Use ordered, non-overlapping receiver bands")
        validate(band["settings"])
        previous = stop
    return config


def validate(config):
    keys = set(FIELDS)-{"dwell_ms"} | {"min_dwell_ms"}
    if not isinstance(config, dict) or set(config) != keys:
        raise ValueError("Expected receiver profile fields "+", ".join(sorted(keys)))
    for key, v in config.items():
        if key in ("rbw_hz", "min_dwell_ms"):
            if not isinstance(v, Decimal) or not v.is_finite() or v <= 0:
                raise ValueError(f"Expected positive receiver {key}")
        elif not isinstance(v, str) or not v.strip():
            raise ValueError(f"Expected nonempty receiver {key}")
        else:
            config[key] = v.strip()
    return config


def mismatch(expected, settings):
    issues = []
    for key, raw in zip(FIELDS, settings, strict=True):
        if key in ("rbw_hz", "dwell_ms"):
            try:
                number = Decimal(raw)
                valid = number.is_finite() and (number >= expected["min_dwell_ms"] if key == "dwell_ms"
                                                 else number == expected[key])
            except InvalidOperation:
                valid = False
        else:
            valid = raw == expected[key]
        if not valid:
            issues.append(key)
    return issues


class Receiver:
    def __init__(self, path):
        self.expected = profile(path)
        self.bands = self.expected.get("bands", [])
        self.starts = [b["start_hz"] for b in self.bands]
        self.counts = [{} for _ in self.bands]
        self.failed = {}
        self.checked = {}

    def band_index(self, hz):
        index = bisect_right(self.starts, hz)-1
        if index >= 0 and hz < self.bands[index]["stop_hz"]:
            return index
        return None

    def record(self, role, state, index, hz, settings, line):
        self.checked[role] = self.checked.get(role, 0)+1
        band = self.band_index(hz)
        if band is not None:
            counts = self.counts[band]
            counts[role] = counts.get(role, 0)+1
            issues = mismatch(self.bands[band]["settings"], settings)
        elif self.bands:
            issues = ["outside_bands"]
        else:
            issues = mismatch(self.expected, settings)
        if issues:
            self.failed.setdefault((role, state), {})[index] = dict(
                trace=role, state=state, line=line, hz=float(hz),
                fields=issues, band=band, actual=dict(zip(FIELDS, settings)))

    def inspect(self, role, state, sweep, span, step):
        """Include sweep brackets and immediate neighbors used for local peak tests."""
        failed = self.failed.get((role, state))
        if not failed and not self.bands:
            return []
        freq = sweep[0]
        if not freq:
            return []
        lo, hi = span
        first = max(0, bisect_right(freq, lo)-1)
        last = min(len(freq)-1, bisect_left(freq, hi))
        if role == "on":
            if first and freq[first] == lo and lo-freq[first-1] <= step:
                first -= 1
            if last+1 < len(freq) and freq[last] == hi and freq[last+1]-hi <= step:
                last += 1
        errors = [failed[i] for i in range(first, last+1) if i in failed] if failed else []
        if self.bands:
            # A valid row on either side of a switch does not make levels comparable.
            left, right = min(lo, freq[first]), max(hi, freq[last])
            i, j = self.band_index(left), self.band_index(right)
            if i is None or j is None or i != j:
                errors.append(dict(trace=role, state=state, span_hz=[float(left), float(right)],
                                   fields=["outside_bands" if None in (i, j) else "band_transition"],
                                   bands=[i, j]))
        return errors

    def summary(self):
        if self.bands:
            expected = dict(bands=[dict(start_hz=str(b["start_hz"]), stop_hz=str(b["stop_hz"]),
                                        settings={k: str(v) for k, v in b["settings"].items()},
                                        checked=counts)
                                   for b, counts in zip(self.bands, self.counts)])
        else:
            expected = {k: str(v) for k, v in self.expected.items()}
        return dict(expected=expected,
                    checked=self.checked, mismatch_rows=sum(map(len, self.failed.values())))
