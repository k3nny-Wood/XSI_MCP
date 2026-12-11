"""Talks to mcp_server.py the way an MCP client does, against a running Softimage that has run XsiMcpStart.
    python tools/smoke.py [--shot out.png]"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
server = subprocess.Popen([sys.executable, os.path.join(here, "..", "mcp_server.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
ident = 0
failures = 0


def rpc(method, params=None):
    global ident
    ident += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}}) + "\n")
    server.stdin.flush()
    return json.loads(server.stdout.readline())["result"]


def tool(name, /, **args):
    r = rpc("tools/call", {"name": name, "arguments": args})
    text = "\n".join(c["text"] for c in r["content"] if c["type"] == "text")
    return r, text


def check(ok, what, detail=""):
    global failures
    print(("ok   " if ok else "FAIL ") + what + ((" -> " + detail[:300]) if (detail and not ok) else ""))
    failures += 0 if ok else 1


rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "1"}})
names = [t["name"] for t in rpc("tools/list")["tools"]]
check("xsi_run" in names and "xsi_screenshot" in names, "tools are listed", str(names))
r, t = tool("xsi_status")
check(not r["isError"] and "pid" in t, "status answers", t)
r, t = tool("xsi_run", code="result = 6 * 7")
check("42" in t and not r["isError"], "run returns a result", t)
r, first = tool("xsi_run", code="counter = globals().get('counter', 0) + 1\nprint('count %d' % counter)")
r, t = tool("xsi_run", code="counter = globals().get('counter', 0) + 1\nprint('count %d' % counter)")
check(int(t.split()[-1]) == int(first.split()[-1]) + 1, "state stays between calls", t)
r, t = tool("xsi_run", code="raise ValueError('boom')")
check(r["isError"] and "boom" in t, "an error comes back with its traceback", t)
r, t = tool("xsi_run", code="Application.NewScene('', False)\nresult = Application.ActiveProject.ActiveScene.Name")
check(not r["isError"], "Application is there (new scene)", t)
r, t = tool("xsi_run", code="o = Application.ActiveSceneRoot.AddGeometry('Cube', 'MeshSurface', 'mcpcube')\no.Kinematics.Local.Parameters('posx').Value = 2\nresult = o.FullName")
check("mcpcube" in t and not r["isError"], "creates a cube", t)
r, t = tool("xsi_scene", depth=2)
check("mcpcube [polymsh]" in t and "6 polys" in t, "scene lists it with its size", t)
r, t = tool("xsi_get", target="mcpcube.kine.local", filter="pos")
check("posx = 2" in t, "get reads a parameter", t)
r, t = tool("xsi_set", target="mcpcube.kine.local.posy", value=3.5)
check("3.5" in t, "set writes a parameter", t)
r, t = tool("xsi_select", names=["mcpcube"])
check("mcpcube" in t, "select", t)
r, t = tool("xsi_scene", depth=1)
check(any(x.startswith("*") for x in t.split(chr(10))), "the selection is marked", t)
r = rpc("tools/call", {"name": "xsi_screenshot", "arguments": {}})
images = [c for c in r["content"] if c["type"] == "image"]
check(len(images) == 1 and base64.b64decode(images[0]["data"])[:8] == b"\x89PNG\r\n\x1a\n", "screenshot is a PNG", str(r["content"][0]))
if images and "--shot" in sys.argv:
    open(sys.argv[sys.argv.index("--shot") + 1], "wb").write(base64.b64decode(images[0]["data"]))
r, t = tool("xsi_run", code="import time\ntime.sleep(2)\nresult='slept'", timeout=1)
check(r["isError"] and "did not answer" in t, "a script that runs too long gives a clear message", t)
# a dialog that blocks Softimage: reported by name, and dismissed from here
r, t = tool("xsi_run", code="Application.SaveSceneAs()", timeout=4)   # no file name: Softimage's own Save Scene browser opens
check(r["isError"] and "Save Scene" in t, "a blocking dialog is named in the timeout message", t)
r, t = tool("xsi_dialog", action="list")
check("Save Scene" in t and "Cancel" in t, "xsi_dialog lists it with its buttons", t)
r, t = tool("xsi_dialog", action="press", title="Save Scene", button="Cancel")
check("pressed" in t, "xsi_dialog presses Cancel", t)
import time
time.sleep(3)
r, t = tool("xsi_run", code="result = 'free again'")
check("free again" in t, "Softimage answers again afterwards", t)
r, t = tool("xsi_create", type="Cube", name="mcpbox")
check(not r["isError"] and '"polygons": 6' in t, "xsi_create makes a cube", t)
r, t = tool("xsi_modify", target="mcpbox", operation="extrude", indices=[0], parameters={"length": 1})
check(not r["isError"] and '"polygons": 10' in t, "xsi_modify extrudes a polygon", t)
r, t = tool("xsi_modify", target="mcpbox", operation="subdivide_polygon", indices="all")
check(not r["isError"], "xsi_modify subdivides", t)
r, t = tool("xsi_modify", target="mcpbox", operation="extrude", parameters={"nope": 1})
check(r["isError"] and "no parameter" in t, "a wrong operator parameter is explained", t)
r, t = tool("xsi_create_mesh", name="mcpquad", points=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], polygons=[[0, 1, 2, 3]])
check(not r["isError"] and '"polygons": 1' in t, "xsi_create_mesh builds a quad", t)
r, t = tool("xsi_set_points", target="mcpquad", indices=[2], positions=[[2, 2, 0]])
check(not r["isError"], "xsi_set_points moves a point", t)
r, t = tool("xsi_transform", target="mcpquad", position=[0, 1, 0])
check(not r["isError"] and '"position"' in t, "xsi_transform", t)
r, t = tool("xsi_object", action="boolean", names=["mcpbox", "mcpquad"], mode="union")
check(not r["isError"] or "Exception" in t, "xsi_object boolean runs", t)
r, t = tool("xsi_object", action="delete", target="mcpquad")
check(not r["isError"], "xsi_object deletes", t)
r, t = tool("xsi_create", type="Cube", name="cb2")
r, t = tool("xsi_material", name="mcpred", color=[1, 0, 0], objects=["cb2"])
check(not r["isError"] and "mcpred" in t, "xsi_material creates and assigns", t)
r, t = tool("xsi_light", type="spot", name="mcpspot", position=[4, 6, 4], look_at="cb2", color=[1, 1, 1], intensity=2)
check(not r["isError"], "xsi_light spot", t)
r, t = tool("xsi_camera", name="mcpcam", position=[8, 5, 8], look_at="cb2", fov=45)
check(not r["isError"], "xsi_camera", t)
r, t = tool("xsi_curve", shape="Circle", name="mcpcirc")
check(not r["isError"], "xsi_curve circle", t)
r, t = tool("xsi_components", target="cb2", indices=[0, 1], action="cluster", name="mcptop")
check(not r["isError"] and "mcptop" in t, "xsi_components cluster", t)
r, t = tool("xsi_animate", target="cb2.kine.local.posx", frame=1, value=0)
r, t = tool("xsi_animate", target="cb2.kine.local.posx", frame=20, value=4)
r, t = tool("xsi_animate", action="list", target="cb2.kine.local.posx")
check(not r["isError"] and "20.0" in t, "xsi_animate keys", t)
r, t = tool("xsi_group", name="mcpgrp", members=["cb2"])
check(not r["isError"], "xsi_group", t)
r, t = tool("xsi_chain", points=[[0, 0, 0], [0, 2, 0], [0, 4, 1]], name="mcparm")
check(not r["isError"] and '"bones": 2' in t, "xsi_chain", t)
r, t = tool("xsi_symmetry", target="cb2", axis="x")
check(not r["isError"], "xsi_symmetry", t)
r, t = tool("xsi_find", pattern="mcp*")
check(not r["isError"] and "mcpcam" in t, "xsi_find", t)
r, t = tool("xsi_command_info", query="DuplicateSymmetry")
check("DuplicateSymmetry(" in t, "xsi_command_info", t)
r, t = tool("xsi_project")
check(not r["isError"] and "mcpred" in t, "xsi_project", t)
r, t = tool("xsi_undo")
check(not r["isError"], "xsi_undo", t)
r, t = tool("xsi_create", type="Grid", name="mcpgrid")
r, t = tool("xsi_shader", action="list", query="checker")
check(not r["isError"] and "Checkerboard" in t, "xsi_shader lists presets", t)
r, t = tool("xsi_shader", action="add", material="mcpred", shader="Checkerboard", name="mcpchk", connect_to="mcpred.diffuse")
check(not r["isError"] and "mcpchk" in t, "xsi_shader adds a shader and plugs it in", t)
r, t = tool("xsi_shader", action="graph", material="mcpred")
check(not r["isError"] and "checkerboard" in t, "xsi_shader graph shows the connection", t)
r, t = tool("xsi_shader", action="disconnect", input="mcpred.diffuse")
check(not r["isError"], "xsi_shader disconnects", t)
r, t = tool("xsi_ice", action="apply", target="mcpgrid", compound="Turbulize Mesh")
check(not r["isError"] and "Turbulize_Mesh" in t, "xsi_ice applies a compound", t)
r, t = tool("xsi_create", type="Sphere", name="mcpemit")
r, t = tool("xsi_ice", action="particles", target="mcpemit")
check(not r["isError"] and "pointcloud" in t, "xsi_ice makes a particle cloud", t)
r, t = tool("xsi_ice", action="info", target="mcpgrid")
check(not r["isError"] and "Variance_x" in t, "xsi_ice info lists node parameters", t)
r, t = tool("xsi_ice", action="tree", target="mcpgrid")
check(not r["isError"], "xsi_ice tree", t)
tree = t.strip()
r, t = tool("xsi_ice", action="get_data", tree=tree, attribute="self.PointPosition")
port = json.loads(t)["output_port"] if not r["isError"] else ""
r, t = tool("xsi_ice", action="set_data", tree=tree, attribute="self.PointPosition", output_port=port)
check(not r["isError"] and "Set_Data" in t, "xsi_ice set_data builds a Get Data -> Set Data graph", t)
r, t = tool("xsi_ice", action="graph", tree=tree)
check(not r["isError"] and "Set_Data" in t and "from" in t, "xsi_ice graph shows connections", t)
r, t = tool("xsi_ice", action="attribute", target="mcpgrid", operation="add", name="mcpw", type="scalar", context="point")
r, t = tool("xsi_ice", action="attribute", target="mcpgrid", operation="list", query="mcpw")
check(not r["isError"] and '"scalar"' in t, "xsi_ice custom attribute", t)
r, t = tool("xsi_ice", action="read", target="mcpgrid", attribute="PointPosition", limit=2)
check(not r["isError"] and "count" in t, "xsi_ice reads attribute data", t)
r, t = tool("xsi_ice", action="simulate", target="pointcloud", start=1, end=4)
check(not r["isError"] and "points_per_frame" in t, "xsi_ice simulate", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcprender")
r, t = tool("xsi_render", width=160, height=90, frame=4)
png = [base64.b64decode(c["data"]) for c in r["content"] if c["type"] == "image"]
check(not r["isError"] and '.4.png' in t and png and png[0][16:24] == (160).to_bytes(4, "big") + (90).to_bytes(4, "big"), "xsi_render renders the one frame asked for, at the size asked for", t)
r, t = tool("xsi_run", code="p = Application.Dictionary.GetObject('Passes.Default_Pass')\nresult = [p.Parameters('ImageFormatOverride').Value, p.Parameters('ImageWidth').Value]")
check("1920" in t and "false" in t.lower(), "xsi_render puts the pass settings back", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Sphere", name="mcpskin")
tool("xsi_create", type="Null", name="lf_n")
tool("xsi_create", type="Null", name="rt_n")
tool("xsi_create", type="Null", name="mid_n")
tool("xsi_transform", target="lf_n", position=[4, 0, 0])
tool("xsi_transform", target="rt_n", position=[-4, 0, 0])
r, t = tool("xsi_envelope", action="apply", mesh="mcpskin", deformers=["lf_n", "rt_n", "mid_n"])
check(not r["isError"] and '"unweighted_points": 0' in t, "xsi_envelope applies an envelope", t)
tool("xsi_envelope", action="set", mesh="mcpskin", deformer="mid_n", value=100, box={"min": [-99, -99, -99], "max": [99, 99, 99]})
r, t = tool("xsi_envelope", action="set", mesh="mcpskin", deformer="lf_n", value=80, box={"min": [1, -99, -99], "max": [99, 99, 99]})
check(not r["isError"] and '"points_not_summing_to_100": 0' in t, "xsi_envelope sets weights and keeps them normalized", t)
r, t = tool("xsi_envelope", action="mirror", mesh="mcpskin")
info = json.loads(t) if not r["isError"] else {"deformers": []}
pts = dict((d["name"], d["points"]) for d in info["deformers"])
check(pts.get("lf_n", 0) > 0 and pts.get("lf_n") == pts.get("rt_n"), "xsi_envelope mirrors weights to the other side", t)
r, t = tool("xsi_envelope", action="smooth", mesh="mcpskin", iterations=2)
check(not r["isError"] and '"unweighted_points": 0' in t, "xsi_envelope smooths", t)
tool("xsi_create", type="Sphere", name="mcpskin2")
r, t = tool("xsi_envelope", action="copy", mesh="mcpskin2", source="mcpskin")
check(not r["isError"] and "lf_n" in t, "xsi_envelope copies weights from another mesh", t)
r, t = tool("xsi_envelope", action="remove_deformers", mesh="mcpskin", deformers=["mid_n"])
check(not r["isError"] and "mid_n" not in t and '"unweighted_points": 0' in t, "xsi_envelope removes a deformer without leaving points unweighted", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcpuv")
r, t = tool("xsi_uv", action="project", mesh="mcpuv", type="cubic")
check(not r["isError"] and '"uv_set": "cubic"' in t, "xsi_uv projects", t)
r, t = tool("xsi_uv", action="transform", mesh="mcpuv", scale=0.5)
check(not r["isError"] and "0.25" in t and "0.75" in t, "xsi_uv transforms", t)
r, t = tool("xsi_uv", action="unwrap", mesh="mcpuv", uv_set="net", seam_edges=[4, 5, 6, 7, 8, 9, 10])
check(not r["isError"] and '"pieces": 1' in t and '"islands": 1' in t, "xsi_uv unwraps a cube with seams into one net", t)
r, t = tool("xsi_uv", action="layout", mesh="mcpuv", uv_set="net", size=128)
check(not r["isError"] and any(c["type"] == "image" for c in r["content"]), "xsi_uv draws the layout", t)
r, t = tool("xsi_uv", action="unfold", mesh="mcpuv")
check(r["isError"] and "seams" in t, "xsi_uv unfold asks for seams", t)
tool("xsi_create", type="Cube", name="mcpuv2")
r, t = tool("xsi_uv", action="copy", mesh="mcpuv2", source="mcpuv", source_set="net")
check(not r["isError"] and '"farthest_from_source": 0.0' in t, "xsi_uv copies UVs from another mesh", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcpa")
curve = "mcpa.kine.local.posx"
r, t = tool("xsi_fcurve", action="set", target=curve, keys=[[1, 0], [11, 10]], interpolation="linear")
r, t = tool("xsi_fcurve", action="sample", target=curve, frames=[6])
check(not r["isError"] and "5.0" in t, "xsi_fcurve sets linear keys", t)
r, t = tool("xsi_fcurve", action="move", target=curve, offset_frames=10, scale_value=2)
check(not r["isError"] and "21.0" in t and "20.0" in t, "xsi_fcurve moves and scales keys", t)
tool("xsi_create", type="Cube", name="mcpface")
tool("xsi_create", type="Null", name="mcpbone")
tool("xsi_envelope", action="apply", mesh="mcpface", deformers=["mcpbone"])
TOP = "p = Application.Dictionary.GetObject('mcpface').ActivePrimitive.Geometry.Points.PositionArray\nresult = round(max(p[1]), 2)"
r, t = tool("xsi_shape", action="add", mesh="mcpface", shape="up", offsets={"2": [0, 4, 0], "3": [0, 4, 0]})
check(not r["isError"] and '"up"' in t, "xsi_shape adds a shape from offsets on an enveloped mesh", t)
tool("xsi_shape", action="set", mesh="mcpface", shape="up", value=0.5)
r, t = tool("xsi_run", code=TOP)
check("6.0" in t, "xsi_shape weight moves the points", t)
r, t = tool("xsi_shape", action="add", mesh="mcpface", shape="more", offsets={"2": [0, 1, 0]})
tool("xsi_undo", action="undo")
r, t = tool("xsi_shape", action="list", mesh="mcpface")
check('"more"' not in t and '"up"' in t, "one undo takes back adding a shape", t)
tool("xsi_run", code="r = Application.ActiveSceneRoot\nr.AddGeometry('Circle', 'NurbsCurve', 'mcpring')\nr.AddNull('mcprider')")
r, t = tool("xsi_path", action="apply", objects=["mcprider"], curve="mcpring", start=1, end=25)
check(not r["isError"] and "percent_keys" in t, "xsi_path puts an object on a curve", t)
AT = "t = Application.Dictionary.GetObject('mcprider').Kinematics.Global.GetTransform2(7)\nresult = [round(t.PosX, 2), round(t.PosY, 2)]"
r, before = tool("xsi_run", code=AT)
r, t = tool("xsi_plot", objects=["mcprider"], start=1, end=25)
r, after = tool("xsi_run", code=AT)
r2, cns = tool("xsi_run", code="result = Application.Dictionary.GetObject('mcprider').Kinematics.Constraints.Count")
check(not r["isError"] and before == after and cns.strip().endswith("0"), "xsi_plot keys the motion and removes the constraint", t + before + after + cns)
tool("xsi_undo", action="undo")
r, cns = tool("xsi_run", code="result = Application.Dictionary.GetObject('mcprider').Kinematics.Constraints.Count")
check(cns.strip().endswith("1"), "one undo takes back a plot", cns)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcpmisc")
r, t = tool("xsi_mesh_info", target="mcpmisc")
check(not r["isError"] and '"polygons": 6' in t, "xsi_mesh_info counts a cube", t)
r, t = tool("xsi_view", action="frame_all")
r2, t2 = tool("xsi_view", action="display", mode="Shaded")
check(not r["isError"] and not r2["isError"], "xsi_view frames and sets the display mode", t + t2)
tool("xsi_create", type="Null", name="mcpfollow")
tool("xsi_constrain", type="Position", object="mcpfollow", to="mcpmisc")
tool("xsi_transform", target="mcpmisc", position=[3, 2, 1])
r, t = tool("xsi_run", code="t = Application.Dictionary.GetObject('mcpfollow').Kinematics.Global.GetTransform2(1)\nresult = [round(t.PosX), round(t.PosY), round(t.PosZ)]")
check(json.loads(t) == [3, 2, 1], "xsi_constrain: a position constraint follows its target", t)
r, t = tool("xsi_run", code="result = Application.Commands('XsiExport') is not None")
if "true" in t.lower():
    fbx = os.path.join(tempfile.gettempdir(), "xsimcp_smoke.fbx")
    r, t = tool("xsi_import_export", direction="export", path=fbx, selection_only=False)
    r2, t2 = tool("xsi_import_export", direction="import", path=fbx)
    check(not r["isError"] and "written" in t and not r2["isError"] and "imported" in t2, "xsi_import_export writes an FBX and reads it back", t + t2)
else:
    print("skip xsi_import_export (the XsiFbx add-on is not loaded)")
r, t = tool("xsi_genmodel", action="status")
check("XsiGenModel add-on is not loaded" in t if r["isError"] else "{" in t, "xsi_genmodel answers (or says the add-on is missing)", t)
# a pick session holds a request up until Esc: send both without waiting for the first answer
ident += 1
waiting = ident
server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": waiting, "method": "tools/call", "params": {"name": "xsi_run", "arguments": {"code": "Application.PickElement()", "timeout": 90}}}) + "\n")
server.stdin.flush()
time.sleep(4)
ident += 1
server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {"name": "xsi_cancel", "arguments": {}}}) + "\n")
server.stdin.flush()
answers = {}
for _ in range(2):
    reply = json.loads(server.stdout.readline())
    answers[reply["id"]] = reply["result"]["content"][0]["text"]
check("Esc sent. 1 script(s) were running" in answers.get(ident, "") and waiting in answers, "xsi_cancel ends a pick session", str(answers))
r, t = tool("xsi_run", code="result = 6 * 7")
check("42" in t, "Softimage answers after the cancelled pick", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcpm1")
tool("xsi_create", type="Cube", name="mcpm2")
r, t = tool("xsi_model", action="create", objects=["mcpm1", "mcpm2"], name="McpProp")
check(not r["isError"] and "McpProp" in t, "xsi_model groups objects into a model", t)
emdl = os.path.join(tempfile.gettempdir(), "xsimcp_smoke.emdl")
r, t = tool("xsi_model", action="export", model="McpProp", file=emdl)
r, t = tool("xsi_model", action="import", file=emdl, name="McpRef", reference=True)
check(not r["isError"] and "referenced" in t, "xsi_model exports and references a model", t)
r, t = tool("xsi_model", action="offload", model="McpRef")
r2, t2 = tool("xsi_model", action="load", model="McpRef")
check('"children": []' in t and "mcpm1" in t2, "xsi_model offloads and reloads a referenced model", t + t2)
r, t = tool("xsi_model", action="remove", model="McpProp", objects=["mcpm2"])
check(not r["isError"] and "mcpm2" not in t, "xsi_model moves an object out by its short name", t)
tool("xsi_material", name="mcpred", color=[1, 0, 0])
r, t = tool("xsi_pass", action="create", objects=["mcpm2"], partition="McpPart", size=[96, 54], frames=[1, 2], **{"pass": "McpPass"})
check(not r["isError"] and "McpPart" in t, "xsi_pass creates a pass with a partition", t)
args = {"pass": "McpPass", "partition": "McpPart"}
tool("xsi_pass", action="override", material="mcpred", render_visible=False, **args)
tool("xsi_pass", action="override", parameter_values={"mcpm2.kine.local.posx": 3}, **args)
r, t = tool("xsi_pass", action="override", parameter_values={"mcpm2.kine.local.posx": 2}, **args)
check(not r["isError"] and '"posx": 2.0' in t and "mcpred" in t, "xsi_pass overrides, and changes an override", t)
CHECK = "o = Application.Dictionary.GetObject('mcpm2')\nout = []\nfor p in ('Passes.Default_Pass', 'Passes.McpPass'):\n    Application.SetCurrentPass(p)\n    out.append([o.Material.Name, o.Kinematics.Global.Transform.PosX])\nApplication.SetCurrentPass('Passes.Default_Pass')\nresult = out"
r, t = tool("xsi_run", code=CHECK)
seen = json.loads(t) if not r["isError"] else [[], []]
check(seen[0] != seen[1] and seen[1] == ["mcpred", 2.0], "xsi_pass overrides only take effect in their pass", t)
out = os.path.join(tempfile.mkdtemp(prefix="xsimcp_render_"), "p")
r, t = tool("xsi_pass", action="render", path=out, **{"pass": "McpPass"})
check(not r["isError"] and '"files_written": 2' in t, "xsi_pass renders the frames of a pass", t)
r, t = tool("xsi_pass", action="delete", **{"pass": "McpPass"})
check(not r["isError"], "xsi_pass deletes a pass", t)
# scene layers
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cylinder", name="mcpd")
tool("xsi_create", type="Sphere", name="mcpe")
tool("xsi_run", code="Application.SetValue('mcpd.polymsh.geom.subdivv', 24, None)")
r, t = tool("xsi_layer", action="create", layer="McpLayer", objects=["mcpd"], visible=False)
d = json.loads(t) if not r["isError"] else {}
check(d.get("members") == ["mcpd"] and d.get("visible") is False and d.get("renderable") is True, "xsi_layer creates a layer with objects and flags", t)
r, t = tool("xsi_layer", action="set_current", layer="McpLayer")
tool("xsi_create", type="Cube", name="mcpf")
r, t = tool("xsi_layer", action="list", layer="McpLayer")
check("mcpf" in t, "xsi_layer: new objects go to the current layer", t)
r, t = tool("xsi_layer", action="delete", layer="McpLayer")
r2, t2 = tool("xsi_layer", action="list")
check(not r["isError"] and "McpLayer" not in t2 and "mcpd" in t2 and "mcpf" in t2, "xsi_layer deletes a layer and keeps its objects", t + t2)
# deformers
SPAN = "a = Application.Dictionary.GetObject('mcpd').ActivePrimitive.Geometry.Points.PositionArray\nresult = [round(max(x) - min(x), 2) for x in a] + [round(sum(abs(v) for x in a for v in x), 2)]"
base = json.loads(tool("xsi_run", code=SPAN)[1])
def span():
    return json.loads(tool("xsi_run", code=SPAN)[1])
r, t = tool("xsi_deform", action="apply", object="mcpd", type="bend", parameters={"angle": 60})
op = json.loads(t)["operator"] if not r["isError"] else ""
check(op and span() != base, "xsi_deform applies a bend", t)
r, t = tool("xsi_deform", action="mute", operator=op)
check(not r["isError"] and span() == base, "xsi_deform mutes an operator", t)
r, t = tool("xsi_deform", action="delete", operator=op)
check(not r["isError"] and span() == base, "xsi_deform deletes an operator", t)
r, t = tool("xsi_deform", action="apply", object="mcpd", type="bend", parameters={"nosuch": 1})
check(r["isError"] and "angle" in t, "xsi_deform names the parameters when one is wrong", t)
tool("xsi_deform", action="freeze", object="mcpd")
base = span()
r, t = tool("xsi_deform", action="apply", object="mcpd", type="push", points=[0, 1, 2], parameters={"ampl": 1})
check(not r["isError"] and span() != base, "xsi_deform deforms selected points only", t)
tool("xsi_deform", action="freeze", object="mcpd")
base = span()
r, t = tool("xsi_deform", action="apply", object="mcpd", type="lattice")
lat = json.loads(t).get("created", "") if not r["isError"] else ""
r2, t2 = tool("xsi_deform", action="move_points", object=lat, points=list(range(0, 125, 5)), offsets=[[1, 0, 0]])
check(lat and not r2["isError"] and span() != base, "xsi_deform makes a lattice and moves its points", t + t2)
tool("xsi_deform", action="freeze", object="mcpd")
base = span()
r, t = tool("xsi_deform", action="apply", object="mcpd", type="cluster_center", points=[0, 1, 2, 3])
handle = json.loads(t).get("created", "") if not r["isError"] else ""
tool("xsi_transform", target=handle, position=[2, 0, 0], relative=True)
check(handle and span() != base, "xsi_deform cluster centre follows its handle", t)
tool("xsi_deform", action="freeze", object="mcpd")
base = span()
r, t = tool("xsi_deform", action="apply", object="mcpd", type="shrinkwrap", deformer="mcpe")
check(not r["isError"] and span() != base, "xsi_deform shrinkwraps onto another object", t)
tool("xsi_deform", action="freeze", object="mcpd")
r, t = tool("xsi_run", code="Application.ActiveSceneRoot.AddNurbsCurve([0,-2,0,1, 1,-.5,0,1, 1.5,.5,0,1, 0,2,0,1], None, False, 3, 1, 1, 'mcpcrv')")
for kind, deformer in (("curve", "mcpcrv"), ("wave", None), ("cage", "mcpf")):
    r, t = tool("xsi_deform", action="apply", object="mcpd", type=kind, **({"deformer": deformer} if deformer else {}))
    check(not r["isError"], "xsi_deform applies " + kind, t)
    tool("xsi_deform", action="freeze", object="mcpd")
r, t = tool("xsi_deform", action="list", object="mcpd")
check(not r["isError"] and "bendop" not in t and "crvdeform" not in t, "xsi_deform freezes the stack", t)
def pts(name):
    return json.loads(tool("xsi_deform", action="points", object=name)[1])["positions"]


def shifted(a, b):
    return [i for i, (x, y) in enumerate(zip(a, b)) if max(abs(p - q) for p, q in zip(x, y)) > 1e-3]


tool("xsi_create", type="Sphere", name="mcpv")
rest = pts("mcpv")
top = max(p[1] for p in rest)
r, t = tool("xsi_deform", action="apply", object="mcpv", type="volume", center=[0, top, 0], radius=top)
vol = json.loads(t).get("created", "") if not r["isError"] else ""
check(vol and not shifted(rest, pts("mcpv")), "xsi_deform places a volume without moving the mesh", t)
tool("xsi_transform", target=vol, position=[0, 2, 0], relative=True)
hit = shifted(rest, pts("mcpv"))
check(hit and all(rest[i][1] > 0 for i in hit), "xsi_deform moving the volume deforms only the points in reach", str(hit))
tool("xsi_create", type="Cube", name="mcpv2")
tool("xsi_transform", target="mcpv2", position=[0, top + 2, 0], scale=[0.5, 0.5, 0.5])
rest2 = pts("mcpv2")
r, t = tool("xsi_deform", action="apply", object="mcpv2", type="volume", deformer=vol)
tool("xsi_transform", target=vol, position=[1, 0, 0], relative=True)
check(not r["isError"] and shifted(rest2, pts("mcpv2")), "xsi_deform adds a second object to a volume", t)
tool("xsi_create", type="Cylinder", name="mcptube")
tool("xsi_run", code="Application.ActiveSceneRoot.AddNurbsCurve([0,-2,0,1, 0,-.7,0,1, 0,.7,0,1, 0,2,0,1], None, False, 3, 1, 1, 'mcpspine')")
rest = pts("mcptube")
r, t = tool("xsi_deform", action="apply", object="mcptube", type="spine", deformer="mcpspine", controls=True)
ctl = json.loads(t).get("controls", []) if not r["isError"] else []
check(len(ctl) == 4 and not shifted(rest, pts("mcptube")), "xsi_deform applies a spine with controls", t)
tool("xsi_transform", target=ctl[-1] if ctl else "", position=[3, 0, 0], relative=True)
hit = shifted(rest, pts("mcptube"))
check(hit and any(rest[i][1] > 0 for i in hit), "xsi_deform the mesh follows a spine control", str(len(hit)))
tool("xsi_create", type="Cube", name="mcpo")
for kind, params in (("twist", {"angle": 60}), ("push", {"ampl": 2})):
    tool("xsi_deform", action="apply", object="mcpo", type=kind, parameters=params)


def order():
    return [(o["type"], o.get("region")) for o in json.loads(tool("xsi_deform", action="list", object="mcpo")[1])["stack"]]


rest = pts("mcpo")
check([k for k, _ in order()] == ["pushop", "twistop", "geom"], "xsi_deform lists the stack top first", str(order()))
r, t = tool("xsi_deform", action="reorder", object="mcpo", operator="pushop", before="twistop")
check(not r["isError"] and [k for k, _ in order()] == ["twistop", "pushop", "geom"] and shifted(rest, pts("mcpo")), "xsi_deform reorders operators", t)
r, t = tool("xsi_deform", action="reorder", object="mcpo", operator="pushop", after="twistop")
check(not r["isError"] and [k for k, _ in order()] == ["pushop", "twistop", "geom"] and not shifted(rest, pts("mcpo")), "xsi_deform reorders them back", t)
r, t = tool("xsi_deform", action="reorder", object="mcpo", operator="pushop", region="animation")
check(not r["isError"] and order()[0] == ("pushop", "animation") and order()[1] == ("twistop", "modeling"), "xsi_deform moves an operator to another region", t)
r, t = tool("xsi_deform", action="reorder", object="mcpo", operator="pushop", before="geom")
check(r["isError"] and "bottom" in t, "xsi_deform keeps the geometry at the bottom", t)
r, t = tool("xsi_deform", action="apply", object="mcpo", type="bend", region="shape")
check(not r["isError"] and ("bendop", "shape") in order(), "xsi_deform applies in a chosen region", t)
# expressions
tool("xsi_set", target="mcpe.kine.local.posy", value=3)
r, t = tool("xsi_expression", target="mcpf.kine.local.posx", expression="mcpe.kine.local.posy * 2")
check(not r["isError"] and '"value": 6.0' in t, "xsi_expression sets an expression", t)
r, t = tool("xsi_expression", target="mcpf.kine.local.posx", expression="nothing.here + 1")
r2, t2 = tool("xsi_expression", action="list", object="mcpf")
check(r["isError"] and "mcpe.kine.local.posy * 2" in t2, "xsi_expression reports a rejected expression and keeps the old one", t + t2)
r, t = tool("xsi_expression", action="remove", target="mcpf.kine.local.posx")
r2, t2 = tool("xsi_expression", action="list", object="mcpf")
check(not r["isError"] and "posx" not in t2, "xsi_expression removes an expression", t + t2)
tool("xsi_animate", action="key", target="mcpf.kine.local.posz", frame=1, value=1)
r, t = tool("xsi_expression", target="mcpf.kine.local.posz", expression="5")
r2, t2 = tool("xsi_expression", target="mcpf.kine.local.posz", expression="5", replace=True)
check(r["isError"] and not r2["isError"] and '"value": 5.0' in t2, "xsi_expression asks before replacing animation", t + t2)
# custom parameters
r, t = tool("xsi_custom_params", action="create", object="mcpf", name="Ctrl", parameters=[{"name": "Height", "value": 2, "type": "float", "min": -5, "max": 5}, {"name": "Open", "type": "bool"}, {"name": "Count", "value": 3}, {"name": "Note", "value": "hi"}])
d = json.loads(t) if not r["isError"] else {}
check([q["type"] for q in d.get("parameters", [])] == ["float", "bool", "int", "string"], "xsi_custom_params creates a set of each type", t)
tool("xsi_expression", target="mcpe.kine.local.sclx", expression="mcpf.Ctrl.Height")
r, t = tool("xsi_custom_params", action="set", set="mcpf.Ctrl", values={"Height": 4})
r2, t2 = tool("xsi_expression", action="get", target="mcpe.kine.local.sclx")
check(not r["isError"] and '"value": 4.0' in t2, "a custom parameter drives an expression", t + t2)
r, t = tool("xsi_custom_params", action="proxy", set="mcpf.Ctrl", targets=["mcpe.kine.local.posy"], name="Lift")
r2, t2 = tool("xsi_custom_params", action="set", set="mcpf.Ctrl", values={"Lift": 1.5})
r3, t3 = tool("xsi_run", code="result = Application.GetValue('mcpe.kine.local.posy')")
check(not r["isError"] and "1.5" in t3, "xsi_custom_params proxy drives the real parameter", t + t2 + t3)
r, t = tool("xsi_custom_params", action="remove", set="mcpf.Ctrl", names=["Note", "Open"])
check(not r["isError"] and "Note" not in t, "xsi_custom_params removes parameters", t)
r, t = tool("xsi_custom_params", action="delete", set="mcpf.Ctrl")
check(not r["isError"], "xsi_custom_params deletes the set", t)
# GATOR
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Sphere", name="mcpsrc")
tool("xsi_create", type="Sphere", name="mcpdst")
tool("xsi_run", code="Application.SetValue('mcpdst.polymsh.geom.subdivu', 20, None)\nApplication.CreateProjection('mcpsrc', 'siTxtSpherical', 'siTxtDefaultSpherical', '', 'Texture_Projection', None, '', None)\n"
     "Application.CreateVertexColorSupport(None, 'vcols', 'mcpsrc')\ng = Application.Dictionary.GetObject('mcpsrc').ActivePrimitive.Geometry\ng.AddCluster('pnt', 'mcpTop', [0, 1, 2])\n"
     "Application.CreateWeightMap(None, 'mcpsrc.polymsh.cls.mcpTop', 'wmap', None, False)\nfor n, y in (('mcpda', -4), ('mcpdb', 4)):\n    Application.ActiveSceneRoot.AddNull(n).Kinematics.Local.Parameters('posy').Value = y\n"
     "Application.ApplyFlexEnv('mcpsrc;mcpda,mcpdb', False, 2)")
tool("xsi_material", name="mcpblue", color=[0, 0, 1], objects=["mcpsrc"])
r, t = tool("xsi_gator", target="mcpdst", source="mcpsrc", freeze=True)
d = json.loads(t) if not r["isError"] else {}
props = sum(d.get("clusters", {}).values(), [])
check(all(x in props for x in ("Texture_Projection", "vcols", "wmap", "Envelope_Weights")) and d.get("envelope_deformers") == ["mcpda", "mcpdb"] and "mcpblue" in d.get("material", ""),
      "xsi_gator transfers UVs, colours, weight map, envelope and material", t)
r, t = tool("xsi_object", action="delete", target="mcpsrc")
check(not r["isError"] and "mcpsrc" not in tool("xsi_scene")[1], "the GATOR source is deleted", t)
r, t = tool("xsi_run", code="o = Application.Dictionary.GetObject('mcpdst')\nw = o.Envelopes(0).Weights.Array\np = o.ActivePrimitive.Geometry.Points.PositionArray\ni = min(range(len(p[1])), key=lambda n: p[1][n])\nresult = [round(w[0][i]), round(w[1][i])]")
check(json.loads(t) == [100, 0] if not r["isError"] else False, "xsi_gator: frozen weights stay right after the source is deleted", t)
r, t = tool("xsi_gator", target="mcpdst", source="mcpdst", what=["envelope"])
check(r["isError"] and "already has an envelope" in t, "xsi_gator will not stack a second envelope", t)
tool("xsi_create", type="Cube", name="mcpsrc2")
tool("xsi_create", type="Cube", name="mcpdst2")
r, t = tool("xsi_gator", target="mcpdst2", source="mcpsrc2", what=["uv"])
check(r["isError"] and "no source has a uv" in t, "xsi_gator says when the source lacks what was asked", t)
tool("xsi_run", code="Application.CreateProjection('mcpsrc2', 'siTxtCubic', 'siTxtDefaultCubic', '', 'Texture_Projection', None, '', None)")
r, t = tool("xsi_gator", target="mcpdst2", source="mcpsrc2", what=["uv"])
check(not r["isError"] and "Texture_Projection" in t and "live:" in t, "xsi_gator transfers just the UVs, live", t)
tool("xsi_undo", count=1)
r, t = tool("xsi_mesh_info", target="mcpdst2")
check(not r["isError"] and "TransferAttributes" not in t and "Texture_Coordinates" not in t, "one undo removes a GATOR transfer", t)
# mixer
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Cube", name="mcpmix")
def key(frame, value):
    tool("xsi_animate", action="key", target="mcpmix.kine.local.posx", frame=frame, value=value)
def at(frame):
    return json.loads(tool("xsi_run", code="Application.SetValue('PlayControl.Current', %d, None)\nresult = round(Application.GetValue('mcpmix.kine.local.posx'), 2)" % frame)[1])
key(1, 0)
key(11, 10)
r, t = tool("xsi_mixer", action="store", name="mcprise", objects=["mcpmix"])
check(not r["isError"] and "mcpmix.kine.local.posx" in t, "xsi_mixer stores an object's animation as an action", t)
key(1, 30)
key(11, 30)
r, t = tool("xsi_mixer", action="store", name="mcpflat", parameters=["mcpmix.kine.local.posx"])
r, t = tool("xsi_mixer", action="add_clip", name="mcprise", start=1, clip_name="a")
check(not r["isError"] and at(11) == 10, "xsi_mixer adds a clip that drives the object", t)
r, t = tool("xsi_mixer", action="add_clip", name="mcpflat", start=31, clip_name="b")
check(not r["isError"] and at(35) == 30, "xsi_mixer adds a second clip", t)
r, t = tool("xsi_mixer", action="transition", clip="a", to_clip="b")
check(not r["isError"] and 10 < at(21) < 30, "xsi_mixer makes a transition", t)
r, t = tool("xsi_mixer", action="set_clip", clip="a", speed=0.5)
check(not r["isError"] and '"duration": 22.0' in t, "xsi_mixer retimes a clip", t)
tool("xsi_mixer", action="set_clip", clip="a", speed=1)
r, t = tool("xsi_mixer", action="set_clip", clip="b", start=51)
check(not r["isError"] and '"start": 51.0' in t, "xsi_mixer moves a clip", t)
r, t = tool("xsi_mixer", action="add_clip", name="mcpflat", start=5, clip_name="c", track="Mixer_Anim_Track")
check(r["isError"] and "taken" in t, "xsi_mixer refuses an overlap on one track", t)
r, t = tool("xsi_mixer", action="add_clip", name="mcpflat", start=1, clip_name="c")
check(not r["isError"] and 10 < at(11) < 30, "xsi_mixer puts an overlapping clip on another track and blends", t)
r, t = tool("xsi_mixer", action="key_weight", clip="c", keys=[[1, 0], [11, 1]])
check(not r["isError"] and at(1) == 0 and at(11) == 20, "xsi_mixer keys a clip's weight in scene frames", t)
r, t = tool("xsi_mixer", action="set_clip", clip="c", active=False)
check(not r["isError"] and at(11) == 10, "xsi_mixer mutes a clip", t)
r, t = tool("xsi_mixer", action="delete_clip", clip="c")
r, t = tool("xsi_mixer", action="set_clip", clip="b", after="cycle", count=2)
check(not r["isError"] and '"after": "cycle"' in t, "xsi_mixer cycles a clip", t)
r, t = tool("xsi_mixer", action="copy_clip", clip="a", start=90, track="mcpTrack2")
check(not r["isError"] and "mcpTrack2" in t, "xsi_mixer copies a clip to a new track", t)
tool("xsi_mixer", action="set_clip", clip="mcpTrack2." + json.loads(t)["clip"], before="hold", count=20)
r, t2 = tool("xsi_mixer", action="set_clip", clip="mcpTrack2." + json.loads(t)["clip"], start=140)
check(not r["isError"] and '"start": 140.0' in t2, "xsi_mixer moves a clip with a held region to the asked frame", t2)
r, t2 = tool("xsi_mixer", action="set_clip", clip="mcpTrack2." + json.loads(t)["clip"], start=160, track="mcpTrack3")
check(not r["isError"] and '"start": 160.0' in t2 and "mcpTrack3" in t2, "xsi_mixer moves it to another track at the asked frame", t2)
tool("xsi_mixer", action="delete_track", track="mcpTrack3")
r, t = tool("xsi_mixer", action="set_track", track="mcpTrack2", mute=True)
check(not r["isError"] and '"muted": true' in t, "xsi_mixer mutes a track", t)
r, t = tool("xsi_mixer", action="delete_track", track="mcpTrack2")
r, t = tool("xsi_mixer", action="list")
check(not r["isError"] and '"mcprise"' in t and "mcpTrack2" not in t, "xsi_mixer lists actions, tracks and clips", t)
tool("xsi_create", type="Cube", name="mcppose")
tool("xsi_transform", target="mcppose", position=[1, 2, 3])
r, t = tool("xsi_mixer", action="store", name="mcpposed", objects=["mcppose"], pose=True)
check(not r["isError"] and "mcppose.kine.local.posz" in t, "xsi_mixer stores a pose", t)
tool("xsi_create", type="Sphere", name="mcpball")
tool("xsi_model", action="create", objects=["mcpball"], name="McpRig")
for f, v in ((1, 0), (11, 4)):
    tool("xsi_animate", action="key", target="McpRig.mcpball.kine.local.posy", frame=f, value=v)
r, t = tool("xsi_mixer", action="store", model="McpRig", name="mcphop", objects=["McpRig.mcpball"], add_clip=True)
check(not r["isError"] and "McpRig.Mixer" in t, "xsi_mixer works on a model's own mixer", t)
r, t = tool("xsi_scene_file", op="new")
check(not r["isError"], "new scene", t)
def cache_counts():
    return json.loads(tool("xsi_ice", action="simulate", target="mcpsim", start=1, end=8)[1])["points_per_frame"]


# ICE effects: strands, layout, caches
cachedir = os.path.join(tempfile.mkdtemp(prefix="mcpcache"), "c")
tool("xsi_create", type="Grid", name="mcplawn")
tool("xsi_transform", target="mcplawn", position=[0, 2, 0])
r, t = tool("xsi_strands", target="mcplawn", name="mcpgrass", count=40, length=2, segments=4)
info = json.loads(t) if not r["isError"] else {}
check(info.get("cloud") == "mcpgrass" and info.get("count") == 40, "xsi_strands makes a strand cloud", t)


def tips():
    code = "a = Application.Dictionary.GetObject('mcpgrass').ActivePrimitive.ICEAttributes.GetItem('StrandPosition').DataArray2D\n" \
           "p = Application.Dictionary.GetObject('mcpgrass').ActivePrimitive.Geometry.Points.PositionArray\n" \
           "Application.LogMessage('TIP %d %d %.3f %.3f %.3f' % (len(a), len(a[0]), p[1][0], a[0][-1].Y, a[0][-1].X - p[0][0]))"
    words = tool("xsi_run", code=code)[1].split("TIP ")[1].split()
    return int(words[0]), int(words[1]), float(words[2]), float(words[3]), float(words[4])


n, segs, base, top, side = tips()
check(n == 40 and segs == 4 and abs(base - 2) < 0.01 and abs(top - 4) < 0.01 and abs(side) < 0.01, "xsi_strands grows them along the surface normal", str((n, segs, base, top, side)))
tool("xsi_set", target=info.get("length_parameter", ""), value=3)
check(abs(tips()[3] - 5) < 0.01, "xsi_strands length can be changed afterwards", str(tips()))
r, t = tool("xsi_strands", target="mcplawn", name="mcpwire", count=5, direction=[1, 0, 0], bend=[0, -1, 0], length=2)
code = "a = Application.Dictionary.GetObject('mcpwire').ActivePrimitive.ICEAttributes.GetItem('StrandPosition').DataArray2D\n" \
       "p = Application.Dictionary.GetObject('mcpwire').ActivePrimitive.Geometry.Points.PositionArray\n" \
       "Application.LogMessage('TIP %.2f %.2f' % (a[0][-1].X - p[0][0], a[0][-1].Y - p[1][0]))"
check(not r["isError"] and "TIP 2.00 -1.00" in tool("xsi_run", code=code)[1], "xsi_strands follows a direction and bends", t)
r, t = tool("xsi_strands", target="mcplawn", name="mcptubes", count=6, segments=4, length=2, mesh=True, sides=5)
info = json.loads(t) if not r["isError"] else {}
check(info.get("mesh") == "mcptubes_mesh" and info.get("mesh_points", 0) >= 6 * 4 * 5, "xsi_strands builds mesh tubes for rendering", t)
r, t = tool("xsi_ice_layout", target="mcpgrass")
check(not r["isError"] and "mcpgrass." in t, "xsi_ice_layout arranges a tree", t)
r, t = tool("xsi_ice_layout", target="mcplawn")
check(r["isError"] and "no ICE tree" in t, "xsi_ice_layout says when there is no tree", t)
tool("xsi_create", type="Grid", name="mcpsource")
r, t = tool("xsi_ice", action="particles", target="mcpsource")
tool("xsi_run", code="Application.Dictionary.GetObject('%s').Name = 'mcpsim'" % (json.loads(t)["cloud"] if not r["isError"] else ""))
live = cache_counts()
replay = cache_counts()   # Softimage's second playback of a simulation differs from the first, cache or no cache
r, t = tool("xsi_cache", action="write", object="mcpsim", start=1, end=8, path=cachedir, apply=True)
r2, t2 = tool("xsi_ice", action="simulate", target="mcpsim_cache", start=1, end=8)
check(not r["isError"] and '"frames": 8' in t and live[-1] > 0 and json.loads(t2)["points_per_frame"] == live,
      "xsi_cache writes a simulation and plays it back on a stand-in cloud", t + t2 + str(live))
r, t = tool("xsi_deform", action="list", object="mcpsim")
check(not r["isError"] and "Emit_from_Surface" in t, "xsi_cache keeps the simulation (and xsi_deform lists a simulated stack)", t)
r, t = tool("xsi_cache", action="list")
check(not r["isError"] and "mcpsim_[1..8].icecache" in t, "xsi_cache lists what is cached", t)
r, t = tool("xsi_cache", action="read", object="mcpcopy", name="mcpsim", path=cachedir)
r2, t2 = tool("xsi_ice", action="simulate", target="mcpcopy", start=1, end=8)
check(not r["isError"] and json.loads(t2)["points_per_frame"] == live, "xsi_cache plays a cache on a new point cloud", t + t2)
r, t = tool("xsi_cache", action="remove", object="mcpsim")
r2, t2 = tool("xsi_find", pattern="mcpsim*")
check(not r["isError"] and "mcpsim_cache" not in t2 and cache_counts() == replay, "xsi_cache removed: the stand-in goes and the simulation runs live", t + t2)
tool("xsi_create", type="Cube", name="mcpwarp")
tool("xsi_deform", action="apply", object="mcpwarp", type="twist")
for f, v in ((1, 0), (8, 90)):
    tool("xsi_animate", action="key", target="mcpwarp.polymsh.twistop.angle", frame=f, value=v)


def warped():
    tool("xsi_set", target="PlayControl.Current", value=8)
    return pts("mcpwarp")


bent = warped()
r, t = tool("xsi_cache", action="write", object="mcpwarp", start=1, end=8, path=cachedir)
tool("xsi_deform", action="delete", object="mcpwarp", operator="twistop")
flat = warped()
r2, t2 = tool("xsi_cache", action="read", object="mcpwarp", path=cachedir)
check(not r["isError"] and not r2["isError"] and shifted(flat, bent) and not shifted(bent, warped()), "xsi_cache bakes a deforming mesh", t + t2)
r, t = tool("xsi_cache", action="write", object="mcpwarp", start=1, end=8, path=cachedir, overwrite=False)
check(r["isError"] and "already" in t, "xsi_cache does not overwrite when told not to", t)
tool("xsi_scene_file", op="new")
# simulation: rigid bodies, cloth, hair
def js(name, **args):
    r, t = tool(name, **args)
    try:
        return json.loads(t) if not r["isError"] else {}, t
    except ValueError:
        return {}, t


tool("xsi_create", type="Cube", name="mcpdrop")
tool("xsi_transform", target="mcpdrop", position=[0, 12, 0])
tool("xsi_create", type="Grid", name="mcpfloor")
tool("xsi_transform", target="mcpfloor", scale=[4, 1, 4])
d1, t = js("xsi_rigid", action="add", object="mcpdrop", mass=2, elasticity=0.2)
d2, t2 = js("xsi_rigid", action="add", object="mcpfloor", type="passive")
check(d1.get("gravity_added") and d1["bodies"][0]["mass"] == 2 and d2["bodies"][0]["type"] == "passive", "xsi_rigid makes active and passive bodies", t + t2)
d1, t = js("xsi_rigid", action="simulate", start=1, end=60)
y = d1.get("bodies", [{}])[0].get("position", [0, 99, 0])[1]
check(3.0 < y < 5.0, "xsi_rigid the box falls and lands on the floor", t)
d1, t = js("xsi_rigid", action="force", type="wind", rotation=[0, 0, -90])
check("wind" in d1.get("force", ""), "xsi_rigid adds a force", t)
tool("xsi_run", code="Application.DeleteObj(%r)" % str(d1.get("force", "wind")))
d1, t = js("xsi_rigid", action="bake", start=1, end=30)
tool("xsi_set", target="PlayControl.Current", value=1)
# a held Parameter keeps the value of the frame it was fetched at: fetch it again on each frame
code = chr(10).join([
    "out = []",
    "for f in (1, 30, 1):",
    "    Application.SetValue('PlayControl.Current', f)",
    "    out.append(Application.Dictionary.GetObject('mcpdrop').Kinematics.Local.Parameters('posy').Value)",
    "Application.LogMessage('BAKE %.2f %.2f %.2f' % tuple(out))"])
words = tool("xsi_run", code=code)[1].split("BAKE ")[-1].split()
check(d1.get("baked") == ["mcpdrop"] and abs(float(words[0]) - 12) < 0.1 and float(words[1]) < 6 and abs(float(words[2]) - 12) < 0.1, "xsi_rigid bakes the motion to keys", t + str(words))
d1, t = js("xsi_rigid", action="list")
check([b["object"] for b in d1.get("bodies", [])] == ["mcpfloor"], "xsi_rigid baked bodies stop being rigid bodies", t)
tool("xsi_scene_file", op="new")

tool("xsi_create", type="Grid", name="mcpcloth")
tool("xsi_run", code="Application.SetValue('mcpcloth.polymsh.geom.subdivu', 12); Application.SetValue('mcpcloth.polymsh.geom.subdivv', 12)")
tool("xsi_transform", target="mcpcloth", position=[0, 6, 0])
tool("xsi_create", type="Sphere", name="mcpball")
d1, t = js("xsi_cloth", action="create", object="mcpcloth", colliders=["mcpball"])
check(d1.get("collisions") and any(p["type"] == "syGravity" for p in d1.get("parts", [])), "xsi_cloth makes a cloth with gravity and a collider", t)
d1, t = js("xsi_cloth", action="simulate", object="mcpcloth", start=1, end=45)
last = d1.get("samples", [{}])[-1]
check(3.4 < last.get("highest", 0) < 4.4 and last.get("lowest", 9) < last.get("highest", 0), "xsi_cloth drapes over the sphere without passing through", t)
tool("xsi_set", target="PlayControl.Current", value=1)
d1, t = js("xsi_cloth", action="nail", object="mcpcloth", points=[0, 12])
d2, t2 = js("xsi_cloth", action="simulate", object="mcpcloth", start=1, end=30)
check(d1.get("handle") and abs(d2["samples"][-1]["highest"] - 6) < 0.3, "xsi_cloth nails hold their points", t + t2)
tool("xsi_set", target="PlayControl.Current", value=1)
d1, t = js("xsi_cloth", action="force", object="mcpcloth", type="wind")
d2, t2 = js("xsi_cloth", action="set", object="mcpcloth", parameters={"BendStiffness": 0.002})
check(d1.get("force") and abs(d2.get("parameters", {}).get("BendStiffness", 0) - 0.002) < 1e-6, "xsi_cloth adds wind and changes properties", t + t2)
d1, t = js("xsi_cloth", action="floor", object="mcpcloth", height=-1)
check(d1.get("handle"), "xsi_cloth adds a floor", t)
d1, t = js("xsi_cloth", action="remove", object="mcpcloth")
d2, t2 = js("xsi_cloth", action="list")
check(d1.get("removed") == "mcpcloth" and d2.get("cloths") == [], "xsi_cloth removes a cloth and its helpers", t + t2)
tool("xsi_scene_file", op="new")

tool("xsi_create", type="Sphere", name="mcphead")
d1, t = js("xsi_hair", action="add", object="mcphead", count=2000, length=2, color=[0.4, 0.2, 0.05])
check(d1.get("hairs") == 2000 and abs(d1.get("length", 0) - 2) < 0.05, "xsi_hair adds hair of a given length", t)
d2, t2 = js("xsi_hair", action="set", object="mcphead", length=1, thickness=2)
check(abs(d2.get("length", 0) - 1) < 0.05 and d2.get("thickness") == 2, "xsi_hair changes length and thickness", t2)
before = d2.get("guide_mean_y", 0)
d1, t = js("xsi_hair", action="comb", object="mcphead", direction=[0, -4, 0])
check(d1.get("guide_mean_y", 0) < before - 0.1, "xsi_hair combs", t)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Sphere", name="mcphead")
d1, t = js("xsi_hair", action="add", object="mcphead", length=2)
d2, t2 = js("xsi_hair", action="dynamics", object="mcphead", stiffness=0.05)
d3, t3 = js("xsi_hair", action="simulate", object="mcphead", start=1, end=30)
check(d2.get("force") and d3.get("guide_mean_y", 0) < d1.get("guide_mean_y", 0) - 0.05, "xsi_hair dynamics: gravity pulls the hair down", t2 + t3)
d1, t = js("xsi_hair", action="delete", object="mcphead")
d2, t2 = js("xsi_hair", action="list")
check(d1.get("deleted") and d2.get("hairs") == [], "xsi_hair deletes", t + t2)
tool("xsi_scene_file", op="new")
tool("xsi_create", type="Sphere", name="mcpbuild")
d1, t = js("xsi_ice", action="build", target="mcpbuild", name="mcpbuildcloud",
           nodes={"gp": {"preset": "GetDataNode", "reference": "self.PointPosition"}, "add": "AddNode", "shp": {"preset": "ShapeNode", "values": {"value": 4}}},
           connect=[["add.value1", "gp"], ["add.value2", [0, 2, 0]]],
           set=[{"attribute": "self.PointPosition", "value": "add"}, {"attribute": "self.Shape", "value": "shp.result"}, {"attribute": "self.Size", "value": 0.5}])
check(d1.get("tree", "").startswith("mcpbuildcloud") and "add" in d1.get("nodes", {}), "xsi_ice build makes a cloud with constants and writers in one call", t)
d2, t2 = js("xsi_ice", action="inspect", target="mcpbuildcloud", frames=[2, 5], attributes=["PointPosition", "Size"], limit=2)
fr = d2.get("frames", [])
check(len(fr) == 2 and fr[0]["points"] > 0 and fr[1]["attributes"]["Size"].get("max") == 0.5 and fr[1]["attributes"]["PointPosition"]["maxy"] > fr[0]["attributes"]["PointPosition"]["maxy"],
      "xsi_ice inspect steps in order and reads fresh values", t2)
tool("xsi_scene_file", op="new")
server.stdin.close()
print("xsi mcp smoke: %s" % ("OK" if not failures else "%d FAILED" % failures))
sys.exit(1 if failures else 0)

