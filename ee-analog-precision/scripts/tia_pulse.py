"""Continuous-window error bounds for isolated or periodic rectangular photocurrent pulses."""
import math

from noise import checked


def evolve(x, v, a, t):
    """Propagate x'' + 2a x' + x = 0 in normalized time."""
    if t == 0:
        return x, v
    if a < 1:
        w = math.sqrt((1-a)*(1+a))
        decay = math.exp(-a*t)
        c = decay*math.cos(w*t)
        s = decay*math.sin(w*t)/w
    elif a == 1:
        c = math.exp(-t)
        s = t*c
    else:
        w = math.sqrt((a-1)*(a+1))
        slow = math.exp(-t/(a+w))
        s = -slow*math.expm1(-2*w*t)/(2*w)
        c = slow-w*s
    return x*c+(v+a*x)*s, v*c-(x+a*v)*s


def worst(x, v, a, interval, unit, span_mv):
    lo, hi = interval
    if checked(lo) > checked(hi):
        raise ValueError("Reversed pulse window")
    x, v = evolve(x, v, a, lo/unit)
    duration = (hi-lo)/unit
    candidates = [0., duration]
    # At a stationary point v*cos(wt) = (x+a*v)*sin(wt)/w.
    # Successive oscillatory extrema decay, so the first suffices.
    b = x+a*v
    if a < 1:
        w = math.sqrt((1-a)*(1+a))
        candidates.append((math.atan2(w*v, b) % math.pi)/w)
    elif a == 1 and b:
        candidates.append(v/b)
    elif a > 1 and b:
        w = math.sqrt((a-1)*(a+1))
        ratio = w*v/b
        if 0 < ratio < 1:
            candidates.append(math.atanh(ratio)/w)
    error, time = max(((evolve(x,v,a,t)[0],t) for t in candidates if 0 <= t <= duration),
                      key=lambda pair: abs(pair[0]))
    return dict(at_ns=lo+time*unit, error_mv=-error*span_mv, abs_pct=100*abs(error))


def complement(a, t):
    """Entries of I - exp(A*t), avoiding subtraction from 1 at short periods."""
    if a > 1:
        w = math.sqrt((a-1)*(a+1))
        slow = -t/(a+w)
        s = -math.exp(slow)*math.expm1(-2*w*t)/(2*w)
        h = -math.expm1(slow)-s/(a+w)
    else:
        w = math.sqrt((1-a)*(1+a))
        decay = math.exp(-a*t)
        s = decay*(math.sin(w*t)/w if w else t)
        h = -math.expm1(-a*t)+2*decay*math.sin(w*t/2)**2-a*s
    if t*max(1.,a) < 1e-4:
        h = t*t*(.5-a*t/3+(4*a*a-1)*t*t/24)
    return h, -s, s, h+2*a*s


def periodic_start(a, on, off):
    # Relative to the high target, the rising-edge state z satisfies
    # (I-M(period)) z = -(I-M(off)) [1,0]^T for transition matrix M.
    h, j, k, l = complement(a,on+off)
    u, _, v, _ = complement(a,off)
    det = h*l-j*k
    return (j*v-l*u)/det, (k*u-h*v)/det


def pulse_result(spec, scale, d, dc_ohm):
    width = checked(spec["width_ns"], True)
    span = checked(spec["delta_ua"], True)*dc_ohm/1000
    unit, a = scale*1e9, d/2
    for key in ("capture_ns","recovery_ns"):
        if not isinstance(spec[key], list) or len(spec[key]) != 2:
            raise ValueError("Each pulse window requires two endpoints")
    if spec["capture_ns"][1] > width:
        raise ValueError("Capture must lie inside the pulse")
    count = spec.get("startup_cycles")
    if "startup_cycles" in spec and ("period_ns" not in spec or type(count) is not int
                                     or not 1 <= count <= 10000):
        raise ValueError("startup_cycles requires period_ns and an integer from 1 to 10000")

    def measure(x, v):
        capture = worst(x, v, a, spec["capture_ns"], unit, span)
        x, v = evolve(x, v, a, width/unit)
        recovery = worst(1+x, v, a, spec["recovery_ns"], unit, span)
        return dict(capture=capture, recovery=recovery), (1+x, v)

    first, end = measure(-1., 0.)
    peaks = first
    extra = {}
    if "period_ns" in spec:
        period = checked(spec["period_ns"], True)
        if period <= width or spec["recovery_ns"][1] > period-width:
            raise ValueError("Period must exceed pulse width and include the recovery window")
        off = (period-width)/unit
        sx, sv = periodic_start(a, width/unit, off)
        extra.update(pre_edge_mv=-(1+sx)*span, first=first)
        peaks, _ = measure(sx, sv)
        if count:
            extra["steady"] = peaks
            peaks = {key: dict(value,cycle=None) for key,value in peaks.items()}
            row = first
            for cycle in range(1,count+1):
                for key, value in row.items():
                    if value["abs_pct"] > peaks[key]["abs_pct"]:
                        peaks[key] = dict(value,cycle=cycle)
                x, v = evolve(*end,a,off)
                if cycle < count:
                    row, end = measure(x-1,v)
            # Difference from the periodic trajectory follows the homogeneous
            # equation even across edges. Its squared norm has derivative -4a v².
            delta = 100*math.hypot(x-1-sx,v-sv)
            extra["tail_upper_pct"] = {key: value["abs_pct"]+delta
                                       for key,value in extra["steady"].items()}
    return dict(**extra, target_mv=-span, **peaks,
                capture_pct=peaks["capture"]["abs_pct"], recovery_pct=peaks["recovery"]["abs_pct"])
