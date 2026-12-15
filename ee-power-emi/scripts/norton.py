# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Identify per-line modal Norton equivalents from coherent multi-load measurements."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

import numpy as np

from prescan import number

PAIR = np.array([[1., 1.], [1., -1.]])
FIELDS = ["load_plus", "load_minus", "v1", "v2"]


def records(path):
    if path.suffix.lower() != ".json":
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)
        return
    for state, cfg in json.loads(path.read_text()).items():
        with (path.parent/cfg["capture"]).open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                row.update(state=state, role=cfg["role"])
                for k in ("load_plus", "load_minus"):
                    if k in cfg and k+"_re" not in row and k+"_im" not in row:
                        row[k+"_re"], row[k+"_im"] = cfg[k]
                yield row


def read(path):
    groups, skipped, seen = {}, {}, set()
    for row in records(path):
        hz, name, role = number(row["hz"]), row["state"].strip(), row["role"]
        group = groups.setdefault(hz, {})
        if hz <= 0 or not name or (hz, name) in seen or role not in ("fit", "check"):
            raise ValueError("Use positive Hz, distinct state names per tone and fit/check roles")
        seen.add((hz, name))
        if row.get("status", "ok") != "ok":
            skipped.setdefault(hz, []).append(name+"_unavailable")
            continue
        z1, z2, v1, v2 = [complex(number(row[k+"_re"+unit]), number(row[k+"_im"+unit]))
                          for k, unit in zip(FIELDS, ("", "", "_v", "_v"))]
        if not z1 or not z2:
            raise ValueError("Load impedances must be nonzero")
        group[name] = role, np.array([z1, z2]), np.array([v1, v2])
    if not groups:
        raise ValueError("No measurements")
    return groups, skipped


def coupled_fit(row, u, current, du, floor):
    # Samples are rows. The physical mapping I = I_N - Y V uses column vectors.
    coeff, _, rank, singular = np.linalg.lstsq(du, current.mean(axis=0)-current, rcond=None)
    weakest = float(singular[-1]*1e6/np.sqrt(len(u)))
    row.update(rank=int(rank), weakest_spread_uv=weakest,
               condition=float(singular[0]/singular[-1]) if rank == 2 else None)
    if rank < 2 or weakest < floor:
        row["reasons"].append("dependent_modes" if rank < 2 else "weak_joint_excitation")
        return None
    source = current + u @ coeff
    drive = source.mean(axis=0)
    y = coeff.T
    row["admittance_s"] = {key: [value.real, value.imag]
                           for key, value in zip(("cc", "cd", "dc", "dd"), y.flat)}
    for j, mode in enumerate(("cm", "dm")):
        row[mode].update(i_re_a=drive[j].real, i_im_a=drive[j].imag,
                         residual_ua=float(np.sqrt(np.mean(abs(source[:, j]-drive[j])**2))*1e6))
    return y, drive


def solve(hz, group, args, reasons, coupled):
    fit = [(z, v) for role, z, v in group.values() if role == "fit"]
    row = dict(hz=hz, fit_count=len(fit), checks=[], status="partial", reasons=reasons)
    if len({tuple(z) for z, _ in fit}) < (3 if coupled else 2):
        row["reasons"].append("need_distinct_fit_loads")
        return row
    z, v = map(np.array, zip(*fit))
    # Each modal load current is I_N - Y_s V. Center before fitting the slope.
    u = v @ PAIR / 2
    current = (v/z) @ PAIR / 2
    du = u-u.mean(axis=0)
    span = np.sqrt(np.mean(abs(du)**2, axis=0))*1e6
    for j, mode in enumerate(("cm", "dm")):
        row[mode] = dict(spread_uv=float(span[j]))
    if coupled:
        fit_result = coupled_fit(row, u, current, du, args.min_spread_uv)
        if fit_result is None:
            return row
        modal, drive = fit_result
    else:
        ys, drive = [], []
        for j, mode in enumerate(("cm", "dm")):
            if span[j] < args.min_spread_uv:
                row["reasons"].append(mode+"_low_spread")
                continue
            y = -np.vdot(du[:, j], current[:, j]-current[:, j].mean())/np.vdot(du[:, j], du[:, j])
            if not y:
                row["reasons"].append(mode+"_zero_admittance")
                continue
            source = current[:, j]+y*u[:, j]
            i = source.mean()
            ys.append(y)
            drive.append(i)
            row[mode].update(z_re=(1/y).real, z_im=(1/y).imag, i_re_a=i.real, i_im_a=i.imag,
                             residual_ua=float(np.sqrt(np.mean(abs(source-i)**2))*1e6))
        modal = np.diag(ys)
    if row["reasons"]:
        return row
    if args.reference not in group or group[args.reference][0] != "fit":
        row["reasons"].append("missing_fit_reference")
    matrix = PAIR @ modal @ PAIR/2
    for name, (role, load, measured) in group.items():
        if role != "check":
            continue
        if any(np.allclose(load, other, rtol=1e-10, atol=0) for other, _ in fit):
            row["reasons"].append(name+"_repeats_fit_load")
            continue
        try:
            predicted = np.linalg.solve(matrix+np.diag(1/load), PAIR @ drive)
        except np.linalg.LinAlgError:
            row["reasons"].append(name+"_singular")
            continue
        for line, actual, estimate in zip(("plus", "minus"), measured, predicted):
            row["checks"].append(dict(hz=hz, state=name, line=line, error_uv=float(abs(estimate-actual)*1e6),
                                      predicted_re_v=estimate.real, predicted_im_v=estimate.imag))
    if not row["checks"]:
        row["reasons"].append("need_independent_load")
    if any(c["error_uv"] > args.max_error_uv for c in row["checks"]):
        row["status"] = "over"
    elif not row["reasons"]:
        row["status"] = "ok"
    return row


