# ICE effects tools of the XsiMcp server: strands, tidying node layout and caching to disk.
# Like xsi_extra.py, each tool is a snippet of Python 2.7 that runs inside Softimage.

STRANDS = r'''
import os
target = find(ARGS["target"])
if target.Type not in ("polymsh", "surfmsh"):
    raise Exception("target must be a mesh or surface")
count = int(ARGS.get("count", 200))
segments = int(ARGS.get("segments", 6))
if count < 1 or not 1 <= segments <= 40:
    raise Exception("count must be at least 1 and segments 1 to 40")
length = float(ARGS.get("length", 1.0))
width = float(ARGS.get("width", 0.05))
tip = float(ARGS.get("tip_width", width * 0.2))
direction = ARGS.get("direction")
bend = ARGS.get("bend")
compounds = os.path.join(Application.InstallationPath(K.siFactoryPath), "Data", "Compounds")

undo_begin("MCP strands")
try:
    had = [o.FullName for o in Application.ActiveSceneRoot.FindChildren("*", "pointcloud")]
    tree = str(Application.GeneratePointCloudWithICETerminal(os.path.join(compounds, "Particles", "Emitters", "Generate Points.xsicompound"), target.FullName, 0))
    gen = tree + "." + tree.split(".")[-1]
    cloud = [o for o in Application.ActiveSceneRoot.FindChildren("*", "pointcloud") if o.FullName not in had][0]
    def node(preset):
        return str(Application.AddICENode(preset, tree))
    def get(reference):
        n = node("GetDataNode")
        Application.SetValue(n + ".reference", reference)
        return n
    def value(preset, v):
        n = node(preset)
        Application.SetValue(n + ".value", v)
        return n + ".result"
    def vector(v):
        n = node("3DVectorNode")
        for axis, x in zip("xyz", v):
            Application.SetValue(n + ".value_" + axis, float(x))
        return n + ".result"
    def scaled(port, factor):
        n = node("MultiplyByScalarNode")
        Application.ConnectICENodes(n + ".value", port)
        Application.SetValue(n + ".factor", float(factor))
        return n
    def array(ports):
        a = node("BuildArrayNode")
        slot = a + ".value1"
        for i, port in enumerate(ports):
            if i:
                slot = str(Application.AddPortToICENode(slot, 1))
            Application.ConnectICENodes(slot, port)
        return a + ".array"
    def write(attribute, port):
        sd = str(Application.AddICECompoundNode(os.path.join(compounds, "Set Data.xsicompound"), tree))
        Application.SetValue(sd + ".Reference", attribute)
        Application.ConnectICENodes(sd + ".Value", port)
        tr = Application.Dictionary.GetObject(tree)
        free = [p.FullName for p in tr.InputPorts if not p.IsConnected]
        free = free[0] if free else str(Application.AddPortToICENode(tr.InputPorts(tr.InputPorts.Count - 1).FullName, 1))
        Application.ConnectICENodes(free, sd + ".Execute")

    surface = get(target.FullName) + ".value"
    Application.ConnectICENodes(gen + ".Geometry1", surface)
    Application.SetValue(gen + ".Select_Rate_Type", 1)   # a fixed number of points
    Application.SetValue(gen + ".Rate", count)
    if "seed" in ARGS:
        Application.SetValue(gen + ".Seed", int(ARGS["seed"]))
    root = get("self.PointPosition") + ".value"
    if direction:
        way = vector(direction)
    else:   # the surface normal under each point
        closest = node("GetClosestLocationNode")
        Application.ConnectICENodes(closest + ".geometry", surface)
        Application.ConnectICENodes(closest + ".position", root)
        normal = get("PointNormal")
        Application.ConnectICENodes(normal + ".source", closest + ".location")
        way = normal + ".value"
    reach = scaled(way, length)
    curve = vector(bend) if bend else None
    positions, widths = [], []
    for i in range(1, segments + 1):
        t = i / float(segments)
        step = node("AddNode")
        Application.ConnectICENodes(step + ".value1", root)
        Application.ConnectICENodes(step + ".value2", scaled(reach + ".result", t) + ".result")
        if curve:   # grows with the square of the way along, like something bending under its weight
            third = str(Application.AddPortToICENode(step + ".value2", 1))
            Application.ConnectICENodes(third, scaled(curve, t * t) + ".result")
        positions.append(step + ".result")
        widths.append(value("ScalarNode", width + (tip - width) * t))
    write("self.StrandPosition", array(positions))
    write("self.StrandSize", array(widths))
    write("self.Size", value("ScalarNode", width))
    write("self.Shape", value("ShapeNode", 1))   # segments, the continuous strand; the solid shapes draw one blob per segment
    if ARGS.get("name"):
        old = cloud.Name
        cloud.Name = ARGS["name"]
        tree = cloud.Name + tree[len(old):]
        reach = cloud.Name + reach[len(old):]
    cloud = Application.Dictionary.GetObject(tree.split(".")[0])
    mesh = None
    if ARGS.get("mesh"):   # real tubes: Softimage renders strand segments only as hair lines
        mesh = Application.ActiveSceneRoot.AddPrimitive("EmptyPolygonMesh", cloud.Name + "_mesh")
        mtree = str(Application.ApplyOp("ICETree", mesh.FullName))
        tubes = str(Application.AddICECompoundNode(os.path.join(compounds, "Topology", "Generators", "Create Extrusion Along Strands.2.0.xsicompound"), mtree))
        source = str(Application.AddICENode("GetDataNode", mtree))
        Application.SetValue(source + ".reference", cloud.FullName)
        Application.ConnectICENodes(tubes + ".Cloud_Name", source + ".outname")
        sides = str(Application.AddICENode("IntegerNode", mtree))
        Application.SetValue(sides + ".value", int(ARGS.get("sides", 6)))
        Application.ConnectICENodes(tubes + ".Nb_Subdivisions", sides + ".result")
        Application.ConnectICENodes(Application.Dictionary.GetObject(mtree).InputPorts(0).FullName, tubes + ".Execute")
        cloud.Properties("Visibility").Parameters("rendvis").Value = False
finally:
    undo_end()
result = {"cloud": cloud.FullName, "tree": tree, "count": cloud.ActivePrimitive.Geometry.Points.Count, "segments": segments,
          "length_parameter": reach + ".factor", "note": "change the length with xsi_set on length_parameter"}
if mesh is not None:
    result["mesh"] = mesh.FullName
    result["mesh_points"] = mesh.ActivePrimitive.Geometry.Points.Count
else:
    result["note"] += "; strands render as thin dark lines, pass mesh true for solid ones you can shade"
'''

