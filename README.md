# cad-ci

[Test a design](#test-a-design) against engineering requirements, [review parallel edits](#review-parallel-edits-before-export) or [compare two CAD revisions](#what-a-comment-shows) on a pull request. The tools read committed evidence. Your project owns the model rebuild and release decisions.

## What a comment shows

- Solids added, removed, or changed in box, bore, or mesh.
- Edited components, shared dimensions, and bodies that changed without either.
- Reported gaps and overlap volumes that moved.
- Before and after pictures. Coral is a former surface, teal is a revised surface, and gray matches. That legend is at the end of the comment.
- Literal feature dimensions when the bundle includes them.

The depth match is 0.001 mm along the view. It hides rendering noise. Faceting can still add or hide a small change. A gray cylinder wall is used only when both revisions describe the same simple cylinder and both meshes pass the wall test. A picture is not a measured fit.

![A pull-request comment comparing a wheel assembly and a brake caliper. Coral is the former revision and teal is the revised one.](docs/comment.png)

## Review parallel edits before export

Use [three source snapshots](schema/impact.md) from the common ancestor, the current target and a proposed branch to find shared edits, affected interfaces and missing endpoints. This advisory command needs only the source records.

```sh
python3 -m cad_ci impact ancestor.json base.json head.json
```

Producers can also import the [Python API](schema/impact.md#python-api) for feature inputs, comparison and rendering. The existing two-revision actions and bundle format stay unchanged.

## Test a design

Try the [working examples](examples/README.md) from a clean checkout with Python 3.10 or newer. The test command needs no CAD application, third-party Python package or access token.

```sh
trial="$(mktemp -d)"
python3 examples/slide/export.py "$trial/cad"
python3 -m cad_ci test "$trial/cad" examples/slide/requirements.json
python3 -m examples.cartridge
python3 -m examples.cartridge --defect shoulder
```

The last command fails on purpose. The bolt still projects 2 mm but has lost most of its usable thread overlap. The [standalone example](examples/cartridge.py) also tests straight withdrawal and missing evidence using ordinary Python functions. Only required findings and analysis errors block the run. A passing check applies to the stated inputs and limits.

Run `python3 -m examples.keyed_block` for a [worked mounting joint](examples/keyed_block/README.md) with four blind tapped holes, counterbored seats, a locating dowel and installation clearance. The example solves for the screw lengths and drill depths that work across all four corners. Try `--defect proud` to see how one counterbore can leave each corner individually feasible while ruling out a common screw length.

**For another project**, keep its [requirements](schema/engineering.md) separate from the model. Use the [read-only test workflow](templates/engineering.yml) to compare accepted limits with the proposed [bundle](schema/bundle.md). For custom measurements, import the [Python API](schema/engineering.md#write-a-custom-check) from trusted project code. [Follow the setup guide](examples/README.md#use-this-in-your-repository) to pin the runner, prove a defect is detected and add CI. The comment and picture workflows below are optional for engineering tests.

## Add it to a repository

An agent wiring this into another repository should follow these steps and [schema/bundle.md](schema/bundle.md). Do not copy this Python into that repository. Pin the actions. GitHub Marketplace lists the root comparison action. The comment publisher is `peteoxenham/cad-ci/publish` and is not a separate listing.

1. Commit one bundle directory, with `model.glb` and `review.json`, on the default branch. This repository does not turn a STEP file or a native CAD file into that bundle. The pull request and the default branch both need the directory. A pull request that introduces the directory has no base revision to compare, so land the bundle first and review later changes.
2. Copy [templates/cad-review.yml](templates/cad-review.yml) and [templates/cad-comment.yml](templates/cad-comment.yml) into `.github/workflows/`. Keep the comparison workflow's name, `CAD comparison`. In both files replace `PIN` with one release commit:

   ```sh
   gh release view --repo peteoxenham/cad-ci --json tagName,targetCommitish
   ```

   Use that commit in both `uses` lines. A moving tag such as `@v1` is not a pin. Replace the bundle path, `OWNER/NAME`, and the comment title.
3. Merge those workflows to the default branch. The comment job reads the workflow file that is already on that branch, so the pull request that adds the workflows does not comment on itself. The next same-repository pull request into the default branch does. A fork is ignored.
4. For pictures, create the environment named in the comment workflow. The template uses `cad-ci` and allows only the default branch. Store a fine-grained personal access token as the environment secret `CAD_CI_ATTACHMENT_TOKEN`. Give that token Contents read and write on this one repository. The owner stores the token. An agent does not read it or put it on the pull-request job. The Actions token cannot upload the pictures. If that secret is missing, the comment still posts the text, names `CAD_CI_ATTACHMENT_TOKEN`, and links the review run.

   ```sh
   gh api --method PUT repos/OWNER/NAME/environments/cad-ci --input - <<'EOF'
   {"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}
   EOF
   gh api --method POST repos/OWNER/NAME/environments/cad-ci/deployment-branch-policies \
     --input - <<'EOF'
   {"name":"DEFAULT_BRANCH","type":"branch"}
   EOF
   gh api --method PUT repos/OWNER/NAME/environments/cad-ci --input - <<'EOF'
   {"can_admins_bypass":false}
   EOF
   gh secret set CAD_CI_ATTACHMENT_TOKEN --env cad-ci --repo OWNER/NAME
   ```

   A private repository keeps `private: "true"`. The job uploads a blank image and continues with the real pictures only after an anonymous request returns HTTP 404. A public repository sets `private: "false"` because its pictures are public and that check would fail. It still needs the token for inline images.

The comparison job is read-only. The comment job rebuilds the comment from the manifest. It does not post Markdown written by the pull request. Releases name the commits that are safe to pin. `main` requires the `Synthetic reviews` check.

## What the tool checks

Every review reconciles `model.glb` with `review.json`. The mesh names are the solid names, and each mesh box must lie within 0.33 mm of the reported box. The pictures, the triangle comparison, and the bore and distance lists come from those two files.

A STEP file or a SolidCraft document is an exact model. Opening one and comparing its solids takes the kernel that wrote it. This package has no kernel, and the pull-request job does not run one. Record that kernel result in `exchanges`. `reconciled` must be true and `worst_bbox_mm` must be from 0 through 0.05, or the picture is refused. A producer that already reopens those files copies the result from its reopen report. Leave `exchanges` out only for a mesh review, and say so in that project's docs. A mesh review makes no claim that a STEP file matches the picture.

## Use the command

```sh
python3 -m cad_ci compare old/cad new/cad .cache/review \
  --base-commit "$(git rev-parse OLD)" --head-commit "$(git rev-parse NEW)"
```

`python3 -m cad_ci publish` is the comment job. It reads `GITHUB_EVENT_PATH` and the `CAD_CI_*` variables documented in [AGENTS.md](AGENTS.md).

`--cli` is the path of a local SolidCraft executable, for example `solidcraft-cli`. SolidCraft screenshots the saved native documents, and those screenshots replace the drawings made from the GLB. Use the same SolidCraft version that saved the files. This is a local view for a machine that has SolidCraft. The pull-request job leaves the flag unset and reviews the mesh.
