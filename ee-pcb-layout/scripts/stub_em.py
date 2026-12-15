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
        hz, a, b, c, d, e, f = map(float, line.split())
        if hz != 15e9+i*50e6 or not all(map(math.isfinite, (a, b, c, d, e, f))):
            raise ValueError(f"Unexpected solver sample at row {i+1}")
        samples.append((hz, complex(a, b), complex(c, d), complex(e, f)))
    if len(samples) != 321:
        raise ValueError("Expected 321 frequency points from 15 to 31 GHz")
    return samples


def scatter(forward, reverse):
    # Each excitation is normalized by its driven incident wave.
    # B = S A, with A = [[1, q], [p, 1]]. Keep both passive incident waves.
    if not forward or [r[0] for r in forward] != [r[0] for r in reverse]:
        raise ValueError("Drive sweeps must share a nonempty frequency grid")
    rows = []
    for (hz, r1, t1, p), (_, r2, t2, q) in zip(forward, reverse):
        det = 1-p*q
        if abs(det) < 1e-10:
            raise ValueError(f"Dependent port excitations at {hz} Hz")
        s11, s21 = (r1-p*t2)/det, (t1-p*r2)/det
        s12, s22 = (t2-q*r1)/det, (r2-q*t1)/det
        db = 20*math.log10(max(abs(s21), 1e-15))
        rows.append((hz, s11.real, s11.imag, s21.real, s21.imag, db, abs(s11)**2+abs(s21)**2,
                     s12.real, s12.imag, s22.real, s22.imag, abs(s12)**2+abs(s22)**2,
                     abs(s21-s12), abs(s11.conjugate()*s12+s21.conjugate()*s22),
                     max(abs(p), abs(q))))
    return rows


def diagnostics(rows):
    return dict(max_reciprocity_error=max(r[12] for r in rows),
                max_unitarity_error=max(max(abs(r[6]-1), abs(r[11]-1), r[13]) for r in rows),
                max_passive_incident_ratio=max(r[14] for r in rows))


def write_network(path, rows, cell, depth):
    with path.open("w") as stream:
        stream.write(f"! Shielded strip, mesh {cell} mm, pin {depth} mm, epsilon_r 4\n# Hz S RI R 50\n")
        for row in rows:
            stream.write(" ".join(f"{x:.15g}" for x in row[:5]+row[7:11])+"\n")


def simulate(tmp, depth, cell, port):
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        cmd = ["octave-cli", "-qfH", Path(__file__).resolve().with_suffix(".m"),
               str(depth), str(cell), "4", str(port)]
        proc = subprocess.run(cmd, cwd=folder, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
        if proc.returncode or "before the end-criteria" in proc.stdout:
            raise ValueError(f"{cell} mm mesh, {depth} mm stub, port {port}: {proc.stdout[-1300:]}")
        return sweep(Path(folder)/"sweep.dat")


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


def run(output, touchstone=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    cases, networks = {}, {}
    if touchstone:
        touchstone.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        target = Path(tmp)/"results.csv"
        with target.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["cell_mm", "depth_mm", "hz", "s11_re", "s11_im", "s21_re",
                             "s21_im", "s21_db", "power_sum", "s12_re", "s12_im", "s22_re", "s22_im",
                             "reverse_power_sum", "reciprocity_error", "column_overlap", "passive_incident_ratio"])
            for cell, label in ((.05, "coarse"), (.025, "fine")):
                for depth in ([0, 1.4] if label == "coarse" else [0, 1.4, 1.2]):
                    name = label+"-through" if depth == 0 else label if depth == 1.4 else "short"
                    data = scatter(simulate(tmp, depth, cell, 1), simulate(tmp, depth, cell, 2))
                    writer.writerows((cell, depth, *row) for row in data)
                    networks[name] = diagnostics(data)
                    if touchstone:
                        with tempfile.TemporaryDirectory(dir=touchstone) as stage:
                            trace = Path(stage)/(name+".s2p")
                            write_network(trace, data, cell, depth)
                            trace.replace(touchstone/trace.name)
                    if depth == 0:
                        through = data
                    else:
                        cases[name] = compare(data, through, depth)
        target.replace(output)
    result = evaluate(cases)
    result["networks"] = networks
    for name, metrics in networks.items():
        if metrics["max_reciprocity_error"] > .01 or metrics["max_unitarity_error"] > .05:
            result["errors"].append(name+" reciprocity or lossless power balance")
            result["status"] = "failed"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--touchstone", type=Path, help="Directory for five 50-ohm S2P files")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".csv":
        parser.error("Choose a CSV path for all five sweeps")
    try:
        result = run(args.output, args.touchstone)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))
    raise SystemExit(int(bool(result["errors"])))
