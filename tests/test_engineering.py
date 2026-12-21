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


class KeyedBlockTests(unittest.TestCase):
    """Controls from the independent drawing and hand-calculated station C section."""

    def setUp(self):
        from examples.keyed_block.cases import examples
        self.cases = examples()
        self.good = self.cases["good"]

    def rows(self, assembly):
        from examples.keyed_block.checks import evaluate
        return {r["id"]: r for r in evaluate(assembly)["results"]}

    def test_complete_pattern_and_limiting_values(self):
        rows = self.rows(self.good)
        self.assertEqual(len(rows), 70)
        self.assertTrue(all(r["status"] == "pass" and r["policy"] == "required" for r in rows.values()))
        for station in "abcd":
            for key, value in {"tap-room": .0501934765, "engagement": .4035, "back-wall": .108,
                               "tip-room": .08475, "recess": .0605, "floor": .4335, "shank": .02725,
                               "head": .0235, "neck": .00225, "land": .03625}.items():
                self.assertAlmostEqual(rows[station+"-"+key]["value"], value)
        for key, value in {"press-min": .0001, "press-max": .0004, "slip": .00035,
                           "slip-max": .0024, "pin-end": .0445, "pin-land": .305,
                           "web": .1845, "c-insertion": .0255}.items():
            self.assertAlmostEqual(rows[key]["value"], value)

    def test_every_seed_trips_only_the_intended_checks(self):
        def four(*ids):
            return {station+"-"+key for station in "abcd" for key in ids}
        expected = {
            "good": set(), "shallow-drill": {"c-tap-room"}, "overtravel": four("back-wall"),
            "thin-plate": four("back-wall") | {"drill-window"},
            "thick-block": four("engagement"), "short": four("engagement", "hardware"),
            "long": four("tip-room", "hardware"), "bottom": {"c-tip-room", "length-window"},
            "shoulder": four("engagement") | {"length-window"}, "unknown": four("engagement") | {"length-window"},
            "proud": {"c-recess", "c-engagement", "length-window"}, "tight-head": {"c-head"},
            "tight-neck": {"c-neck"}, "offset-bore": {"pattern", "c-shank", "c-neck", "c-land"},
            "thin-seat": {"c-land"}, "wrong-thread": {"c-hardware"}, "washer": {"c-hardware"},
            "mixed": {"layout", "c-hardware"}, "missing": {"layout", "c-hardware", "keying", "length-window"},
            "loose-pin": {"press-min"}, "tight-pin": {"press-max"}, "mislocated": {"slip"},
            "pin-bottom": {"pin-end"}, "missing-pin": {"layout"}, "centered": {"keying"},
            "blocked": {"c-insertion"}, "short-key": four("driver"), "collar": {"c-driver"},
            "out-of-order": {"sequence"},
        }
        self.assertEqual(expected.keys(), self.cases.keys())
        for case, assembly in self.cases.items():
            with self.subTest(case=case):
                rows = self.rows(assembly)
                self.assertEqual({k for k, r in rows.items() if r["blocking"]}, expected[case])
                for key in expected[case]:
                    missing = case == "unknown" or (case == "missing" and key in ("length-window", "keying"))
                    self.assertEqual(rows[key]["status"], "unknown" if missing else "fail")

    def test_windows_predict_the_direct_checks_at_and_outside_each_boundary(self):
        from examples.keyed_block.drawing import Size, pm
        rows = self.rows(self.good)
        limits = rows["length-window"]["witness"]
        self.assertEqual((limits["minimum_nominal"], limits["maximum_nominal"]), (.9715, 1.02225))
        drill = rows["drill-window"]["witness"]
        self.assertAlmostEqual(drill["minimum_nominal"], 1.1148065235)
        self.assertAlmostEqual(drill["maximum_nominal"], 1.133)
        for length, failure in ((.97149, "engagement"), (.9715, None), (1.02225, None), (1.02226, "tip-room")):
            screw = replace(self.good.stations[0].screw, length=Size(length, .030))
            edited = replace(self.good, stations=tuple(replace(s, screw=screw) for s in self.good.stations))
            trial = self.rows(edited)
            for name in ("engagement", "tip-room"):
                self.assertEqual(trial["c-"+name]["blocking"], failure == name)
        for depth, failure in ((1.1148, "tap-room"), (1.11481, None), (1.133, None), (1.13301, "back-wall")):
            stations = tuple(replace(s, drill_to_tip=pm(depth, .005)) for s in self.good.stations)
            trial = self.rows(replace(self.good, stations=stations))
            for name in ("tap-room", "back-wall"):
                self.assertEqual(trial["d-"+name]["blocking"], failure == name)
        # Individually feasible corners can still demand incompatible lengths.
        bad = self.cases["proud"]
        self.assertLess(self.rows(bad)["length-window"]["value"], 0)
        self.assertTrue(all(lo < hi for lo, hi in self.rows(bad)["length-window"]["witness"]["stations"].values()))

    def test_five_pitch_lead_and_tip_must_both_fit(self):
        rows = self.rows(self.cases["shallow-drill"])
        w = rows["c-tap-room"]["witness"]
        self.assertAlmostEqual(w["lead"], .3125)
        self.assertAlmostEqual(w["cylinder"], .9614434765)
        # Counting the cone as full diameter or forgetting the five pitches hides this defect.
        self.assertGreater(w["cylinder"] + w["point"] - w["last_full"] - w["lead"], .04)
        self.assertGreater(w["cylinder"] - w["last_full"], .04)
        self.assertAlmostEqual(rows["c-tap-room"]["value"], -.0123065235)
        self.assertEqual(self.rows(replace(self.good, tap_lead=2))["c-tap-room"]["witness"]["lead"], .3125)
        self.assertEqual(self.rows(replace(self.good, tap_lead=6))["c-tap-room"]["status"], "fail")

    def test_tap_end_and_thread_overlap_are_separate_constraints(self):
        bottom = self.rows(self.cases["bottom"])
        self.assertEqual(bottom["c-engagement"]["status"], "pass")
        self.assertAlmostEqual(bottom["c-tip-room"]["value"], -.009)
        shoulder = self.rows(self.cases["shoulder"])
        self.assertAlmostEqual(shoulder["c-engagement"]["value"], .1575)
        self.assertAlmostEqual(shoulder["c-tip-room"]["value"], .08475)
        self.assertAlmostEqual(self.rows(self.cases["thick-block"])["c-engagement"]["value"], .341)
        self.assertNotIn("value", self.rows(self.cases["unknown"])["a-engagement"])

    def test_dowel_rejects_rotations_even_with_clear_screws(self):
        poses = self.rows(self.good)["keying"]["witness"]["poses"]
        self.assertEqual(len(poses), 7)
        for key, pose in poses.items():
            self.assertGreater(pose["margin"], 0, key)
        centered = self.rows(self.cases["centered"])
        for angle in (90, 180, 270):
            self.assertLess(centered["keying"]["witness"]["poses"][f"upright-{angle}"]["margin"], 0)
        slip = self.rows(self.cases["mislocated"])["slip"]
        self.assertAlmostEqual(slip["witness"]["diametral"], .0017)
        self.assertAlmostEqual(slip["value"], -.00015)
        bad = replace(self.good, pin=replace(self.good.pin, press_at=(1.235, 1.25)))
        self.assertLess(self.rows(bad)["web"]["value"], 0)

    def test_staged_and_seated_screw_can_miss_a_collision(self):
        hit = self.rows(self.cases["blocked"])["c-insertion"]
        for stage in ("staged", "seated", "shank"):
            self.assertGreater(hit["witness"][stage], 0)
        self.assertAlmostEqual(hit["witness"]["head"], -.037)
        self.assertAlmostEqual(hit["value"], -.037)

    def test_pin_and_seat_limits_are_independent(self):
        from examples.keyed_block.drawing import Size, pm
        for change, finding in [
            (dict(slip=Size(.2527)), "slip-max"),
            (dict(socket_depth=pm(.780, .003)), "pin-roof"),
            (dict(insertion=pm(.455, .005)), "pin-land"),
            (dict(press_at=(1.1, 1.), slip_at=(1.1, 1.)), "web"),
        ]:
            with self.subTest(change=change):
                pin = replace(self.good.pin, **change)
                rows = self.rows(replace(self.good, pin=pin))
                self.assertEqual(rows[finding]["status"], "fail")
                self.assertEqual(rows["slip"]["status"], "pass")
                self.assertEqual(rows["pin-end"]["status"], "pass")

    def test_touching_the_work_stop_is_not_installation_clearance(self):
        low, high = self.good.stop
        # Maximum head radius 0.285 plus 0.002 radial position error.
        for edge, expected in ((1.53699, "fail"), (1.537, "fail"), (1.53701, "pass")):
            stop = ((edge, *low[1:]), high)
            self.assertEqual(self.rows(replace(self.good, stop=stop))["c-insertion"]["status"], expected)

    def test_station_coverage_and_invalid_inputs(self):
        from examples.keyed_block.drawing import Size
        stations = self.good.stations
        for items in (stations[:-1], stations + stations[:1], stations[:3] + stations[:1]):
            self.assertTrue(self.rows(replace(self.good, stations=items))["layout"]["blocking"])
        bad = replace(stations[-1], point_angle=Size(180))
        self.assertEqual(self.rows(replace(self.good, stations=stations[:-1]+(bad,)))["d-tap-room"]["status"],
                         "error")
        for invalid in (dict(radial_position=-.0001), dict(drill_overshoot=float("nan")), dict(tap_lead=True)):
            with self.assertRaises(ValueError):
                self.rows(replace(self.good, **invalid))

    def test_sufficient_bit_reach_can_still_leave_a_holder_collision(self):
        rows = self.rows(self.cases["collar"])
        w = rows["c-driver"]["witness"]
        self.assertGreater(min(w["side"], w["pocket"], w["reach"]), 0)
        self.assertLess(w["collar"], 0)
        self.assertEqual(rows["c-insertion"]["status"], "pass")
        for station in "abd":
            self.assertEqual(rows[station+"-driver"]["status"], "pass")

    def test_example_cli_returns_a_report_for_failures(self):
        for case, code in [(None, 0), ("blocked", 1), ("unknown", 1)]:
            cmd = [sys.executable, "-m", "examples.keyed_block", "--json"]
            if case:
                cmd.extend(["--defect", case])
            proc = subprocess.run(cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["inputs"]["case"], case or "good")
            self.assertEqual(report["blocking"], bool(code))
            self.assertEqual(len(report["results"]), 70)