LAYOUT = r'''
given = find(ARGS["target"])
if str(given.Type) == "ICETree":
    trees = [given.FullName]
else:
    trees = [t.FullName for t in given.ActivePrimitive.NestedObjects if str(t.Type) == "ICETree"]
if not trees:
    raise Exception(ARGS["target"] + " has no ICE tree")
keep = bool(ARGS.get("keep_open"))
desktop = Application.Desktop
selected = [s.FullName for s in Application.Selection]
done = []
try:
    for tree in (trees[:1] if keep else trees):
        # a new ICE view shows what is selected, and rearranging is a method of the view
        Application.SelectObj(tree)
        view = desktop.ActiveLayout.CreateView("ICE Tree", "xsimcp_tidy")
        try:
            desktop.RedrawUI()
            shown = view.GetAttributeValue("container")
            if shown != tree:
                raise Exception("the ICE view shows %r instead of %s" % (shown, tree))
            view.Rearrange()
            done.append(tree)
        finally:
            if not keep:
                view.State = 1
finally:
    if selected:
        Application.SelectObj(",".join(selected))
    else:
        Application.DeselectAll()
result = {"arranged": done, "view_open": keep}
'''

CACHE = r'''
import os, re
CLOUD = "ID,PointPosition,PointVelocity,Size,Scale,Shape,Color,Orientation,StrandPosition,StrandSize,StrandCount"
def models():
    found = {Application.ActiveSceneRoot.FullName: Application.ActiveSceneRoot}
    for m in Application.ActiveSceneRoot.FindChildren("*", "#model"):
        found.setdefault(m.FullName, m)
    return found.values()
def cache_clips():
    out = []
    for m in models():
        if not m.HasMixer():
            continue
        for track in m.Mixer.Tracks:
            for clip in track.Clips:
                if str(clip.Type) != "mixercacheclip":
                    continue
                source = clip.Source
                name = source.Parameters("ObjectName").Value.rsplit(".", 1)[0]
                if m.FullName != Application.ActiveSceneRoot.FullName and not name.startswith(m.FullName + "."):
                    name = m.FullName + "." + name
                out.append((name, clip, source))
    return out
def describe(entry):
    name, clip, source = entry
    return {"object": name, "files": source.Parameters("FileName").Value, "start": source.Parameters("FrameStart").Value,
            "end": source.Parameters("FrameEnd").Value, "clip": clip.FullName}
def folder_of():
    path = ARGS.get("path") or os.path.join(Application.ActiveProject.Path, "Simulation", "mcp_cache")
    return os.path.normpath(os.path.abspath(path))
def safe(name):
    return re.sub(r"[^A-Za-z0-9_\-]", "_", name)
def frames_on_disk(folder, base):
    pattern = re.compile(re.escape(base) + r"_(-?\d+)\.icecache$", re.I)
    found = [pattern.match(n) for n in os.listdir(folder)] if os.path.isdir(folder) else []
    return sorted(int(m.group(1)) for m in found if m)
def simulated(o):
    return any(str(x.Type) == "simulationmarker" for x in o.ActivePrimitive.ConstructionHistory)
def show(o, on):
    for par in ("viewvis", "rendvis"):
        o.Properties("Visibility").Parameters(par).Value = on
def attach(o, folder, base):
    # returns the object that plays the cache
    frames = frames_on_disk(folder, base)
    if not frames:
        raise Exception("no %s_<frame>.icecache files in %s" % (base, folder))
    if simulated(o):
        # on a simulated object Softimage asks to delete the simulation first: play on a cloud of its own instead
        if o.Type != "pointcloud":
            raise Exception(o.Name + " has a simulation; read the cache onto a copy without one")
        twin = Application.Dictionary.GetObject(o.FullName + "_cache", False)
        if twin is None:
            twin = o.Parent.AddPrimitive("PointCloud", o.Name + "_cache")
        show(o, False)
        o = twin
    for entry in cache_clips():   # one cache per object
        if entry[0] == o.FullName:
            remove(entry)
    Application.AddFileCacheSource(o.FullName, os.path.join(folder, "%s_[%d..%d].icecache" % (base, frames[0], frames[-1])), "", "")
    return o
def remove(entry):
    source = entry[2].FullName
    Application.DeleteObj(entry[1].FullName)
    Application.DeleteObj(source)

action = ARGS.get("action", "list")
objs = names(ARGS.get("objects") or ARGS.get("object"))
if action == "list":
    wanted = [find(n).FullName for n in objs]
    result = {"caches": [describe(e) for e in cache_clips() if not wanted or e[0] in wanted]}
elif action == "write":
    if not objs:
        raise Exception("give object or objects")
    if ARGS.get("name") and len(objs) > 1:
        raise Exception("name works with a single object")
    start = int(ARGS.get("start", Application.GetValue("PlayControl.In")))
    end = int(ARGS.get("end", Application.GetValue("PlayControl.Out")))
    step = int(ARGS.get("step", 1))
    if end < start or step < 1:
        raise Exception("end must not be before start, and step at least 1")
    folder = folder_of()
    if not os.path.isdir(folder):
        os.makedirs(folder)
    jobs = []
    for n in objs:
        o = find(n)
        base = safe(ARGS.get("name") or o.FullName)
        old = frames_on_disk(folder, base)
        if old and not ARGS.get("overwrite", True):
            raise Exception("%s already has %d cache files in %s" % (base, len(old), folder))
        jobs.append((o, base, old))
    current = Application.GetValue("PlayControl.Current")
    result = {"folder": folder, "start": start, "end": end, "written": []}
    try:
        for o, base, old in jobs:
            for frame in old:   # stale frames outside the new range would end up in the playback
                os.remove(os.path.join(folder, "%s_%d.icecache" % (base, frame)))
            attributes = ARGS.get("attributes") or (CLOUD if o.Type == "pointcloud" else "PointPosition")
            if isinstance(attributes, (list, tuple)):
                attributes = ",".join(attributes)
            Application.SetValue("PlayControl.Current", start)
            Application.CacheObjectsIntoFile(o.FullName, 5, start, end, step, True, False, attributes, "", os.path.join(folder, base + "_#.icecache"), False)
            frames = frames_on_disk(folder, base)
            if len(frames) != len(range(start, end + 1, step)):
                raise Exception("Softimage wrote %d of %d files for %s (see the script log)" % (len(frames), len(range(start, end + 1, step)), o.Name))
            bytes_ = sum(os.path.getsize(os.path.join(folder, "%s_%d.icecache" % (base, f))) for f in frames)
            entry = {"object": o.FullName, "name": base, "frames": len(frames), "bytes": bytes_}
            if ARGS.get("apply"):
                entry["plays_on"] = attach(o, folder, base).FullName
            result["written"].append(entry)
    finally:
        Application.SetValue("PlayControl.Current", current)
elif action == "read":
    if len(objs) != 1:
        raise Exception("give one object (a name that does not exist yet becomes a new point cloud)")
    folder = folder_of()
    base = safe(ARGS.get("name") or objs[0])
    if not frames_on_disk(folder, base):
        raise Exception("no %s_<frame>.icecache files in %s" % (base, folder))
    undo_begin("MCP cache read")
    try:
        o = Application.Dictionary.GetObject(objs[0], False)
        if o is None:
            made = Application.ActiveSceneRoot.AddPrimitive("PointCloud", objs[0])
            o = made
        player = attach(o, folder, base)
    finally:
        undo_end()
    result = {"plays_on": player.FullName, "caches": [describe(e) for e in cache_clips() if e[0] == player.FullName]}
elif action == "remove":
    if not objs:
        raise Exception("give object or objects")
    wanted = [find(n) for n in objs]
    undo_begin("MCP cache remove")
    try:
        clips = cache_clips()
        removed = []
        for o in wanted:
            twin = o.FullName + "_cache"
            mine = [e for e in clips if e[0] in (o.FullName, twin)]
            if not mine:
                raise Exception("no cache on " + o.FullName)
            for e in mine:
                removed.append(describe(e))
                remove(e)
            if any(e["object"] == twin for e in removed):   # the cloud that stood in for a simulation
                Application.DeleteObj(twin)
                show(o, True)
    finally:
        undo_end()
    result = {"removed": removed, "note": "the files stay on disk"}
else:
    raise Exception("unknown action " + action)
'''


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


