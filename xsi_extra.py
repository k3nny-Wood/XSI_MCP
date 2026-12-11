# More tools for the XsiMcp server: materials, lights, cameras, views, rendering, curves and surfaces, components and clusters,
# animation, constraints, groups, chains, symmetry, search, undo.  Each tool is a snippet of Python 2.7 that runs inside Softimage
# (ARGS is defined by the server); mcp_server.py adds TOOLS to its list and looks the snippets up in SNIPPETS.
import json

import xsi_anim
import xsi_icefx
import xsi_mix
import xsi_rig
import xsi_scene
import xsi_sim
import xsi_stack

COMMON = r'''
import win32com.client
K = win32com.client.constants
def find(name):
    o = Application.Dictionary.GetObject(name, False)
    if o is None:
        raise Exception("no object named " + str(name))
    return o
def names(x):
    if x is None:
        return []
    return list(x) if isinstance(x, (list, tuple)) else [x]
def undo_begin(label):
    try:
        Application.BeginUndo(label)
    except Exception:
        pass
def undo_end():
    try:
        Application.EndUndo()
    except Exception:
        pass
'''

UNDO = r'''
n = int(ARGS.get("count", 1))
if ARGS.get("action", "undo") == "redo":
    Application.Redo(n)
else:
    Application.Undo(n)
print("%s x%d done" % (ARGS.get("action", "undo"), n))
'''

MATERIAL = r'''
action = ARGS.get("action", "create")
objs = names(ARGS.get("objects"))
lib = Application.ActiveProject.ActiveScene.ActiveMaterialLibrary
def get_mat(name):
    m = Application.Dictionary.GetObject(name, False)
    if m is None:
        m = Application.Dictionary.GetObject("Sources.Materials.DefaultLib." + name, False)
    if m is None:
        raise Exception("no material " + name)
    return m
def paint(mat, a):
    sh = mat.Shaders(0)
    def rgb(par, col):
        p = sh.Parameters(par)
        for k, v in zip(("red", "green", "blue"), col):
            p.Parameters(k).Value = float(v)
    if a.get("color"):
        rgb("diffuse", a["color"])
        if "ambient" not in a:
            rgb("ambient", [x * 0.3 for x in a["color"]])
    if a.get("ambient"):
        rgb("ambient", a["ambient"])
    if a.get("specular"):
        rgb("specular", a["specular"])
    for key, par in (("shininess", "shiny"), ("reflectivity", "reflectivity"), ("transparency", "transparency")):
        if key in a:
            sh.Parameters(par).Value = float(a[key])
undo_begin("MCP material")
try:
    if action == "create":
        mat = lib.CreateMaterial(ARGS.get("shader", "Phong"), ARGS.get("name", "Material"))
        paint(mat, ARGS)
    else:
        mat = get_mat(ARGS["name"])
        if action == "set":
            paint(mat, ARGS)
    if ARGS.get("texture"):   # an image file used as the diffuse colour
        clip = Application.CreateImageClip2(ARGS["texture"], ARGS.get("clip_name", mat.Name + "_clip"))
        tex = Application.CreateShaderFromProgID("Softimage.txt2d-image-explicit.1", mat, mat.Name + "_tex")
        tex = Application.Dictionary.GetObject(str(tex))
        tex.Parameters("tex").Connect(Application.Dictionary.GetObject(str(clip)))
        mat.Shaders(0).Parameters("diffuse").Connect(tex)
    if objs and action in ("create", "assign", "set"):
        Application.SIAssignMaterial(",".join(objs), mat.FullName)
finally:
    undo_end()
result = {"material": mat.FullName, "assigned": objs}
'''

LIGHT = r'''
kind = {"point": "Point", "spot": "Spot", "infinite": "Infinite", "sun": "Infinite"}[ARGS.get("type", "point").lower()]
undo_begin("MCP light")
try:
    r = Application.GetPrim(kind, ARGS.get("name", kind + "Light"))
    o = Application.Dictionary.GetObject(str(r))
    if ARGS.get("position"):
        for n, v in zip(("posx", "posy", "posz"), ARGS["position"]):
            o.Kinematics.Local.Parameters(n).Value = v
    if ARGS.get("rotation"):
        for n, v in zip(("rotx", "roty", "rotz"), ARGS["rotation"]):
            o.Kinematics.Local.Parameters(n).Value = v
    if ARGS.get("look_at"):   # aim the light at an object
        Application.ApplyCns("Direction", o.FullName, ARGS["look_at"])
    lp = o.ActivePrimitive
    if ARGS.get("color"):
        for k, v in zip(("LightEnergyR", "LightEnergyG", "LightEnergyB"), ARGS["color"]):
            lp.Parameters(k).Value = v
    if "intensity" in ARGS:
        lp.Parameters("LightEnergyIntens").Value = ARGS["intensity"]
    if "cone" in ARGS:
        lp.Parameters("LightCone").Value = ARGS["cone"]
finally:
    undo_end()
result = o.FullName
'''

CAMERA = r'''
action = ARGS.get("action", "create")
undo_begin("MCP camera")
try:
    if action == "create":
        o = Application.Dictionary.GetObject(str(Application.GetPrim("Camera", ARGS.get("name", "Camera"))))
    else:
        o = find(ARGS["name"])
    if ARGS.get("position"):
        for n, v in zip(("posx", "posy", "posz"), ARGS["position"]):
            o.Kinematics.Local.Parameters(n).Value = v
    if ARGS.get("look_at"):
        Application.ApplyCns("Direction", o.FullName, ARGS["look_at"])
    cp = Application.Dictionary.GetObject(o.FullName + ".camera")
    if ARGS.get("fov"):
        cp.Parameters("fov").Value = ARGS["fov"]
    if ARGS.get("near"):
        cp.Parameters("near").Value = ARGS["near"]
    if ARGS.get("far"):
        cp.Parameters("far").Value = ARGS["far"]
    if ARGS.get("use_in_viewport", True) and action in ("create", "use"):
        Application.SetViewCamera(o.FullName, -1) if False else Application.SetViewCamera(o.FullName)
finally:
    undo_end()
result = o.FullName
'''

VIEW = r'''
what = ARGS.get("action", "frame_all")
if what == "frame_all":
    Application.FrameAll()
elif what == "frame_selection":
    Application.FrameSelection()
elif what == "display":
    Application.SetDisplayMode(ARGS.get("camera", "Camera"), ARGS.get("mode", "Shaded"))
elif what == "camera":
    Application.SetViewCamera(ARGS["name"])
print("ok " + what)
'''

RENDER = r'''
import os, time
path = ARGS.get("path") or os.path.join(os.environ.get("TEMP", "."), "xsimcp_render")
path = os.path.normpath(os.path.abspath(path))
if os.path.splitext(path)[1].lower() in (".png", ".jpg", ".bmp", ".tif", ".tga", ".exr"):
    path = os.path.splitext(path)[0]
folder, base = os.path.split(path)
if not os.path.isdir(folder):
    os.makedirs(folder)
pas = Application.Dictionary.GetObject("Passes.Default_Pass")
if ARGS.get("pass"):
    pas = find(ARGS["pass"] if "." in ARGS["pass"] else "Passes." + ARGS["pass"])
main = Application.Dictionary.GetObject(pas.FullName + ".Main")
frame = ARGS.get("frame")
frame = int(round(float(Application.GetValue("PlayControl.Current") if frame is None else frame)))
saved = []
def put(obj, name, value):
    p = obj.Parameters(name)
    saved.append((p, p.Value))
    p.Value = value
started = time.time()
try:
    if ARGS.get("width") or ARGS.get("height"):
        # the pass only has its own size when it overrides the scene's image format
        w, h = pas.Parameters("ImageWidth").Value, pas.Parameters("ImageHeight").Value
        if not pas.Parameters("ImageFormatOverride").Value:
            scene_format = Application.ActiveProject.ActiveScene.PassContainer.Properties("Scene Render Options")
            if scene_format is not None:
                w, h = scene_format.Parameters("ImageWidth").Value, scene_format.Parameters("ImageHeight").Value
        new_w, new_h = ARGS.get("width"), ARGS.get("height")
        new_w = int(new_w or round(new_h * float(w) / h))
        new_h = int(new_h or round(new_w * float(h) / w))
        put(pas, "ImageFormatOverride", True)
        put(pas, "ImageLockAspectRatio", False)
        put(pas, "ImageWidth", new_w)
        put(pas, "ImageHeight", new_h)
        put(pas, "ImageAspectRatio", float(new_w) * pas.Parameters("ImagePixelRatio").Value / new_h)
    if ARGS.get("camera"):
        put(pas, "Camera", ARGS["camera"])
    put(main, "Filename", path)
    put(main, "Format", ARGS.get("format", "png"))
    if ARGS.get("end") is not None:
        # a range, rendered in order from `start` (default 1): ICE simulations only come out right when every frame is stepped from the first
        first = int(round(float(ARGS.get("start", 1))))
        last = int(round(float(ARGS["end"])))
        if last < first:
            raise Exception("end must not be before start")
        Application.RenderPasses(pas.FullName, first, last, max(1, int(ARGS.get("step", 1))))
        frame = last
    else:
        Application.RenderPasses(pas.FullName, frame, frame, 1)
finally:
    for p, v in reversed(saved):
        try:
            p.Value = v
        except Exception:
            pass
# Softimage's ResolvedFilename does not follow the frame that was rendered, so look for what was written
written = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().startswith(base.lower() + ".")]
written = [f for f in written if os.path.getmtime(f) >= started - 2]
if not written:
    raise Exception("the render finished but wrote no file at " + path + ".* (see the script log)")
def frame_of(f):
    digits = [t for t in os.path.splitext(f)[0].split(".") if t.isdigit()]
    return int(digits[-1]) if digits else -1
written.sort(key=lambda f: (frame_of(f), os.path.getmtime(f)))
result = {"file": written[-1], "frame": frame, "pass": pas.FullName}
if ARGS.get("end") is not None:
    result["files"] = written
    result["note"] = "the image returned is the last frame; the frames before it are the files listed"

'''

