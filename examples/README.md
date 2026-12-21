# Run a first engineering check

Start in the root of a cad-ci checkout with Python 3.10 or newer. Each example uses synthetic geometry and the standard library. Try the [slide](#check-a-bundle) for a data-only bundle, the [cartridge](#test-a-custom-measurement) for a small Python check or the [keyed block](keyed_block/README.md) for a complete dimensional stack.

## Check a bundle

A cover must touch a stop and keep at least 0.5 mm clear of a guide rail. The [exporter](slide/export.py) knows the three box shapes and computes gaps and overlap volumes. The [requirements](slide/requirements.json) supply the independent limits. The fixture is mesh-only and explicitly allows absent exchange evidence.

```sh
trial="$(mktemp -d)"
python3 examples/slide/export.py "$trial/good"
python3 -m cad_ci test "$trial/good" examples/slide/requirements.json
python3 examples/slide/export.py "$trial/bad" --defect intrusion
python3 -m cad_ci test "$trial/bad" examples/slide/requirements.json
```

The last command should exit 1. The contact distance is still zero, but 18 mm³ of the cover is inside the stop. Check the **same** requirements against each variant. Supply a new output directory to each export.

| Export option | Expected result | Why |
|---|---|---|
| No defect | Both pass, exit 0 | 0.75 mm beside the rail and zero gap at the stop |
| `--defect tight` | `rail-space` fails, exit 1 | 0.25 mm is below the required clearance |
| `--defect unseated` | `stop-seat` fails, exit 1 | 0.1 mm is outside the 0.002 mm contact band |
| `--defect intrusion` | `stop-seat` fails, exit 1 | Positive interference at zero gap |
| `--defect missing` | `rail-space` is unknown, exit 1 | The producer omitted the measured pair |

Add `--json` to the test command for input digests and per-check results. Inspect `blocking`, then each result's `id`, `status`, `value` when present, `reason`, `witness` and `next_check`. A malformed bundle or rule exits 2. Always propagate the process result in CI.

## Test a custom measurement

[cartridge.py](cartridge.py) uses a different design. It checks the bolt tip, intersects usable thread intervals measured along one axis and evaluates the whole removal path of a rectangular part. It imports the runner without loading a mesh.

```sh
python3 -m examples.cartridge --json
python3 -m examples.cartridge --defect shoulder
```

With the shoulder defect, projection stays at 2 mm and usable overlap drops from 6 to 2 mm against a 5 mm requirement. Try `--defect unknown` to remove the interval or `--defect rib` to obstruct the path from 25 to 37 mm. Both endpoints of that path remain clear. These limits and the axis-aligned box calculation apply only to the example.

## Test a joint at its tolerance limits

The [keyed block](keyed_block/README.md) uses four identical 3/8-16 socket head cap screws and an offset 1/4 inch dowel. The drawing, acceptance checks and deliberate defects live in separate files. All dimensions are in inches.

```sh
python3 -m examples.keyed_block
python3 -m examples.keyed_block --defect shallow-drill
python3 -m examples.keyed_block --defect blocked --json
```

Expect a pass, then two intentional failures. The shallow pilot leaves too little space for the five tap lead pitches at C. The obstructed path passes the endpoint checks but catches the screw head partway down. The full list of defects and the dimensioned section are in the [project guide](keyed_block/README.md).

## Use this in your repository

**1. Pin the runner.** Select a reviewed release containing the engineering API, starting with v1.2.0. Resolve its full commit and record that SHA in your project. The following creates a new checkout in a temporary folder and verifies it. A previously verified checkout works offline.

```sh
pin="$(gh release view v1.2.0 --repo peteoxenham/cad-ci --json targetCommitish --jq .targetCommitish)"
runner="$(mktemp -d)/cad-ci"
git init --quiet "$runner"
git -C "$runner" fetch --quiet --depth=1 --no-tags https://github.com/peteoxenham/cad-ci.git "$pin"
git -C "$runner" checkout --quiet --detach "$pin"
test "$(git -C "$runner" rev-parse HEAD)" = "$pin"
```

**2. Try a disposable project.** Run these commands in the same shell. The generated input directory and the rules live outside the runner. The commands leave the runner untouched.

```sh
project="$(mktemp -d)"
cp "$runner/examples/slide/requirements.json" "$project/requirements.json"
python3 "$runner/examples/slide/export.py" "$project/cad"
(cd "$runner" && python3 -E -s -m cad_ci test "$project/cad" "$project/requirements.json" --json)
```

For custom analysis, adapt the example in a trusted project. Run the project entry point with the pinned checkout on its import path.

```sh
cp "$runner/examples/cartridge.py" "$project/check_design.py"
PYTHONPATH="$runner" python3 "$project/check_design.py"
```

**3. Write the first real requirement.** Pick one interface. Record the source of the limit, pose, units, datum, intended contacts, exclusions and what to do if the measurement is missing. Keep the expected value separate from the parameter being changed. Use `study` to report a hypothesis and `required` for an accepted constraint. A failed measurement function blocks in either mode.

| You have | Use |
|---|---|
| Named meshes and a reliable pair report | Export [the two bundle files](../schema/bundle.md) into `cad/` and author `requirements.json` outside that folder. Use `require_exchanges: true` when exact-file agreement is required. |
| Your own measurements, interval data or geometry functions | Import [the Python API](../schema/engineering.md#write-a-custom-check). Validate inputs, return a reading with a witness or an explicit unknown, and raise on a broken analysis. |
| Only a screenshot or no measured pair | Mark the measurement unknown. Establish a trustworthy measurement before treating the interface as checked. |

Keep one passing case, one seeded defect that passes the weaker test, and one missing input. Check the failing ID and the diagnostic as well as the exit code. A crash must never count as a successful defect test.

**4. Add CI.** For reported pairs, first land the reviewed requirements on your base branch. Copy [templates/engineering.yml](../templates/engineering.yml) into `.github/workflows/`, replace `PIN` with the verified 40-character SHA, and update all paths if you chose a different layout. The workflow uses the accepted requirements against same-repository PR data. It needs read access only. Test proposed rules against the fixtures before accepting them. Run custom Python from a trusted checkout with proposed data supplied separately.

**5. Review the result.** Compare the inputs, evidence coverage and controlling part with the claim. A positive margin applies to that scope. It cannot establish missing physical dimensions, load capacity or permission to manufacture.
