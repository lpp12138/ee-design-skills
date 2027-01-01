# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Verify one I/Q correction over an explicit set of signed tone offsets."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from iq_balance import apply, fit, load, settings, validate


def sweep(path):
    plan = settings(path)
    if not isinstance(plan, dict) or set(plan) != {"calibration", "verification", "max_condition", "targets"}:
        raise ValueError("Expected calibration, verification, max_condition and targets")
    ref, common = plan["calibration"], plan["verification"]
    if not isinstance(ref, dict) or set(ref) != {"capture","config"}:
        raise ValueError("Specify calibration capture and config")
    if not isinstance(common, dict) or {"offset_hz","sigmf"} & common.keys():
        raise ValueError("Specify offset and SigMF selection per target")
    limit = plan["max_condition"]
    if type(limit) not in (float,int) or not math.isfinite(limit) or limit < 1:
        raise ValueError("Invalid matrix condition limit")
    root = path.parent
    source = root/ref["capture"]
    training = load(source, settings(root/ref["config"]))
    cal = fit(source, *training)
    targets = plan["targets"]
    if not isinstance(targets,list) or not targets:
        raise ValueError("Provide at least one required tone")
    grid = {}
    for target in targets:
        if not isinstance(target,dict) or set(target)-{"offset_hz","capture","sigmf"}:
            raise ValueError("Expected an offset with optional capture and SigMF selection")
        f = target["offset_hz"]
        validate(dict(common,offset_hz=f))
        if f in grid or ("sigmf" in target and "capture" not in target):
            raise ValueError("Duplicate offset or missing SigMF capture")
        grid[f] = target
    if any(common[k]!=training[2][k] for k in ("center_hz","sample_rate_hz")):
        raise ValueError("Calibration and sweep must share center and rate")
    criteria = dict(calibration=training[2], verification=common, offsets_hz=sorted(grid),
                    calibration_sha256=hashlib.sha256(training[0].astype("<c16",copy=False).tobytes()).hexdigest(),
                    max_condition=limit)
    result = dict(criteria=criteria, calibration=cal, points=[], missing_hz=[], failed_hz=[],
                  unconfirmed_hz=[], frequency_hz=[], worst=None, correction=None)
    used, hashes = {}, set()
    channel = None
    for f in sorted(grid):
        target = grid[f]
        hz = common["center_hz"]+f
        if "capture" not in target:
            result["missing_hz"].append(hz)
            continue
        filename = root/target["capture"]
        config = dict(common,offset_hz=f)
        if "sigmf" in target:
            config["sigmf"] = target["sigmf"]
        record = load(filename, config)
        data, first, _, meta = record
        if meta:
            if channel is not None and channel != meta["channel"]:
                raise ValueError("Use a single verification channel throughout the sweep")
            channel = meta["channel"]
        stat = (Path(meta["dataset"]) if meta else filename).stat()
        spans = used.setdefault((stat.st_dev,stat.st_ino), [])
        end = first+len(data)
        digest = hashlib.sha256(data.astype("<c16",copy=False).tobytes()).hexdigest()
        if digest in hashes or any(first < b and end > a for a,b in spans):
            raise ValueError("Overlapping or duplicated verification data across offsets")
        hashes.add(digest)
        spans.append((first,end))
        row = apply(filename,record,source,training,cal,limit)
        row.pop("calibration")
        if "correction" in row:
            result["correction"] = row.pop("correction")
        row.update(hz=hz, offset_hz=f)
        result["points"].append(row)
        if row["incomplete"]:
            result["unconfirmed_hz"].append(hz)
            continue
        result["frequency_hz"].append(hz)
        if row["sampled_status"] == "over":
            result["failed_hz"].append(hz)
        after = row["after"]
        margin = after["limit_pct"]-after["upper_pct"]
        if result["worst"] is None or margin < result["worst"]["margin_pct"]:
            result["worst"] = dict(hz=hz, offset_hz=f, margin_pct=margin, irr_db=after["irr_db"])
    criteria["measurements"] = [dict(offset_hz=r["offset_hz"], samples=r["samples"],
                                     sigmf=r["criteria"]["verification"].get("sigmf"))
                                for r in result["points"]]
    incomplete = bool(result["missing_hz"] or result["unconfirmed_hz"])
    result.update(incomplete=incomplete, verified_count=len(result["frequency_hz"]),
                  sampled_status="over" if result["failed_hz"] else "unconfirmed" if incomplete else "within")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("--svg", type=Path, help="New SVG of the signed tone grid and image bounds")
    args = parser.parse_args()
    try:
        report = sweep(args.plan)
        payload = json.dumps(report,indent=2,allow_nan=False)
        if args.svg:
            from iq_plot import svg
            plot = svg(report)
            with args.svg.open("x", encoding="utf-8") as stream:
                stream.write(plot)
        print(payload)
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, AttributeError,
            np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[report["sampled_status"]])
