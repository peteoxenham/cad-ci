# Review parallel source changes

Use `python3 -m cad_ci impact ancestor.json base.json head.json` before a combined export. Supply a common ancestor, the target tip and the proposed tip in that order. The caller chooses these revisions. No Git access, geometry files or credentials are needed.

The command writes a JSON report to stdout. Success means it could compare the three snapshots. A human or integration tool still has to resolve edits, check the combined geometry and review fit. The command never merges or publishes a change.

## Source snapshot v1

Each file is one object. This is a separate input from the [rendered bundle](bundle.md). Do not put source fields in `review.json`.

```json
{
  "version": 1,
  "owners": {"post": "base", "plate": "cover", "bolt": "kit"},
  "components": {"base": "a1", "cover": "b1", "kit": "c1"},
  "checks": [["post", "plate", null]],
  "links": [["plate", "bolt"]],
  "parameters": {"pitch": "20 mm"}
}
```

- `version` and `owners` are required. Each stable solid name maps to one component ID. Name changes count as a removal and an addition.
- `components` maps IDs to deterministic source fingerprints. Include everything that defines the component locally. Use the same method on all three revisions.
- `checks` lists unordered solid pairs and their design targets. A nonnegative number means a requested distance in millimeters. Zero means contact. Null means positive clearance.
- `links` lists additional unordered pairs, such as previously reported intersections. Include both solid names, with no dimensions. A measured distance is never a target.
- `parameters` maps shared names to expressions or fingerprints. No expressions are executed. A changed shared input may affect the whole model.

A pair must name two different listed solids and appear at most once per list. Unknown versions, extra fields, duplicate keys and invalid targets stop the comparison. Omit an unavailable field. Use an empty map or list only for known empty data.

## Reading the result

Try the example three times, changing only `base`’s fingerprint to `a2` in the target and `cover`’s fingerprint to `b2` in the proposed tip. The tips share no edited component. The report still identifies the `plate` and `post` interface and lists `kit` as a neighbor.

| Field | Meaning |
|---|---|
| `base`, `head` | Changes since the ancestor in components, solid ownership, parameters and checks. Moving a solid brings its old and new owners into scope. |
| `shared`, `divergent` | Both tips edited the same key. The second list narrows this to different known results. |
| `interfaces` | Declared pairs touched from opposite sides, including old links. A component edit puts all its solids in scope. |
| `targets` | Old and proposed targets for each changed pair. `"absent"` means no check and `"unknown"` means no check list. |
| `removed_endpoints` | One branch added or edited a check against a solid the other removed. |
| `neighbors` | Additional components one connection away. Review any motion, new contacts or unmodeled connections separately. |
| `changed_parameters` | Shared inputs to review beyond the local neighborhood. |
| `missing`, `unknown_components` | Unavailable fields by snapshot and owners with missing source fingerprints. An empty finding with incomplete data is inconclusive. |

## Python API

Use a checkout pinned to a tested release commit. Import from `cad_ci.api`. The package uses only the Python standard library for analysis. Drawing GLB views also uses Node.

- `impact(ancestor, base, head)` accepts the three decoded source objects above and returns the same dictionary as the command.
- `inputs(operations)` and `cylinder_walls(operations)` accept an optional sequence of SolidCraft command dictionaries. They only extract literals. The first returns unique `(feature, owner, field)` keys. The second returns eligible `(axis, u, v, radius)` tuples by name, subject to mesh verification during review. Other producers can supply their own bundle values.
- `bundle(directory)` reads and validates a v1 bundle. `diff(before, after)` compares normalized solid, bore, distance and intersection records. It omits triangle comparison. Use `compare(before, after)` for the full review, including mesh validation, change groups and dimensions.
- `revision(sha)`, `persist(folder, data, title)` and `draw(cli, data, before, after, out, title)` support a producer with its own trusted file reader. Follow the ordering in [review.execute](../cad_ci/review.py) and its failure handling. Use `cli=None` for normal GLB rendering.

An exact-file producer must enforce its own native and exchange checks before comparison. Missing exchange evidence is permitted for mesh-only bundles. A valid export or a clean source comparison cannot authorize fabrication.
