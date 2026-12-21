"""Small engineering controls. No project, network or CAD kernel."""
import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from cad_ci import api, engineering as eng
from test_review import glb, model


def gap(part, **overrides):
    args = dict(id="cover-space", question="Does the cover clear the base?",
                source="Fixture drawing A, section 2", next_check="Check the locating face.",
                pair=["cap", "base"], minimum_mm=1.5)
    return eng.gap(part, **(args | overrides))


def result(check):
    return eng.run([check])["results"][0]


class PairTests(unittest.TestCase):
    def test_clearance_has_a_limit_independent_of_the_model(self):
        part = model()
        self.assertEqual(result(gap(part))["status"], "pass")
        part["gaps"]["base", "cap"] = 1.5
        self.assertEqual(result(gap(part))["margin"], 0)
        part["gaps"]["base", "cap"] = 1.49
        check = result(gap(part))
        self.assertEqual(check["status"], "fail")
        self.assertAlmostEqual(check["margin"], -.01)
        self.assertTrue(check["blocking"])
        self.assertEqual(check["witness"]["pair"], ["cap", "base"])

    def test_a_seat_may_touch_but_must_not_cut_into_its_neighbor(self):
        part = model()
        pair = ("base", "cap")
        part["gaps"][pair] = 0
        seat = dict(minimum_mm=None, contact_mm=.002)
        self.assertEqual(result(gap(part, **seat))["status"], "pass")
        self.assertEqual(result(gap(part, minimum_mm=0))["status"], "fail")
        part["gaps"][pair] = .0021
        self.assertEqual(result(gap(part, **seat))["status"], "fail")
        part["gaps"][pair] = 0
        part["overlaps"][pair] = .000001
        hit = result(gap(part, **seat))
        self.assertEqual(hit["status"], "fail")
        self.assertEqual(hit["witness"]["overlap_mm3"], .000001)
        del part["gaps"][pair]
        self.assertEqual(result(gap(part, **seat))["status"], "fail")

    def test_study_shortfalls_are_visible_and_missing_is_not_zero(self):
        part = model()
        missing = part["gaps"].pop(("base", "cap"))
        for policy in ("study", "required"):
            check = result(gap(part, policy=policy))
            self.assertEqual(check["status"], "unknown")
            self.assertEqual(check["blocking"], policy == "required")
        part["gaps"]["base", "cap"] = missing
        miss = result(gap(part, minimum_mm=3, policy="study"))
        self.assertEqual(miss["status"], "fail")
        self.assertFalse(miss["blocking"])
        del part["overlaps"]
        self.assertEqual(result(gap(part))["status"], "unknown")

    def test_bad_inputs_never_get_a_study_exemption(self):
        for options in (dict(pair=["base", "base"]), dict(pair=["base", "removed"]),
                        dict(contact_mm=.1), dict(minimum_mm=None), dict(minimum_mm=-1)):
            with self.subTest(options=options), self.assertRaises(api.Invalid):
                gap(model(), **options)
        for value in (False, -1, float("inf"), float("nan")):
            part = model()
            part["gaps"]["base", "cap"] = value
            check = result(gap(part, policy="study"))
            self.assertEqual(check["status"], "error")
            self.assertTrue(check["blocking"])
        part = model()
        part["overlaps"]["cap", "base"] = 1
        self.assertEqual(result(gap(part))["status"], "error")


