# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Predict two LISN line voltages from a direct-through capture and a choke S4P."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
import skrf

from modes import dbuv
from prescan import number

# Columns excite common and differential per-line voltages.
PAIR = np.array([[1., 1.], [1., -1.]])


def admittance(pair):
    r, x = map(number, pair)
    return 1/complex(r, x)


def source_matrix(setup, row):
    if any(k.startswith("source_y_") for k in row):
        modal = np.array([complex(number(row["source_y_"+k+"_re"]), number(row["source_y_"+k+"_im"]))
                          for k in ("cc", "cd", "dc", "dd")]).reshape(2, 2)
    else:
        modal = np.diag([admittance(setup[k]) for k in ("source_cm", "source_dm")])
    return PAIR @ modal @ PAIR/2


def termination(cfg):
    return np.diag([admittance(cfg[k]) for k in ("load_plus", "load_minus")])


def predict(s, root, source, load, baseline):
    y = np.zeros((4, 4), complex)
    y[:2, :2], y[2:, 2:] = source, load
    # Recover the Norton currents that would produce each through voltage.
    drive = np.zeros((4, 2), complex)
    drive[:2] = (source + load) @ PAIR
    identity = np.eye(4)
    matrix = identity - s + (root[:, None]*y*root) @ (identity + s)
    waves = np.linalg.solve(matrix, root[:, None]*drive)
    volts = root[:, None]*((identity + s) @ waves)
    h = PAIR @ volts[2:]/2
    cm, dm = PAIR @ baseline/2
    out = h @ [cm, dm]
    plus, minus = PAIR @ out
    result = dict(cm_dbuv=float(dbuv(out[0])), dm_dbuv=float(dbuv(out[1])),
                  cm_from_dm_dbuv=float(dbuv(h[0, 1]*dm)), dm_from_cm_dbuv=float(dbuv(h[1, 0]*cm)))
    for line, before, after in zip(("plus", "minus"), baseline, (plus, minus)):
        result[line+"_dbuv"] = float(dbuv(after))
        result[line+"_re_v"] = after.real
        result[line+"_im_v"] = after.imag
        result[line+"_through_re_v"] = before.real
        result[line+"_through_im_v"] = before.imag
        # A displayed floor is not a measured amplitude.
        result[line+"_insertion_db"] = (float(dbuv(before)-dbuv(after))
                                        if min(dbuv(before), dbuv(after)) > -300 else None)
    return result


def summarize(rows, missing):
    worst = min(rows, key=lambda row: row["margin_db"], default=None)
    failed = sum(row["margin_db"] < 0 for row in rows)
    return dict(worst=worst, violations=failed, samples=len(rows), tones=rows,
                sampled_status="over" if failed else "partial" if missing else "within")


def overrides(row, keys, prefix=""):
    return {k: [number(row[prefix+k+"_re"]), number(row[prefix+k+"_im"])]
            for k in keys if prefix+k+"_re" in row or prefix+k+"_im" in row}


def analyze(path, capture):
    cfg = json.loads(path.read_text())
    ports = cfg["ports"]
    if sorted(ports) != [1, 2, 3, 4] or any(type(i) is not int for i in ports):
        raise ValueError("Map source +/− and load +/− to distinct one-based ports")
    order = np.array(ports)-1
    network = skrf.Network(str(path.parent/cfg["network"]))
    if (network.nports != 4 or not np.all(network.port_modes == "S")
            or not np.isfinite(network.f).all() or not np.all(np.diff(network.f) > 0)
            or not np.isfinite(network.s).all() or not np.isfinite(network.z0).all()
            or np.any(network.z0.imag) or np.any(network.z0.real <= 0)):
        raise ValueError("Expected finite single-ended four-port sweep with real positive references")
    reserve = number(cfg["reserve_db"])
    limit = number(cfg["limit_dbuv"])
    if reserve < 0 or limit-reserve <= -300:
        raise ValueError("Use nonnegative reserve and a target above the display floor")
    alternatives = cfg.get("load_cases", {})
    keys = ("load_plus", "load_minus")
    for name, trial in alternatives.items():
        if not name or name == "original" or not trial or not set(trial) <= set(keys):
            raise ValueError("Use a named load case with load_plus and/or load_minus")
    cases = {name: [] for name in ("original", *alternatives)}
    missing = []
    with (capture or path.parent/cfg["baseline"]).open(encoding="utf-8-sig", newline="") as f:
        previous = 0
        for row in csv.DictReader(f):
            hz = number(row["hz"])
            if hz <= previous:
                raise ValueError("Expected increasing positive frequencies")
            previous = hz
            if row["status"] != "ok":
                missing.append(dict(hz=hz, reason=row["status"]))
                continue
            i = np.searchsorted(network.f, hz)
            i = min(range(max(0, i-1), min(i+1, len(network.f))), key=lambda j: abs(network.f[j]-hz))
            if abs(network.f[i]-hz) > hz*1e-9:
                missing.append(dict(hz=hz, reason="no_network_sample"))
                continue
            baseline = np.array([complex(number(row[k+"_re_v"]), number(row[k+"_im_v"]))
                                 for k in ("v1", "v2")])
            setup = cfg | overrides(row, ("source_cm", "source_dm", *keys))
            source = source_matrix(setup, row)
            original = termination(setup)
            norton = (source + original) @ baseline
            s = network.s[i][order][:, order]
            root = np.sqrt(network.z0[i, order].real)
            for name, rows in cases.items():
                if name == "original":
                    load, through = original, baseline
                else:
                    load = termination(setup | alternatives[name] | overrides(row, keys, name+"_"))
                    through = np.linalg.solve(source + load, norton)
                result = predict(s, root, source, load, through)
                line = max(("plus", "minus"), key=lambda key: result[key+"_dbuv"])
                peak = result[line+"_dbuv"]
                rows.append(dict(case=name, hz=hz, line=line, peak_dbuv=peak,
                                 margin_db=limit-reserve-peak, **result))
    if not cases["original"] and not missing:
        raise ValueError("Empty baseline")
    original_rows = cases.pop("original")
    report = summarize(original_rows, missing)
    trials = {}
    for name, rows in cases.items():
        for row, ref in zip(rows, original_rows):
            for line in ("plus", "minus"):
                a, b = row[line+"_dbuv"], ref[line+"_dbuv"]
                row[line+"_change_db"] = a-b if min(a, b) > -300 else None
        trials[name] = summarize(rows, missing)
    worst = min((row for rows in [original_rows, *cases.values()] for row in rows),
                key=lambda row: row["margin_db"], default=None)
    return dict(**report, incomplete=bool(missing), skipped=missing, load_cases=trials,
                envelope_worst=worst, limit_dbuv=limit, reserve_db=reserve)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--capture", type=Path, help="Override baseline with modes.py CSV")
    args = parser.parse_args()
    try:
        report = analyze(args.config, args.capture)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError,
            AttributeError, np.linalg.LinAlgError, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "partial": 3}[report["sampled_status"]])
