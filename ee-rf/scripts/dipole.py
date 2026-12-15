"""Run an openEMS strip dipole model and export a one-port Touchstone file."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile


def summarize(path):
    samples = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith(("!", "#")):
            continue
        f, re, im = map(float, line.split())
        magnitude = math.hypot(re, im)
        if not (0 < f < math.inf and math.isfinite(magnitude)):
            raise ValueError("Invalid solver output")
        gamma = complex(re, im)
        z = 50*(1+gamma)/(1-gamma) if gamma != 1 else None
        samples.append((f, 20*math.log10(max(magnitude, 1e-15)), z))
    if len(samples) != 241 or any(a[0] >= b[0] for a, b in zip(samples, samples[1:])):
        raise ValueError("Expected a complete 241-point sweep")
    freq, depth, impedance = min(samples, key=lambda row: row[1])
    return dict(samples=len(samples), minimum_hz=freq, minimum_db=depth,
                resistance_at_min_ohm=impedance.real if impedance is not None else None,
                reactance_at_min_ohm=impedance.imag if impedance is not None else None,
                maximum_db=max(x[1] for x in samples),
                at_edge=freq in (samples[0][0], samples[-1][0]))


def far_field(path, frequency):
    incident, accepted, radiated, peak = map(float, path.read_text().split())
    if not all(math.isfinite(x) and x > 0 for x in (incident, accepted, radiated, peak)):
        raise ValueError("Expected positive finite powers and directivity")
    return dict(frequency_hz=frequency, accepted_fraction=accepted/incident,
                radiation_efficiency=radiated/accepted, total_efficiency=radiated/incident,
                peak_directivity_dbi=10*math.log10(peak),
                peak_realized_gain_dbi=10*math.log10(peak*radiated/incident))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--length-mm", type=float, default=60)
    p.add_argument("--cell-mm", type=float, default=3)
    p.add_argument("--box-half-mm", type=float, default=100)
    p.add_argument("--far-hz", type=float, help="Also write a matching .csv angular grid at this Hz")
    a = p.parse_args()
    tip, step, extent = a.length_mm/2, a.cell_mm, a.box_half_mm
    if not (all(map(math.isfinite, [tip, step, extent])) and tip > 1 and step > 0
            and extent > tip+8*step):
        p.error("Check dimensions: both arms must fit inside the eight-cell PML")
    if a.output.suffix.lower() != ".s1p":
        p.error("Choose a .s1p output")
    f0 = 299792458/(4*tip*1e-3)
    if a.far_hz is not None and not .65*f0 <= a.far_hz <= 1.25*f0:
        p.error("Choose --far-hz inside the S11 sweep")
    try:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
            script = Path(__file__).resolve().with_suffix(".m")
            subprocess.run(["octave-cli", "-qfH", script, str(tip), str(step), str(extent),
                            str(a.far_hz or 0)],
                           cwd=tmp, stdout=sys.stderr, check=True)
            trace = Path(tmp, "dipole.s1p")
            report = summarize(trace)
            report.update(length_mm=2*tip, cell_mm=step, box_half_mm=extent,
                          reference_half_wave_hz=299792458/(4*tip*1e-3))
            if a.far_hz is not None:
                report["far_field"] = far_field(Path(tmp)/"power.dat", a.far_hz)
                pattern = a.output.with_suffix(".csv")
                (Path(tmp)/"pattern.csv").replace(pattern)
                report["pattern"] = pattern.name
            trace.replace(a.output)
            print(json.dumps(report, indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
