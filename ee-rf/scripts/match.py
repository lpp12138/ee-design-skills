# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Compare lossless lumped matching candidates on a one-port Touchstone sweep."""
import argparse
import json
import numpy as np
import skrf


def predict(network, elements):
    # Use normalized wave ratios so open and short loads remain representable.
    g = network.s[:, 0, 0].copy()
    z0 = network.z0[:, 0].real
    w = 2*np.pi*network.f
    for item in elements:
        kind, raw = item.split(":")
        value = float(raw)
        if kind not in ("SL", "SC", "PL", "PC") or not np.isfinite(value) or value <= 0:
            raise ValueError(f"Expected SL/SC/PL/PC and positive nH or pF, got {item}")
        z = 1j*w*value*1e-9 if kind[1] == "L" else 1/(1j*w*value*1e-12)
        if kind[0] == "S":
            term = z/z0*(1-g)
            g = (2*g + term)/(2 + term)
        else:
            term = z0/z*(1+g)
            g = (2*g - term)/(2 + term)
    db = 20*np.log10(np.maximum(abs(g), 1e-15))
    i = int(db.argmax())
    return dict(load_to_source=elements, worst_db=float(db[i]), worst_hz=float(network.f[i]),
                s11_db=db.tolist())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("load")
    p.add_argument("--candidate", action="append", required=True,
                   help="comma-separated elements from load to source, e.g. PL:3.3,SC:1")
    a = p.parse_args()
    try:
        n = skrf.Network(a.load)
        if (n.nports != 1 or not len(n.f) or not np.isfinite(n.s).all()
                or not np.isfinite(n.f).all() or np.any(n.f <= 0) or np.any(np.diff(n.f) <= 0)
                or not np.isfinite(n.z0).all() or np.any(n.z0.real <= 0) or np.any(n.z0.imag)):
            raise ValueError("Expected one port, real positive reference and increasing positive Hz")
        baseline = predict(n, [])
        options = [predict(n, c.upper().split(",")) for c in a.candidate]
        options.sort(key=lambda row: row["worst_db"])
        print(json.dumps(dict(frequency_hz=n.f.tolist(), reference_ohm=n.z0[:,0].real.tolist(),
                              baseline=baseline, candidates=options), allow_nan=False, indent=2))
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
