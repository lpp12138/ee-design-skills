"""Generate one-port calibration standards with an offset line and nonideal termination."""
import argparse
import cmath
import json
import math
from pathlib import Path
import tempfile


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return float(value)


def generate(model, frequencies, z0):
    """Yield reflection at the reference plane for each requested frequency in Hz."""
    kind = model["kind"]
    key = {"open": "capacitance_ff", "short": "inductance_ph", "load": "resistance_ohm"}[kind]
    unknown = set(model)-{"kind", key, "delay_ps", "line_ohm", "loss_db", "min_hz", "max_hz"}
    if unknown:
        raise ValueError("Unexpected model fields: "+", ".join(sorted(unknown)))
    delay = number(model.get("delay_ps", 0))*1e-12
    line = number(model.get("line_ohm", z0))
    loss = number(model.get("loss_db", 0))
    low = number(model.get("min_hz", 0))
    high = number(model["max_hz"]) if "max_hz" in model else math.inf
    if min(z0, line) <= 0 or min(delay, loss, low) < 0 or high < low:
        raise ValueError("Check impedances, offset delay, loss and frequency range")
    if kind == "load":
        resistance = number(model[key])
        if resistance <= 0:
            raise ValueError("Expected positive resistance_ohm")
    else:
        if not isinstance(model[key], list) or not 1 <= len(model[key]) <= 4:
            raise ValueError("Supply one to four coefficients in ascending order")
        coefficients = list(map(number, model[key]))
    step = (line-z0)/(line+z0)
    for f in frequencies:
        if not low <= f <= high:
            raise ValueError(f"{f} Hz outside standard definition")
        if kind == "load":
            end = (resistance-line)/(resistance+line)
        else:
            value = 0.
            for c in reversed(coefficients):
                value = value*(f*1e-9)+c
            if value < 0 or not math.isfinite(value):
                raise ValueError(f"Invalid {key} at {f} Hz")
            if kind == "open":
                y = 2j*math.pi*f*value*1e-15*line
                end = (1-y)/(1+y)
            else:
                z = 2j*math.pi*f*value*1e-12/line
                end = (z-1)/(z+1)
        # Propagate to the line input and change reference from line to z0.
        reflection = end*10**(-loss/10)*cmath.exp(-4j*math.pi*f*delay)
        gamma = (reflection+step)/(1+step*reflection)
        if not cmath.isfinite(gamma):
            raise ValueError("Nonfinite reflection")
        yield gamma


def write(path, export):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    grid = cfg.pop("frequency_hz")
    z0 = number(cfg.pop("z0_ohm"))
    if not isinstance(grid, list) or not grid:
        raise ValueError("Supply frequency_hz as an array")
    hz = list(map(number, grid))
    if any(a >= b for a, b in zip(hz, hz[1:])):
        raise ValueError("Use strictly increasing frequencies")
    values = list(generate(cfg, hz, z0))
    if export.suffix.lower() != ".s1p" or (export.exists() and export.samefile(path)):
        raise ValueError("Choose a separate .s1p output")
    export.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=export.parent) as folder:
        tmp = Path(folder)/"standard.s1p"
        with tmp.open("w", encoding="ascii") as out:
            print("! Modeled", cfg["kind"], "standard", file=out)
            print("# Hz S RI R", z0, file=out)
            for f, g in zip(hz, values):
                print(f, g.real, g.imag, file=out)
        tmp.replace(export)
    return dict(kind=cfg["kind"], z0_ohm=z0, points=len(values), exported=str(export))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--export", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(write(args.config, args.export), allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError) as exc:
        parser.error(str(exc))