CURVE = r'''
action = ARGS.get("action", "create")
undo_begin("MCP curve")
try:
    if action == "create":   # from points (list of [x,y,z]) or a primitive (Circle, Square, Arc, Spiral...)
        if ARGS.get("points"):
            pts = ARGS["points"]
            cols = [[float(p[i]) for p in pts] + [] for i in range(3)] + [[1.0] * len(pts)]
            o = Application.GetPrim("Circle") if False else Application.ActiveSceneRoot.AddNurbsCurve(tuple(tuple(c) for c in cols), None, bool(ARGS.get("closed", False)), int(ARGS.get("degree", 3)),
                                                                                         K.siUniformParameterization, K.siSINurbs, ARGS.get("name", "Curve"))
            res = o.FullName
        else:
            res = str(Application.CreatePrim(ARGS.get("shape", "Circle"), "NurbsCurve", ARGS.get("name", "Curve")))
    elif action == "revolve":   # revolves around world Y at the origin; angle in degrees
        c = find(ARGS["curve"])
        r = Application.ApplyGenOp("Revolution", "", c.FullName, 3, "siPersistentOperation")
        op = Application.Dictionary.GetObject(str(r))
        if ARGS.get("angle"):
            op.Parameters("ang").Value = ARGS["angle"]
        if ARGS.get("subdivisions"):
            op.Parameters("subdivu").Value = ARGS["subdivisions"]
        res = str(r)
    elif action == "extrude":
        r = Application.ApplyGenOp("Extrusion", "", ",".join(names(ARGS["curve"])) , 3, "siPersistentOperation")
        res = str(r)
    elif action == "loft":
        r = Application.ApplyGenOp("Loft", "", ",".join(names(ARGS["curves"])), 3, "siPersistentOperation")
        res = str(r)
    else:
        raise Exception("unknown action " + action)
finally:
    undo_end()
result = res
'''

COMPONENTS = r'''
o = find(ARGS["target"])
key = {"polygon": "poly", "poly": "poly", "edge": "edge", "point": "pnt", "vertex": "pnt"}[ARGS.get("type", "polygon")]
idx = ARGS.get("indices", "all")
spec = "%s.%s[%s]" % (o.FullName, key, "*" if idx in ("all", "*") else ",".join(str(int(i)) for i in idx))
action = ARGS.get("action", "select")
if action in ("select", "cluster"):
    Application.SelectGeometryComponents(spec)
if action == "cluster":
    cl = Application.CreateCluster(spec)
    if ARGS.get("name"):
        Application.Dictionary.GetObject(str(cl)).Name = ARGS["name"]
    result = str(cl)
elif action == "select":
    result = "selected " + spec
elif action == "clusters":
    g = o.ActivePrimitive.Geometry
    result = [{"name": c.Name, "type": c.Type, "elements": c.Elements.Count} for c in g.Clusters]
'''

ANIMATE = r'''
action = ARGS.get("action", "key")
target = ARGS.get("target")
if action == "frame":
    Application.SetValue("PlayControl.Current", float(ARGS["frame"]))
    result = Application.GetValue("PlayControl.Current")
elif action == "range":
    for k, p in (("start", "In"), ("end", "Out")):
        if k in ARGS:
            Application.SetValue("PlayControl." + p, float(ARGS[k]))
    result = [Application.GetValue("PlayControl.In"), Application.GetValue("PlayControl.Out")]
else:
    undo_begin("MCP animate")
    try:
        params = names(target)
        out = []
        for p in params:
            if action == "key":
                if "value" in ARGS:
                    Application.SetValue(p, ARGS["value"], ARGS["frame"])   # value at that time, then store a key
                Application.SaveKey(p, ARGS["frame"])
            elif action == "remove":
                Application.RemoveKey(p, ARGS["frame"])
            elif action == "list":
                fc = Application.Dictionary.GetObject(p).Source
                out.append({"param": p, "keys": [[k.Time, k.Value] for k in fc.Keys] if hasattr(fc, "Keys") else "not animated"})
        result = out or "ok"
    finally:
        undo_end()
'''

CONSTRAIN = r'''
undo_begin("MCP constrain")
try:
    r = Application.ApplyCns(ARGS.get("type", "Position"), ARGS["object"], ARGS["to"], bool(ARGS.get("compensation", False)))
finally:
    undo_end()
result = str(r)
'''

GROUP = r'''
action = ARGS.get("action", "create")
if action == "create":
    result = str(Application.CreateGroup(ARGS.get("name", "Group"), ",".join(names(ARGS.get("members")))))
elif action == "add":
    Application.AddToGroup(ARGS["name"], ",".join(names(ARGS["members"])))
    result = "added"
else:
    g = find(ARGS["name"])
    result = [m.FullName for m in g.Members]
'''

CHAIN = r'''
pts = ARGS["points"]   # [[x,y,z], ...] joint positions, at least 2
undo_begin("MCP chain")
try:
    V = XSIMath.CreateVector3
    root = Application.ActiveSceneRoot.Add3DChain(V(*pts[0]), V(*pts[1]), V(*ARGS.get("plane", [0, 0, 1])) if False else None) if False else Application.ActiveSceneRoot.Add3DChain(V(*pts[0]), V(*pts[1]))
    for p in pts[2:]:
        root.AddBone(V(*p))
    if ARGS.get("name"):
        root.Name = ARGS["name"]
finally:
    undo_end()
result = {"root": root.FullName, "bones": root.Bones.Count}
'''

SYMMETRY = r'''
a = ARGS.get("axis", "x").lower()
n = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[a]
undo_begin("MCP symmetry")
try:
    r = Application.DuplicateSymmetry(ARGS["target"], True, False, n[0], n[1], n[2], float(ARGS.get("offset", 0.0)))
finally:
    undo_end()
result = str(r)
'''

FIND = r'''
import fnmatch
pat = ARGS.get("pattern", "*")
kind = (ARGS.get("type") or "").lower()
limit = int(ARGS.get("limit", 200))
out = []
def walk(o):
    for c in o.Children:
        yield c
        for d in walk(c):
            yield d
for o in walk(Application.ActiveSceneRoot):
    if fnmatch.fnmatch(o.Name.lower(), pat.lower()) and (not kind or kind in str(o.Type).lower()):
        out.append("%s  [%s]" % (o.FullName, o.Type))
        if len(out) >= limit:
            break
print(chr(10).join(out) or "nothing found")
'''

COMMAND_INFO = r'''
q = ARGS["query"].lower()
hits = []
for x in Application.Commands:
    if q in x.ScriptingName.lower() or q in x.Name.lower():
        hits.append(x)
hits = hits[:int(ARGS.get("limit", 25))]
for x in hits:
    args = ", ".join("%s=%s" % (a.Name, "?" if a.Value is None else str(a.Value)[:20]) for a in x.Arguments)
    print("%s(%s)" % (x.ScriptingName, args))
if not hits:
    print("no command matches " + q)
'''

PROJECT = r'''
sc = Application.ActiveProject.ActiveScene
result = {"scene": sc.Name, "project": Application.ActiveProject.Path, "frame": Application.GetValue("PlayControl.Current"),
          "range": [Application.GetValue("PlayControl.In"), Application.GetValue("PlayControl.Out")],
          "selection": [s.FullName for s in Application.Selection][:50], "objects": sc.Root.Children.Count,
          "materials": [m.Name for m in sc.ActiveMaterialLibrary.Items][:100]}
'''

