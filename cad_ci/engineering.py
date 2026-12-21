"""Engineering requirements over producer evidence or trusted Python measurements.

A result describes one claim. Policy only changes whether a finding blocks the
run. No callbacks are loaded from a bundle, a requirement file or a report.
"""
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Callable

from .checks import ID, array, bundle, code, keys, pretty, read_with_digest, require, scalar, unique


@dataclass(frozen=True)
class Reading:
    """A scalar and optional symmetric error bound, both in the stated unit."""
    value: float
    unit: str
    uncertainty: float = 0
    witness: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Unknown:
    """Missing evidence. Invalid evidence or failed computation should raise."""
    reason: str
    witness: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Violation:
    """A disqualifying condition independent of the scalar, such as intrusion."""
    reason: str
    witness: dict = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Check:
    """All limits are inclusive unless strict is set. No implicit unit conversion."""
    id: str
    question: str
    source: str
    next_check: str
    measure: Callable[[], Reading | Unknown | Violation]
    unit: str
    minimum: float | None = None
    maximum: float | None = None
    strict: bool = False
    policy: str = "required"


def _text(value, label):
    require(type(value) is str and value.strip() and value.isprintable(), f"invalid {label}")
    return value


def _validate(check):
    require(isinstance(check, Check), "expected an engineering Check")
    code(check.id, "check ID", ID)
    for name in ("question", "source", "next_check", "unit"):
        _text(getattr(check, name), name)
    require(check.policy in ("required", "study"), "expected required or study")
    require(callable(check.measure), "expected a measurement function")
    require(type(check.strict) is bool, "invalid strict flag")
    lo, hi = check.minimum, check.maximum
    require(lo is not None or hi is not None, "at least one limit is required")
    if lo is not None:
        scalar(lo, "minimum")
    if hi is not None:
        scalar(hi, "maximum")
    if lo is not None and hi is not None:
        require(lo < hi or lo == hi and not check.strict, "empty interval")


def _assess(check, reading):
    require(isinstance(reading, (Reading, Unknown, Violation)), "expected Reading, Unknown or Violation")
    require(type(reading.witness) is dict, "expected a witness object")
    pretty(reading.witness)  # Reject non-finite or unserializable diagnostics even on a study.
    if isinstance(reading, (Unknown, Violation)):
        status = "unknown" if isinstance(reading, Unknown) else "fail"
        return dict(status=status, reason=_text(reading.reason, "reason"), witness=reading.witness)
    require(reading.unit == check.unit, f"expected {check.unit}, received {reading.unit}")
    value = scalar(reading.value, "reading")
    radius = scalar(reading.uncertainty, "uncertainty")
    require(radius >= 0, "negative uncertainty")
    # Compare the supplied decimals at an exact boundary (e.g. 0.3 - 0.2).
    distances = []
    if check.minimum is not None:
        distances.append(Decimal(str(value)) - Decimal(str(check.minimum)))
    if check.maximum is not None:
        distances.append(Decimal(str(check.maximum)) - Decimal(str(value)))
    margin = min(distances) - Decimal(str(radius))

    def outside(distance):
        return distance < 0 or check.strict and distance == 0

    reason = ""
    if outside(min(distances) + Decimal(str(radius))):
        status, reason = "fail", "outside limit"
    elif outside(margin):
        status, reason = "unknown", "uncertainty crosses limit"
    else:
        status = "pass"
    return dict(status=status, value=value, uncertainty=radius, margin=float(margin),
                reason=reason, witness=reading.witness)


def run(checks, *, inputs=None):
    """Run every check once. An invalid suite never runs, an analysis error always blocks."""
    checks = list(checks)
    require(checks, "empty engineering suite")
    for check in checks:
        _validate(check)
    unique((c.id for c in checks), "check ID")
    if inputs is None:
        inputs = {}
    require(type(inputs) is dict, "expected inputs object")
    pretty(inputs)
    inputs = deepcopy(inputs)
    results = []
    for check in checks:
        try:
            outcome = deepcopy(_assess(check, check.measure()))
        except Exception as exc:
            outcome = dict(status="error", reason=f"{type(exc).__name__}: {exc}", witness={})
        status = outcome["status"]
        blocking = status == "error" or (status != "pass" and check.policy == "required")
        results.append(dict(id=check.id, policy=check.policy, question=check.question,
                            source=check.source, next_check=check.next_check, unit=check.unit,
                            minimum=check.minimum, maximum=check.maximum, strict=check.strict,
                            blocking=blocking, **outcome))
    return dict(version=1, inputs=inputs, results=results,
                blocking=any(row["blocking"] for row in results))