class ComputationTests(unittest.TestCase):
    def setUp(self):
        self.check = eng.Check(id="approach", unit="mm", minimum=.1, maximum=1,
                               question="Is the travel in tolerance?", source="Bench fixture sketch",
                               next_check="Inspect the carriage stop.", measure=lambda: eng.Reading(.3, "mm", .2))

    def test_interval_must_be_entirely_inside(self):
        self.assertEqual(result(self.check)["status"], "pass")
        self.assertEqual(result(replace(self.check, strict=True))["status"], "unknown")
        for value, state in ((-.2, "fail"), (.08, "unknown"), (.8, "pass"),
                             (.85, "unknown"), (1.2, "unknown"), (1.21, "fail")):
            with self.subTest(value=value):
                row = result(replace(self.check, measure=lambda: eng.Reading(value, "mm", .2)))
                self.assertEqual(row["status"], state)
                self.assertEqual(row["blocking"], state != "pass")

    def test_errors_block_even_studies_and_preserve_later_diagnostics(self):
        def unconverged():
            raise RuntimeError("residual too large")

        for bad in (unconverged, lambda: None, lambda: True, lambda: eng.Reading(1, "in"),
                    lambda: eng.Reading(1, "mm", -.1), lambda: eng.Reading(1, "mm", witness={"x": float("inf")}),
                    lambda: eng.Unknown("")):
            with self.subTest(measure=bad):
                trial = replace(self.check, id="trial", policy="study", measure=bad)
                report = eng.run([trial, self.check])
                self.assertTrue(report["blocking"])
                self.assertEqual([r["status"] for r in report["results"]], ["error", "pass"])
                json.dumps(report, allow_nan=False)

    def test_validate_whole_suite_before_starting_a_solver(self):
        calls = []
        check = replace(self.check, measure=lambda: calls.append(1))
        for suite in ([], [check, check], [check, replace(check, id="b", source="")],
                      [replace(check, minimum=2)], [replace(check, minimum=None, maximum=None)],
                      [replace(check, policy="optional")], [replace(check, strict=1)],
                      [replace(check, maximum=float("inf"))]):
            with self.subTest(suite=suite), self.assertRaises(api.Invalid):
                eng.run(suite)
        self.assertFalse(calls)

    def test_overlap_uses_only_full_intervals_at_one_datum(self):
        def measure(a, b):
            return eng.axial_overlap_mm(a, b, datum="fixed stop, +X")
        for a, b, expected in [((1, 2), (2, 3), 0), ((-2, 3), (-1, 1), 2),
                                ((.1, .3), (.2, .4), .1), ((7, 8), (0, 2), 0)]:
            self.assertEqual(measure(a, b).value, expected)
            self.assertEqual(measure(b, a).value, expected)
        self.assertIsInstance(measure(None, (1, 2)), eng.Unknown)
        for bad in ((1, 1), (2, 1), (.2,), (False, 1), (1, float("nan"))):
            with self.assertRaises(api.Invalid):
                measure(None, bad)

    def test_standalone_project_keeps_positive_controls_when_defects_are_injected(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            # Give the project just the public Python package. No checkout or test helpers.
            folder = Path(tmp)
            shutil.copytree(root / "cad_ci", folder / "lib" / "cad_ci",
                            ignore=shutil.ignore_patterns("__pycache__", "*.cjs"))
            shutil.copyfile(root / "examples/cartridge.py", folder / "inspect_fixture.py")

            def fixture(*args):
                cmd = [sys.executable, "-I", "-c", "import sys, runpy; sys.path.insert(0, 'lib'); "
                       "runpy.run_path('inspect_fixture.py', run_name='__main__')", "--json", *args]
                result = subprocess.run(cmd, cwd=folder, capture_output=True, text=True)
                self.assertEqual(result.returncode, int(bool(args)), result.stderr)
                return {r["id"]: r for r in json.loads(result.stdout)["results"]}

            self.assertEqual(fixture()["threads"]["value"], 6)
            shoulder = fixture("--defect", "shoulder")
            self.assertEqual(shoulder["tip"]["value"], 2)
            self.assertEqual(shoulder["threads"]["status"], "fail")
            self.assertEqual(shoulder["threads"]["value"], 2)
            self.assertEqual(fixture("--defect", "unknown")["threads"]["status"], "unknown")
            rib = fixture("--defect", "rib")["remove"]
            self.assertEqual(rib["status"], "fail")
            self.assertGreater(rib["witness"]["seated_mm"], 0)
            self.assertGreater(rib["witness"]["removed_mm"], 0)
            self.assertEqual(rib["witness"]["closest_travel_mm"], [25, 37])


class SlideExample(unittest.TestCase):
    def test_a_separate_project_runs_every_variant_against_the_same_requirements(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)/"other project"
            shutil.copytree(root/"examples"/"slide", project)
            rules = project/"requirements.json"
            rule_digest = sha256(rules.read_bytes()).hexdigest()
            for mode, expected in (("good", ("pass", "pass")), ("tight", ("fail", "pass")),
                                   ("unseated", ("pass", "fail")), ("intrusion", ("pass", "fail")),
                                   ("missing", ("unknown", "pass"))):
                with self.subTest(mode=mode):
                    folder = project/mode
                    options = [] if mode == "good" else ["--defect", mode]
                    subprocess.run([sys.executable, "-I", "export.py", str(folder), *options],
                                   cwd=project, check=True)
                    trial = subprocess.run([sys.executable, "-E", "-s", "-m", "cad_ci", "test",
                                            str(folder), str(rules), "--json"], cwd=root,
                                           capture_output=True, text=True)
                    self.assertEqual(trial.returncode, int(mode != "good"), trial.stderr)
                    result = json.loads(trial.stdout)
                    self.assertEqual(result["inputs"]["requirements_sha256"], rule_digest)
                    self.assertIsNone(result["inputs"]["exchanges"])
                    rail, seat = result["results"]
                    self.assertEqual((rail["id"], seat["id"]), ("rail-space", "stop-seat"))
                    self.assertEqual((rail["status"], seat["status"]), expected)
                    if mode == "intrusion":
                        self.assertEqual(seat["witness"]["overlap_mm3"], 18)
                    if mode == "tight":
                        self.assertEqual(rail["margin"], -.25)
                    if mode == "missing":
                        self.assertNotIn("value", rail)


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.spec = self.folder / "requirements.json"
        part = model()
        self.report = dict(version=1, solids=part["solids"], owners=part["owners"],
                           gaps=[["base", "cap", 2]], overlaps=[],
                           exchanges=dict(reconciled=True, worst_bbox_mm=.05))
        (self.folder / "model.glb").write_bytes(part["glb"])
        self.rule = dict(id="base-space", pair=["cap", "base"], minimum_mm=2, question="Enough room?",
                         source="Fixture drawing", next_check="Inspect the stack.")

    def write(self, **options):
        spec = dict(version=1, require_exchanges=True, checks=[self.rule]) | options
        self.spec.write_text(json.dumps(spec))
        (self.folder / "review.json").write_text(json.dumps(self.report))

    def evaluate(self, **options):
        self.write(**options)
        return api.engineering.test_bundle(self.folder, self.spec)

    def test_exit_codes_witness_and_determinism(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-m", "cad_ci", "test", str(self.folder), str(self.spec), *args],
                                  capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
        ref = self.evaluate()
        self.assertEqual(ref["inputs"]["review_sha256"], sha256((self.folder / "review.json").read_bytes()).hexdigest())
        self.assertEqual(ref["inputs"]["mesh_sha256"], sha256((self.folder / "model.glb").read_bytes()).hexdigest())
        self.assertEqual(ref["inputs"]["requirements_sha256"], sha256(self.spec.read_bytes()).hexdigest())
        self.assertEqual(ref["results"][0]["witness"]["pair"], self.rule["pair"])
        self.assertEqual(cli().returncode, 0)
        self.assertEqual(json.loads(cli("--json").stdout), ref)
        self.rule.update(minimum_mm=3)
        self.write()
        failed = cli("--json")
        self.assertEqual(failed.returncode, 1)
        self.assertNotEqual(json.loads(failed.stdout)["inputs"], ref["inputs"])
        self.assertIn("Inspect the stack", cli().stdout)
        self.rule.update(policy="study")
        self.write()
        self.assertEqual(cli().returncode, 0)
        self.spec.write_text('{"checks":[],"checks":[]}')
        self.assertEqual(cli().returncode, 2)

    def test_no_invented_overlap_or_exchange_coverage(self):
        del self.report["overlaps"]
        self.assertEqual(self.evaluate()["results"][0]["status"], "unknown")
        del self.report["exchanges"]
        with self.assertRaisesRegex(api.Invalid, "missing exchange"):
            self.evaluate()
        self.report["overlaps"] = []
        self.assertFalse(self.evaluate(require_exchanges=False)["blocking"])
        for error in (-.1, .051, True):
            self.report["exchanges"] = dict(reconciled=True, worst_bbox_mm=error)
            with self.assertRaises(api.Invalid):
                self.evaluate(require_exchanges=False)

    def test_validate_mesh_before_using_reported_gaps(self):
        boxes = {k: v["bounds"] for k, v in self.report["solids"].items()}
        (self.folder / "model.glb").write_bytes(glb(boxes, moved=True))
        with self.assertRaisesRegex(api.Invalid, "transform"):
            self.evaluate()

    def test_reject_ambiguous_or_executable_data(self):
        for options in (dict(version=True), dict(version=2), dict(require_exchanges=1), dict(checks=[]),
                        dict(checks=[self.rule] * 2), dict(checks=[self.rule | dict(measure="program.py")])):
            with self.subTest(options=options), self.assertRaises(api.Invalid):
                self.evaluate(**options)
        self.report["gaps"].append(["cap", "base", 2])
        with self.assertRaises(api.Invalid):
            self.evaluate()

    def test_reject_bad_reports_and_links(self):
        for field, value in (("exchanges", None), ("version", True), ("overlaps", [["cap", "base", -1]]),
                             ("gaps", [["cap", "base", True]])):
            old = self.report[field]
            with self.subTest(field=field), self.assertRaises(api.Invalid):
                self.report[field] = value
                self.evaluate(require_exchanges=False)
            self.report[field] = old
        mesh = self.folder / "model.glb"
        mesh.rename(self.folder / "link-target.glb")
        mesh.symlink_to("link-target.glb")
        with self.assertRaisesRegex(api.Invalid, "regular model"):
            self.evaluate()