ICE = r'''
import fnmatch
action = ARGS.get("action", "info")
root = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds")
def compound_path(c):
    if os.path.isfile(c):
        return c
    q = c.lower().replace(".xsicompound", "")
    best = None
    for d, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".xsicompound"):
                base = f[:-12].lower()
                full = os.path.join(d, f)
                if base == q or os.path.relpath(full, root).lower().replace(os.sep, "/") in (q, q + ".xsicompound"):
                    if best is None or len(base) < len(os.path.basename(best)):   # shortest file name = unversioned one
                        best = full
    if best is None:
        raise Exception("no compound named " + c + " (use action list)")
    return best
def ice_ops(o):
    out = []
    for op in o.ActivePrimitive.ConstructionHistory:
        if "ice" in str(op.Type).lower() or str(op.Type) == "ICETree" or op.Name.startswith(("Emit", "Turb")) or True:
            out.append(op)
    return out
if action == "list":
    q = (ARGS.get("query") or "").lower()
    found = []
    for d, _, files in os.walk(root):
        for f in sorted(files):
            if f.lower().endswith(".xsicompound") and q in os.path.join(d, f).lower():
                found.append(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")[:-12])
    limit = int(ARGS.get("limit", 60))
    print(chr(10).join(found[:limit]) or "no compounds match")
    if len(found) > limit:
        print("(%d more: narrow the query)" % (len(found) - limit))
elif action == "apply":   # a compound (modifier, deformer, setter...) on the target's ICE tree
    undo_begin("MCP ice")
    try:
        r = Application.ApplyICEOp(compound_path(ARGS["compound"]), ARGS["target"], "", 0)
    finally:
        undo_end()
    result = str(r)
elif action == "particles":   # a new point cloud driven by an emitter compound (default Emit from Surface) from the target
    undo_begin("MCP ice")
    try:
        r = Application.GeneratePointCloudWithICETerminal(compound_path(ARGS.get("compound", "Emit from Surface")), ARGS["target"], 0)
        op = str(r)
        node = op + "." + op.split(".")[-1]
        port = None
        for p in Application.Dictionary.GetObject(node).InputPorts:   # the emitter-object input is not connected by the command
            if p.Name.lower().startswith("emitter"):
                port = p.Name
                break
        if port:
            gd = Application.AddICENode("GetDataNode", op)
            Application.SetValue(str(gd) + ".reference", Application.Dictionary.GetObject(ARGS["target"]).FullName)
            Application.ConnectICENodes(node + "." + port, str(gd) + ".value")
    finally:
        undo_end()
    result = {"operator": op, "cloud": op.split(".")[0], "note": "step frames from the start (frame 1, 2, 3...) to simulate; points appear as the emitter runs"}
elif action == "bind":   # connect an object to an input port of a compound: operator (full name), port (name), object
    undo_begin("MCP ice")
    try:
        op = ARGS["operator"]
        node = op + "." + op.split(".")[-1]
        gd = Application.AddICENode("GetDataNode", op)
        Application.SetValue(str(gd) + ".reference", Application.Dictionary.GetObject(ARGS["object"]).FullName)
        Application.ConnectICENodes(node + "." + ARGS["port"], str(gd) + ".value")
    finally:
        undo_end()
    result = "connected " + ARGS["object"] + " to " + ARGS["port"]
elif action == "add":   # another compound on a point cloud / object that already has a tree
    undo_begin("MCP ice")
    try:
        r = Application.ApplyICEOp(compound_path(ARGS["compound"]), ARGS["target"], ARGS.get("input", ""), 0)
    finally:
        undo_end()
    result = str(r)
elif action == "info":
    o = find(ARGS["target"])
    out = []
    for t in o.ActivePrimitive.NestedObjects:
        if str(t.Type) == "ICETree":
            nodes = []
            for node in t.Nodes:
                nodes.append({"node": node.FullName, "name": node.Name, "params": [p.ScriptName + " = " + str(p.Value)[:40] for p in node.Parameters][:12]})
            out.append({"tree": t.FullName, "nodes": nodes})
    result = out
elif action == "params":   # every parameter of the compounds on the target (what xsi_set can change)
    o = find(ARGS["target"])
    out = []
    for op in o.ActivePrimitive.ConstructionHistory:
        try:
            for p in op.Parameters:
                out.append(p.FullName + " = " + str(p.Value)[:40])
        except Exception:
            pass
    result = out[:int(ARGS.get("limit", 100))]
elif action == "remove":
    Application.DeleteObj(ARGS["operator"])
    result = "removed " + ARGS["operator"]
elif action == "node":   # a single ICE node by preset name (e.g. TurbulenceNode, AddNode) in the target's tree
    tree = ARGS["tree"]
    result = str(Application.AddICENode(ARGS["preset"], tree))
elif action == "connect":   # input_port <- output_port, full port names
    Application.ConnectICENodes(ARGS["input_port"], ARGS["output_port"])
    result = "connected"
elif action == "get_data":   # a Get Data node reading an attribute (self.PointPosition, sph.PointPosition...); returns its output port
    gd = Application.AddICENode("GetDataNode", ARGS["tree"])
    Application.SetValue(str(gd) + ".reference", ARGS["attribute"])
    result = {"node": str(gd), "output_port": str(gd) + ".value"}
elif action == "set_data":   # writes the value from output_port into an attribute, and hooks the writer to the tree
    tr = Application.Dictionary.GetObject(ARGS["tree"])
    f = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds", "Set Data.xsicompound")
    undo_begin("MCP ice")
    try:
        node = str(Application.AddICECompoundNode(f, tr.FullName))
        Application.SetValue(node + ".Reference", ARGS["attribute"])
        Application.ConnectICENodes(node + ".Value", ARGS["output_port"])
        free = None
        for p in tr.InputPorts:
            if not p.IsConnected:
                free = p.FullName
                break
        if free is None:   # every port is taken: add one to the tree's root
            free = str(Application.AddPortToICENode(tr.InputPorts(tr.InputPorts.Count - 1).FullName, 1))
        Application.ConnectICENodes(free, node + ".Execute")
    finally:
        undo_end()
    result = node
elif action == "graph":   # the whole tree: nodes, their ports, what feeds each connected input
    tr = Application.Dictionary.GetObject(ARGS["tree"])
    out = []
    for n in tr.Nodes:
        ports = []
        for p in n.InputPorts:
            e = {"port": p.Name}
            if p.IsConnected:
                try:
                    e["from"] = [str(x) for x in p.ConnectedPorts]
                except Exception:
                    e["from"] = "connected"
            ports.append(e)
        out.append({"node": n.FullName, "kind": n.Name, "inputs": ports, "outputs": [p.Name for p in n.OutputPorts]})
    result = {"tree": tr.FullName, "root_ports": [{"port": p.Name, "from": [str(x) for x in p.ConnectedPorts] if p.IsConnected else None} for p in tr.InputPorts], "nodes": out}
elif action == "disconnect":
    Application.DisconnectICENodePort(ARGS["port"])
    result = "disconnected " + ARGS["port"]
elif action == "add_port":   # another port on a node (array / group nodes, the tree root)
    result = str(Application.AddPortToICENode(ARGS["port"], int(ARGS.get("location", 1))))
elif action == "remove_port":
    Application.RemovePortFromICENode(ARGS["port"])
    result = "removed " + ARGS["port"]
elif action == "delete_node":
    Application.DeleteObj(ARGS["node"])
    result = "deleted " + ARGS["node"]
elif action == "clean":   # remove nodes nothing is connected to
    Application.CleanDisconnectedICENodes(ARGS["tree"])
    result = "cleaned"
elif action == "mute":
    Application.SetValue(ARGS["operator"] + ".mute", bool(ARGS.get("on", True)))   # operators (compounds applied with apply / add); plain nodes have no mute
    result = "ok"
elif action == "comment":
    result = str(Application.CreateICENodeComment(ARGS["tree"]))
elif action == "compound_create":   # wrap nodes (names) in a new compound
    undo_begin("MCP ice")
    try:
        result = str(Application.CreateICECompoundNode(",".join(names(ARGS["nodes"])), ARGS.get("name", "Compound")))
    finally:
        undo_end()
elif action == "compound_add":   # an installed or exported compound as a node in a tree (compound name or path)
    result = str(Application.AddICECompoundNode(compound_path(ARGS["compound"]), ARGS["tree"]))
elif action == "explode":
    Application.ExplodeICECompoundNode(ARGS["compound"])
    result = "exploded " + ARGS["compound"]
elif action == "compound_props":   # name, category, tasks, author, description of a compound
    Application.EditICECompoundProperties(ARGS["compound"], ARGS.get("name", ""), ARGS.get("category", ""), ARGS.get("tasks", ""), ARGS.get("author", ""), ARGS.get("description", ""))
    result = "ok"
elif action == "compound_export":   # saves the compound as .xsicompound in an existing directory
    d = ARGS["directory"].replace("/", chr(92))
    if not os.path.isdir(d):
        os.makedirs(d)
    result = str(Application.ExportICECompoundNode(ARGS["compound"], "", d, ARGS.get("name", ""), ARGS.get("version", "1.0"), bool(ARGS.get("private", False))))
elif action == "expose":   # expose a node parameter on its compound as a port
    result = str(Application.AddExposedParamToICECompoundNode(ARGS["parameter"], ARGS["compound"], None, ARGS.get("name", "")))
elif action == "attribute":   # custom (static) attributes: add / remove / rename / always_evaluated / list
    o = ARGS["target"]
    TYPES = {"bool": 1, "integer": 2, "scalar": 4, "vector2": 8, "vector3": 16, "vector4": 32, "quaternion": 64, "matrix44": 128, "color": 512, "location": 2048, "rotation": 16384, "shape": 32768}
    CONTEXT = {"singleton": 1, "point": 2, "edge": 4, "polygon": 8, "component": 2}
    op = ARGS.get("operation", "list")
    def num(table, v, default):
        return table.get(str(v).lower(), v if isinstance(v, int) else default) if v is not None else default
    if op == "add":
        Application.AddStaticICEAttribute(o, ARGS["name"], num(TYPES, ARGS.get("type"), 4), num(CONTEXT, ARGS.get("context"), 2), 2 if ARGS.get("array") else 1)
        result = "added " + ARGS["name"]
    elif op == "remove":
        Application.RemoveStaticICEAttribute(o, ARGS["name"])
        result = "removed"
    elif op == "rename":
        Application.RenameStaticICEAttribute(o, ARGS["name"], ARGS["new_name"])
        result = "renamed"
    elif op == "always_evaluated":
        Application.ToggleICEAttributeAlwaysEvaluated(o, ARGS["name"])
        result = "toggled"
    else:
        q = (ARGS.get("query") or "").lower()
        inv = dict((v, k) for k, v in TYPES.items())
        cx = {1: "singleton", 2: "point", 4: "edge", 8: "polygon", 16: "point/polygon corner", 32: "subset"}
        result = [{"name": a.Name, "type": inv.get(a.DataType, a.DataType), "context": cx.get(a.ContextType, a.ContextType), "array": a.StructureType == 2}
                  for a in find(o).ActivePrimitive.ICEAttributes if q in a.Name.lower() and (ARGS.get("all") or not a.Name.startswith("__"))][:int(ARGS.get("limit", 120))]
elif action == "sim_state":   # store (frame) or clear the initial state of a simulated cloud
    if ARGS.get("clear"):
        Application.RemoveICESimInitState(ARGS["target"])
    else:
        Application.SetICESimInitState(ARGS["target"], float(ARGS.get("frame", 1)))
    result = "ok"
elif action == "transfer":   # move an ICE operator onto another object
    Application.TransferICETree(ARGS["operator"], ARGS["to"], int(ARGS.get("mode", 0)), bool(ARGS.get("branch", False)))
    result = "ok"
elif action == "promote":   # turn the tree's branch into its own operator
    result = str(Application.PromoteICETree(ARGS["operator"]))
elif action == "simulate":   # step the frames (default 1..end) so a simulation runs; reports the point count per step
    o = find(ARGS["target"])
    a, b = int(ARGS.get("start", 1)), int(ARGS.get("end", 20))
    counts = []
    Application.SetValue("PlayControl.Current", a)
    for f in range(a, b + 1):
        Application.SetValue("PlayControl.Current", f)
        counts.append(o.ActivePrimitive.Geometry.Points.Count)
    result = {"frames": [a, b], "points_per_frame": counts}
elif action == "read":   # the values of an ICE attribute (first `limit`)
    o = find(ARGS["target"])
    at = o.ActivePrimitive.ICEAttributes.GetItem(ARGS["attribute"])
    data = at.DataArray
    limit = int(ARGS.get("limit", 20))
    vals = []
    for v in list(data)[:limit]:
        try:
            if hasattr(v, "X"):
                vals.append([round(v.X, 4), round(v.Y, 4), round(v.Z, 4)] + ([round(v.W, 4)] if hasattr(v, "W") else []))
            elif hasattr(v, "Red"):
                vals.append([round(v.Red, 4), round(v.Green, 4), round(v.Blue, 4), round(v.Alpha, 4)])
            else:
                vals.append(round(v, 4) if isinstance(v, float) else v)
        except Exception:
            vals.append(str(v))
    result = {"attribute": at.Name, "count": len(data), "values": vals}
elif action == "build":   # a whole ICE graph in one call: nodes, connections, constants and attribute writers (see the tool description)
    undo_begin("MCP ice build")
    try:
        made = {}
        log = []
        factory = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds")
        tree = ARGS.get("tree")
        if not tree:   # no tree given: a new point cloud from an emitter compound on `target` (default Emit from Surface)
            comp = ARGS.get("emitter") or "Emit from Surface"
            had = [x.FullName for x in Application.ActiveSceneRoot.FindChildren("*", "pointcloud")]
            tree = str(Application.GeneratePointCloudWithICETerminal(compound_path(comp), find(ARGS["target"]).FullName, 0))
            emit = tree + "." + tree.split(".")[-1]
            for p in Application.Dictionary.GetObject(emit).InputPorts:   # the command leaves the emitter object unconnected
                if p.Name.lower().startswith(("emitter", "geometry")) and not p.IsConnected:
                    gd = str(Application.AddICENode("GetDataNode", tree))
                    Application.SetValue(gd + ".reference", find(ARGS["target"]).FullName)
                    Application.ConnectICENodes(emit + "." + p.Name, gd + ".value")
                    break
            cloud = [x for x in Application.ActiveSceneRoot.FindChildren("*", "pointcloud") if x.FullName not in had][0]
            if ARGS.get("name"):
                old = cloud.Name
                cloud.Name = ARGS["name"]
                tree = cloud.Name + tree[len(old):]
        tr = Application.Dictionary.GetObject(tree)
        emit = tree + "." + tree.split(".")[-1]
        if Application.Dictionary.GetObject(emit, False) is not None:
            made["emit"] = emit
        def port_of(node, name, want):
            o = Application.Dictionary.GetObject(node)
            ports = o.OutputPorts if want == "out" else o.InputPorts
            for p in ports:
                if p.Name.lower() == name.lower():
                    return p.FullName
            raise Exception("%s has no %s port '%s' (it has: %s)" % (node, want == "out" and "output" or "input", name, ", ".join(p.Name for p in ports)))
        def constant(v):
            if isinstance(v, bool):
                n = str(Application.AddICENode("BooleanNode", tree)); Application.SetValue(n + ".value", v)
            elif isinstance(v, int):
                n = str(Application.AddICENode("IntegerNode", tree)); Application.SetValue(n + ".value", v)
            elif isinstance(v, float):
                n = str(Application.AddICENode("ScalarNode", tree)); Application.SetValue(n + ".value", v)
            elif isinstance(v, (list, tuple)) and len(v) == 3:
                n = str(Application.AddICENode("3DVectorNode", tree))
                for ax, x in zip("xyz", v):
                    Application.SetValue(n + ".value_" + ax, float(x))
            elif isinstance(v, (list, tuple)) and len(v) == 4:
                n = str(Application.AddICENode("ColorNode", tree))
                for ch, x in zip(("red", "green", "blue", "alpha"), v):
                    Application.SetValue(n + ".value_" + ch, float(x))
            else:
                raise Exception("cannot make a constant of " + repr(v))
            return Application.Dictionary.GetObject(n).OutputPorts(0).FullName
        def source(ref):   # "id", "id.port", a number, or [x,y,z]
            if not isinstance(ref, basestring):
                return constant(ref)
            nid, _, port = ref.partition(".")
            if nid not in made:
                raise Exception("unknown node id '%s' (defined: %s)" % (nid, ", ".join(sorted(made))))
            if port:
                return port_of(made[nid], port, "out")
            return Application.Dictionary.GetObject(made[nid]).OutputPorts(0).FullName
        def free_port():
            for p in tr.InputPorts:
                if not p.IsConnected:
                    return p.FullName
            return str(Application.AddPortToICENode(tr.InputPorts(tr.InputPorts.Count - 1).FullName, 1))
        for nid, spec in (ARGS.get("nodes") or {}).items():
            if isinstance(spec, basestring):
                spec = {"preset": spec}
            preset = spec["preset"]
            if preset.lower().startswith("compound:"):
                n = str(Application.AddICECompoundNode(compound_path(preset[9:]), tree))
            else:
                n = str(Application.AddICENode(preset, tree))
            made[nid] = n
            if spec.get("reference"):
                Application.SetValue(n + ".reference", spec["reference"])
            log.append(nid + " = " + n)
        for nid, spec in (ARGS.get("nodes") or {}).items():
            if isinstance(spec, basestring):
                continue
            for port, v in (spec.get("values") or {}).items():
                full = port_of(made[nid], port, "in")
                try:
                    Application.SetValue(full, v)
                except Exception:   # a port without a type yet (Add, If, Build Array...) takes no value: feed it a constant node
                    Application.ConnectICENodes(full, constant(v if not isinstance(v, int) or isinstance(v, bool) else float(v)))
        for pair in ARGS.get("connect") or []:
            dest, src = pair[0], pair[1]
            did, _, dport = dest.partition(".")
            if did not in made:
                raise Exception("unknown node id '%s' in connect" % did)
            Application.ConnectICENodes(port_of(made[did], dport, "in"), source(src))
        for w in ARGS.get("set") or []:
            sd = str(Application.AddICECompoundNode(os.path.join(factory, "Set Data.xsicompound"), tree))
            Application.SetValue(sd + ".Reference", w["attribute"])
            Application.ConnectICENodes(sd + ".Value", source(w["value"]))
            Application.ConnectICENodes(free_port(), sd + ".Execute")
            log.append("set " + w["attribute"])
        for pair in ARGS.get("execute") or []:   # compound nodes with an Execute output (Align Particle to Vector...) go on the tree root
            nid = pair if isinstance(pair, basestring) else pair[0]
            Application.ConnectICENodes(free_port(), port_of(made[nid], "Execute", "out"))
        for port, v in (ARGS.get("emitter_values") or {}).items():   # e.g. Rate, Select_Rate_Type, Enable (number, or an id to connect)
            full = port_of(emit, port, "in")
            if isinstance(v, basestring):
                Application.ConnectICENodes(full, source(v))
            else:
                Application.SetValue(full, v)
    finally:
        undo_end()
    result = {"tree": tree, "nodes": made, "log": log}
elif action == "inspect":   # step a simulation from its first frame, in order, and report real values at the frames asked for
    o = find(ARGS["target"])
    frames = sorted(set(int(f) for f in (ARGS.get("frames") or [int(ARGS.get("end", 20))])))
    first = int(ARGS.get("start", 1))
    names = ARGS.get("attributes") or ["PointPosition"]
    limit = int(ARGS.get("limit", 5))
    out = []
    Application.SetValue("PlayControl.Current", first)
    for f in range(first, frames[-1] + 1):
        Application.SetValue("PlayControl.Current", f)
        if f not in frames:
            continue
        o = find(ARGS["target"])   # fresh object: a held geometry keeps the values of the frame it was fetched at
        geo = o.ActivePrimitive.Geometry
        rec = {"frame": f, "points": geo.Points.Count, "attributes": {}}
        for nm in names:
            try:
                data = list(geo.GetICEAttributeFromName(nm).DataArray)
            except Exception as e:
                rec["attributes"][nm] = "unreadable: " + str(e)[:80]
                continue
            info = {"count": len(data)}
            if data and hasattr(data[0], "X"):
                for ax in "XYZ":
                    col = [getattr(v, ax) for v in data]
                    info["min" + ax.lower()], info["max" + ax.lower()] = round(min(col), 4), round(max(col), 4)
                info["first"] = [[round(v.X, 4), round(v.Y, 4), round(v.Z, 4)] for v in data[:limit]]
            elif data and isinstance(data[0], (int, long, float, bool)):
                info["min"], info["max"] = round(min(data), 4), round(max(data), 4)
                info["mean"] = round(sum(data) / float(len(data)), 4)
                info["first"] = [round(v, 4) if isinstance(v, float) else v for v in data[:limit]]
            elif data and hasattr(data[0], "Red"):
                info["first"] = [[round(v.Red, 3), round(v.Green, 3), round(v.Blue, 3), round(v.Alpha, 3)] for v in data[:limit]]
            else:
                info["first"] = [str(v)[:40] for v in data[:limit]]
            rec["attributes"][nm] = info
        out.append(rec)
    result = {"target": o.FullName, "stepped": [first, frames[-1]], "frames": out}
elif action == "plexus":   # a plexus built with ICE: points in a sphere, drifting with turbulence, each joined by strand lines to its nearest neighbours
    NB = int(ARGS.get("neighbors", 4))
    count = int(ARGS.get("points", 60))
    radius = float(ARGS.get("radius", 6.0))
    cutoff = float(ARGS.get("distance", 4.0))
    amp = float(ARGS.get("amplitude", 4.0))
    speed = float(ARGS.get("speed", 0.6))
    nm = ARGS.get("name", "plexus")
    undo_begin("MCP plexus")
    try:
        vol = Application.ActiveSceneRoot.AddGeometry("Sphere", "MeshSurface", nm + "_volume")
        vol.Parameters("radius").Value = radius
        for vp in ("viewvis", "rendvis"):
            try:
                Application.SetValue(vol.FullName + ".visibility." + vp, False)
            except Exception:
                pass
        comp = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds", "Particles", "Emitters", "Generate Points.xsicompound")
        t1 = str(Application.GeneratePointCloudWithICETerminal(comp, vol.FullName, 0))
        cloud = t1.split(".")[0]
        gen = t1 + "." + t1.split(".")[-1]
        g1 = str(Application.AddICENode("GetDataNode", t1))
        Application.SetValue(g1 + ".reference", vol.FullName)
        Application.ConnectICENodes(gen + ".Geometry1", g1 + ".value")
        Application.SetValue(gen + ".Select_Rate_Type", 1)   # a fixed number of points
        Application.SetValue(gen + ".Rate", count)
        # tree 1: drift. position + turbulence(position, time) * amplitude
        def node(tree, preset):
            return str(Application.AddICENode(preset, tree))
        def get(tree, ref):
            n = node(tree, "GetDataNode")
            Application.SetValue(n + ".reference", ref)
            return n
        def free_port(tree):
            tr = Application.Dictionary.GetObject(tree)
            for pt in tr.InputPorts:
                if not pt.IsConnected:
                    return pt.FullName
            return str(Application.AddPortToICENode(tr.InputPorts(tr.InputPorts.Count - 1).FullName, 1))
        def write(tree, attribute, port):
            sd = str(Application.AddICECompoundNode(os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds", "Set Data.xsicompound"), tree))
            Application.SetValue(sd + ".Reference", attribute)
            Application.ConnectICENodes(sd + ".Value", port)
            Application.ConnectICENodes(free_port(tree), sd + ".Execute")
        gp1 = get(t1, "self.PointPosition")
        tb = node(t1, "TurbulenceNode")
        mul = node(t1, "MultiplyByScalarNode")
        add = node(t1, "AddNode")
        Application.ConnectICENodes(tb + ".position", gp1 + ".value")
        Application.ConnectICENodes(mul + ".value", tb + ".result")
        Application.ConnectICENodes(add + ".value1", gp1 + ".value")
        Application.ConnectICENodes(add + ".value2", mul + ".result")
        Application.SetValue(mul + ".factor", amp)
        Application.SetValue(tb + ".timevarying", True)
        Application.SetValue(tb + ".timefrequency", speed)
        write(t1, "self.PointPosition", add + ".result")
        # tree 2 (a later operator, so it sees the moved points): neighbours -> strand polyline  P, n1, P, n2, P ...
        t2 = str(Application.ApplyOp("ICETree", cloud))
        gp = get(t2, "self.PointPosition")
        gself = get(t2, "self")
        gcp = node(t2, "GetClosestPointsNode")
        Application.ConnectICENodes(gcp + ".geometry", gself + ".value")
        Application.ConnectICENodes(gcp + ".position", gp + ".value")
        Application.SetValue(gcp + ".enablecutoffdistance", True)
        Application.SetValue(gcp + ".cutoffdistance", cutoff)
        Application.SetValue(gcp + ".enablemaxnumberpoints", True)
        Application.SetValue(gcp + ".maxnumberpoints", NB + 1)   # the point itself comes first
        gn = get(t2, "PointPosition")
        Application.ConnectICENodes(gn + ".source", gcp + ".points")
        size = node(t2, "GetArraySizeNode")
        Application.ConnectICENodes(size + ".array", gn + ".value")
        one = node(t2, "IntegerNode")
        Application.SetValue(one + ".value", 1)
        sub = node(t2, "SubtractNode")
        Application.ConnectICENodes(sub + ".first", size + ".size")
        Application.ConnectICENodes(sub + ".second", one + ".result")
        arr = node(t2, "BuildArrayNode")
        ports = [arr + ".value1"]
        for i in range(2, 2 * NB + 2):
            ports.append(str(Application.AddPortToICENode(ports[-1], 1)))
        for j, port in enumerate(ports):
            if j % 2 == 0:
                Application.ConnectICENodes(port, gp + ".value")
            else:   # the j-th neighbour, or the last one that exists when fewer are in range
                idx = node(t2, "IntegerNode")
                Application.SetValue(idx + ".value", (j + 1) // 2)
                mn = node(t2, "MinimumNode")
                Application.ConnectICENodes(mn + ".value1", idx + ".result")
                Application.ConnectICENodes(mn + ".value2", sub + ".result")
                sel = node(t2, "SelectInArrayNode")
                Application.ConnectICENodes(sel + ".index", mn + ".min")
                Application.ConnectICENodes(sel + ".array", gn + ".value")
                Application.ConnectICENodes(port, sel + ".value")
        write(t2, "self.StrandPosition", arr + ".array")
        # look: Shape 4 renders points and strands as tubes; strand width alternates node-size (at the points) / line-width (along the lines)
        sh = node(t2, "ShapeNode")
        Application.SetValue(sh + ".value", 4)
        write(t2, "self.Shape", sh + ".result")
        big = node(t2, "ScalarNode")
        thin = node(t2, "ScalarNode")
        Application.SetValue(big + ".value", float(ARGS.get("node_size", 0.12)))
        Application.SetValue(thin + ".value", float(ARGS.get("line_width", 0.02)))
        write(t2, "self.Size", big + ".result")
        sarr = node(t2, "BuildArrayNode")
        sports = [sarr + ".value1"]
        for i in range(2, 2 * NB + 2):
            sports.append(str(Application.AddPortToICENode(sports[-1], 1)))
        for j, port in enumerate(sports):
            Application.ConnectICENodes(port, (big if j % 2 == 0 else thin) + ".result")
        write(t2, "self.StrandSize", sarr + ".array")
        Application.Dictionary.GetObject(cloud).Name = nm
        Application.Dictionary.GetObject(nm + "_volume")
    finally:
        undo_end()
    result = {"cloud": nm, "volume": nm + "_volume", "note": "points are regenerated every frame inside the volume and drift; the strands join each point to its nearest neighbours"}
elif action == "tree":   # make an (empty) ICE tree on the target
    result = str(Application.ApplyOp("ICETree", ARGS["target"]))
else:
    raise Exception("unknown action " + action)
'''

