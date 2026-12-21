"""Run the keyed block example. All dimensions and worst-case drawing bounds are in inches."""
import argparse
import json

from cad_ci import engineering as eng
from .cases import examples
from .checks import evaluate


def describe(report):
    rows = report["results"]
    passed = sum(row["status"] == "pass" for row in rows)
    print(f"Keyed block  /  {passed} of {len(rows)} passed  /  inches unless marked")
    for r in rows:
        if r["id"].endswith("-window") and "minimum_nominal" in r["witness"]:
            label = "Screw length" if r["id"] == "length-window" else "Drill to tip"
            w = r["witness"]
            suffix = "  (no common setting)" if r["status"] == "fail" else ""
            print(f"{label:<14} min {w['minimum_nominal']:.7g}  max {w['maximum_nominal']:.7g}{suffix}")
    print()
    print(f"{'Station':<14}{'A':>12}{'B':>12}{'C':>12}{'D':>12}")
    table = {}
    for r in rows:
        value = f"{r['value']:.6g}" if r["status"] == "pass" and r["unit"] == "in" else r["status"]
        if r["id"][1:2] == "-":
            letter, check = r["id"].split("-", 1)
            table.setdefault(check, {})[letter] = value
        else:
            table[r["id"]] = value
    for key, values in table.items():
        if isinstance(values, dict):
            print(f"{key:<14}" + "".join(f"{values.get(k, '—'):>12}" for k in "abcd"))
    print()
    for key, value in table.items():
        if isinstance(value, str) and not key.endswith("-window"):
            print(f"{key:<14}{value:>12}")
    print()
    findings = [r for r in rows if r["status"] != "pass"]
    print(eng.describe(dict(report, results=findings)), end="")


if __name__ == "__main__":
    candidates = examples()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--defect", choices=list(candidates)[1:])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    case = args.defect or "good"
    report = evaluate(candidates[case])
    report["inputs"]["case"] = case
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        describe(report)
    raise SystemExit(int(report["blocking"]))
