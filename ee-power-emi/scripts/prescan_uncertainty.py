"""Screen dB-domain margins with an explicit standard uncertainty budget."""
import math


def prepare(spec, signs, factor, number):
    if set(spec) != {"k", "components"} or number(spec["k"]) <= 0:
        raise ValueError("Expected positive coverage factor k and components")
    components = spec["components"]
    if not isinstance(components, list) or not components:
        raise ValueError("Expected a nonempty uncertainty budget")
    sources, seen, entries = set(), set(), []
    for item in components:
        if set(item) - {"group"} != {"id", "source", "standard_db"}:
            raise ValueError("Expected id, source, standard_db and optional group")
        name, source = item["id"], item["source"]
        group = item.get("group")
        labels = [name] + ([group] if "group" in item else [])
        if any(not isinstance(x, str) or not x.strip() or x.strip() != x for x in labels):
            raise ValueError("Expected nonempty uncertainty IDs and groups")
        if name in seen or source not in signs:
            raise ValueError(f"Duplicate component or unknown correction: {name}, {source}")
        seen.add(name)
        sources.add(source)
        data = item["standard_db"]
        fn = factor(data)
        values = [row[1] for row in data] if isinstance(data, list) else [data]
        if any(number(x) < 0 for x in values):
            raise ValueError("Expected nonnegative standard uncertainties in dB")
        entries.append((name, signs[source], group, fn))
    if sources != set(signs):
        raise ValueError(f"Unbudgeted sources: {sorted(set(signs)-sources)}")
    return number(spec["k"]), entries


def assess(points, spec, signs, factor, number):
    k, entries = prepare(spec, signs, factor, number)
    rows, missing, pending = [], [], []
    for point in points:
        hz = point["hz"]
        terms, groups, absent = {}, {}, []
        for name, sign, group, fn in entries:
            value = fn(hz)
            if value is None:
                absent.append(name)
                continue
            terms[name] = sign*number(value)
            # Independent components cannot alias explicitly named groups.
            key = ("shared", group) if group else ("single", name)
            groups.setdefault(key, []).append(terms[name])
        if absent:
            missing.append(dict(hz=hz, components=absent))
            continue
        combined = math.hypot(*(math.fsum(values) for values in groups.values()))
        expanded = number(k*combined)
        remaining = point["remaining_db"]
        low, high = number(remaining-expanded), number(remaining+expanded)
        status = "within" if low >= 0 else "over" if high < 0 else "uncertain"
        if status == "uncertain":
            pending.append(hz)
        rows.append(dict(hz=hz, signed_standard_db=terms, combined_db=combined, expanded_db=expanded,
                         remaining_range_db=[low, high], status=status))
    return dict(k=k, evaluated=len(rows), rows=rows, missing=missing, uncertain_hz=pending,
                over=sum(r["status"] == "over" for r in rows),
                within=sum(r["status"] == "within" for r in rows),
                pending=len(missing)+len(pending),
                worst=min(rows, key=lambda r: r["remaining_range_db"][0], default=None))
