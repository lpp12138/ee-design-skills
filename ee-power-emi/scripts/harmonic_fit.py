"""Shared source frequency feasibility for signed EMI line combinations."""
from fractions import Fraction
from itertools import product


class SearchLimit(Exception):
    pass


def witness(names, constraints, spend):
    """Eliminate bounded variables, then back-substitute one exact feasible point."""
    rows = {}
    for terms, lo, hi in constraints:
        coeff = tuple(Fraction(terms.get(k, 0)) for k in names)
        for sign, rhs in ((1, hi), (-1, -lo)):
            key = tuple(sign*x for x in coeff)
            rows[key] = min(rows.get(key, rhs), rhs)
    history = []
    for _ in names:
        lower, upper, projected = [], [], {}
        for (*rest, x), rhs in rows.items():
            if not x:
                projected[tuple(rest)] = rhs
                continue
            # Store affine bounds on the last frequency.
            (upper if x > 0 else lower).append((tuple(-a/x for a in rest), rhs/x))
        history.append((lower, upper))
        spend(len(lower)*len(upper))
        for (a, b), (c, d) in product(lower, upper):
            key = tuple(x-y for x, y in zip(a, c))
            rhs = d-b
            scale = next((abs(x) for x in key if x), None)
            if scale is None:
                if rhs < 0:
                    return None
                continue
            key = tuple(x/scale for x in key)
            rhs /= scale
            projected[key] = min(projected.get(key, rhs), rhs)
        rows = projected
    values = []
    for lower, upper in reversed(history):
        def evaluate(bound):
            coeff, intercept = bound
            return intercept+sum(x*y for x, y in zip(coeff, values))
        values.append((max(map(evaluate, lower))+min(map(evaluate, upper)))/2)
    return dict(zip(names, values))


def state_fit(state, assignment, sources, peaks, spend):
    names = sorted({k for line in assignment.values() for k, _ in line})
    bounds = [({k: 1}, *sources[k][state]) for k in names]
    choices = []
    for key, line in assignment.items():
        lo, hi = peaks[key][state]
        left = sum(min(n*f for f in sources[k][state]) for k, n in line)
        right = sum(max(n*f for f in sources[k][state]) for k, n in line)
        choices.append([(dict(line), l, h) for l, h in ((lo, hi), (-hi, -lo))
                        if l <= right and h >= left])
    for selected in product(*choices):
        spend(1)
        values = witness(names, [*bounds, *selected], spend)
        if values is not None:
            signed = {key: sum(n*values[k] for k, n in line) for key, line in assignment.items()}
            return dict(source_hz={k: float(v) for k, v in values.items()},
                        signed_hz={k: float(v) for k, v in signed.items()})
    return None


def mixed_fit(keys, tracks, peaks, sources, budget=500000):
    """Count coefficient assignments once, regardless of the number of sign branches."""
    by_id = {t["id"]: t for t in tracks}
    if len(keys) < 2 or len(set(keys)) != len(keys) or not set(keys) <= by_id.keys():
        raise ValueError("Select at least two distinct known peak IDs for joint fitting")
    result = dict(model="harmonics_and_mixes", tracks=keys, fits_found=0, examples=[],
                  conflicts=[], work=0, budget=budget)
    missing = {k: by_id[k]["missing_states"] for k in keys if by_id[k]["missing_states"]}
    if missing:
        return dict(result, status="incomplete", missing_states=missing)

    def spend(amount):
        if result["work"]+amount > budget:
            raise SearchLimit
        result["work"] += amount

    options = {}
    for key in keys:
        track = by_id[key]
        options[key] = [((c["source"], c["order"]),) for c in track["candidates"]]
        options[key].extend(tuple(c["coefficients"].items()) for c in track["mix_candidates"])
    order = sorted(keys, key=lambda k: len(options[k]))
    result["without_candidates"] = [k for k in order if not options[k]]
    supported = {k: set() for k in keys}
    stack = [iter(options[order[0]])]
    assigned = {}
    try:
        while stack:
            key = order[len(stack)-1]
            assigned.pop(key, None)
            line = next(stack[-1], None)
            if line is None:
                stack.pop()
                continue
            spend(1)
            if line in assigned.values():
                if len(result["conflicts"]) < 8:
                    result["conflicts"].append(dict(track=key, reason="reused_line", line=dict(line)))
                continue
            assigned[key] = line
            examples = {}
            for state in peaks[key]:
                point = state_fit(state, assigned, sources, peaks, spend)
                if point is None:
                    if len(result["conflicts"]) < 8:
                        result["conflicts"].append(dict(state=state, reason="disjoint",
                                                        lines={k: dict(v) for k, v in assigned.items()}))
                    break
                examples[state] = point
            else:
                if len(stack) < len(order):
                    stack.append(iter(options[order[len(stack)]]))
                    continue
                result["fits_found"] += 1
                for k, v in assigned.items():
                    supported[k].add(v)
                if len(result["examples"]) < 8:
                    result["examples"].append(dict(lines={k: dict(v) for k, v in assigned.items()},
                                                   witness=examples))
    except SearchLimit:
        return dict(result, status="search_limit")
    result["supported"] = {k: [dict(v) for v in sorted(lines)] for k, lines in supported.items()}
    count = result["fits_found"]
    return dict(result, status="inconsistent" if not count else "unique" if count == 1 else "ambiguous")
