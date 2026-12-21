# Test engineering requirements

Use a versioned requirement to check **one design**. Compare revisions with [the review tools](../README.md). Keep the design inputs, the engineering reason for a limit and the method for measuring it separately reviewable.

## Try it outside a CAD project

The [examples guide](../examples/README.md) includes a complete data-only project, independent Python checks, expected outcomes and an adoption checklist. Start there to test the installation without any existing files. The [keyed block](../examples/keyed_block/README.md) demonstrates computing a worst-case bound over manufacturing limits. Report that bound as its own measurement. Applying the same tolerance again as reading uncertainty would count it twice.

Use Python 3.10+ and a clean checkout of cad-ci at a reviewed release commit containing this API. No package install, modeler, renderer, GitHub access or credentials are needed to run checks. With that checkout on `PYTHONPATH`, run [cartridge.py](../examples/cartridge.py) from any folder.

```sh
export PYTHONPATH=/path/to/cad-ci
python3 /path/to/cad-ci/examples/cartridge.py --json
python3 /path/to/cad-ci/examples/cartridge.py --defect rib
```

The second command should fail. The two end positions clear. The swept box reaches a rib after 25 mm along the 60 mm slide. This exact construction only covers translation along one box axis with fixed orientation.

Try `--defect shoulder` and `--defect unknown`. The first changes the start of usable thread without changing projection. The second removes that evidence. All numbers in this example are synthetic. `axial_overlap_mm` intersects two increasing, fully usable intervals measured from one datum along one direction. A missing interval is unknown. Check that the thread forms match, exclude runout and chamfers, and establish the required overlap independently. The operation makes no strength claim.

## Check a bundle without running its code

Save this example as `requirements.json` in a project that exports `cover`, `rail` and `stop` with reconciled exchanges. Run `python3 -m cad_ci test cad requirements.json` from a trusted project with the runner on the import path. Add `--json` for the report. Use your own limits and sources. The [mesh-only slide fixture](../examples/slide/requirements.json) has its own explicit exchange policy.

```json
{
  "version": 1,
  "require_exchanges": true,
  "checks": [
    {
      "id": "slide-gap",
      "question": "Is there enough room beside the rail at rest?",
      "source": "Fixture drawing A, section 2, nominal geometry",
      "next_check": "Check the worst tolerance stack through travel.",
      "pair": ["cover", "rail"],
      "minimum_mm": 0.5
    },
    {
      "id": "stop-seat",
      "question": "Does the cover reach the stop in the trial pose?",
      "source": "Assembly sequence B, step 1, numerical contact band",
      "next_check": "Inspect the actual bearing patch.",
      "pair": ["cover", "stop"],
      "contact_mm": 0.002,
      "policy": "study"
    }
  ]
}
```

Each check names two distinct solids and exactly one nonnegative limit. A positive minimum includes equality. A zero minimum asks for **strictly positive** clearance. Contact accepts zero through the stated numerical tolerance. Any reported positive intersection volume fails either kind, even at zero distance. Zero distance alone cannot establish contact area.

The [v1 bundle reader](bundle.md) checks mesh consistency and any exchange declaration. With `require_exchanges: true` it must include the producer's native and STEP reconciliation. Use `false` for an explicitly documented mesh-only review. A missing pair distance or omitted overlap register gives unknown. A missing body, duplicate key, unknown field, bad version or malformed input invalidates the run. No specification can name a script or import path. The CLI tests reported measurements. It cannot detect a producer that missed an obstruction or supplied a false result.

## Write a custom check

```python
from cad_ci import engineering as eng

def inspect_travel():
    solution = solve_travel()  # Your trusted project function, with its own timeout.
    if not solution.converged:
        raise ValueError("travel solver did not converge")
    return eng.Reading(solution.gap_mm, "mm", uncertainty=solution.bound_mm,
                       witness={"angle_deg": solution.angle_deg})

report = eng.run([
    eng.Check(id="travel", unit="mm", minimum=0.5, measure=inspect_travel,
              question="Does the cover clear the rail through travel?",
              source="Fixture drawing A, section 2, prescribed motion",
              next_check="Review the limiting pose against the assembly sequence.")
], inputs={"model": model_digest, "solver": solver_version})
print(eng.describe(report), end="")
raise SystemExit(int(report["blocking"]))
```

Combine these with `eng.gap(model, **rule)` using a model from `cad_ci.api.bundle(path)` and the same fields as a JSON check. Use a nonempty list of unique lowercase IDs. Declare at least one of `minimum` or `maximum`. Both are inclusive unless `strict=True`. Values must be finite, have magnitude below 10⁹ and use exactly the declared unit. No conversions or implied rounding tolerances apply.

A function can return a scalar `Reading`, `Unknown(reason, witness)` for insufficient evidence or `Violation(reason, witness)` for an observed disqualifier. Supply a symmetric uncertainty bound in the reading's unit when available. An omitted bound tests the nominal value only. Record inputs, method, relevant exclusions, the limiting part or pose, and how to reproduce the calculation. Distinguish a sampled minimum from a bound on the continuous path. For a solver, validate the setup, termination and convergence before returning a reading.

| Status | Meaning | Required (default) | Study |
|---|---|---|---|
| pass | Entire reported interval satisfies the limit | Continue | Continue |
| fail | Entire interval is outside, or a disqualifier was observed | Block | Report |
| unknown | Evidence is missing or the interval straddles a limit | Block | Report |
| error | Callback failed or returned an invalid reading | Block | Block |

The version 1 JSON report has `inputs`, ordered `results` and an overall `blocking` flag. Each row includes the requirement, policy, status, reason, witness and its blocking flag. Numeric results include the value, uncertainty and signed worst-case margin to the nearest limit. A zero margin at a strict boundary cannot pass. The CLI records hashes of the three input files and exchange evidence. Exit codes are 0 for no blockers, 1 for blocking results, 2 for invalid invocation or input. No result authorizes fabrication or operation.

## CI and independent controls

Start with the [read-only workflow](../templates/engineering.yml). It reads requirements from the base revision and a bundle from the proposed head. Land the initial requirements first. Run proposed requirements separately when changing them. Keep the folder containing the trusted runner on the import path and the candidate off it. Execute custom Python only from trusted code. Review source and evidence hashes as well as pass counts. A digest identifies bytes and cannot attest to the analysis that produced them.

For each new rule, keep a positive control and introduce a defect while holding the requirement fixed. Check the failing ID and the limiting value, then remove a critical input and check the result again. A replay of a known failure tests detection. A prediction on a new part needs separate evidence collected after freezing the prediction.
