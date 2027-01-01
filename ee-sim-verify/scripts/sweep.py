"""Record the evaluated frequency grid and check direct sample coverage."""
from decimal import Decimal
import math


def hz_decimal(value):
    """Compare the decimal frequencies carried by JSON and CSV, without an epsilon."""
    return Decimal(str(value))


def grid(tool, data):
    if "frequency_hz" in data and isinstance(data["frequency_hz"], list):
        return data["frequency_hz"]
    if tool in ("cascade", "deembed"):
        return data["hz"]
    if tool in ("stability", "transducer"):
        return [r["hz"] for r in data["points"]]
    if tool in ("norton", "choke"):
        return [r["hz"] for r in data["tones"] if r.get("status", "ok") == "ok"]
    return None


def valid(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def missing_targets(direct, required, tolerance):
    # Ordered matching maximizes the number of distinct covered targets.
    # When a missed target is already a sample, move its earlier assignment
    # along the chain until the requested replacement is a genuinely new point.
    owner, missing = {}, []
    tol = hz_decimal(tolerance)
    i = 0
    for target in sorted(set(required)):
        center = hz_decimal(target)
        while i < len(direct) and hz_decimal(direct[i]) < center-tol:
            i += 1
        if i < len(direct) and hz_decimal(direct[i]) <= center+tol:
            owner[direct[i]] = target
            i += 1
        else:
            while target in owner:
                previous = owner[target]
                owner[target] = target
                target = previous
            missing.append(target)
    return sorted(missing)


def assess(tool, data, rule):
    hz = grid(tool, data)
    if hz is None:
        if rule is not None:
            raise ValueError(f"No absolute frequency grid for {tool}")
        return None
    if not all(map(valid, hz)) or any(x >= y for x, y in zip(hz, hz[1:])):
        raise ValueError("Expected increasing finite frequencies in Hz")
    if rule is None:
        rule = {}
    elif not isinstance(rule, dict) or not rule or set(rule) - {"required_hz", "max_gap_hz", "tolerance_hz"}:
        raise ValueError("Specify required_hz or max_gap_hz and optional tolerance_hz")
    required = rule.get("required_hz", [])
    tolerance = rule.get("tolerance_hz", 0)
    maximum = rule.get("max_gap_hz")
    if (not isinstance(required, list) or not all(map(valid, required)) or not valid(tolerance)
            or ("max_gap_hz" in rule and (not valid(maximum) or not maximum))
            or (rule and not required and maximum is None)):
        raise ValueError("Use nonnegative required frequencies and tolerance, and a positive gap in Hz")
    stages = {}
    if tool in ("group_delay", "tdr"):
        stages = {"network": data}
    elif tool == "cascade":
        stages = {str(i): stage for i, stage in enumerate(data["stages"], 1)}
    elif tool in ("deembed", "transducer", "feed", "osl") or (tool=="match_loss" and "inputs" in data):
        stages = data["inputs"]
    interpolated = {name: stage["interpolated_hz"] for name, stage in stages.items() if stage["interpolated_hz"]}
    synthetic = {f for frequencies in interpolated.values() for f in frequencies}
    direct = [f for f in hz if f not in synthetic]
    missing = missing_targets(direct, required, tolerance)
    gaps = []
    if maximum is not None:
        step = hz_decimal(maximum)
        gaps = [[a, b] for a, b in zip(direct, direct[1:]) if hz_decimal(b)-hz_decimal(a) > step]
    too_few = maximum is not None and len(direct) < 2
    return dict(hz=hz, interpolated_hz=interpolated, samples=len(hz), direct_count=len(direct),
                missing_hz=missing, excess_gaps=gaps, too_few=too_few,
                incomplete=bool(missing or gaps or too_few))