SHADER = r'''
action = ARGS.get("action", "graph")
import os
def D(n):
    o = Application.Dictionary.GetObject(str(n), False)
    if o is None:
        raise Exception("no object named " + str(n))
    return o
def mat_of(name):
    m = Application.Dictionary.GetObject(name, False)
    if m is None:
        m = Application.Dictionary.GetObject("Sources.Materials.DefaultLib." + name, False)
    if m is None:
        raise Exception("no material " + name)
    return m
def param_of(path):
    # a full parameter path; or <material>.<param> meaning the material's own surface shader
    o = Application.Dictionary.GetObject(str(path), False)
    if o is not None:
        return o
    head, _, leaf = str(path).rpartition(".")
    m = Application.Dictionary.GetObject(head, False)
    if m is None:
        m = Application.Dictionary.GetObject("Sources.Materials.DefaultLib." + head, False)
    if m is not None and str(m.Type) == "material":
        o = m.Shaders(0).Parameters(leaf)
        return o
    raise Exception("no parameter " + str(path))
def src_name(p):
    try:
        s = p.Source
        return s.FullName if s is not None else None
    except Exception:
        return None
def put(par, v):
    if isinstance(v, (list, tuple)):
        subs = [x for x in par.Parameters]
        for sp, x in zip(subs, v):
            sp.Value = float(x)
    elif isinstance(v, bool):
        par.Value = v
    elif isinstance(v, (int, float)):
        par.Value = v
    else:
        par.Value = str(v)
def describe(sh, deep=False):
    ps = []
    for p in sh.Parameters:
        if p.Name in ("Name",):
            continue
        d = {"name": p.Name, "connected": src_name(p)}
        try:
            subs = [x for x in p.Parameters]
            d["value"] = [round(float(x.Value), 4) for x in subs] if subs else p.Value
        except Exception:
            pass
        ps.append(d)
    try:
        ot = sh.OutputType
    except Exception:
        ot = None
    return {"shader": sh.FullName, "progid": str(sh.ProgID), "output_type": ot, "inputs": ps}
def walk(sh, seen, depth=0):
    out = {"shader": sh.FullName, "progid": str(getattr(sh, "ProgID", "")), "inputs": {}}
    for p in sh.Parameters:
        s = src_name(p)
        if not s:
            continue
        try:
            tgt = D(s).Parent
            if not hasattr(tgt, "ProgID"):
                tgt = None
        except Exception:
            tgt = None
        if tgt is not None and depth < 12 and tgt.FullName not in seen:
            seen.add(tgt.FullName)
            out["inputs"][p.Name] = walk(tgt, seen, depth + 1)
        else:
            out["inputs"][p.Name] = s
    return out
undo_begin("MCP shader")
try:
    if action == "list":   # presets in the Render Tree browser: category/name
        root = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "DSPresets", "Shaders")
        q = str(ARGS.get("query", "")).lower()
        cat = str(ARGS.get("category", "")).lower()
        found = []
        for dp, dn, fn in os.walk(root):
            c = os.path.relpath(dp, root).replace(os.sep, "/")
            if cat and cat not in c.lower():
                continue
            for f in fn:
                if f.lower().endswith(".preset") and q in f.lower():
                    found.append(c + "/" + f[:-7])
        found.sort()
        result = {"count": len(found), "presets": found[:int(ARGS.get("limit", 400))]}
    elif action == "add":   # a shader under a material: preset name (Image, Checkerboard...) or ProgID
        mat = mat_of(ARGS["material"])
        sh = ARGS["shader"]
        if "." in sh and "/" not in sh:
            t = Application.CreateShaderFromProgID(sh, mat, ARGS.get("name", ""))
        else:
            parts = sh.replace("\\", "/").split("/")
            cands = []
            for i in range(0, len(parts)):   # Texture/Mixers/Mix_2colors -> Texture\Mixers\Mix_2colors, Mixers\Mix_2colors, Mix_2colors
                cands.append("\\".join(parts[i:]))
            t = None
            last = None
            for c in cands[::-1] if len(parts) == 1 else cands[1:] + cands[:1]:
                try:
                    t = Application.CreateShaderFromPreset(c, mat)
                    break
                except Exception as e:
                    last = e
            if t is None:
                raise Exception("no shader preset " + sh + " (use the list action): " + str(last))
        t = D(t)
        if ARGS.get("name") and t.Name != ARGS["name"]:
            try:
                t.Name = ARGS["name"]
            except Exception:
                pass
        for k, v in (ARGS.get("values") or {}).items():
            put(t.Parameters(k), v)
        result = describe(t)
        if ARGS.get("connect_to"):   # connect straight away: a parameter path
            Application.SIConnectShaderToCnxPoint(t.FullName, param_of(ARGS["connect_to"]).FullName)
            result["connected_to"] = ARGS["connect_to"]
    elif action == "inputs":   # parameters, values and connections of a shader
        result = describe(D(ARGS["shader"]))
    elif action == "connect":   # source shader output -> a target parameter, e.g. Mat.Phong.diffuse
        tp = param_of(ARGS["input"])
        if ARGS.get("output"):
            Application.SIConnectShaderToCnxPoint(ARGS["shader"], tp.FullName, ARGS["output"])
        else:
            Application.SIConnectShaderToCnxPoint(ARGS["shader"], tp.FullName)
        result = {"input": tp.FullName, "source": src_name(tp)}
    elif action == "disconnect":
        p = param_of(ARGS["input"])
        p.Disconnect()
        result = {"input": p.FullName, "source": src_name(p)}
    elif action == "set":   # values = {param: value or [r,g,b]} on a shader
        sh = D(ARGS["shader"])
        for k, v in (ARGS.get("values") or {}).items():
            put(sh.Parameters(k), v)
        result = describe(sh)
    elif action == "remove":
        Application.DeleteObj(ARGS["shader"])
        result = {"removed": ARGS["shader"]}
    elif action == "image":   # an image file as an image clip, plugged into a shader's image parameter (tex) - makes the image shader first when given a material
        clip = Application.CreateImageClip2(ARGS["file"], ARGS.get("clip_name", ""))
        clip = D(clip)
        sh = D(ARGS["shader"])
        tgt = ARGS.get("parameter", "tex")
        sh.Parameters(tgt).Connect(clip)
        result = {"clip": clip.FullName, "shader": sh.FullName, "parameter": tgt}
    elif action == "graph":   # the whole render tree of a material, as nested shaders
        mat = mat_of(ARGS["material"])
        roots = []
        seen = set()
        for s in mat.Shaders:
            seen.add(s.FullName)
        for s in mat.Shaders:
            roots.append(walk(s, seen))
        extra = []
        for p in mat.Parameters:
            s = src_name(p)
            if s:
                extra.append({"parameter": p.Name, "source": s})
        result = {"material": mat.FullName, "shaders": roots, "material_inputs": extra}
    elif action == "assign":
        Application.SIAssignMaterial(",".join(names(ARGS["objects"])), mat_of(ARGS["material"]).FullName)
        result = {"assigned": names(ARGS["objects"])}
    else:
        raise Exception("unknown action " + action)
finally:
    undo_end()
'''

