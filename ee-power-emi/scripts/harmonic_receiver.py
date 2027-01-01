"""Compare per-bin receiver settings with a declared rescan profile."""
from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation
import json

FIELDS = ("detector", "rbw_hz", "filter", "dwell_ms", "plane", "status")


def profile(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal, parse_int=Decimal)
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
        self.failed = {}
        self.checked = {}

    def record(self, role, state, index, hz, settings, line):
        self.checked[role] = self.checked.get(role, 0)+1
        issues = mismatch(self.expected, settings)
        if issues:
            self.failed.setdefault((role, state), {})[index] = dict(
                trace=role, state=state, line=line, hz=float(hz),
                fields=issues, actual=dict(zip(FIELDS, settings)))

    def inspect(self, role, state, sweep, span, step):
        """Include sweep brackets and immediate neighbors used for local peak tests."""
        failed = self.failed.get((role, state))
        if not failed:
            return []
        freq = sweep[0]
        lo, hi = span
        first = max(0, bisect_right(freq, lo)-1)
        last = min(len(freq)-1, bisect_left(freq, hi))
        if role == "on":
            if first and freq[first] == lo and lo-freq[first-1] <= step:
                first -= 1
            if last+1 < len(freq) and freq[last] == hi and freq[last+1]-hi <= step:
                last += 1
        return [failed[i] for i in range(first, last+1) if i in failed]

    def summary(self):
        return dict(expected={k: str(v) for k, v in self.expected.items()},
                    checked=self.checked, mismatch_rows=sum(map(len, self.failed.values())))
