"""Synthetic named solids, HTTP responses and archives. No CAD executable or live credentials."""
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib
from unittest.mock import patch
from zipfile import ZipFile

from cad_ci import review as diff, surface
from cad_ci import publish as publisher
from cad_ci.checks import Invalid, mesh_check
from cad_ci.comment import MARK, PREVIOUS, comment, frames

BASE, HEAD = "a"*40, "b"*40
ASSET = "https://github.com/user-attachments/assets/01234567-89ab-cdef-0123-456789abcdef"


def glb(bounds, *, moved=False, offset=0, scenes=None):
    root = dict(name="Fixture", scale=[.001]*3, rotation=[-2**-.5, 0, 0, 2**-.5], children=list(range(1, len(bounds)+1)))
    doc = dict(nodes=[root], meshes=[], accessors=[], bufferViews=[], scene=0, scenes=[{"nodes": [0]}])
    if scenes is not None:
        doc["scenes"] = scenes
    buf = bytearray()

    def store(values, indices=False):
        kind = "I" if indices else "f"
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(buf), byteLength=len(values)*4, target=34963 if indices else 34962))
        buf.extend(struct.pack("<" + str(len(values)) + kind, *values))
        n = len(doc["accessors"])
        doc["accessors"].append(dict(bufferView=n, componentType=5125 if indices else 5126,
                                     count=len(values) if indices else len(values)//3, type="SCALAR" if indices else "VEC3"))
        return n

    for i, (name, box) in enumerate(bounds.items()):
        doc["nodes"].append(dict(name=name, mesh=i))
        lo, hi = list(box["min"]), list(box["max"])
        pos = store([lo[0]+offset, *lo[1:], *hi, hi[0], hi[1], lo[2]])
        doc["accessors"][pos].update(min=lo, max=hi)
        primitive = dict(attributes=dict(POSITION=pos, NORMAL=store([0, 0, 1]*3)),
                         indices=store([0, 1, 2], True), material=0)
        doc["meshes"].append(dict(name=name, primitives=[primitive]))
    if moved:
        doc["nodes"][1]["translation"] = [0, 1, 0]
    doc["buffers"] = [dict(byteLength=len(buf))]
    raw = json.dumps(doc).encode()
    raw += b" "*(-len(raw) % 4)
    return struct.pack("<4sIII4s", b"glTF", 2, 28+len(raw)+len(buf), len(raw), b"JSON")+raw+struct.pack("<I4s", len(buf), b"BIN\0")+buf


def model():
    bounds = {"base":{"min":[0,0,0],"max":[4,3,3]}, "cap":{"min":[6,0,0],"max":[9,3,3]}}
    return dict(solids={name:dict(bounds=b,holes=[]) for name,b in bounds.items()},
                gaps={("base","cap"):2}, overlaps={}, glb=glb(bounds), sc="fixture.sc",
                components={"clamps":"v1","bars":"v2"}, owners={"base":"bars","cap":"clamps"},
                fingerprints={"json":"a"}, parameters={"pitch":"32 mm"})


def manifest():
    old,new = model(), model()
    new["solids"]["cap"]["holes"] = [{"diameter":8}]
    new["components"]["clamps"] = "edited"
    return dict(version=1,base=BASE,head=HEAD,status="complete",
                views=[dict(component="clamps",sides=[True,True])],**diff.compare(old,new))


def bundle(data=None, image=None, extra=None):
    stream = io.BytesIO()
    with ZipFile(stream,"w") as z:
        z.writestr("manifest.json",json.dumps(manifest() if data is None else data))
        z.writestr("comment.md","@everyone ![evil](https://example.org/track)")
        for name in ("0-0.png","0-1.png"):
            z.writestr(name, image or publisher.probe(1080,720))
        if extra:
            z.writestr(extra,b"x")
    return stream.getvalue()


def trigger():
    repo = dict(id=7, private=True, default_branch="main", full_name=publisher.REPO)
    pr = dict(number=3,base=dict(ref="main",sha=BASE,repo=repo),head=dict(sha=HEAD,repo=repo))
    run = dict(id=49558342317,head_branch="codex/change",path=publisher.WORKFLOW,repository=repo,head_repository=repo,run_attempt=1,
               event="pull_request",head_sha=HEAD,pull_requests=[pr],conclusion="success")
    return dict(repository=repo,workflow_run=run)


class Comparison(unittest.TestCase):
    def test_a_scene_label_does_not_change_body_identity_or_geometry(self):
        base = model()
        boxes = {k: s["bounds"] for k, s in base["solids"].items()}
        scenes = [{"name":"Keyed block", "nodes":[0]}]
        proposed = glb(boxes, scenes=scenes)
        self.assertEqual(mesh_check(proposed, base["solids"]), mesh_check(base["glb"], base["solids"]))
        for other in ([], scenes*2, [{"name":4, "nodes":[0]}], [{"name":"Part", "nodes":[1]}],
                      [{"name":"Part", "nodes":[False]}], [{"name":"Part", "nodes":[0], "translation":[0,1,0]}]):
            with self.subTest(scenes=other), self.assertRaises(Invalid):
                mesh_check(glb(boxes, scenes=other), base["solids"])
        with self.assertRaisesRegex(Invalid, "transform"):
            mesh_check(glb(boxes, moved=True, scenes=scenes), base["solids"])

    def test_api_reads_literal_features_and_reports_renames(self):
        from cad_ci import api
        pin = {"command": "solid.cylinder", "params": {
            "name": "pin", "body_name": "pin", "operation": "new", "diameter": 8,
            "base": [0, 0, 0], "axis": [0, 0, 1], "height": "height"}}
        self.assertEqual(api.inputs([pin]), {("pin", "pin", "cylinder-diameter"): 8})
        self.assertEqual(api.cylinder_walls([pin]), {"pin": (2, 0, 0, 4)})
        old, new = model(), model()
        new["solids"]["cover"] = new["solids"].pop("cap")
        new["owners"]["cover"] = new["owners"].pop("cap")
        new["gaps"] = {("base", "cover"): 2}
        new["glb"] = glb({k: v["bounds"] for k, v in new["solids"].items()})
        delta = api.compare(old, new)["diff"]
        self.assertEqual(delta["added"], ["cover"])
        self.assertEqual(delta["removed"], ["cap"])
        self.assertEqual(api.diff(old, new)["removed"], ["cap"])
        new["exchanges"] = {"reconciled": False, "worst_bbox_mm": 0}
        with self.assertRaisesRegex(api.Invalid, "not reconciled"):
            api.compare(old, new)

    def test_only_simple_literal_cylinders_can_supply_a_wall(self):
        p = dict(name="pin",body_name="pin",base=[2,"-tip",4],axis=[0,1,0],
                 operation="new",radius=3,height="tip + reach")

        def cylinder(**kwargs):
            return dict(command="solid.cylinder",params=dict(p,**kwargs))

        bevel = dict(command="solid.chamfer",params=dict(body="pin",edges=[[0,0,0]],distance=.75))
        color = dict(command="appearance.assign",params=dict(body="pin"))
        expected = {"pin":(1,4,2,3)}
        self.assertEqual(surface.cylinder_walls([cylinder(),bevel,color]),expected)
        diameter = cylinder(diameter=6)
        del diameter["params"]["radius"]
        self.assertEqual(surface.cylinder_walls([diameter]),expected)
        for edit in (dict(axis=[1,1,0]),dict(radius="r"),dict(base=["x",0,0]),dict(radius=False)):
            self.assertEqual(surface.cylinder_walls([cylinder(**edit)]),{})
        for op in (cylinder(),bevel,cylinder(operation="cut",targets=["pin"]),
                   dict(command="solid.extrude",params=dict(operation="cut",targets=["pin"])),
                   dict(command="solid.move",params=dict(bodies=["pin"])),
                   dict(command="solid.thread",params=dict(edge=dict(body="pin",index=1)))):
            self.assertEqual(surface.cylinder_walls([cylinder(),bevel,op]),{})

    def test_exact_feature_inputs_are_separate_from_mesh_and_cutter_travel(self):
        def features(diameter, height):
            return [dict(command="solid.cylinder",params=dict(name=n+"_bar", targets=[n], operation="cut",
                                                              diameter=diameter, height=height)) for n in ("base","cap")]
        old,new = model(),model()
        old["inputs"] = surface.inputs(features(22.3,31))
        new["inputs"] = surface.inputs(features(22.2,30))
        edits = surface.dimensions(old,new,{"clamps":{"base":["shape"],"cap":["shape"]}})
        self.assertEqual(edits,[dict(component="clamps", field="cut-diameter", before=22.3, after=22.2,
                                      features=[["base","base_bar"],["cap","cap_bar"]])])
        self.assertEqual(surface.inputs(features("BarDiameter",32)),{})
        self.assertEqual(surface.inputs(features(22.3,31)*2),{})
        self.assertEqual(surface.dimensions(old,new,{}),[])
        edits[0]["features"] = [["cap","cap_bar"]]
        data = dict(manifest(), dimensions=edits)
        self.assertIn("22.3 | 22.2 | -0.1",comment(data))
        for prop,value in (("field","bad"), ("before",float("inf")),("features",[["cap","@all"]]),
                           ("features",[["base","unrelated"]])):
            with self.subTest(prop=prop),self.assertRaises(Invalid):
                comment(dict(data,dimensions=[{**edits[0],prop:value}]))

    def test_bore_with_unchanged_box_and_single_owner(self):
        result = manifest()
        self.assertEqual(result["groups"],{"clamps":{"cap":["bores"]}})
        self.assertEqual(result["mesh_compared"],1)
        self.assertEqual(result["unexpected"],[])
        self.assertIn("Before | After",comment(result))

    def test_mesh_only_change_is_visible_even_if_no_source_edit(self):
        old,new = model(),model()
        data = bytearray(old["glb"])
        start = 28 + struct.unpack_from("<I",data,12)[0]
        # Move the third vertex within the old bounds. The other two anchor the extrema.
        struct.pack_into("<f",data,start+24,2)
        new["glb"] = bytes(data)
        change = diff.compare(old,new)
        self.assertEqual(change["groups"],{"bars":{"base":["shape"]}})
        self.assertEqual(change["unexpected"],["bars"])
        new["components"]["clamps"] = "unrelated"
        self.assertEqual(diff.compare(old,new)["unexpected"],["bars"])
        new["parameters"]["pitch"] = "33 mm"
        both = diff.compare(old,new)
        self.assertEqual(both["unexpected"],[])
        self.assertEqual(both["groups"],change["groups"])
        self.assertEqual(both["parameters"],[["pitch","32 mm","33 mm"]])
        msg = comment(dict(version=1,base=BASE,head=HEAD,status="render-failed",**both))
        self.assertIn("Unedited component",msg)
        self.assertIn("Rendering failed",msg)
        self.assertIn("mesh only",msg)

    def test_index_reordering_and_contacts_do_not_move_a_body(self):
        old,new = model(),model()
        data = bytearray(old["glb"])
        struct.pack_into("<3I",data,len(data)-12,2,0,1)
        new.update(glb=data,gaps={("base","cap"):0},overlaps={("base","cap"):1})
        change = diff.compare(old,new)
        self.assertEqual(change["diff"]["new_intersections"],[("base","cap")])
        self.assertEqual(change["diff"]["distances"],[["base","cap",2,0]])
        self.assertFalse(change["groups"])
        new["glb"] = b"broken"
        with self.assertRaises(Invalid):
            diff.compare(old,new)

    def test_added_removed_and_moved(self):
        old,new = model(),model()
        bounds = {"base":{"min":[1,1,1],"max":[5,4,4]},"new":new["solids"]["cap"]["bounds"]}
        new.update(glb=glb(bounds),owners={"base":"bars","new":"clamps"},
                   solids={n:dict(bounds=b,holes=[]) for n,b in bounds.items()})
        change = diff.compare(old,new)
        self.assertEqual(change["groups"]["clamps"],{"cap":["removed"],"new":["added"]})
        self.assertEqual(change["groups"]["bars"],{"base":["bounds"]})
        self.assertEqual(diff.camera(old,new,{"base"}),diff.camera(new,old,{"base"}))

    def test_renderer_failure_leaves_the_real_diff_and_same_camera(self):
        old,new=model(),model()
        new["solids"]["cap"]["holes"]=[{"diameter":8}]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(diff,"snapshot",side_effect=RuntimeError("no drawing")) as draw:
            folder = Path(tmp)/"review"
            with self.assertRaisesRegex(RuntimeError,"no drawing"):
                diff.execute(old,new,BASE,HEAD,"fake",folder)
            data = json.loads((folder/"manifest.json").read_text())
            self.assertEqual(data["status"],"render-failed")
            self.assertIn("Unexpected changes",(folder/"comment.md").read_text())
            self.assertEqual(draw.call_count,2)
            self.assertEqual(draw.call_args_list[0].args[3],draw.call_args_list[1].args[3])
            self.assertTrue(all(call.args[2]=={"cap"} for call in draw.call_args_list))

    def test_many_components_prioritize_unexpected_and_show_omission_count(self):
        data = manifest()
        data.update(groups={f"k{i}":{f"part{i}":["shape"]} for i in range(8)},unexpected=["k7"])
        self.assertEqual(frames(data),[None,"k7","k0","k1"])
        data["views"] = [dict(component=k,sides=[True,True]) for k in frames(data)]
        text = comment(data)
        self.assertIn("5 component pairs omitted",text)
        self.assertIn("part6",text)
        self.assertEqual(text.count("Before | After"),4)


class Surfaces(unittest.TestCase):
    @staticmethod
    def samples(path):
        raw = path.read_bytes()
        publisher.check_png(raw)
        # The renderer writes one unfiltered RGB IDAT. Count only unambiguous interior pixels.
        rgb = zlib.decompress(raw[41:-16])
        return [rgb[i:i+3] for row in range(0,720,5)
                for i in range(3241*row+1,3241*row+3241,15)]

    @staticmethod
    def cylinder(sides, *, ident=1, phase=0, radius=3, x=0, y=0, z=0, length=32,
                 bevel=0, taper=0, defect=None):
        # Axial normals at the caps, radial normals on the wall. Duplicate
        # boundary nodes at the sharp edges just as the exported GLB does.
        vertices, normals, triangles = [], [], []

        def ring(r,t,axial=0):
            first=len(vertices)//3
            for i in range(sides):
                a=(i+phase)*math.tau/sides
                u,w=math.cos(a),math.sin(a)
                vertices.extend((x+r*u,y+t,z+r*w))
                radial=math.sqrt(1-axial*axial)
                normals.extend((radial*u,axial,radial*w))
            return first

        def strip(a,b):
            for i in range(sides):
                j=(i+1)%sides
                triangles.extend((a+i,b+i,a+j,a+j,b+i,b+j))

        strip(ring(radius,bevel),ring(radius+taper,length))
        if defect=="split":
            del triangles[:6]
        if defect=="missing":
            del triangles[27:30]
        if defect=="balanced":
            # Remove one triangle and duplicate its equal-area neighbor.
            triangles[:3]=triangles[3:6]
        if defect=="bore":
            normals[:3]=[-v for v in normals[:3]]
        if defect=="relief":
            # A thin internal shoulder interrupts an otherwise complete wall.
            a=ring(radius,0.002,-1)
            triangles.extend((a,a+1,a+2))
        if bevel:
            strip(ring(radius-bevel,0,-math.sqrt(.5)),ring(radius,bevel,-math.sqrt(.5)))
        for r,t,sign in ((radius-bevel,0,-1),(radius+taper,length,1)):
            a=ring(r,t,sign)
            for i in range(1,sides-1):
                triangles.extend((a,a+i,a+i+1) if sign<0 else (a,a+i+1,a+i))
        return struct.pack(f"<III{len(vertices)*2}f{len(triangles)}I",ident,
                         len(vertices),len(triangles),*vertices,*normals,*triangles)

    def test_every_view_requires_exact_agreement_of_both_sources(self):
        old,new = model(),model()
        old["walls"] = {"base":(1,0,0,3),"cap":(1,0,6,3)}
        # Even a literal radius change below the depth threshold disqualifies the wall.
        new["walls"] = dict(old["walls"],cap=(1,0,6,3.00001))
        data = dict(groups={"bars":{"base":["shape"],"cap":["bounds"]}},views=[],unexpected=[])
        with patch.object(surface,"render") as render:
            surface.draw(data,old,new,None)
        self.assertEqual(render.call_count,3)
        for call in render.call_args_list:
            self.assertEqual(call.kwargs["walls"],{1:(1,0,0,3)})

    def test_common_cylinder_wall_stays_gray_but_cap_and_bevel_changes_remain(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"before.bin").write_bytes(self.cylinder(32))
            for edit in ({},dict(length=40,y=-8),dict(bevel=.75)):
                with self.subTest(edit=edit):
                    (root/"after.bin").write_bytes(self.cylinder(23,phase=.23,**edit))
                    surface.render(root,[1],{0:"before.png",1:"after.png"},root,
                                   across=True,walls={1:(1,0,0,3)})
                    for side in ("before","after"):
                        pixels=self.samples(root/(side+".png"))
                        accent=sum(abs(g-r)>25 for r,g,b in pixels)
                        gray=sum(r<=g<=b and 60<r<225 for r,g,b in pixels)
                        self.assertGreater(gray,3500)
                        if edit:
                            self.assertGreater(accent,200)
                        else:
                            self.assertEqual(accent,0)

    def test_incompatible_walls_use_the_original_depth_test(self):
        # Place one of each rejected shape on a separate row of the image.
        before,after,walls=[],[],{}
        edits=[dict(radius=3.002),dict(x=.002),dict(y=-.002),dict(taper=.002),
               dict(defect="balanced"),dict(defect="bore"),dict(defect="missing"),
               dict(defect="split"),dict(defect="relief")]
        for i,edit in enumerate(edits,1):
            p=dict(ident=i,z=i*10)
            before.append(self.cylinder(32,**p))
            after.append(self.cylinder(23,phase=.23,**p,**edit))
            walls[i]=(1,p["z"],0,3)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"before.bin").write_bytes(b"".join(before))
            (root/"after.bin").write_bytes(b"".join(after))
            surface.render(root,list(walls),{1:"depth.png"},root,across=True)
            surface.render(root,list(walls),{1:"check.png"},root,across=True,walls=walls)
            self.assertTrue((root/"depth.png").read_bytes()==(root/"check.png").read_bytes())

    def test_same_plane_remains_gray_across_a_new_diagonal_and_a_small_move_is_local(self):
        # Two panels in one solid. Change one by 0.05 mm, retriangulate both.
        def panel(file,z,reverse):
            v = [v for x,d in ((-2,0),(0,z)) for dx,y in ((0,-1),(2,-1),(2,1),(0,1))
                 for v in (x+dx,y,d)]
            f = [0,1,3,1,2,3] if reverse else [0,1,2,0,2,3]
            file.write_bytes(struct.pack("<III48f12I",1,24,12,*v,*([0,0,1]*8),*f,*(i+4 for i in f)))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            panel(root/"before.bin",0,False)
            for z in (0,.05):
                panel(root/"after.bin",z,True)
                surface.render(root,[1],{0:"before.png",1:"after.png"},root,across=False)
                for side in ("before","after"):
                    pixels = self.samples(root/(side+".png"))
                    coral = sum(r>g+25 for r,g,b in pixels)
                    teal = sum(g>r+25 for r,g,b in pixels)
                    gray = sum(r<=g<=b and 60<r<225 for r,g,b in pixels)
                    self.assertGreater(gray,300)
                    self.assertEqual(coral if side=="after" else teal,0)
                    if z:
                        self.assertGreater(coral+teal,300)
                    else:
                        self.assertEqual(coral+teal,0)

    def test_actual_synthetic_export_and_publisher_round_trip(self):
        old,new = model(),model()
        data = dict(manifest(),views=[],status="render-failed")
        new["solids"]["cap"]["holes"] = [{"diameter":8}]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            diff.draw(None,data,old,new,root)
            data["status"]="complete"
            diff.persist(root,data)
            stream = io.BytesIO()
            with ZipFile(stream,"w") as z:
                for p in root.iterdir():
                    z.write(p,p.name)
            checked,imgs = publisher.review(stream.getvalue(),BASE,HEAD)
            self.assertEqual(set(imgs),{"0-0.png","0-1.png","detail.png","context.png"})
            text = comment(checked,{k:ASSET for k in imgs})
            self.assertEqual(text.count("!["),4)
            self.assertIn("Detail ·",text)
            self.assertIn("Gray",text)
            self.assertLess(text.index("Recorded gaps"), text.index("Coral shows former surfaces"))
            self.assertLess(text.index("Coral shows former surfaces"), text.index("Reference CAD only"))
            for invalid in ("base","@me"):
                with self.assertRaises(Invalid):
                    comment(dict(checked,detail=invalid))
            self.assertRaises(Invalid, comment, dict(checked,surface_mm=-1))

    def test_subprocess_failure_keeps_the_report(self):
        old,new=model(),model()
        new["solids"]["cap"]["holes"]=[{"diameter":8}]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(surface,"render",side_effect=RuntimeError("failed")):
            folder = Path(tmp)/"review"
            with self.assertRaisesRegex(RuntimeError,"failed"):
                diff.execute(old,new,BASE,HEAD,None,folder)
            self.assertIn("Rendering failed",(folder/"comment.md").read_text())
            self.assertEqual(json.loads((folder/"manifest.json").read_text())["diff"]["bores"],["cap"])


class TrustBoundary(unittest.TestCase):
    def test_archive_is_data_and_untrusted_markdown_is_ignored(self):
        result,files = publisher.review(bundle(),BASE,HEAD)
        self.assertEqual(set(files),{"0-0.png","0-1.png"})
        self.assertNotIn("example.org",comment(result,{k:ASSET for k in files}))
        bad = manifest()
        bad["groups"]["clamps"]={"x](https://example.org/)":["bounds"]}
        for blob in (bundle(bad),bundle(extra="../../file"),bundle(image=b"not a picture"),
                     bundle(image=publisher.probe(1080,720)+b"<script>"),bundle(dict(manifest(),head=BASE))):
            with self.assertRaises(Invalid):
                publisher.review(blob,BASE,HEAD)
        with self.assertRaises(Invalid):
            comment(result,{k:ASSET+"?extra=yes" for k in files})

    def test_no_token_and_failed_anonymous_probe_cannot_publish_geometry(self):
        files = {"0-0.png":b"geometry"}
        with patch.dict(os.environ,{},clear=True),patch.object(publisher,"request") as http:
            self.assertEqual(publisher.attach(7,files)[0],{})
            http.assert_not_called()
        for status in (200,302,401,429,500,404):
            with self.subTest(status=status),patch.dict(os.environ,CAD_CI_ATTACHMENT_TOKEN="fixture"), \
                    patch.object(publisher,"request") as http:
                ok = (201,None,json.dumps({"url":ASSET}))
                http.side_effect=[ok,(status,None,b""),ok]
                if status==404:
                    self.assertEqual(publisher.attach(7,files)[0],{"0-0.png":ASSET})
                    self.assertEqual(http.call_args_list[-1].kwargs["data"],b"geometry")
                else:
                    with self.assertRaises(Invalid):
                        publisher.attach(7,files)
                    self.assertEqual(http.call_count,2)
                self.assertEqual(http.call_args_list[0].kwargs["data"],publisher.probe())
                self.assertNotIn("token",http.call_args_list[1].kwargs)
                self.assertEqual(http.call_args_list[1].args[0],"github.com")

    def test_review_targets_whatever_the_repository_calls_its_default_branch(self):
        event = trigger()
        event["repository"]["default_branch"] = "develop"
        with self.assertRaises(Invalid):
            publisher.source(event)
        event["workflow_run"]["pull_requests"][0]["base"]["ref"] = "develop"
        self.assertEqual(publisher.source(event),(3,BASE,HEAD))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"event.json"
            path.write_text(json.dumps(event))
            env = dict(GITHUB_EVENT_NAME="workflow_run", GITHUB_REF="refs/heads/develop",
                       GITHUB_REPOSITORY=publisher.REPO, GITHUB_EVENT_PATH=str(path),
                       CAD_CI_REPOSITORY=publisher.REPO, CAD_CI_TITLE="CAD", CAD_CI_PRIVATE="true",
                       CAD_CI_WORKFLOW=publisher.WORKFLOW)
            with patch.dict(os.environ, env, clear=True), patch.object(publisher, "publish") as go:
                publisher.main()
                go.assert_called_once()
            env["GITHUB_REF"] = "refs/heads/main"
            with patch.dict(os.environ, env, clear=True), patch.object(publisher, "publish") as go:
                with self.assertRaisesRegex(Invalid, "default-branch"):
                    publisher.main()
                go.assert_not_called()

    def test_fork_other_workflow_or_stale_head_cannot_target_comment(self):
        self.assertEqual(publisher.source(trigger()),(3,BASE,HEAD))
        for change in (dict(event="push"),dict(path=".github/workflows/other.yml"),
                       dict(head_repository={"id":8}),dict(head_sha=BASE),dict(pull_requests=[{},{}])):
            event=trigger()
            event["workflow_run"].update(change)
            with self.assertRaises(Invalid):
                publisher.source(event)
        with patch.object(publisher,"current",return_value=False),patch.object(publisher,"download") as get:
            publisher.publish(trigger())
            get.assert_not_called()

    def test_missing_association_uses_github_only_for_a_unique_live_match(self):
        event = trigger()
        pr = event["workflow_run"]["pull_requests"].pop()
        pr["state"] = "open"
        pr["head"]["ref"] = "codex/change"
        with patch.object(publisher,"api",side_effect=[[],[pr],[pr,pr]]) as api:
            self.assertIsNone(publisher.source(event))
            self.assertEqual(publisher.source(event),(3,BASE,HEAD))
            with self.assertRaises(Invalid):
                publisher.source(event)
            api.assert_called_with(f"/commits/{HEAD}/pulls?per_page=100")

    def test_overwrite_only_marked_bot_comment_even_on_second_page(self):
        user=dict(id=22,body=MARK+"\nx",user={"login":"someone","type":"User"})
        ours=dict(user,id=71,user={"login":"github-actions[bot]","type":"Bot"})
        with patch.object(publisher,"api",side_effect=[[user]*100,[ours],{}]) as api:
            publisher.post(3,"update")
            api.assert_called_with("/issues/comments/71","PATCH",{"body":"update"})
        with patch.object(publisher,"api",side_effect=[[user],{}]) as api:
            publisher.post(3,"first")
            api.assert_called_with("/issues/3/comments","POST",{"body":"first"})
        earlier=dict(ours,body=PREVIOUS+"\nold")
        with patch.object(publisher,"api",side_effect=[[earlier],{}]) as api:
            publisher.post(3,"update")
            api.assert_called_with("/issues/comments/71","PATCH",{"body":"update"})

    def test_pipeline_posts_text_with_run_link_if_secret_missing(self):
        with patch.dict(os.environ,{},clear=True),patch.object(publisher,"current",return_value=True), \
                patch.object(publisher,"download",return_value=bundle()),patch.object(publisher,"post") as post:
            publisher.publish(trigger())
            self.assertEqual(post.call_count,1)
            message = post.call_args.args[1]
            self.assertIn("/actions/runs/49558342317",message)
            self.assertIn("CAD_CI_ATTACHMENT_TOKEN",message)
            self.assertIn("environment",message)
            self.assertNotIn("Attachments are disabled",message)
            self.assertNotIn("![",message)
            self.assertIn("bores",message)

    def test_failed_upload_names_the_token(self):
        with patch.dict(os.environ,CAD_CI_ATTACHMENT_TOKEN="fixture"), \
                patch.object(publisher,"current",return_value=True), \
                patch.object(publisher,"download",return_value=bundle()), \
                patch.object(publisher,"attach",side_effect=Invalid("anonymous image privacy was not established")), \
                patch.object(publisher,"post") as post:
            with self.assertRaises(SystemExit):
                publisher.publish(trigger())
            message = post.call_args.args[1]
            self.assertIn("CAD_CI_ATTACHMENT_TOKEN",message)
            self.assertNotIn("![",message)

    def test_unreconciled_exact_files_are_refused_before_a_picture(self):
        old, new = model(), model()
        old["exchanges"] = {"reconciled": False, "worst_bbox_mm": 1}
        with self.assertRaisesRegex(Invalid, "not reconciled"):
            diff.compare(old, new)
        new["exchanges"] = {"reconciled": True, "worst_bbox_mm": 0.2}
        with self.assertRaisesRegex(Invalid, "bounds disagree"):
            diff.compare(model(), new)
        agreed = model()
        agreed["exchanges"] = {"reconciled": True, "worst_bbox_mm": 0.01}
        self.assertFalse(diff.compare(agreed, agreed)["groups"])