GENMODEL = r'''
action = ARGS.get("action", "status")
if not hasattr(Application, "XsiGenModelStatus"):
    raise Exception("the XsiGenModel add-on is not loaded")
if action == "front":
    result = {"folder": str(Application.XsiGenModelFront(ARGS.get("prompt", ""), int(ARGS.get("seed", -1)))), "note": "makes only the front picture from the prompt; poll with action status"}
elif action == "views":
    result = {"folder": str(Application.XsiGenModelViews(ARGS.get("image", ""), ARGS.get("prompt", ""), int(ARGS.get("seed", -1)))), "note": "the four-view job runs in the background: poll with action status"}
elif action == "mesh":
    result = {"folder": str(Application.XsiGenModelMesh(bool(ARGS.get("quick", False)), ARGS.get("name", ""), int(ARGS.get("faces", 0)), int(ARGS.get("texture_size", 0)), int(ARGS.get("seed", -1)))),
              "note": "the mesh job runs in the background (minutes): poll with action status; the GLB is imported when it is done"}
elif action == "cancel":
    result = bool(Application.XsiGenModelCancel())
elif action == "import":
    Application.XsiGenModelImport(ARGS.get("file", ""))
    result = "imported"
elif action == "status":
    import json as _j
    result = _j.loads(str(Application.XsiGenModelStatus()))
else:
    raise Exception("unknown action " + action)
'''