_ANY = {"type": "string"}
_INT = {"type": "integer"}
_NUM = {"type": "number"}
_BOOL = {"type": "boolean"}
_NAMES = {"type": "array", "items": {"type": "string"}}
_VEC = {"type": "array", "items": {"type": "number"}}

SNIPPETS = {"xsi_strands": (STRANDS, 300), "xsi_ice_layout": (LAYOUT, 120), "xsi_cache": (CACHE, 1800)}

TOOLS = [
    ("xsi_strands", "Make ICE strands (grass, fur, bristles, wires) on a mesh or surface: a new point cloud with count points on target, each growing a strand along the surface normal "
     "(or a fixed direction [x,y,z]). length, segments, width at the root, tip_width, bend [x,y,z] = how far the tip is pulled sideways or down (e.g. [0,-0.5,0]), seed, name. "
     "On their own ICE strands render only as thin lines: mesh true adds a <name>_mesh of real tubes (sides = their roundness) that renders and takes a material.",
     _o({"target": _ANY, "name": _ANY, "count": _INT, "length": _NUM, "segments": _INT, "width": _NUM, "tip_width": _NUM, "direction": _VEC, "bend": _VEC, "seed": _INT, "mesh": _BOOL, "sides": _INT}, ["target"])),
    ("xsi_ice_layout", "Tidy the node layout of ICE trees (Softimage's own rearrange). target = an object (all its trees) or one tree full name. keep_open leaves the ICE view of the first tree on screen.",
     _o({"target": _ANY, "keep_open": _BOOL}, ["target"])),
    ("xsi_cache", "ICE geometry caches on disk (.icecache), for simulated point clouds and for deforming meshes. action: write (object or objects, start, end, step; path = folder, default <project>/Simulation/mcp_cache; "
     "name = file base for one object; attributes; apply true plays the cache back straight away; a simulated cloud is hidden and a <name>_cache cloud plays it, so the simulation is kept), read (object = an existing mesh or cloud with the same make-up, or a new name which becomes a point cloud; path, name), "
     "remove (object: the live simulation or deformation takes over again; files stay), list.",
     _o({"action": {"type": "string", "enum": ["write", "read", "remove", "list"]}, "object": _ANY, "objects": _NAMES, "path": _ANY, "name": _ANY, "start": _INT, "end": _INT, "step": _INT,
         "attributes": _NAMES, "apply": _BOOL, "overwrite": _BOOL}, ["action"])),
]
