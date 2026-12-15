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


def predict(s, root, cfg, baseline):
    source = PAIR @ np.diag([admittance(cfg[k]) for k in ("source_cm", "source_dm")]) @ PAIR/2
    load = np.diag([admittance(cfg[k]) for k in ("load_plus", "load_minus")])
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
    return dict(plus_dbuv=float(dbuv(plus)), minus_dbuv=float(dbuv(minus)),
                cm_dbuv=float(dbuv(out[0])), dm_dbuv=float(dbuv(out[1])),
                cm_from_dm_dbuv=float(dbuv(h[0, 1]*dm)), dm_from_cm_dbuv=float(dbuv(h[1, 0]*cm)),
                plus_re_v=plus.real, plus_im_v=plus.imag, minus_re_v=minus.real, minus_im_v=minus.imag)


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
    rows, missing = [], []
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
            result = predict(network.s[i][order][:, order], np.sqrt(network.z0[i, order].real),
                             cfg | {k: [number(row[k+"_re"]), number(row[k+"_im"])]
                                    for k in ("source_cm", "source_dm", "load_plus", "load_minus")
                                    if k+"_re" in row or k+"_im" in row}, baseline)
            line = max(("plus", "minus"), key=lambda key: result[key+"_dbuv"])
            peak = result[line+"_dbuv"]
            rows.append(dict(hz=hz, line=line, peak_dbuv=peak, margin_db=limit-reserve-peak, **result))
    if not rows and not missing:
        raise ValueError("Empty baseline")
    worst = min(rows, key=lambda row: row["margin_db"], default=None)
    failed = sum(row["margin_db"] < 0 for row in rows)
    return dict(worst=worst, violations=failed, incomplete=bool(missing), skipped=missing,
                limit_dbuv=limit, reserve_db=reserve, samples=len(rows), tones=rows,
                sampled_status="over" if failed else "partial" if missing else "within")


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
