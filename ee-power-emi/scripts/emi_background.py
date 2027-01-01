"""Check paired on/off contrast without subtracting background from the measured spectrum."""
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
        row = dict(hz=hz, off_level=number(raw+point["correction_db"]), on_minus_off_db=contrast)
        rows.append(row)
        if contrast < minimum:
            issues.append(dict(row, reason="ambient_contrast"))
    return dict(file=path.name, source_path=str(path), receiver_checked="receiver" in cfg,
                valid_hz=[f for f, (_, _, invalid) in off.items() if not invalid],
                rows=rows, issues=issues, worst=min(rows, key=lambda p: p["on_minus_off_db"], default=None))


def check(args, cfg, other, before, after, frequencies):
    if (args.ambient_pair is None) != (args.min_on_off_db is None):
        raise ValueError("Use --ambient-pair together with --min-on-off-db")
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
    affected = sorted({item["hz"] for stage in stages.values() for item in stage["issues"]})
    return dict(min_on_off_db=args.min_on_off_db, stages=stages, affected_hz=affected)
