"""Run local dipole and shielded stub field models with mesh comparisons."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RF = ROOT / "ee-rf/scripts"
CHECK = ROOT / "ee-sim-verify/scripts/check.py"


def missing_tools(directory):
    missing = [name for name in ("octave-cli", "openEMS", "uv") if not shutil.which(name)]
    if "octave-cli" not in missing:
        probe = subprocess.run(["octave-cli", "-qfH", "--eval", "pkg load csxcad; pkg load openems;"],
                               cwd=directory, capture_output=True, text=True)
        if probe.returncode:
            missing.append("Octave csxcad/openems: " + (probe.stderr or probe.stdout).strip())
    return missing


def read_json(directory, *command):
    proc = subprocess.run(command, cwd=directory, capture_output=True, text=True)
    if proc.returncode:
        raise ValueError(f"{' '.join(map(str, command))}: {(proc.stderr or proc.stdout)[-2000:]}")
    return json.loads(proc.stdout)


def verify(rows, patterns, reader):
    errors = []
    for cell, row in rows.items():
        pattern = patterns[cell]
        far = row["far_field"]
        tests = {
            "mean directivity": abs(pattern["mean_directivity"]-1) < .1,
            "peak angle": abs(pattern["peak_theta_deg"]-90) <= 10,
            "axial suppression": pattern["axial_suppression_db"] > 15,
            "integrated peak": abs(pattern["inferred_peak_dbi"]-far["peak_directivity_dbi"]) < .5,
            "interior S11 minimum": not row["at_edge"] and row["minimum_db"] < -5,
            "maximum S11": row["maximum_db"] < .1,
            "peak directivity": 1 < far["peak_directivity_dbi"] < 3,
            "radiation efficiency": .8 < far["radiation_efficiency"] < 1.2,
        }
        errors.extend(f"{cell} mm: {key}" for key, passed in tests.items() if not passed)
    fine = rows[3]
    delta = abs(rows[4]["minimum_hz"]/fine["minimum_hz"]-1)
    if not delta < .1:
        errors.append("relative frequency shift")
    if reader["samples"] != fine["samples"]:
        errors.append("Touchstone sample count")
    if not abs(reader["minimum"]-fine["minimum_db"]) < 1e-7:
        errors.append("Touchstone minimum depth")
    if not abs(reader["minimum_at"]-fine["minimum_hz"]) < 1:
        errors.append("Touchstone minimum frequency")
    return delta, errors


def run(directory):
    missing = missing_tools(directory)
    if missing:
        return 3, dict(status="missing", missing=missing)
    rows, patterns = {}, {}
    for cell in (4, 3):
        trace = directory / f"mesh-{cell}.s1p"
        rows[cell] = read_json(directory, sys.executable, RF/"dipole.py", trace,
                               "--cell-mm", str(cell), "--far-hz", "2.2e9")
        patterns[cell] = read_json(directory, sys.executable, RF/"pattern.py", trace.with_suffix(".csv"))
    reader = read_json(directory, "uv", "run", CHECK, "rf", directory/"mesh-3.s1p")
    delta, errors = verify(rows, patterns, reader)
    stub = read_json(directory, sys.executable, ROOT/"ee-pcb-layout/scripts/stub_em.py", directory/"stub.csv",
                     "--touchstone", directory/"ports")
    stub["readback"] = read_json(directory, "uv", "run", Path(__file__).resolve().with_name("stub_readback.py"),
                                 directory/"stub.csv", directory/"ports")
    for name, network in stub["networks"].items():
        check = read_json(directory, "uv", "run", RF/"passivity.py", directory/"ports"/(name+".s2p"),
                          "--power-tolerance", ".02", "--max-lossless", ".02", "--max-reciprocity", ".01")
        network["coherent_power_ratio"] = check["tests"]["power_ratio"]["maximum"]
        network["lossless_spectral_error"] = check["tests"]["lossless"]["maximum"]
    for key, expected in (("fine", 21.75), ("short", 25.15)):
        if abs(stub["cases"][key]["notch_ghz"]-expected) > .5:
            errors.append(f"Unexpected {key} stub frequency")
    return int(bool(errors)), dict(stub=stub, status="failed" if errors else "passed", errors=errors,
                                   relative_shift=delta, meshes=rows, patterns=patterns, readback=reader)


def main():
    try:
        with tempfile.TemporaryDirectory() as tmp:
            code, report = run(Path(tmp))
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
        return code
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        print(json.dumps(dict(status="failed", error=str(exc)), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
