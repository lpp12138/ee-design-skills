"""Compare matched receiver chains using Friis noise and channel noise bandwidth."""
import argparse
import csv
import json
import math
from pathlib import Path

K_B = 1.380649e-23
T0 = 290.0


def number(value, name, lower=None):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (lower is not None and value < lower)):
        raise ValueError(f"Invalid {name}: {value}")
    return value


def linear(db):
    return 10**(db/10)


def bandwidth(config, directory):
    if ("enbw_hz" in config) == ("response_csv" in config):
        raise ValueError("Choose enbw_hz or response_csv")
    if "enbw_hz" in config:
        return dict(enbw_hz=number(config["enbw_hz"], "enbw_hz"), method="specified")
    points = []
    with (directory/config["response_csv"]).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            f = number(float(row["offset_hz"]), "offset_hz")
            gain = number(float(row["gain_db"]), "gain_db")
            if points and f <= points[-1][0]:
                raise ValueError("Use strictly increasing frequency offsets")
            points.append((f, gain))
    if not points or not points[0][0] < 0 < points[-1][0] or 0 not in dict(points):
        raise ValueError("Include zero offset and both sides of the channel")
    ref = dict(points)[0]
    power = [(f, linear(db-ref)) for f, db in points]
    area = math.fsum((x1-x0)*(y0+y1)/2 for (x0, y0), (x1, y1) in zip(power, power[1:]))
    return dict(enbw_hz=area, method="trapezoidal_power", samples=len(points),
                offset_hz=[points[0][0], points[-1][0]], reference_db=ref,
                edge_relative_db=[points[0][1]-ref, points[-1][1]-ref])


def model(stage):
    if "loss_db" in stage:
        if "gain_db" in stage or "nf_db" in stage:
            raise ValueError("Do not combine passive loss with gain or NF")
        loss = number(stage["loss_db"], "loss_db", 0)
        return -loss, (linear(loss)-1)*number(stage["physical_k"], "physical_k", 0)
    if "physical_k" in stage:
        raise ValueError("physical_k requires loss_db")
    return number(stage["gain_db"], "gain_db"), T0*(linear(number(stage["nf_db"], "nf_db", 0))-1)


def chain(order, stages, source, bw, snr, limit):
    if not isinstance(order, list) or not order:
        raise ValueError("Expected a nonempty list of stage names")
    rows = []
    gain = 0.
    for name in order:
        db, temp = model(stages[name])
        referred = temp/linear(gain)
        gain += db
        rows.append(dict(name=name, gain_db=db, cumulative_gain_db=gain,
                         equivalent_k=temp, input_contribution_k=referred))
    added = math.fsum(row["input_contribution_k"] for row in rows)
    system = source+added
    if system <= 0:
        raise ValueError("System temperature must be positive")
    noise = 10*math.log10(K_B*system*bw*1000)
    sensitivity = noise+snr
    return dict(gain_db=gain, noise_figure_db=10*math.log10(1+added/T0),
                receiver_k=added, system_k=system, input_noise_dbm=noise,
                output_noise_dbm=noise+gain, sensitivity_dbm=sensitivity,
                margin_db=None if limit is None else limit-sensitivity, stages=rows)


def analyze(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    return evaluate(config, bandwidth(config, path.parent))


def evaluate(config, band):
    if band["enbw_hz"] <= 0:
        raise ValueError("Expected positive noise bandwidth")
    source = number(config["source_k"], "source_k", 0)
    if "required_eb_n0_db" in config or "bit_rate_bps" in config:
        if "required_snr_db" in config:
            raise ValueError("Choose either SNR or Eb/N0 and bit rate")
        rate = number(config["bit_rate_bps"], "bit_rate_bps")
        if rate <= 0:
            raise ValueError("Expected positive bit rate")
        snr = number(config["required_eb_n0_db"], "required_eb_n0_db") + 10*math.log10(rate/band["enbw_hz"])
    else:
        snr = number(config["required_snr_db"], "required_snr_db")
    limit = number(config["max_sensitivity_dbm"], "max_sensitivity_dbm") if "max_sensitivity_dbm" in config else None
    chains = {name: chain(order, config["stages"], source, band["enbw_hz"], snr, limit)
              for name, order in config["chains"].items()}
    if not chains:
        raise ValueError("Expected at least one receiver chain")
    def threshold(name):
        return chains[name]["sensitivity_dbm"]
    best, worst = min(chains, key=threshold), max(chains, key=threshold)
    failed = [name for name in chains if limit is not None and threshold(name) > limit]
    return dict(source_k=source, required_snr_db=snr, bandwidth=band, max_sensitivity_dbm=limit,
                best=best, worst=worst, spread_db=threshold(worst)-threshold(best),
                failed=failed, chains=chains,
                sampled_status="unrated" if limit is None else "over" if failed else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    try:
        result = analyze(p.parse_args().config)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return int(bool(result["failed"]))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
