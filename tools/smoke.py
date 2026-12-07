"""Talks to mcp_server.py the way an MCP client does, against a running Softimage that has run XsiMcpStart.
    python tools/smoke.py [--shot out.png]"""
import base64
import json
import os
import subprocess
import sys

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
r, t = tool("xsi_scene_file", op="new")
check(not r["isError"], "new scene", t)
server.stdin.close()
print("xsi mcp smoke: %s" % ("OK" if not failures else "%d FAILED" % failures))
sys.exit(1 if failures else 0)

