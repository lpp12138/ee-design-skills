# /// script
# requires-python = ">=3.10"
# dependencies = ["scikit-rf", "numpy"]
# ///
"""Check all complex entries in the five openEMS Touchstone exports against CSV."""
import csv
import json
from pathlib import Path
import sys

import numpy as np
import skrf


def verify(path, directory):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    cases = {"coarse-through": (.05, 0), "fine-through": (.025, 0), "coarse": (.05, 1.4),
             "fine": (.025, 1.4), "short": (.025, 1.2)}
    worst = 0.
    for name, geometry in cases.items():
        selected = [r for r in rows if (float(r["cell_mm"]), float(r["depth_mm"])) == geometry]
        net = skrf.Network(str(directory/(name+".s2p")))
        if (net.nports != 2 or len(selected) != 321 or not np.all(net.z0 == 50)
                or not np.array_equal(net.f, [float(r["hz"]) for r in selected])):
            raise ValueError(f"{name}: port count, reference or grid mismatch")
        for i, j in np.ndindex(2, 2):
            key = f"s{i+1}{j+1}"
            expected = [complex(float(r[key+"_re"]), float(r[key+"_im"])) for r in selected]
            delta = float(np.max(np.abs(net.s[:, i, j]-expected)))
            if not delta < 1e-12:
                raise ValueError(f"{name}: complex {key} readback error {delta}")
            worst = max(worst, delta)
    return dict(files=len(cases), complex_values=321*4*len(cases), max_error=worst)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]), Path(sys.argv[2]))))