def gap(model, *, id, question, source, next_check, pair, minimum_mm=None, contact_mm=None,
        policy="required"):
    """Test a reported gap against a separate clearance or contact requirement, in mm."""
    require(len(array(pair, "pair")) == 2, "expected two endpoints")
    a, b = (code(n, "endpoint") for n in pair)
    require(a != b and a in model["solids"] and b in model["solids"], f"bad endpoints {a} / {b}")
    require((minimum_mm is None) != (contact_mm is None), "choose minimum_mm or contact_mm")
    contact = contact_mm is not None
    limit = scalar(contact_mm if contact else minimum_mm, "gap limit")
    require(limit >= 0, "negative gap limit")
    key = tuple(sorted((a, b)))

    def measure():
        witness = dict(pair=[a, b])
        # Bundle pairs are canonical. Refuse ambiguous producer dictionaries
        # instead of silently treating a reversed intrusion as free space.
        reverse = key[::-1]
        require(reverse not in model.get("overlaps", {}) and reverse not in model["gaps"],
                "pair keys must be sorted")
        if key in model["gaps"]:
            value = scalar(model["gaps"][key], "gap")
            require(value >= 0, "negative gap")
        reported = model.get("overlaps_reported", "overlaps" in model)
        require(type(reported) is bool, "invalid interference coverage")
        if not reported:
            return Unknown("missing interference report", witness)
        volume = scalar(model["overlaps"].get(key, 0), "overlap")
        require(volume >= 0, "negative overlap")
        witness["overlap_mm3"] = volume
        if volume:
            return Violation(f"interference {volume:g} mm³", witness)
        if key not in model["gaps"]:
            return Unknown("missing gap", witness)
        return Reading(value, "mm", witness=witness)

    return Check(id=id, question=question, source=source, next_check=next_check, policy=policy,
                 unit="mm", minimum=minimum_mm, maximum=contact_mm,
                 strict=not contact and limit == 0, measure=measure)


def axial_overlap_mm(first, second, *, datum):
    """Intersection length of two usable intervals on one directed axis. No thread inference."""
    witness = dict(datum=_text(datum, "datum"))
    missing = []
    for key, span in (("first_mm", first), ("second_mm", second)):
        if span is None:
            missing.append(key)
            continue
        require(type(span) in (list, tuple) and len(span) == 2, f"expected two endpoints for {key}")
        lo, hi = (scalar(x, key) for x in span)
        require(lo < hi, f"expected increasing endpoints for {key}")
        witness[key] = [lo, hi]
    if missing:
        return Unknown("missing usable interval · " + ", ".join(missing), witness)
    lo, hi = max(first[0], second[0]), min(first[1], second[1])
    length = max(Decimal(0), Decimal(str(hi)) - Decimal(str(lo)))
    return Reading(float(length), "mm", witness=witness)


def test_bundle(folder, requirements):
    """Data-only adapter. Mesh reconciliation still goes through the v1 reader."""
    folder, requirements = Path(folder), Path(requirements)
    spec, digest = read_with_digest(requirements)
    keys(spec, "version require_exchanges checks", where="requirements")
    require(type(spec["version"]) is int and spec["version"] == 1, "unsupported requirements")
    require(type(spec["require_exchanges"]) is bool, "expected boolean require_exchanges")
    model = bundle(folder)
    require(model["exchanges"] or not spec["require_exchanges"], "missing exchange evidence")
    checks = []
    for row in array(spec["checks"], "checks"):
        keys(row, "id question source next_check pair", "policy minimum_mm contact_mm", where="gap check")
        require(("minimum_mm" in row) != ("contact_mm" in row), "expected one gap limit")
        checks.append(gap(model, **row))
    return run(checks, inputs=dict(review_sha256=model["review_sha256"],
                                   mesh_sha256=sha256(model["glb"]).hexdigest(),
                                   requirements_sha256=digest,
                                   exchanges=model["exchanges"]))


def describe(report):
    """Plain text for a terminal. The JSON retains all inputs and witnesses."""
    lines = []
    for row in report["results"]:
        verdict = row["status"].upper()
        limits = []
        for name, sign in (("minimum", ">"), ("maximum", "<")):
            if row[name] is not None:
                op = sign if row["strict"] else sign + "="
                limits.append(f"{op} {row[name]}")
        actual = str(row["value"]) + " " + row["unit"] if "value" in row else "—"
        if row.get("uncertainty"):
            actual += f" ± {row['uncertainty']} {row['unit']}"
        label = f"{row['id']} [{row['policy']}]"
        lines.append(f"{verdict} {label}  {actual}  (expected {' and '.join(limits)} {row['unit']})")
        if "pair" in row["witness"]:
            lines.append(f"  Pair · {row['witness']['pair']}")
        if row["reason"]:
            lines.extend([f"  {row['question']} · {row['reason']}", f"  Source · {row['source']}",
                          f"  Next · {row['next_check']}"])
    lines.append("Blocked" if report["blocking"] else "No blocking findings")
    lines.append("Engineering checks only. No fabrication release.")
    return "\n".join(lines) + "\n"
