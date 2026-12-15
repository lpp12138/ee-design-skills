"""Integrate a complete regular spherical grid of linear power directivity."""
import argparse
import csv
import json
import math
from pathlib import Path


def summarize(path):
    grid = {}
    with path.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            theta, phi, value = (float(row[k]) for k in
                                 ("theta_deg", "phi_deg", "directivity_linear"))
            if not (0 <= theta <= 180 and 0 <= phi < 360 and math.isfinite(value) and value >= 0):
                raise ValueError("Check angular ranges and nonnegative linear directivity")
            if (theta, phi) in grid:
                raise ValueError(f"Duplicate sample at {theta}, {phi}")
            grid[theta, phi] = value
    angles = sorted({t for t, p in grid})
    azimuths = sorted({p for t, p in grid})
    n, m = len(angles)-1, len(azimuths)
    if n < 2 or m < 2 or (n+1)*m != len(grid):
        raise ValueError("Expected complete angular grid including both poles")
    for seq, step in ((angles, 180/n), (azimuths, 360/m)):
        if any(not math.isclose(x, i*step, abs_tol=1e-6) for i, x in enumerate(seq)):
            raise ValueError("Expected regular theta [0,180] and phi [0,360) grids")

    # Average each periodic azimuth ring. The solid-angle measure is sin(theta)
    # dtheta dphi, with zero weight at both poles. Simpson for even intervals,
    # composite trapezoids otherwise.
    rings = [math.fsum(grid[t, p] for p in azimuths)/m for t in angles]
    weighted = [rings[i]*math.sin(i*math.pi/n) for i in range(1, n)]
    if n % 2:
        integral = math.fsum(weighted)*math.pi/n
    else:
        integral = (4*math.fsum(weighted[::2])+2*math.fsum(weighted[1::2]))*math.pi/(3*n)
    mean = integral/2
    if mean <= 0:
        raise ValueError("No positive power away from the poles")
    peak = max(grid.values())
    theta, phi = min(key for key, value in grid.items() if value == peak)
    axial = max(grid[t, p] for t in (angles[0], angles[-1]) for p in azimuths)
    return dict(samples=len(grid), mean_directivity=mean,
                inferred_peak_dbi=10*math.log10(peak/mean),
                peak_theta_deg=theta, peak_phi_deg=phi,
                axial_suppression_db=-10*math.log10(max(axial/peak, 1e-30)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.csv), indent=2, allow_nan=False))
    except (OSError, csv.Error, KeyError, ValueError, TypeError, ArithmeticError) as exc:
        parser.error(str(exc))
