"""Select one common panel rotation against per-pair skew budgets."""

COMMON = {"installed_deg", "candidate_deg", "angle_tolerance_deg", "angle_precision_ps", "angle_max_samples"}


def combine(angle, rows):
    margins = {}
    for name, row in rows.items():
        if "window" in row:
            window = row["window"]
            lower, upper = window["margin_lower_ps"], window["margin_upper_ps"]
            witness = window["witness_deg"]
        else:
            lower = upper = row["margin_ps"]
            witness = angle
        margins[name] = dict(lower_ps=lower, upper_ps=upper, witness_deg=witness,
                             witness_case=row["worst_case"])
    limiting = min(margins, key=lambda key: margins[key]["lower_ps"])
    lower = margins[limiting]["lower_ps"]
    upper = min(m["upper_ps"] for m in margins.values())
    failed = [key for key, m in margins.items() if m["upper_ps"] < 0]
    unknown = [key for key, m in margins.items() if m["lower_ps"] < 0 <= m["upper_ps"]]
    status = "over" if failed else "unconfirmed" if unknown else "within"
    return dict(angle_deg=angle, limiting_pair=limiting, margin_lower_ps=lower, margin_upper_ps=upper,
                margin_ps=None if status == "unconfirmed" else lower,
                failed_pairs=failed, unresolved_pairs=unknown, status=status, margins=margins)


def panel(cfg, solve):
    pairs = cfg["pairs"]
    if not isinstance(pairs, dict) or not pairs or not all(k.strip() for k in pairs):
        raise ValueError("Provide named pairs")
    base = {k: v for k, v in cfg.items() if k != "pairs"}
    if "installed_deg" not in base:
        raise ValueError("Specify installed_deg once for the panel")
    reports = {}
    for name, spec in pairs.items():
        if not isinstance(spec, dict) or COMMON.intersection(spec) or "pairs" in spec:
            raise ValueError(f"{name}: specify shared rotation and search options at panel level")
        try:
            reports[name] = solve({**base, **spec})
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
    by_angle = {}
    for name, report in reports.items():
        for row in report["candidates"]:
            by_angle.setdefault(row["angle_deg"], {})[name] = row
    candidates = [combine(angle, rows) for angle, rows in by_angle.items()]
    current = candidates[0]
    best = max(candidates, key=lambda row: row["margin_lower_ps"])
    feasible = [row["angle_deg"] for row in candidates if row["status"] == "within"]
    unresolved = [row["angle_deg"] for row in candidates if row["status"] == "unconfirmed"]
    return dict(installed=current, best=best, candidates=candidates, feasible=len(feasible),
                feasible_deg=feasible, unresolved_deg=unresolved,
                recommendation_deg=best["angle_deg"] if feasible else None,
                pairs=reports, sampled_status=current["status"],
                incomplete=bool(current["unresolved_pairs"]))
