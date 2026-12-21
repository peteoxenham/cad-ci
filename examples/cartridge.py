"""Synthetic project. Run with only Python and the cad-ci checkout on PYTHONPATH."""
import argparse
import json
from math import dist

from cad_ci import engineering as eng


def removal(rib_y):
    """Translate a rectangular cartridge along +X with a fixed orientation, in mm.

    The union of these translated boxes is exactly the starting box extended
    by the travel. The two endpoints alone miss the rib halfway along the path.
    """
    travel = 60
    low, high = (0, 0, 0), (10, 12, 6)
    rib = ((35, rib_y, 2), (37, rib_y + 2, 4))

    def gap(start, end):
        bottom, top = (start, *low[1:]), (high[0] + end, *high[1:])
        deltas = [max(a - d, c - b, 0) for a, b, c, d in zip(bottom, top, *rib)]
        return dist((0, 0, 0), deltas)

    return eng.Reading(gap(0, travel), "mm", witness={
        "seated_mm": gap(0, 0), "removed_mm": gap(travel, travel),
        "travel_mm": travel, "rib_y_mm": rib_y,
        "closest_travel_mm": [rib[0][0] - high[0], rib[1][0] - low[0]],
    })


def evaluate(*, rib_y=13, thread_start=11):
    """Invented design limits belong to this fixture. All axial dimensions use the same seat."""
    bolt_end, insert_end = 24, 22
    thread = None if thread_start is None else (thread_start, 23)
    source = "Cartridge fixture A · axial section, nominal mm"
    return eng.run([
        eng.Check(id="tip", question="Does the bolt project beyond the insert?",
                  source=source, next_check="Inspect the seated stack.",
                  unit="mm", minimum=0, strict=True,
                  measure=lambda: eng.Reading(bolt_end - insert_end, "mm")),
        eng.Check(id="threads", question="Do the usable thread intervals overlap by 5 mm?",
                  source=source, next_check="Check runout, chamfers and matching thread forms.",
                  unit="mm", minimum=5, measure=lambda: eng.axial_overlap_mm(
                      thread, (15, 21), datum="Under head toward tip, fully seated")),
        eng.Check(id="remove", question="Does the cartridge clear the rib along the slide?",
                  source="Fixture A · straight 60 mm withdrawal with the bolt out",
                  next_check="Check alignment, leads and hand clearance separately.",
                  unit="mm", minimum=.5, measure=lambda: removal(rib_y)),
    ], inputs={"fixture": "A", "rib_y_mm": rib_y, "thread_start_mm": thread_start})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--defect", choices=("shoulder", "rib", "unknown"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    changes = {"shoulder": dict(thread_start=19), "rib": dict(rib_y=11), "unknown": dict(thread_start=None)}
    report = evaluate(**changes.get(args.defect, {}))
    print(json.dumps(report, indent=2, allow_nan=False) if args.json else eng.describe(report).rstrip())
    raise SystemExit(int(report["blocking"]))
