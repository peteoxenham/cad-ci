# CAD bundle

A bundle is one directory. Body identity is the mesh name. A rename is one added solid and one removed solid. Try the [synthetic slide exporter](../examples/README.md#check-a-bundle) to create both files and exercise two requirements.

| File | Required | Role |
|---|---|---|
| `model.glb` | yes | One named mesh per solid. The pictures and the triangle comparison use this file. |
| `review.json` | yes | Boxes, bores, owners, and the optional fields below. |

`review.json` version 1:

```json
{
  "version": 1,
  "solids": {
    "bracket": {
      "bounds": {"min": [0, 0, 0], "max": [10, 4, 2]},
      "holes": [{"diameter": 6.5}]
    }
  },
  "owners": {"bracket": "frame"},
  "overlaps": [["bracket", "bolt", 0.0]],
  "gaps": [["bracket", "cover", 1.2]],
  "components": {"frame": "source-fingerprint"},
  "parameters": {"pitch": "32 mm"},
  "inputs": [["bracket_bar", "bracket", "cut-diameter", 8.0]],
  "walls": {"pin": [2, 0, 0, 3]},
  "exchanges": {"reconciled": true, "worst_bbox_mm": 0.0}
}
```

`overlaps` and `gaps` are already computed by the producer. This package does not rerun a kernel. `inputs` are literal feature dimensions. `walls` describes a simple axis-aligned cylinder so an unchanged wall can stay gray. `components` and `parameters` let the comment separate an edited source from a body that moved without one.

For [engineering checks](engineering.md), report each unordered pair once per list using listed solid names, with finite nonnegative volume in mm³ or distance in mm. Supply the complete overlap list for the checked interfaces. An empty list claims no interference. Omission leaves that evidence unknown. Use regular files for both inputs. The JSON fragment above illustrates individual fields and needs the bolt and cover solids and owners to form a complete bundle.

## Exact files and the GLB

This package reconciles the GLB with `review.json` on every review. Each mesh box must lie within 0.33 mm of the reported box, and the mesh names must be the solid names. The GLB is the view that is drawn. It is a faceted mesh, so a small surface change can appear or disappear with the triangulation.

`exchanges` records a separate kernel reopen of exact files such as STEP and a native document. This package does not open those files. When the block is present, `reconciled` must be true and `worst_bbox_mm` must be from 0 through 0.05. A false or missing agreement is refused before a picture is drawn. Omit `exchanges` only for a mesh review. A mesh review makes no claim that a STEP file matches the picture.

The GLB has one scene with `nodes: [0]`, one root and one child node per solid. The [optional scene name](https://github.com/KhronosGroup/glTF/blob/main/specification/2.0/schema/glTFChildOfRootProperty.schema.json) is a display string. Only mesh names identify solids. The root scale is `0.001` on each axis and its rotation is Z-up millimetres into glTF. Child nodes have a name and a mesh, and no extra transform. Consumers pinned to v1.2.0 or earlier need an unnamed scene.