SNIPPETS = {
    "xsi_undo": (UNDO, 60), "xsi_material": (MATERIAL, 120), "xsi_light": (LIGHT, 60), "xsi_camera": (CAMERA, 60), "xsi_view": (VIEW, 60),
    "xsi_render": (RENDER, 1800), "xsi_curve": (CURVE, 60), "xsi_components": (COMPONENTS, 60), "xsi_animate": (ANIMATE, 60),
    "xsi_constrain": (CONSTRAIN, 60), "xsi_group": (GROUP, 60), "xsi_chain": (CHAIN, 60), "xsi_symmetry": (SYMMETRY, 60),
    "xsi_find": (FIND, 60), "xsi_command_info": (COMMAND_INFO, 60), "xsi_project": (PROJECT, 60), "xsi_ice": (ICE, 120), "xsi_shader": (SHADER, 120), "xsi_genmodel": (GENMODEL, 120),
}

NUM3 = {"type": "array", "items": {"type": "number"}}


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


TOOLS = [
    ("xsi_undo", "Undo or redo Softimage steps (each xsi_run script and each modeling tool is one step).",
     _o({"action": {"type": "string", "enum": ["undo", "redo"]}, "count": {"type": "integer"}})),
    ("xsi_material", "Create, set or assign a material. action create (default; name, shader Phong|Lambert|Blinn|Constant..., color [r,g,b] 0-1, specular, shininess, reflectivity, "
     "transparency, texture = image file path used as diffuse colour), set (change an existing one), assign (just assign). objects = names to assign it to.",
     _o({"action": {"type": "string", "enum": ["create", "set", "assign"]}, "name": {"type": "string"}, "shader": {"type": "string"}, "color": NUM3, "ambient": NUM3, "specular": NUM3,
         "shininess": {"type": "number"}, "reflectivity": {"type": "number"}, "transparency": {"type": "number"}, "texture": {"type": "string"},
         "objects": {"type": "array", "items": {"type": "string"}}}, ["name"])),
    ("xsi_light", "Add a light: type point, spot or infinite (sun). position, rotation [x,y,z], look_at (object name: aims it with a Direction constraint), color [r,g,b], cone (spot angle).",
     _o({"type": {"type": "string", "enum": ["point", "spot", "infinite"]}, "name": {"type": "string"}, "position": NUM3, "rotation": NUM3, "look_at": {"type": "string"},
         "color": NUM3, "intensity": {"type": "number"}, "cone": {"type": "number"}})),
    ("xsi_camera", "Create (default), change (action set) or switch the viewport to (action use) a camera: position, look_at (object), fov, near, far.",
     _o({"action": {"type": "string", "enum": ["create", "set", "use"]}, "name": {"type": "string"}, "position": NUM3, "look_at": {"type": "string"}, "fov": {"type": "number"},
         "near": {"type": "number"}, "far": {"type": "number"}, "use_in_viewport": {"type": "boolean"}})),
    ("xsi_view", "Viewport control: frame_all, frame_selection, display (camera = view camera name e.g. Camera, mode = Wireframe|Shaded|Textured|Realtime...), camera (name: look through it).",
     _o({"action": {"type": "string", "enum": ["frame_all", "frame_selection", "display", "camera"]}, "mode": {"type": "string"}, "camera": {"type": "string"}, "name": {"type": "string"}})),
    ("xsi_render", "Render one frame of a pass and return the image. frame (default: current), width / height (one alone keeps the aspect), camera, pass (default Default_Pass), "
     "path = output base name (the frame number and extension are added; default in %TEMP%), format png (default) or bmp. The pass settings are put back afterwards. Can take a while. "
     "Range: end (with start, default 1, and step) renders the frames IN ORDER and returns the last one plus the file list. Use it for ICE particles, strands and other simulations: a single frame of a simulation rendered out of sequence comes out empty or wrong.",
     _o({"path": {"type": "string"}, "width": {"type": "integer"}, "height": {"type": "integer"}, "camera": {"type": "string"}, "frame": {"type": "number"}, "start": {"type": "number"}, "end": {"type": "number"}, "step": {"type": "integer"}, "pass": {"type": "string"}, "format": {"type": "string", "enum": ["png", "bmp"]}})),
    ("xsi_curve", "NURBS curves and surfaces. create (points [[x,y,z],...] with degree/closed, or shape Circle|Square|Arc|Spiral...), revolve (curve; revolves around world Y at the origin, "
     "angle degrees, subdivisions), extrude (curve), loft (curves: 2+).",
     _o({"action": {"type": "string", "enum": ["create", "revolve", "extrude", "loft"]}, "name": {"type": "string"}, "points": {"type": "array"}, "degree": {"type": "integer"},
         "closed": {"type": "boolean"}, "shape": {"type": "string"}, "curve": {"type": "string"}, "curves": {"type": "array", "items": {"type": "string"}}, "angle": {"type": "number"},
         "subdivisions": {"type": "integer"}})),
    ("xsi_components", "Select mesh components or make a cluster of them. action select (default), cluster (name), clusters (list existing). type polygon|edge|point, indices list or 'all'.",
     _o({"action": {"type": "string", "enum": ["select", "cluster", "clusters"]}, "target": {"type": "string"}, "type": {"type": "string", "enum": ["polygon", "edge", "point"]},
         "indices": {}, "name": {"type": "string"}}, ["target"])),
    ("xsi_animate", "Animation: key (target = parameter full name or list, frame, optional value: sets it at that frame then keys it), remove (key at frame), list (keys of the parameter), "
     "frame (go to frame), range (start, end).",
     _o({"action": {"type": "string", "enum": ["key", "remove", "list", "frame", "range"]}, "target": {}, "frame": {"type": "number"}, "value": {}, "start": {"type": "number"}, "end": {"type": "number"}})),
    ("xsi_constrain", "Constrain an object to another: type Position, Direction, Orientation, Scaling or Pose.",
     _o({"type": {"type": "string", "enum": ["Position", "Direction", "Orientation", "Scaling", "Pose"]}, "object": {"type": "string"}, "to": {"type": "string"}, "compensation": {"type": "boolean"}}, ["object", "to"])),
    ("xsi_group", "Groups: create (name, members), add (name, members), list (name).",
     _o({"action": {"type": "string", "enum": ["create", "add", "list"]}, "name": {"type": "string"}, "members": {"type": "array", "items": {"type": "string"}}})),
    ("xsi_chain", "Create a bone chain through joint positions [[x,y,z],...] (2 or more).",
     _o({"points": {"type": "array"}, "name": {"type": "string"}}, ["points"])),
    ("xsi_symmetry", "Mirror an object across a plane through the origin: axis x (default), y or z, offset along it. Makes a mirrored copy.",
     _o({"target": {"type": "string"}, "axis": {"type": "string", "enum": ["x", "y", "z"]}, "offset": {"type": "number"}}, ["target"])),
    ("xsi_find", "Find objects by name pattern (wildcards, e.g. 'wall*') and optionally type substring (polymsh, null, light, camera...).",
     _o({"pattern": {"type": "string"}, "type": {"type": "string"}, "limit": {"type": "integer"}})),
    ("xsi_command_info", "Look up Softimage commands by part of their name, with their argument lists, to use in xsi_run.",
     _o({"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"])),
    ("xsi_ice", "ICE (compounds are the practical way). action: list (query = part of a compound name, e.g. turbulize, emit, force), apply (compound, target: put a compound such as "
     "'Turbulize Mesh' on the object's ICE tree), particles (target = emitting object, compound default 'Emit from Surface': makes a new point cloud wired to the target; step frames from 1 to simulate), bind (operator, port, object: connect an object to a compound's input port), add (compound, target = point cloud: e.g. a force or "
     "'Set Color'), params (target: parameters of its compounds, change them with xsi_set), info (trees and nodes), remove (operator = full name of the compound operator), "
     "hand-built trees: tree (make an empty tree on target), node (tree, preset such as TurbulenceNode, MultiplyByScalarNode, AddNode; ports are node.port names, inspect with info; change values with xsi_set), get_data (tree, attribute e.g. self.PointPosition: returns an output port), connect (input_port, output_port, full names; a port that is already connected errors), set_data (tree, attribute, output_port: writes that value to the attribute and attaches it to the tree). "
     "More: graph (tree: nodes, ports, what feeds each input), disconnect / add_port / remove_port (port), delete_node (node), clean (tree: drop unconnected nodes), mute (operator, on: a compound operator), comment (tree), "
     "compound_create (nodes[], name), compound_add (compound name or path, tree), explode (compound), compound_props (compound, name, category, tasks, author, description), compound_export (compound, directory, name, version), "
     "expose (parameter, compound, name), attribute (target, operation list|add|remove|rename|always_evaluated, name, type bool|integer|scalar|vector3|color|location|rotation|shape, context point|edge|polygon|singleton, array), "
     "sim_state (target, frame, or clear), transfer (operator, to), promote (operator), simulate (target cloud, start, end: steps frames, returns the point count per frame), read (target, attribute, limit: attribute values), build (one call for a whole graph. nodes {id: preset | {preset, values {port: value}, reference}} where preset is e.g. ScalarNode, AddNode, SortArrayWithKeyNode, GetDataNode (reference = attribute) or 'compound:Align Particle to Vector'; connect [[\"id.input\", \"id.output\" | number | [x,y,z]], ...] (a number or vector becomes a constant node, an id alone uses its first output; polymorphic ports that refuse values get a constant node automatically); set [{attribute, value: \"id.port\" | number | [x,y,z]}] writes attributes and hooks them to the tree; execute [id...] hooks compound nodes that have an Execute output (Align Particle to Vector...); emitter_values {Rate, Enable...}; tree = an existing tree, or leave it out and give target + emitter (default Emit from Surface) + name to make a new point cloud with its emitter object already connected. Returns the full node names by id), Rendering particles in mental ray: Shape values are 1 segment (renders as dots or faint hairs), 4 sphere, 6 cylinder, 7 capsule; solid lines between points = one cylinder particle per link (Scale (width, length/2, width), Align Particle to Vector); render the frames in order with xsi_render start/end. inspect (target cloud, frames [..], attributes [..], start: steps the simulation IN ORDER from its first frame and returns, per requested frame, the point count and per attribute min/max/mean or bounds plus the first values: use it instead of read, which can show stale data after a jump), plexus (name, points, neighbors, radius, distance, amplitude, speed, node_size, line_width: a complete ICE plexus: drifting points joined by strands to their nearest neighbours).",
     _o({"action": {"type": "string", "enum": ["list", "apply", "particles", "add", "bind", "params", "info", "remove", "tree", "node", "get_data", "set_data", "connect", "graph", "disconnect", "add_port", "remove_port", "delete_node", "clean", "mute", "comment", "compound_create", "compound_add", "explode", "compound_props", "compound_export", "expose", "attribute", "sim_state", "transfer", "promote", "simulate", "read", "plexus", "build", "inspect"]}, "target": {"type": "string"}, "compound": {"type": "string"},
         "query": {"type": "string"}, "operator": {"type": "string"}, "tree": {"type": "string"}, "preset": {"type": "string"}, "input_port": {"type": "string"}, "output_port": {"type": "string"},
         "input": {"type": "string"}, "port": {"type": "string"}, "node": {"type": "string"}, "nodes": {"type": ["array", "object"]}, "name": {"type": "string"}, "new_name": {"type": "string"}, "operation": {"type": "string"}, "type": {"type": "string"}, "context": {"type": "string"}, "array": {"type": "boolean"}, "all": {"type": "boolean"}, "frame": {"type": "number"}, "clear": {"type": "boolean"}, "to": {"type": "string"}, "parameter": {"type": "string"}, "directory": {"type": "string"}, "version": {"type": "string"}, "category": {"type": "string"}, "tasks": {"type": "string"}, "author": {"type": "string"}, "description": {"type": "string"}, "on": {"type": "boolean"}, "points": {"type": "integer"}, "neighbors": {"type": "integer"}, "radius": {"type": "number"}, "distance": {"type": "number"}, "amplitude": {"type": "number"}, "speed": {"type": "number"}, "node_size": {"type": "number"}, "line_width": {"type": "number"}, "start": {"type": "integer"}, "end": {"type": "integer"}, "location": {"type": "integer"}, "attribute": {"type": "string"}, "port": {"type": "string"}, "object": {"type": "string"}, "limit": {"type": "integer"}, "emitter": {"type": "string"}, "emitter_values": {"type": "object"}, "connect": {"type": "array"}, "set": {"type": "array"}, "execute": {"type": "array"}, "frames": {"type": "array", "items": {"type": "integer"}}, "attributes": {"type": "array", "items": {"type": "string"}}})),
    ("xsi_shader", "Render Tree / shader graph of a material. action: list (query, category e.g. Texture: shader presets you can add), add (material, shader = a name from list such as Image, Checkerboard, Mix_2colors (or Texture/Mixers/Mix_2colors) "
     "or a ProgID, name, values {param: number|[r,g,b]}, connect_to = a parameter path such as Mat.Phong.diffuse: plugs it in at once), inputs (shader: parameters, "
     "values, what feeds them), connect (shader = source, input = target parameter path, output = optional output name), disconnect (input), set (shader, values), remove (shader), "
     "image (file, shader, parameter default tex: loads an image clip into an Image shader), graph (material: the whole tree as nested shaders), assign (material, objects). "
     "A parameter path is <shader full name>.<parameter>, e.g. Sources.Materials.DefaultLib.Mat.Image.tex.",
     _o({"action": {"type": "string", "enum": ["list", "add", "inputs", "connect", "disconnect", "set", "remove", "image", "graph", "assign"]}, "material": {"type": "string"},
         "shader": {"type": "string"}, "name": {"type": "string"}, "values": {"type": "object"}, "connect_to": {"type": "string"}, "input": {"type": "string"}, "output": {"type": "string"},
         "file": {"type": "string"}, "clip_name": {"type": "string"}, "parameter": {"type": "string"}, "query": {"type": "string"}, "category": {"type": "string"}, "limit": {"type": "integer"},
         "objects": {"type": "array", "items": {"type": "string"}}})),
    ("xsi_genmodel", "AI model generation (XsiGenModel add-on, ComfyUI): a textured 3D model from a picture or a description. action views (image = the front view picture, or prompt = a description; "
     "seed): makes the four views; then mesh (quick = from the front picture alone, name, faces, texture_size, seed): builds a textured GLB from the views and imports it; status (poll: state, stage, message, "
     "fraction, outputs; the jobs take minutes), cancel, import (file: a GLB, default the last generated). Replace a view first by setting the page's View_front/right/back/left parameters (GenModel property).",
     _o({"action": {"type": "string", "enum": ["front", "views", "mesh", "status", "cancel", "import"]}, "image": {"type": "string"}, "prompt": {"type": "string"}, "name": {"type": "string"},
         "quick": {"type": "boolean"}, "faces": {"type": "integer"}, "texture_size": {"type": "integer"}, "seed": {"type": "integer"}, "file": {"type": "string"}})),
    ("xsi_project", "Scene, project, frame, selection and material overview.", _o({})),
]


# rigging, animation and scene organisation tools live in their own files
SNIPPETS.update(xsi_rig.SNIPPETS)
TOOLS += xsi_rig.TOOLS
SNIPPETS.update(xsi_anim.SNIPPETS)
TOOLS += xsi_anim.TOOLS
SNIPPETS.update(xsi_scene.SNIPPETS)
TOOLS += xsi_scene.TOOLS
SNIPPETS.update(xsi_stack.SNIPPETS)
TOOLS += xsi_stack.TOOLS
SNIPPETS.update(xsi_mix.SNIPPETS)
TOOLS += xsi_mix.TOOLS
SNIPPETS.update(xsi_icefx.SNIPPETS)
TOOLS += xsi_icefx.TOOLS
SNIPPETS.update(xsi_sim.SNIPPETS)
TOOLS += xsi_sim.TOOLS


def build(name, args):
    """(code, timeout) for a tool of this module, or None."""
    entry = SNIPPETS.get(name)
    if entry is None:
        return None
    body, timeout = entry
    return "ARGS = json.loads(%r)\n" % json.dumps(args) + COMMON + body, float(timeout)
