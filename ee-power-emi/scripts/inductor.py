"""Screen buck inductors using differential inductance vs current and hot winding loss."""
import argparse
from bisect import bisect_right
import json
import math
from pathlib import Path


def scalar(x, low=0, inclusive=False):
    if (type(x) not in (int, float) or not math.isfinite(x)
            or x < low or (not inclusive and x == low)):
        raise ValueError(f"Invalid value {x}, expected {'>=' if inclusive else '>'} {low}")
    return x


class Flux:
    """Piecewise linear L in uH. Flux linkage and its current moments use microvolt seconds."""
    def __init__(self, curve):
        self.points = [(scalar(i,0,True), scalar(l)) for i,l in curve]
        if len(curve) < 2 or self.points[0][0] != 0:
            raise ValueError("Start the incremental inductance curve at zero current")
        self.knots = [0.]
        self.segments = []
        for (i,l),(j,m) in zip(self.points,self.points[1:]):
            if j <= i:
                raise ValueError("Curve currents must increase")
            self.knots.append(self.knots[-1]+(j-i)*(l+m)/2)
            self.segments.append((i,l,(m-l)/(j-i)))

    def linkage(self, amps):
        if not 0 <= amps <= self.points[-1][0]:
            raise ValueError("Current outside curve")
        k = min(len(self.segments)-1,bisect_right(self.points,(amps,math.inf))-1)
        start, l, slope = self.segments[k]
        delta = amps-start
        return self.knots[k]+delta*(l+0.5*slope*delta)

    def current(self, flux):
        k = min(len(self.segments)-1,bisect_right(self.knots,flux)-1)
        i,l,slope = self.segments[k]
        area = flux-self.knots[k]
        return i+2*area/(l+math.sqrt(max(0,l*l+2*slope*area)))

    def moments(self, start, span):
        lo, hi = self.current(start), self.current(start+span)
        # Two-point Gauss quadrature integrates I^k L(I), degree <= 3, exactly per segment.
        first, second = [], []
        for (i,l,slope),(end,_) in zip(self.segments,self.points[1:]):
            a,b = max(i,lo), min(end,hi)
            if b <= a:
                continue
            half = (b-a)/2
            for x in ((a+b)/2-half/math.sqrt(3),(a+b)/2+half/math.sqrt(3)):
                w = half*(l+slope*(x-i))
                first.append(w*x)
                second.append(w*x*x)
        return lo, hi, math.fsum(first)/span, math.fsum(second)/span

    def solve(self, span, load):
        left, right = 0., self.knots[-1]-span
        if right < 0:
            return "insufficient_flux_range"
        if self.moments(left,span)[2] >= load:
            return "outside_positive_ccm"
        if self.moments(right,span)[2] < load:
            return "current_above_curve"
        for _ in range(60):
            mid = (left+right)/2
            if self.moments(mid,span)[2] < load:
                left = mid
            else:
                right = mid
        return self.moments((left+right)/2,span)


def evaluate(case, part, flux, output):
    vin, hz, load = (scalar(case[k]) for k in ("vin_v","frequency_hz","load_a"))
    if vin <= output:
        raise ValueError("Expected input above output")
    ambient = scalar(case["ambient_c"], -273.15)
    duty = output/vin
    span = 1e6*output*(1-duty)/hz
    solved = flux.solve(span,load)
    row = dict(case=case["name"], duty=duty, flux_swing_uvs=span, failed=[], missing=[])
    if isinstance(solved,str):
        row["missing"].append(solved)
        return row
    valley, peak, avg, ms = solved
    ripple, rms = peak-valley, math.sqrt(ms)
    row.update(valley_a=valley, peak_a=peak, mean_a=avg, rms_a=rms, ripple_a=ripple,
               effective_uh=span/ripple, saturation_margin_a=part["isat_a"]-peak,
               switch_margin_a=scalar(case["peak_limit_a"])-peak, rms_margin_a=part["irms_a"]-rms,
               ripple_margin_a=scalar(case["max_ripple_a"])-ripple)
    for key in ("saturation","switch","rms","ripple"):
        if row[key+"_margin_a"] < 0:
            row["failed"].append(key)
    extra = part.get("additional_mw",{}).get(case["name"])
    if extra is None:
        row["missing"].append("additional_loss")
        return row
    theta, alpha = part["theta_c_per_w"],part["alpha_per_c"]
    cold = ms*part["dcr25_mohm"]/1000
    factor = 1-theta*cold*alpha
    if factor <= 0:
        row["missing"].append("no_thermal_equilibrium")
        return row
    rise = theta*(cold*(1+alpha*(ambient-25))+scalar(extra,0,True)/1000)/factor
    temp = ambient+rise
    hot = part["dcr25_mohm"]*(1+alpha*(temp-25))
    if hot <= 0:
        raise ValueError("DCR temperature law outside its range")
    row.update(hot_mohm=hot,winding_mw=ms*hot,additional_mw=extra,total_mw=ms*hot+extra,
               rise_c=rise, temp_c=temp, thermal_margin_c=part["max_temp_c"]-temp)
    if row["thermal_margin_c"] < 0:
        row["failed"].append("temperature")
    return row


def analyze(cfg):
    output = scalar(cfg["output_v"])
    names = [c["name"] for c in cfg["cases"]]
    if not names or not all(isinstance(n,str) and n for n in names) or len(names)!=len(set(names)):
        raise ValueError("Provide uniquely named operating cases")
    results = {}
    for name,part in cfg["parts"].items():
        for key in ("isat_a","irms_a","theta_c_per_w","dcr25_mohm"):
            scalar(part[key])
        scalar(part["alpha_per_c"],0,True)
        scalar(part["max_temp_c"],-273.15)
        flux = Flux(part["incremental_uh"])
        rows = [evaluate(case,part,flux,output) for case in cfg["cases"]]
        failed = any(r["failed"] for r in rows)
        incomplete = any(r["missing"] for r in rows)
        results[name] = dict(name=name,cases=rows,incomplete=incomplete,
                             status="over" if failed else "unconfirmed" if incomplete else "within",
                             worst_peak=max((r for r in rows if "peak_a" in r),
                                            key=lambda r:r["peak_a"],default=None),
                             hottest=max((r for r in rows if "temp_c" in r),
                                         key=lambda r:r["temp_c"],default=None),
                             worst_loss_mw=max((r["total_mw"] for r in rows if "total_mw" in r),default=None))
    current = results[cfg["installed"]]
    choice = min((r for r in results.values() if r["status"]=="within"),
                 key=lambda r:r["worst_loss_mw"], default=None)
    return dict(installed=current,parts=results,recommended=choice,sampled_status=current["status"],
                incomplete=current["incomplete"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text()))
        print(json.dumps(report,indent=2,allow_nan=False))
    except (OSError,KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
        p.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[report["sampled_status"]])
