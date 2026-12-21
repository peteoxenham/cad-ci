# Maintaining cad-ci

## Adding engineering tests

Start with the [runnable examples](examples/README.md), then read the [engineering contract](schema/engineering.md). Use the [read-only workflow](templates/engineering.yml) for data-only bundle checks. This path needs no publisher or attachment token.

1. In the consuming project, identify the interface, intended contact, relevant poses and independent source of the limit. Name the datum and units. Make unknowns explicit. Keep the rule outside the model generator.
2. Start with a single check. Use the JSON format for reported gaps. For an interval, swept path or custom measurement, write a trusted project function. Keep model loading and engineering decisions in that project. Never import candidate code from a bundle or a requirements file.
3. Demonstrate a pass, then change the design while keeping the rule fixed. Confirm the failing ID, value or witness and exit status. Remove evidence and check the unknown case. Keep these controls repeatable even after the defect is fixed.
4. Record how to rerun locally, why the check is required or exploratory, exclusions and the next check. Review the requirement change independently. Pin the runner to the reviewed release commit.

For changes here, keep synthetic test cases in `tests/test_engineering.py` and the public sample projects in `examples/`. Run the full test suite below and the commands in the examples from a fresh directory. Keep all private inputs out of this repository.

Use the [keyed block](examples/keyed_block/README.md) for a tolerance or installation check. Keep the drawing separate from its requirements. Test both sides of each feasible interval, one corner changed in isolation, and a defect missed by nominal geometry. Verify `--defect blocked` catches the moving head while both end poses clear. Retain the unknown case. Never infer threads from a smooth cylinder.

Use plain technical descriptions in the examples and drawings. Label each view with the feature or measurement it shows. Avoid slogans.

## Adding comparison comments

If you are adding reviews to another repository, follow [Add it to a repository](README.md#add-it-to-a-repository). Pin a release commit. Do not copy this package into that repository, and do not ask the owner to paste an access token into the chat.

This repository compares committed CAD bundles and publishes a pull-request comment. It is stdlib Python plus one Node renderer. Do not add OpenCASCADE, FreeCAD, SolidCraft, or another package. Do not commit a real assembly. Tests use the synthetic solids in `tests/`.

The publisher accepts the repository's default branch. It does not require that branch to be named `main`. A pull request from another repository is refused. The comparison action also refuses a head commit from another repository.

## Boundaries

- Body identity is the mesh name. Do not pair solids by shape.
- `review.json` version 1 is the bundle contract. Reject an unknown manifest version in the publisher.
- The pull-request job may write `comment.md`. The publisher ignores it and builds the comment from `manifest.json` with `cad_ci.comment.comment`.
- A title, URL, color, or path inside the artifact is not trusted. Image names come from `image_names`. Attachment URLs must match the GitHub asset pattern.
- Every review reconciles the GLB to `review.json` in `mesh_check`. The mesh box may differ from the report box by at most 0.33 mm. That is an export tolerance, not a fit tolerance.
- `exchanges` is a kernel reopen of exact files. Do not open STEP or a native document in this repository. `reconciled` must be true and `worst_bbox_mm` must be at most 0.05 when the field is present. Do not drop that check. Omitting `exchanges` means a mesh-only review, which the producer must document.
- The 0.001 mm depth threshold is display noise. Do not describe it as a measured clearance.
- The color legend stays at the end of the comment, after the interface list and before the fabrication line.
- Cylinder walls stay gray only when both feature lists and both meshes agree. Caps, bevels, moves, cuts, and incomplete walls use the depth test.

## Pull requests and secrets

The comparison action has `contents: read` and no secrets. The publish action runs from `workflow_run` on the default branch. A pull request must not receive `CAD_CI_ATTACHMENT_TOKEN`. If that environment secret is empty, the comment names it and keeps the pictures in the run. Private geometry is uploaded only after an anonymous GET of a synthetic PNG returns 404. Any other status keeps the pictures in the artifact.

New comments start with `<!-- cad-ci -->`. Also update a bot comment that still starts with `<!-- cad-diff -->`, and write the new marker over it.

`CAD_CI_REPOSITORY` must equal `GITHUB_REPOSITORY`. `CAD_CI_WORKFLOW` is the comparison workflow path. `CAD_CI_TITLE` is the heading. `CAD_CI_PRIVATE` defaults to true.

## Changing the comment or the picture

Update `tests/test_review.py` with the behavior, including a refusal case. Run:

```sh
node --check cad_ci/surface.cjs
python3 -m unittest discover -s tests -v
```

Consumers pin a release commit. A change here does not reach them until they bump the pin. Say that in the pull request and in the GitHub release. Do not move a tag that has been released.

Do not make a green review a fabrication release. The closing line stays.
