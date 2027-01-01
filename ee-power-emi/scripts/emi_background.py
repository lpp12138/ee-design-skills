"""Check paired on/off contrast without subtracting background from the measured spectrum."""
import math

from prescan import number, read_sweep


def inspect(path, cfg, points, frequencies, minimum):
    off = {f: (raw, actual, invalid) for f, raw, actual, invalid in read_sweep(path, cfg, ambient=True)}
    if not off:
        raise ValueError("Empty background acquisition")
    rows, issues = [], []
    for hz in sorted(frequencies):
        if hz not in off:
            issues.append(dict(hz=hz, reason="ambient_missing"))
            continue
        raw, actual, invalid = off[hz]
        point = points.get(hz)
        expected = point.get("observed", {}) if point else {}
        mismatch = [k for k in expected if expected[k] != actual.get(k)]
        if invalid or mismatch:
            issues.append(dict(hz=hz, reason="ambient_settings", fields=sorted(set(invalid+mismatch)),
                               observed=actual, expected=expected))
            continue
        if point is None:
            continue
        contrast = number(point["raw"]-raw)
        row = dict(hz=hz, raw=raw, off_level=number(raw+point["correction_db"]), on_minus_off_db=contrast)
        rows.append(row)
        if contrast < minimum:
            issues.append(dict(row, reason="ambient_contrast"))
    return dict(file=path.name, source_path=str(path), receiver_checked="receiver" in cfg,
                valid_hz=[f for f, (_, _, invalid) in off.items() if not invalid],
                rows=rows, issues=issues, worst=min(rows, key=lambda p: p["on_minus_off_db"], default=None))


def drift_check(stages, before, after, frequencies, maximum):
    left, right = ({p["hz"]: p["raw"] for p in stages[key]["rows"]}
                   for key in ("before_off", "after_off"))
    rows, unavailable, changed = [], [], []
    for hz in sorted(frequencies):
        if hz not in left or hz not in right:
            unavailable.append(dict(hz=hz, reason="missing_pair"))
            continue
        if before[hz].get("observed") != after[hz].get("observed"):
            unavailable.append(dict(hz=hz, reason="settings"))
            continue
        delta = number(math.fsum((right[hz], -left[hz], after[hz]["correction_db"], -before[hz]["correction_db"])))
        if abs(delta) > maximum:
            changed.append(hz)
        rows.append(dict(hz=hz, delta_db=delta, excess_db=number(abs(delta)-maximum)))
    return dict(max_db=maximum, rows=rows, changed_hz=changed, unavailable=unavailable,
                worst=max(rows, key=lambda p: abs(p["delta_db"]), default=None))


def check(args, cfg, other, before, after, frequencies):
    if (args.ambient_pair is None) != (args.min_on_off_db is None):
        raise ValueError("Use --ambient-pair together with --min-on-off-db")
    if args.max_off_drift_db is not None and (not args.ambient_pair or args.max_off_drift_db < 0):
        raise ValueError("A nonnegative --max-off-drift-db requires --ambient-pair")
    if not args.ambient_pair:
        return None
    if args.min_on_off_db < 0:
        raise ValueError("Specify nonnegative minimum on/off contrast")
    paths = [args.before, args.after, *args.ambient_pair]
    if any(path.samefile(other_path) for i, path in enumerate(paths) for other_path in paths[:i]):
        raise ValueError("Use four distinct on/off acquisitions")
    stages = {name: inspect(path, profile, points, frequencies, args.min_on_off_db)
              for name, path, profile, points in zip(("before_off", "after_off"), args.ambient_pair,
                                                      (cfg, other), (before, after))}
    contrast_hz = {item["hz"] for stage in stages.values() for item in stage["issues"]}
    affected = contrast_hz.copy()
    drift = None
    if args.max_off_drift_db is not None:
        drift = drift_check(stages, before, after, frequencies, args.max_off_drift_db)
        affected.update(drift["changed_hz"])
        affected.update(p["hz"] for p in drift["unavailable"])
    return dict(min_on_off_db=args.min_on_off_db, stages=stages, contrast_hz=sorted(contrast_hz),
                drift=drift, affected_hz=sorted(affected))