def export(path, groups, rows, reference, coupled):
    columns = (["source_y_"+key for key in ("cc", "cd", "dc", "dd")] if coupled
               else ["source_cm", "source_dm"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        tmp = Path(directory)/"source.csv"
        with tmp.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["hz", "status", "v1_re_v", "v1_im_v", "v2_re_v", "v2_im_v",
                             "load_plus_re", "load_plus_im", "load_minus_re", "load_minus_im",
                             *(key+part for key in columns for part in ("_re", "_im"))])
            for row in rows:
                hz = row["hz"]
                if row["status"] != "ok":
                    writer.writerow([hz, row["status"], *([""]*(8+2*len(columns)))])
                    continue
                _, load, voltage = groups[hz][reference]
                params = ([part for key in ("cc", "cd", "dc", "dd") for part in row["admittance_s"][key]]
                          if coupled else [row[mode][k] for mode in ("cm", "dm") for k in ("z_re", "z_im")])
                writer.writerow([hz, "ok", *(t for x in [*voltage, *load] for t in (x.real, x.imag)),
                                 *params])
        tmp.replace(path)


def analyze(args):
    groups, skipped = read(args.capture)
    rows = [solve(hz, groups[hz], args, skipped.get(hz, []).copy(), args.coupled) for hz in sorted(groups)]
    if args.coupled:
        for row in rows:
            hz = row["hz"]
            diagonal = solve(hz, groups[hz], args, skipped.get(hz, []).copy(), False)
            row["diagonal_error_uv"] = max((c["error_uv"] for c in diagonal["checks"]), default=None)
    checks = [item for row in rows for item in row["checks"]]
    incomplete = any(row["reasons"] for row in rows)
    over = sum(row["status"] == "over" for row in rows)
    if args.export:
        sources = [args.capture]
        if args.capture.suffix.lower() == ".json":
            sources.extend(args.capture.parent/c["capture"] for c in json.loads(args.capture.read_text()).values())
        if args.export.resolve() in {p.resolve() for p in sources}:
            raise ValueError("Choose a separate export path")
        export(args.export, groups, rows, args.reference, args.coupled)
    return dict(tones=rows, model="coupled" if args.coupled else "diagonal",
                min_joint_spread_uv=min((r["weakest_spread_uv"] for r in rows if "weakest_spread_uv" in r), default=None),
                diagonal_worst_uv=max((r["diagonal_error_uv"] for r in rows if r.get("diagonal_error_uv") is not None), default=None),
                reference=args.reference, min_spread_uv=args.min_spread_uv,
                max_error_uv=args.max_error_uv, worst=max(checks, key=lambda c: c["error_uv"], default=None),
                accepted=sum(row["status"] == "ok" for row in rows), violations=over, incomplete=incomplete,
                sampled_status="over" if over else "partial" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--coupled", action="store_true", help="Fit a full complex 2x2 modal admittance")
    parser.add_argument("--reference", required=True)
    parser.add_argument("--min-spread-uv", type=number, required=True)
    parser.add_argument("--max-error-uv", type=number, required=True)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.min_spread_uv <= 0 or args.max_error_uv < 0:
        parser.error("Choose a positive spread floor and nonnegative error budget")
    try:
        report = analyze(args)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, AttributeError, np.linalg.LinAlgError, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "partial": 3}[report["sampled_status"]])
