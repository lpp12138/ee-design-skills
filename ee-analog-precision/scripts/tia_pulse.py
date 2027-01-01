"""Continuous-window error bounds for an isolated rectangular photocurrent pulse."""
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


def pulse_result(spec, scale, d, dc_ohm):
    width = checked(spec["width_ns"], True)
    span = checked(spec["delta_ua"], True)*dc_ohm/1000
    unit, a = scale*1e9, d/2
    for key in ("capture_ns","recovery_ns"):
        if not isinstance(spec[key], list) or len(spec[key]) != 2:
            raise ValueError("Each pulse window requires two endpoints")
    if spec["capture_ns"][1] > width:
        raise ValueError("Capture must lie inside the pulse")
    capture = worst(-1., 0., a, spec["capture_ns"], unit, span)
    x, v = evolve(-1., 0., a, width/unit)
    recovery = worst(1+x, v, a, spec["recovery_ns"], unit, span)
    return dict(target_mv=-span, capture=capture, recovery=recovery,
                capture_pct=capture["abs_pct"], recovery_pct=recovery["abs_pct"])
