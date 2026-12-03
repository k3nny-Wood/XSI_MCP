# More tools for the XsiMcp server: materials, lights, cameras, views, rendering, curves and surfaces, components and clusters,
# animation, constraints, groups, chains, symmetry, search, undo.  Each tool is a snippet of Python 2.7 that runs inside Softimage
# (ARGS is defined by the server); mcp_server.py adds TOOLS to its list and looks the snippets up in SNIPPETS.
import json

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
import os
path = ARGS.get("path") or os.path.join(os.environ.get("TEMP", "."), "xsimcp_render")
if not os.path.isdir(os.path.dirname(path) or "."):
    os.makedirs(os.path.dirname(path))
pas = Application.Dictionary.GetObject("Passes.Default_Pass")
if ARGS.get("width"):
    pas.Parameters("ImageWidth").Value = int(ARGS["width"])
if ARGS.get("height"):
    pas.Parameters("ImageHeight").Value = int(ARGS["height"])
if ARGS.get("camera"):
    pas.Parameters("Camera").Value = ARGS["camera"] if False else Application.Dictionary.GetObject(ARGS["camera"])
main = Application.Dictionary.GetObject("Passes.Default_Pass.Main")
main.Parameters("Filename").Value = path
main.Parameters("Format").Value = ARGS.get("format", "png")
if ARGS.get("frame") is not None:
    Application.SetValue("PlayControl.Current", float(ARGS["frame"]))
frame = Application.GetValue("PlayControl.Current")
Application.RenderPass("Passes.Default_Pass")   # renders the current frame (the frame range arguments are rejected by this command)
result = {"resolved": main.Parameters("ResolvedFilename").Value, "frame": frame}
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

SNIPPETS = {
    "xsi_undo": (UNDO, 60), "xsi_material": (MATERIAL, 120), "xsi_light": (LIGHT, 60), "xsi_camera": (CAMERA, 60), "xsi_view": (VIEW, 60),
    "xsi_render": (RENDER, 600), "xsi_curve": (CURVE, 60), "xsi_components": (COMPONENTS, 60), "xsi_animate": (ANIMATE, 60),
    "xsi_constrain": (CONSTRAIN, 60), "xsi_group": (GROUP, 60), "xsi_chain": (CHAIN, 60), "xsi_symmetry": (SYMMETRY, 60),
    "xsi_find": (FIND, 60), "xsi_command_info": (COMMAND_INFO, 60), "xsi_project": (PROJECT, 60),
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
    ("xsi_render", "Render one frame with the current pass and return the image (BMP/PNG file as set by the pass; path = output file base name, width, height, camera, frame). Can take a while.",
     _o({"path": {"type": "string"}, "width": {"type": "integer"}, "height": {"type": "integer"}, "camera": {"type": "string"}, "frame": {"type": "number"}})),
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
    ("xsi_project", "Scene, project, frame, selection and material overview.", _o({})),
]


def build(name, args):
    """(code, timeout) for a tool of this module, or None."""
    entry = SNIPPETS.get(name)
    if entry is None:
        return None
    body, timeout = entry
    return "ARGS = json.loads(%r)\n" % json.dumps(args) + COMMON + body, float(timeout)
