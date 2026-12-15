"""Compare a shielded open via stub against a through line using 3D openEMS."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile


def sweep(path):
    samples = []
    for i, line in enumerate(path.read_text().splitlines()):
        hz, a, b, c, d = map(float, line.split())
        if hz != 15e9+i*50e6 or not all(map(math.isfinite, (a, b, c, d))):
            raise ValueError(f"Unexpected solver sample at row {i+1}")
        db = 20*math.log10(max(math.hypot(c, d), 1e-15))
        samples.append((hz, a, b, c, d, db, a*a+b*b+c*c+d*d))
    if len(samples) != 321:
        raise ValueError("Expected 321 frequency points from 15 to 31 GHz")
    return samples


def compare(stub, through, depth):
    if [r[0] for r in stub] != [r[0] for r in through]:
        raise ValueError("Frequency grids do not match")
    i = min(range(len(stub)), key=lambda j: stub[j][5]-through[j][5])
    freq = stub[i][0]/1e9
    ideal = 299.792458/(4*depth*2)
    return dict(depth_mm=depth, notch_ghz=freq, ideal_ghz=ideal,
                shift_percent=100*(freq/ideal-1), at_edge=i in (0, len(stub)-1),
                s21_db=stub[i][5], through_db=through[i][5],
                relative_db=stub[i][5]-through[i][5],
                min_through_db=min(r[5] for r in through),
                max_power_error=max(abs(r[6]-1) for r in stub+through))


def evaluate(cases):
    coarse, fine, short = cases["coarse"], cases["fine"], cases["short"]
    shift = abs(coarse["notch_ghz"]/fine["notch_ghz"]-1)
    errors = []
    for name, row in cases.items():
        if row["at_edge"] or row["relative_db"] > -20:
            errors.append(name+" missing interior notch")
        if row["min_through_db"] < -1 or row["max_power_error"] > .05:
            errors.append(name+" through response or power balance")
    if shift > .03:
        errors.append("mesh shift over 3 percent")
    if short["notch_ghz"] <= fine["notch_ghz"]:
        errors.append("shorter pin did not raise notch frequency")
    return dict(cases=cases, mesh_shift_percent=100*shift, errors=errors,
                status="failed" if errors else "passed")


def run(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    cases = {}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        target = Path(tmp)/"results.csv"
        with target.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["cell_mm", "depth_mm", "hz", "s11_re", "s11_im", "s21_re",
                             "s21_im", "s21_db", "power_sum"])
            for cell, label in ((.05, "coarse"), (.025, "fine")):
                for depth in ([0, 1.4] if label == "coarse" else [0, 1.4, 1.2]):
                    with tempfile.TemporaryDirectory(dir=tmp) as folder:
                        cmd = ["octave-cli", "-qfH", Path(__file__).resolve().with_suffix(".m"),
                               str(depth), str(cell), "4"]
                        proc = subprocess.run(cmd, cwd=folder, stdout=subprocess.PIPE,
                                              stderr=subprocess.STDOUT, text=True)
                        if proc.returncode or "before the end-criteria" in proc.stdout:
                            raise ValueError(f"{cell} mm mesh, {depth} mm stub: {proc.stdout[-1300:]}")
                        data = sweep(Path(folder)/"sweep.dat")
                        writer.writerows((cell, depth, *row) for row in data)
                        if depth == 0:
                            through = data
                        else:
                            cases[label if depth == 1.4 else "short"] = compare(data, through, depth)
        target.replace(output)
    return evaluate(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".csv":
        parser.error("Choose a CSV path for all five sweeps")
    try:
        result = run(args.output)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))
    raise SystemExit(int(bool(result["errors"])))
