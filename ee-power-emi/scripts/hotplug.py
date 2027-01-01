"""Simulate one unloaded DC input connection with and without an RC damping branch."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile


def validate(obj, keys, nested=()):
    if not isinstance(obj, dict) or set(obj) != set(keys.split()) | set(nested):
        raise ValueError(f"Expected {keys} {' '.join(nested)}")
    for key in keys.split():
        x = obj[key]
        if type(x) not in (float, int) or not math.isfinite(x) or x <= 0:
            raise ValueError(f"Expected positive finite {key}")


def netlist(c, damped, step, points):
    if points:
        source = ["Vsrc src 0 PWL(0 0"] + [f"+ {t} {v}" for t, v in points[1:]]
        source[-1] += ")"
    else:
        source = [f"Vsrc src 0 PWL(0 0 {c['rise_us']}u {c['source_v']})"]
    lines = ["DC input connection, initially discharged",
             ".options reltol=1e-7 vntol=1e-9 abstol=1e-11 method=trap",
             *source,
             f"Rline src lead {c['line_ohm']}", f"Lline lead pin {c['line_uh']}u",
             f"Resr pin cap {c['input_esr_ohm']}", f"Cin cap 0 {c['input_uf']}u"]
    vectors = "v(src) v(pin) i(Lline) v(cap)"
    if damped:
        d = c["damper"]
        lines += [f"Rd pin sense {d['ohm']}", f"Rbulk sense bulk {d['esr_ohm']}",
                  f"Cd bulk 0 {d['uf']}u"]
        vectors += " v(bulk) v(pin,sense)"
    lines += [".control", "set wr_singlescale", "set numdgt=16",
              f"tran {step} {c['stop_us']}u 0 {step}", f"wrdata trace.dat {vectors}",
              "quit", ".endc", ".end"]
    return "\n".join(lines)+"\n"


def simulate(c, damped, step, points):
    d = c["damper"]
    peak = current = power = energy = last_t = last_p = 0.
    peak_t = current_t = None
    negative = reverse = 0.
    negative_t = reverse_t = None
    knot = 0
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "input.cir").write_text(netlist(c, damped, step, points))
        p = subprocess.run(["ngspice", "-n", "-b", "input.cir"], cwd=folder,
                           text=True, capture_output=True, timeout=60)
        trace = Path(folder, "trace.dat")
        if p.returncode or not trace.exists():
            raise ValueError((p.stderr or p.stdout)[-500:])
        with trace.open() as stream:
            for index, line in enumerate(stream):
                values = list(map(float, line.split()))
                t, src, pin, i, vc, *branch = values
                if not all(map(math.isfinite, values)) or (index and t <= last_t):
                    raise ValueError("Invalid transient samples")
                if points and knot < len(points):
                    target, volts = points[knot]
                    if math.isclose(t, target, rel_tol=1e-12, abs_tol=1e-18):
                        if not math.isclose(src, volts, rel_tol=1e-9, abs_tol=1e-9):
                            raise ValueError(f"Source voltage mismatch at {target} s")
                        knot += 1
                    elif t > target:
                        raise ValueError(f"ngspice skipped source sample at {target} s")
                vd, vr = branch if damped else (0, 0)
                watts = vr*vr/d["ohm"]
                energy += (watts+last_p)*(t-last_t)/2
                last_t, last_p = t, watts
                power = max(power, watts)
                if -pin > negative:
                    negative, negative_t = -pin, t
                if -i > reverse:
                    reverse, reverse_t = -i, t
                if pin > peak:
                    peak, peak_t = pin, t
                if i > current:
                    current, current_t = i, t
        if points and knot != len(points):
            raise ValueError("Missing source waveform samples")
        if not math.isclose(last_t, c["stop_us"]*1e-6, rel_tol=1e-8):
            raise ValueError("Truncated transient: "+p.stderr[-500:])

    # Twice the remaining energy about the final equilibrium. With a
    # constant source it can only decrease in this passive circuit.
    l, cin, v = c["line_uh"]*1e-6, c["input_uf"]*1e-6, c["source_v"]
    residual = l*i*i + cin*(vc-v)**2
    r = c["input_esr_ohm"]
    gain = 1/cin + r*r/l
    tail_w = 0.
    if damped:
        cd = d["uf"]*1e-6
        residual += cd*(vd-v)**2
        a = r/(r+d["ohm"]+d["esr_ohm"])
        tail_w = residual*(gain + 1/cd)*d["ohm"]/(r+d["ohm"]+d["esr_ohm"])**2
        gain = (1-a)**2*gain + a*a/cd
    tail = dict(negative_v=max(0., math.sqrt(residual*gain)-v), reverse_a=math.sqrt(residual/l),
                peak_w=tail_w, pin_v=v+math.sqrt(residual*gain), inrush_a=math.sqrt(residual/l),
                pulse_mj=(energy+residual/2)*1000 if damped else 0)
    return dict(negative_v=negative, negative_at_s=negative_t, reverse_a=reverse, reverse_at_s=reverse_t,
                pin_v=peak, pin_at_s=peak_t, inrush_a=current, inrush_at_s=current_t,
                pulse_mj=energy*1000, peak_w=power, tail_bounds=tail,
                remaining_uj=residual*5e5, step_s=step, samples=index+1, verified_source_points=knot)


def assess(c, damped, points=None):
    step = min(c["step_ns"]*1e-9, c["rise_us"]*1e-6/20)
    if c["stop_us"]*1e-6 > 500000*step:
        raise ValueError("Too many transient steps, review time units")
    coarse, fine = (simulate(c, damped, dt, points) for dt in (step, step/2))
    failed, unresolved = [], []
    for key, limit in c["limits"].items():
        if abs(coarse[key]-fine[key]) > 0.001*limit or (coarse[key] > limit) != (fine[key] > limit):
            unresolved.append(key+"_step")
        elif fine[key] > limit:
            failed.append(key)
        if fine[key] <= limit and fine["tail_bounds"][key] > limit:
            unresolved.append(key+"_tail")
    fine.update(coarse=coarse, failed=failed, unresolved=unresolved,
                status="over" if failed else "unconfirmed" if unresolved else "within")
    return fine


def check(c, directory=Path(".")):
    from hotplug_source import prepare
    if not isinstance(c, dict) or not isinstance(c.get("limits"), dict):
        raise ValueError("Expected a hot-plug configuration with limits")
    fields = "pin_v inrush_a pulse_mj peak_w"
    for optional in ("negative_v", "reverse_a"):
        if optional in c["limits"]:
            fields += " " + optional
    validate(c["limits"], fields)
    traces = {}

    def run(config, damped):
        trace = config.get("source_trace")
        return assess(config, damped, traces[trace["sha256"]] if trace else None)

    if isinstance(c, dict) and isinstance(c.get("cases"), dict):
        c = dict(c, cases={name: prepare(case, directory, traces, validate)
                           for name, case in c["cases"].items()})
    else:
        c = prepare(c, directory, traces, validate)
    if isinstance(c, dict) and ("cases" in c or "candidates" in c):
        from hotplug_corners import rank
        result = rank(c, validate, run)
        for name, case in c["cases"].items():
            if "source_trace" in case:
                case.pop("rise_us")
                case.pop("source_v")
        return result
    validate(c, "source_v rise_us line_uh line_ohm input_uf input_esr_ohm stop_us step_ns",
             ("limits", "damper", "source_trace") if traces else ("limits", "damper"))
    validate(c["damper"], "uf esr_ohm ohm")
    if c["stop_us"] <= c["rise_us"]:
        raise ValueError("Run past the end of the voltage ramp")
    base, damped = run(c, False), run(c, True)
    if traces:
        c.pop("rise_us")
        c.pop("source_v")
    return dict(baseline=base, damped=damped, criteria=c,
                sampled_status=damped["status"], incomplete=bool(damped["unresolved"]))


def unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field, case or candidate in hot-plug configuration")
    return fields


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        result = check(json.loads(args.config.read_text(encoding="utf-8-sig"), object_pairs_hook=unique), args.config.parent)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, csv.Error, ValueError, ArithmeticError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
