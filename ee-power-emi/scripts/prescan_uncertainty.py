"""Screen dB-domain margins with an explicit standard uncertainty budget."""
import math
from bisect import bisect_left
from fractions import Fraction


def correlations(entries, rows, number):
    """Build a symmetric sparse matrix and validate positive semidefiniteness."""
    if not isinstance(rows, list) or not rows or any(group for _, _, group, _ in entries):
        raise ValueError("Use a nonempty correlations list without group labels")
    known = {name for name, *_ in entries}
    pairs = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("Expected [component_id, component_id, rho]")
        a, b, rho = row
        if a not in known or b not in known or a == b or type(rho) not in (int, float) or abs(number(rho)) > 1:
            raise ValueError(f"Invalid correlation {row}")
        key = tuple(sorted((a, b)))
        if key in pairs:
            raise ValueError(f"Duplicate correlation {key}")
        pairs[key] = Fraction(str(rho))
    validate_psd(pairs)
    return pairs


def validate_psd(pairs):
    matrix = {}
    for key in pairs:
        a, b = key
        matrix.setdefault(a, {a: Fraction(1)})[b] = pairs[key]
        matrix.setdefault(b, {b: Fraction(1)})[a] = pairs[key]
    # Exact Schur complements accept singular PSD matrices, including perfect correlation.
    for name in sorted(matrix):
        pivot = matrix.pop(name)[name]
        column = {n: r.pop(name) for n, r in matrix.items() if r.get(name)}
        if pivot < 0 or (not pivot and column):
            raise ValueError(f"Correlation matrix is not positive semidefinite at {name}")
        for i, x in column.items():
            for j, y in column.items():
                matrix[i][j] = matrix[i].get(j, 0) - x*y/pivot


class CorrelationTable:
    """Interpolate complete correlation matrices on a shared calibration grid."""

    def __init__(self, table, entries, number, parse=correlations):
        if not isinstance(table, dict) or set(table) != {"max_gap_hz", "knots"}:
            raise ValueError("Expected correlation_table with max_gap_hz and knots")
        self.gap = number(table["max_gap_hz"])
        knots = table["knots"]
        if self.gap < 0 or not isinstance(knots, list) or not knots:
            raise ValueError("Expected nonnegative max_gap_hz and a nonempty correlation grid")
        self.hz, self.matrices = [], []
        for knot in knots:
            if not isinstance(knot, dict) or set(knot) != {"hz", "pairs"}:
                raise ValueError("Each correlation knot requires hz and pairs")
            hz = number(knot["hz"])
            if hz <= 0 or (self.hz and hz <= self.hz[-1]):
                raise ValueError("Correlation frequencies must be positive and increasing")
            matrix = parse(entries, knot["pairs"], number)
            if self.matrices and matrix.keys() != self.matrices[0].keys():
                raise ValueError("Use the same component pairs at every knot, including explicit zeros")
            self.hz.append(hz)
            self.matrices.append(matrix)

    def at(self, hz):
        i = bisect_left(self.hz, hz)
        if i < len(self.hz) and hz == self.hz[i]:
            return self.matrices[i], dict(bounds_hz=[hz, hz], weight=0.)
        if not i or i == len(self.hz):
            return None, dict(reason="outside_table")
        lo, hi = self.hz[i-1:i+1]
        a, b, f = (Fraction(str(v)) for v in (lo, hi, hz))
        if b-a > Fraction(str(self.gap)):
            return None, dict(reason="gap", bounds_hz=[lo, hi])
        # One convex combination preserves semidefiniteness, even for singular endpoints.
        t = (f-a)/(b-a)
        left, right = self.matrices[i-1:i+1]
        matrix = {key: (1-t)*x + t*right[key] for key, x in left.items()}
        return matrix, dict(bounds_hz=[lo, hi], weight=float(t))


