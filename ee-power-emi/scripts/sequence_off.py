"""Continuous threshold intervals and shared dwell across sampled rails."""
from operator import le, lt


def append_run(runs, start, stop, join):
    if start >= stop:
        return
    if runs and runs[-1][1] == start and join:
        runs[-1] = runs[-1][0], stop
    else:
        runs.append((start, stop))


def below(trace, bounds, slew, limit, guaranteed, inclusive=False):
    """Threshold intervals. A touch at equality splits strict runs only."""
    accepted = le if inclusive else lt
    runs = []
    side = 1 if guaranteed else 0
    for i in range(1, len(trace)):
        a, b = trace[i-1][0], trace[i][0]
        left, right = bounds[i-1][side], bounds[i][side]
        if not slew:
            if accepted(left, limit):
                append_run(runs, a, b, True)
        elif guaranteed:
            # min(left + S*t, right + S*(dt-t)) < limit: union.
            end = min(b, a+(limit-left)/slew)
            start = max(a, b-(limit-right)/slew)
            if end > start or (inclusive and end == start):
                append_run(runs, a, b, accepted(left, limit))
            else:
                append_run(runs, a, end, accepted(left, limit))
                append_run(runs, start, b, False)
        else:
            # max(left - S*t, right - S*(dt-t)) < limit: intersection.
            start = max(a, a+(left-limit)/slew)
            end = min(b, b-(right-limit)/slew)
            append_run(runs, start, end, accepted(left, limit))
    return runs


def intersect(first, second):
    result = []
    i = j = 0
    while i < len(first) and j < len(second):
        a, b = first[i]
        c, d = second[j]
        if max(a, c) < min(b, d):
            result.append((max(a, c), min(b, d)))
        if b <= d:
            i += 1
        if d <= b:
            j += 1
    return result


def longest(runs):
    if not runs:
        return 0, None
    a, b = max(runs, key=lambda r: r[1]-r[0])
    return b-a, [float(a), float(b)]


def before_edge(guaranteed, possible, edge):
    """Continuous dwell immediately preceding an uncertain crossing.

    A run (a,b) counts up to an edge at b, but an edge at a cannot
    borrow any time from this run. A touch inside the bracket resets dwell.
    """
    early, late = edge
    lower, certain = 0, None
    for a, b in guaranteed:
        if a < early <= late <= b:
            lower, certain = early-a, [float(a), float(early)]
            break
    upper, candidate = 0, None
    for a, b in possible:
        end = min(late, b)
        if end >= early and end-a > upper:
            upper, candidate = end-a, [float(a), float(end)]
    return lower, certain, upper, candidate
