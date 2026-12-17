"""Source snapshots only. No repository, renderer or CAD app required."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cad_ci.api import Invalid, impact


def example():
    return {
        "version": 1,
        "owners": {"post": "base", "plate": "cover", "bolt": "kit", "tab": "guard"},
        "components": {"base": "v1", "cover": "v2", "kit": "v3", "guard": "v4"},
        "parameters": {"pitch": "20 mm"},
        "checks": [["post", "plate", None]],
        "links": [["plate", "bolt"], ["bolt", "tab"]],
    }


class Impact(unittest.TestCase):
    def test_distinct_components_touch_and_old_links_still_count(self):
        base, head = example(), example()
        base["components"]["base"] = "new"
        head["components"]["cover"] = "new"
        head["links"] = base["links"] = []
        original = copy.deepcopy((base, head))
        result = impact(example(), base, head)
        self.assertEqual(result["base"]["components"], ["base"])
        self.assertEqual(result["head"]["components"], ["cover"])
        self.assertEqual(result["shared"]["components"], [])
        self.assertEqual(result["interfaces"], [["plate", "post"]])
        self.assertEqual(result["neighbors"], ["kit"])  # One hop, not the guard.
        self.assertEqual(result["missing"], {})
        self.assertEqual((base, head), original)

    def test_identical_edits_are_separate_from_different_results(self):
        base, head = example(), example()
        for tip in (base, head):
            tip["components"]["base"] = "same"
            tip["components"]["cover"] = "higher"
            tip["parameters"]["pitch"] = "25 mm"
        base["components"]["cover"] = "other"
        result = impact(example(), base, head)
        self.assertEqual(result["shared"]["components"], ["base", "cover"])
        self.assertEqual(result["divergent"]["components"], ["cover"])
        self.assertEqual(result["changed_parameters"], ["pitch"])
        self.assertEqual(result["divergent"]["parameters"], [])
        head["parameters"].pop("pitch")
        self.assertEqual(impact(example(), base, head)["divergent"]["parameters"], ["pitch"])

    def test_null_clearance_is_different_from_no_request_and_from_zero(self):
        base, head = example(), example()
        base["checks"] = []
        head["checks"] = [["plate", "post", 0]]
        result = impact(example(), base, head)
        self.assertEqual(result["divergent"]["checks"], [["plate", "post"]])
        self.assertEqual(result["targets"], [{"pair": ["plate", "post"], "ancestor": None,
                                               "base": "absent", "head": 0}])
        head["checks"][0][2] = None
        self.assertEqual(impact(example(), base, head)["head"]["checks"], [])

    def test_rename_and_new_constraint_would_drop_endpoint(self):
        base, head = example(), example()
        base["owners"]["clamp"] = base["owners"].pop("post")
        base["checks"][0][0] = "clamp"
        head["checks"].append(["post", "bolt", 1.25])
        for a, b in ((base, head), (head, base)):
            self.assertEqual(impact(example(), a, b)["removed_endpoints"], [["bolt", "post"]])
        self.assertEqual(impact(example(), base, head)["base"]["owners"], ["clamp", "post"])

    def test_reassigned_body_keeps_both_owners_in_scope(self):
        base, head = example(), example()
        base["owners"]["plate"] = "kit"
        head["owners"]["plate"] = "guard"
        report = impact(example(), base, head)
        self.assertEqual(report["base"]["components"], ["cover", "kit"])
        self.assertEqual(report["head"]["components"], ["cover", "guard"])
        self.assertEqual(report["divergent"]["owners"], ["plate"])

    def test_direction_and_order_do_not_change_the_advice(self):
        base, head = example(), example()
        base["components"]["kit"] = "rev3"
        head["components"]["cover"] = "rev7"
        base["checks"].append(["bolt", "post", 0.5])
        head["checks"].append(["post", "bolt", 0.4])
        forward = impact(example(), base, head)
        for tip in (base, head):
            for key in ("checks", "links"):
                tip[key] = [[b, a, *rest] for a, b, *rest in reversed(tip[key])]
        self.assertEqual(impact(example(), base, head), forward)
        reverse = impact(example(), head, base)
        reverse["base"], reverse["head"] = reverse["head"], reverse["base"]
        for record in reverse["targets"]:
            record["head"], record["base"] = record["base"], record["head"]
        self.assertEqual(reverse, forward)

    def test_incomplete_data_is_not_an_edit_or_a_clean_bill(self):
        head = example()
        head.pop("parameters")
        head.pop("checks")
        del head["components"]["cover"]
        result = impact(example(), example(), head)
        self.assertEqual(result["missing"], {"head": ["checks", "parameters"]})
        self.assertEqual(result["unknown_components"], ["cover"])
        self.assertTrue(all(not changes for changes in result["head"].values()))
        minimal = {"version": 1, "owners": {}}
        self.assertEqual(len(impact(minimal, minimal, minimal)["missing"]), 3)

    def test_unknown_versions_bad_pairs_and_unsafe_ids_are_refused(self):
        for changes in ({"version": True}, {"version": 2}, {"version": 1.0}, {"other": {}},
                        {"components": {"../path": "one"}}, {"owners": []}, {"parameters": None},
                        {"links": [["post", "bolt"], ["bolt", "post"]]}, {"links": [["plate", "plate"]]},
                        {"checks": [["post", "missing", 1]]}, {"checks": [["post", "plate"]]},
                        {"checks": [["post", "plate", True]]}, {"checks": [["post", "plate", -1]]},
                        {"checks": [["post", "plate", float("nan")]]}):
            with self.subTest(changes=changes), self.assertRaises(Invalid):
                impact(example(), example(), {**example(), **changes})

    def test_command_uses_source_files_only_and_refuses_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            paths = [folder / k for k in ("ancestor", "base", "head")]
            cmd = [sys.executable, "-B", "-m", "cad_ci", "impact", *paths]
            for path in paths:
                path.write_text(json.dumps(example()))
            self.assertEqual(json.loads(subprocess.check_output(cmd)), impact(example(), example(), example()))
            self.assertEqual(set(paths), set(folder.iterdir()))
            paths[-1].write_text('{"version":1,"owners":{},"owners":{}}')
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, "")
            self.assertIn("duplicate JSON field", proc.stderr)