def combine(terms, pairs):
    diagonal = math.fsum(x*x for x in terms.values())
    cross = math.fsum(2*float(rho)*terms[a]*terms[b] for (a, b), rho in pairs.items())
    variance = math.fsum((diagonal, cross))
    if variance <= 1e-8*diagonal:
        # Recompute close cancellations without losing a small positive residual.
        x = {k: Fraction(str(v)) for k, v in terms.items()}
        variance = sum(v*v for v in x.values()) + sum(
            2*rho*x[a]*x[b] for (a, b), rho in pairs.items())
    return math.sqrt(variance), cross


def prepare(spec, signs, factor, number):
    if "correlations" in spec and "correlation_table" in spec:
        raise ValueError("Choose fixed correlations or a correlation_table")
    if set(spec) - {"correlations", "correlation_table"} != {"k", "components"} or number(spec["k"]) <= 0:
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
    pairs = correlations(entries, spec["correlations"], number) if "correlations" in spec else {}
    table = (CorrelationTable(spec["correlation_table"], entries, number)
             if "correlation_table" in spec else None)
    pair_count = len(table.matrices[0]) if table else len(pairs)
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
        if table:
            pairs, evidence = table.at(hz)
        if absent or pairs is None:
            issue = dict(hz=hz, components=absent)
            if pairs is None:
                issue["correlation_table"] = evidence
            missing.append(issue)
            continue
        if pairs:
            combined, cross = combine(terms, pairs)
        else:
            combined = math.hypot(*(math.fsum(values) for values in groups.values()))
        expanded = number(k*combined)
        remaining = point["remaining_db"]
        low, high = number(remaining-expanded), number(remaining+expanded)
        status = "within" if low >= 0 else "over" if high < 0 else "uncertain"
        if status == "uncertain":
            pending.append(hz)
        rows.append(dict(hz=hz, signed_standard_db=terms, combined_db=combined, expanded_db=expanded,
                         remaining_range_db=[low, high], status=status))
        if pairs:
            rows[-1]["cross_variance_db2"] = cross
        if table:
            rows[-1]["correlation_table"] = evidence
    return dict(k=k, correlation_pairs=pair_count, evaluated=len(rows), rows=rows, missing=missing, uncertain_hz=pending,
                over=sum(r["status"] == "over" for r in rows),
                within=sum(r["status"] == "within" for r in rows),
                pending=len(missing)+len(pending),
                worst=min(rows, key=lambda r: r["remaining_range_db"][0], default=None))


def export_budget(path, report, points):
    """Retain every input frequency, even when its nominal reading cannot be rated."""
    import csv
    import json

    budget = report["uncertainty"]
    nominal = {p["hz"]: p for p in points}
    unrated = {p["hz"]: p for p in report["unrated"]}
    measured = {r["hz"]: r for r in budget["rows"]}
    missing = {r["hz"]: r for r in budget["missing"]}
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Hz", "status", "level_"+report["unit"], "limit_"+report["unit"],
                         "reserve_db", "remaining_db", "combined_db", "k", "expanded_db",
                         "remaining_low_db", "remaining_high_db", "correlation_low_hz",
                         "correlation_high_hz", "weight", "issues_json"])
        for hz in sorted(nominal.keys() | unrated.keys()):
            p = nominal.get(hz, {})
            row = measured.get(hz, {})
            issue = unrated.get(hz, missing.get(hz, {}))
            status = row.get("status", "unrated" if hz in unrated else "missing_budget")
            table = (row or issue).get("correlation_table", {})
            writer.writerow([hz, status, p.get("level"), p.get("limit"), report["reserve_db"],
                             p.get("remaining_db"), row.get("combined_db"), budget["k"], row.get("expanded_db"),
                             *row.get("remaining_range_db", [None, None]), *table.get("bounds_hz", [None, None]),
                             table.get("weight"), json.dumps(issue, ensure_ascii=False, allow_nan=False) if issue else ""])
