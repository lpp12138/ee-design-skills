"""Rank fixed RC choices over explicitly paired hot-plug cases."""


def rank(c, validate, assess):
    validate(c, "stop_us step_ns", ("limits", "cases", "candidates"))
    validate(c["limits"], "pin_v inrush_a pulse_mj peak_w")
    for group in ("cases", "candidates"):
        if not isinstance(c[group], dict) or not c[group] or any(not k.strip() for k in c[group]):
            raise ValueError(f"Provide a nonempty {group} mapping with named entries")
    for part in c["candidates"].values():
        validate(part, "uf esr_ohm ohm")
    for case in c["cases"].values():
        validate(case, "source_v rise_us line_uh line_ohm input_uf input_esr_ohm",
                 tuple(k for k in ("scale", "source_trace") if isinstance(case, dict) and k in case))
        if "scale" in case:
            validate(case["scale"], "uf esr_ohm ohm")
        if c["stop_us"] <= case["rise_us"]:
            raise ValueError("Run past every voltage ramp")

    baselines = {}
    candidates = {}
    best = None
    for name, nominal in c["candidates"].items():
        rows, worst = {}, {}
        for key, case in c["cases"].items():
            params = case.copy()
            scale = params.pop("scale", {})
            part = {k: value*scale.get(k, 1) for k, value in nominal.items()}
            validate(part, "uf esr_ohm ohm")
            params.update(damper=part, limits=c["limits"], step_ns=c["step_ns"], stop_us=c["stop_us"])
            if key not in baselines:
                baselines[key] = assess(params, False)
            row = rows[key] = assess(params, True)
            row["damper"] = part
            for metric, limit in c["limits"].items():
                bound = max(row[metric], row["coarse"][metric], row["tail_bounds"][metric],
                            row["coarse"]["tail_bounds"][metric])
                if metric not in worst or bound > worst[metric]["bound"]:
                    worst[metric] = dict(case=key, bound=bound, margin=limit-bound,
                                         headroom_pct=100*(limit-bound)/limit)
                if row["coarse"]["tail_bounds"][metric] > limit and row["tail_bounds"][metric] <= limit and row[metric] <= limit:
                    row["unresolved"].append(metric+"_coarse_tail")
                    if not row["failed"]:
                        row["status"] = "unconfirmed"

        limiting = min(worst, key=lambda k: worst[k]["headroom_pct"])
        score = worst[limiting]["headroom_pct"]
        failed = [k for k, r in rows.items() if r["failed"]]
        unresolved = [k for k, r in rows.items() if r["unresolved"]]
        status = "over" if failed else "unconfirmed" if unresolved else "within"
        candidates[name] = dict(status=status, cases=rows, worst=worst, limiting=limiting,
                                headroom_pct=score, failed_cases=failed, unresolved_cases=unresolved)
        if status == "within" and (best is None or score > candidates[best]["headroom_pct"]):
            best = name

    pending = any(r["status"] == "unconfirmed" for r in candidates.values())
    status = "within" if best is not None else "unconfirmed" if pending else "over"
    return dict(criteria=c, baseline=baselines, candidates=candidates, selected=best,
                selected_headroom_pct=candidates[best]["headroom_pct"] if best is not None else None,
                passing_count=sum(r["status"] == "within" for r in candidates.values()),
                pending_count=sum(r["status"] == "unconfirmed" for r in candidates.values()),
                sampled_status=status, incomplete=best is None and any(
                    r["unresolved_cases"] for r in candidates.values()))
