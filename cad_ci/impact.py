"""Three-way source comparison. No working tree, CAD kernel or renderer required."""
from .checks import CODE, EXPRESSION, ID, array, code, keys, require

_MISSING = object()
_OPTIONAL = ("components", "checks", "links", "parameters")


def _snapshot(value):
    keys(value, "version owners", " ".join(_OPTIONAL), where="source snapshot")
    require(type(value["version"]) is int and value["version"] == 1, "unsupported source snapshot")
    result = {}
    for field, name_rule, value_rule in (("owners", CODE, ID), ("components", ID, CODE),
                                         ("parameters", CODE, EXPRESSION)):
        records = value.get(field, {})
        require(type(records) is dict, f"{field} must be an object")
        result[field] = {code(k, field, name_rule): code(v, field, value_rule) for k, v in records.items()}

    for field, width in (("checks", 3), ("links", 2)):
        edges = {}
        for row in array(value.get(field, []), field, False):
            require(len(array(row, field)) == width, f"expected {width} values in {field}")
            a, b = sorted((code(row[0], "solid"), code(row[1], "solid")))
            require(a != b and (a, b) not in edges, f"duplicate or self pair in {field}")
            require(a in result["owners"] and b in result["owners"], f"unknown endpoint in {field}")
            target = row[2] if width == 3 else None
            require(target is None or (type(target) in (int, float) and 0 <= target < 10**9),
                    "invalid distance target")
            edges[a, b] = target
        result[field] = edges

    result["missing"] = [key for key in _OPTIONAL if key not in value]
    result["unknown"] = set(result["owners"].values()) - result["components"].keys()
    return result


def _changed(a, b):
    # A null target (positive clearance) is distinct from removing the check.
    return {k for k in a.keys() | b.keys() if a.get(k, _MISSING) != b.get(k, _MISSING)}


def _changes(old, new):
    missing = set(old["missing"] + new["missing"])
    rows = {k: _changed(old[k], new[k]) if k not in missing else set()
            for k in ("components", "parameters", "owners", "checks")}
    # An existing component with a missing digest has unknown edit status.
    rows["components"] -= old["unknown"] | new["unknown"]
    for body in rows["owners"]:
        for state in (old, new):
            if body in state["owners"]:
                rows["components"].add(state["owners"][body])
    return rows


def _ordered(values):
    return [list(v) if isinstance(v, tuple) else v for v in sorted(values)]


def impact(ancestor, base, head):
    """Advise which inputs and interfaces need review. See schema/impact.md."""
    origin, left, right = states = tuple(map(_snapshot, (ancestor, base, head)))
    a, b = _changes(origin, left), _changes(origin, right)
    shared = {k: a[k] & b[k] for k in a}
    divergent = {k: shared[k] & _changed(left[k], right[k]) for k in a}
    unknown_components = set.union(*(s["unknown"] for s in states))
    divergent["components"] -= unknown_components
    missing = {k: s["missing"] for k, s in zip(("ancestor", "base", "head"), states) if s["missing"]}

    # Keep old and new membership. Deleting a link or moving a body between
    # components must not hide the old neighbor from the review.
    owners = {}
    edges = set()
    for state in states:
        for name, owner in state["owners"].items():
            owners.setdefault(name, set()).add(owner)
        edges.update(state["checks"])
        edges.update(state["links"])

    def affected(delta):
        targets = {body for pair in delta["checks"] for body in pair}
        return targets | {name for name, groups in owners.items() if groups & delta["components"]}

    lnames, rnames = affected(a), affected(b)
    changed = lnames | rnames
    interfaces = set()
    neighbors = set()
    for x, y in edges:
        if (x in lnames and y in rnames) or (y in lnames and x in rnames):
            interfaces.add((x, y))
        if x in changed or y in changed:
            neighbors.update(owners[x] | owners[y])

    lost = set()
    for delta, edited, other in ((a, left, right), (b, right, left)):
        removed = origin["owners"].keys() - other["owners"].keys()
        for pair in delta["checks"] & edited["checks"].keys():
            if removed.intersection(pair):
                lost.add(pair)

    def target(state, pair):
        if "checks" in state["missing"]:
            return "unknown"
        return state["checks"].get(pair, "absent")

    return {
        "version": 1,
        **{key: {k: _ordered(v) for k, v in rows.items()}
           for key, rows in (("base", a), ("head", b), ("shared", shared), ("divergent", divergent))},
        "interfaces": _ordered(interfaces),
        "removed_endpoints": _ordered(lost),
        "targets": [{"pair": list(pair), "ancestor": target(origin, pair),
                     "base": target(left, pair), "head": target(right, pair)}
                    for pair in sorted(a["checks"] | b["checks"])],
        "neighbors": sorted(neighbors - a["components"] - b["components"]),
        "changed_parameters": sorted(a["parameters"] | b["parameters"]),
        "unknown_components": sorted(unknown_components),
        "missing": missing,
    }
