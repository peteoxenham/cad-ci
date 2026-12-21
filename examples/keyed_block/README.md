# Counterbored mounting block with a locating dowel

Four identical socket head cap screws seat in the block's counterbores and thread into blind holes in the plate. The square screw pattern lets the block mount in any quarter-turn orientation. An offset dowel pressed into the plate prevents the block from seating unless its underside bore lines up with the pin.

![Section through one screw, with the blind drilling and the four possible pin positions](section.svg)

## Run it

From the cad-ci root with Python 3.10 or newer, run the commands separately. The first passes all 70 checks. Each of the others should return 1 with the indicated finding.

```sh
python3 -m examples.keyed_block
python3 -m examples.keyed_block --defect shallow-drill
python3 -m examples.keyed_block --defect blocked --json
python3 -m examples.keyed_block --defect centered
python3 -m examples.keyed_block --defect unknown
```

The drawing is synthetic. This example uses the [Python runner](../../schema/engineering.md#write-a-custom-check) and dimensional limits. It needs no CAD kernel, supplier file or network connection. It evaluates declared geometry. Reopen exact geometry independently to check that the drawing was built as intended.

- [drawing.py](drawing.py) describes the proposed part, hardware, process allowances and sequence in inches. A through press seat vents the plate. The receiver opens only on the mating face. The temporary stop is present during screw installation.
- [checks.py](checks.py) contains the fixed acceptance criteria. Every station gets its own measurements. A reference to C means the upper right corner in plan.
- [cases.py](cases.py) changes one condition at a time. [Regression tests](../../tests/test_engineering.py) assert the exact blocking IDs, numerical boundaries, witnesses and unknowns. A crash cannot count as catching a defect.

## Drawing A

Use the center of the mating plane as (0, 0, 0), Z up. The plate is 3.500 square × 1.250 thick. The block is 3.500 square × 0.875 thick. Thickness tolerances are ±0.002. The four nominal centers are (±1.250, ±1.250). Allow 0.002 radial position error per screw feature, including relative setup error to the common frame. The axes are parallel.

| Item | Quantity | Catalog basis |
|---|---:|---|
| [McMaster 91251A624](https://www.mcmaster.com/91251A624/) | 4 | Fully threaded 3/8-16 × 1 inch under the head, black-oxide alloy steel. Standard head Ø9/16 × 3/8 high. 5/16 hex. No washers. |
| [McMaster 98381A540](https://www.mcmaster.com/product/98381A540/) | 1 | Alloy steel dowel, 1/4 × 3/4 inch, diameter 0.2501–0.2503. |

The [screw series](https://www.mcmaster.com/products/steel-socket-head-cap-screws-for-standard-hardened-shafts/) also supplies the shorter and longer controls. See [head and drive dimensions](https://www.packerfastener.com/technical/sockets/socket.html) and the [5/16 cut-tap drill reference](https://coplain.com/tools/tap-drill/3-8-16-unc). Catalog references checked 21 December 2026. Except for the catalog facts above, all limits here are example engineering choices. Verify actual lot dimensions, material, thread classes, cutter geometry and tolerances before using a requirement elsewhere.

## Drill depth and tap clearance

The tip reaches 1.125 ±0.005 below the plate face. The 0.3125 ±0.001 pilot has a 118° ±1° included point. The cylindrical depth ends where the cone begins. The last full thread lies 0.65625 ±0.005 below the face. Budget at least five incomplete pitches at the tap end and another 0.040 of space.

| Check | Adverse stack in inches | Result |
|---|---|---:|
| Usable drill depth | 1.120 − 0.3135 / (2 tan 58.5°) | 1.0239435 |
| Room after the tap lead | 1.0239435 − 0.66125 − 5/16 | 0.0501935 ≥ 0.040 |
| Back wall after 0.010 extra overtravel | 1.248 − 1.130 − 0.010 | 0.108 ≥ 0.100 |

The **common nominal tip-depth interval is about 1.114807–1.133 inches**. A shallower setting can run out of full-diameter space before the tap finishes. A deeper one can breach the back-wall allowance. The extra overtravel only hurts the wall. It cannot be credited as guaranteed tap space.

## Screw length and thread engagement

The through passage is Ø0.4375 and the counterbore Ø0.625, both +0.002/−0. The head bears at 0.4375 ±0.002 below the block top. That leaves 0.4335–0.4415 of grip. At maximum head height the minimum recess is 0.0605. Separate checks protect passage, the under-head blend, head clearance, minimum seating ring and remaining floor.

Measure thread overlap down from the plate face for both grip limits. Discount one pitch at the tap entry and one at the screw tip. The first usable screw thread is assumed to be at most 0.1875 from the head seat. Intersect the usable intervals. Keep one pitch between the longest possible bolt tip and the last full internal thread.

- For the 1 inch screw, take 0.970–1.000 under the head. Minimum full overlap is 0.970 − 0.4415 − 0.0625 − 0.0625 = **0.4035**. The example requires six pitches, or 0.375.
- The deepest tip reaches 1.000 − 0.4335 = **0.5665**. Remaining full-depth reserve is 0.65125 − 0.5665 = **0.08475**.
- At those allowances, the **common nominal length interval is 0.9715–1.02225**. The [7/8 inch screw](https://www.mcmaster.com/91251A623/) loses engagement. The [1⅛ inch screw](https://www.mcmaster.com/91251A588/) runs into incomplete threads. Both also violate the specified parts list.

In the `proud` case, C needs a longer screw than the other three holes can accept. The reported interval has negative width. Check replacement lengths with their own tolerances and usable thread intervals.

## Dowel fits and installation clearance

The pin sits at (+0.750, +0.375). Insert 0.375 ±0.005 of the 0.750 ±0.010 length into the plate. The seat goes through the plate, so insertion depth must be controlled during installation. Allow 0.040 at each pin end and 0.015 at each bore mouth. The full-diameter receiver depth is 0.4375 ±0.003.

| Claim | Result at the limiting sizes |
|---|---|
| Plate seat Ø0.24990–0.25000 | 0.0001–0.0004 diametral interference |
| Block bore Ø0.2520–0.2525 | 0.0017–0.0024 diametral clearance |
| Position radius 0.00025 per side | 0.0017 / 2 − 0.00050 = 0.00035 radial room |
| End of pin | Up to 0.390 projects into a socket at least 0.4345 deep. Minimum end gap 0.0445. |

The orientation check requires the pin to hit solid material at 90°, 180° and 270° and at all four angles with the block upside down. It accounts for screw clearance, hole position error, other openings and the outside edge. Since the pin lies inside the square, the maximum displacement of its corners also bounds displacement at the pin. A single round pin allows rotation about its axis until the screws locate the block. Separate checks verify that the pin is present and installed first.

Press the pin, lower the block, then install the temporary work stop near C. The screw insertion check sweeps the head and shank separately down the tap axis, starting with the tip 0.050 above the maximum block height. In `blocked`, the screw clears the stop at both ends of the stroke. The head strikes the stop partway down. The driver check uses the rotating corner diameter of a straight 5/16 hex bit, 1.250 stickout, a Ø0.750 collar and up to 0.210 socket entry. Tool torque, hand clearance and tilted approaches are outside this test.

## Defects to try

| `--defect` | First thing to inspect |
|---|---|
| `shallow-drill`, `overtravel`, `thin-plate` | C tap room, back walls, impossible drill interval |
| `short`, `long`, `thick-block`, `bottom` | Engagement versus tip reserve at the last full thread |
| `shoulder`, `unknown` | Unchanged screw length can hide lost or undocumented usable thread |
| `proud`, `tight-head`, `tight-neck`, `thin-seat`, `offset-bore` | Head recess, radial margins and bearing ring |
| `wrong-thread`, `washer`, `mixed`, `missing` | Hardware identity and completeness |
| `loose-pin`, `tight-pin`, `mislocated`, `pin-bottom`, `missing-pin` | Minimum and maximum interference, residual radial clearance, axial gap and presence |
| `centered`, `blocked`, `short-key`, `collar`, `out-of-order` | Incorrect orientations, mid-stroke collision, tool reach, holder clearance and assembly sequence |

## Adapting the checks to another part

Keep the acceptance module in reviewed code. Supply measured dimensions from the proposed part via your own trusted reader. The native thread feature and a supplier drawing can provide information that smooth STEP cylinders cannot. Missing usable thread endpoints produce a blocking unknown.

```python
from dataclasses import replace
from examples.keyed_block.checks import evaluate
from examples.keyed_block.drawing import drawing, pm

report = evaluate(replace(drawing(), block=pm(.9375, .002)))
print([(r["id"], r.get("value")) for r in report["results"] if r["blocking"]])
raise SystemExit(int(report["blocking"]))
```

Expect four engagement failures at 0.341 inches. Keep the fixed drawing requirements independent of the model being changed. Run the local controls with `python3 -m unittest discover -s tests -p test_engineering.py -k KeyedBlock`. A passing example does not establish strength, press force, reliable assembly or authorization to machine a part.
