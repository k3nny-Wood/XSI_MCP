# Scene organisation tools of the XsiMcp server: models (local, referenced, instances) and render passes (partitions, overrides,
# framebuffers, render options).  Like xsi_extra.py, each tool is a snippet of Python 2.7 that runs inside Softimage.

MODEL = r'''
import os
KINDS = {0: "local", 1: "referenced", 2: "instance"}
def model(name):
    o = find(name)
    if o.Type != "#model":
        raise Exception(o.FullName + " is not a model")
    return o
def root():
    return Application.ActiveSceneRoot
def all_models():
    out = []
    def walk(x):
        for c in x.Children:
            if c.Type == "#model":
                out.append(c)
            walk(c)
    walk(root())
    return out
def describe(m):
    return {"name": m.Name, "kind": KINDS.get(m.ModelKind, m.ModelKind), "parent": m.Parent.Name, "children": [c.Name for c in m.Children][:40]}
def new_models(before):
    return [m for m in all_models() if m.Name not in before]
def emdl(path, exists):
    path = os.path.normpath(os.path.abspath(path))
    if not path.lower().endswith(".emdl"):
        path += ".emdl"
    if exists and not os.path.isfile(path):
        raise Exception("no model file " + path)
    return path

def member(n):
    o = Application.Dictionary.GetObject(n, False)
    if o is None and ARGS.get("model"):
        o = Application.Dictionary.GetObject(ARGS["model"] + "." + n, False)
    if o is None:
        raise Exception("no object named " + n)
    return o.FullName

action = ARGS.get("action", "list")
objs = [member(n) for n in names(ARGS.get("objects"))]
if action == "list":
    result = {"models": [describe(m) for m in all_models()]}
elif action == "export":
    m = model(ARGS["model"])
    path = emdl(ARGS["file"], False)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    started = os.path.getmtime(path) if os.path.exists(path) else None
    Application.ExportModel(m.FullName, path)
    if not os.path.exists(path) or os.path.getmtime(path) == started:
        raise Exception("Softimage wrote no file at " + path)
    result = {"file": path, "bytes": os.path.getsize(path)}
else:
    undo_begin("MCP model " + action)
    try:
        result = None
        before = [m.Name for m in all_models()]
        if action == "create":
            if not objs:
                raise Exception("give objects")
            Application.SICreateModel(",".join(objs), ARGS.get("name", "Model"))
            result = [describe(m) for m in new_models(before)]
        elif action == "import":
            path = emdl(ARGS["file"], True)
            parent = find(ARGS["parent"]).FullName if ARGS.get("parent") else None
            name = ARGS.get("name") or os.path.splitext(os.path.basename(path))[0]
            if ARGS.get("reference"):
                Application.SICreateRefModel(path, name, None, parent)
            else:
                Application.ImportModel(path, parent, False, None, name)
            result = [describe(m) for m in new_models(before)]
        elif action == "instance":
            m = model(ARGS["model"])
            positions = ARGS.get("positions") or []
            count = int(ARGS.get("count", len(positions) or 1))
            if count < 1 or count > 500:
                raise Exception("count is 1 to 500")
            for i in range(count):
                known = [x.Name for x in all_models()]
                Application.SIInstantiate(m.FullName, 1, ARGS.get("name", m.Name + "_inst"))
                made = new_models(known)
                if made and i < len(positions):
                    for axis, v in zip("xyz", positions[i]):
                        made[0].Kinematics.Local.Parameters("pos" + axis).Value = float(v)
            result = [describe(x) for x in new_models(before)]
        else:
            m = model(ARGS["model"])
            full = m.FullName
            if action in ("add", "remove"):
                if not objs:
                    raise Exception("give objects")
                Application.ParentObj(full if action == "add" else root().FullName, ",".join(objs))
                result = describe(model(ARGS["model"]))
            elif action == "dissolve":
                kids = [c.FullName for c in m.Children]
                if kids:
                    Application.ParentObj(m.Parent.FullName, ",".join(kids))
                    if model(ARGS["model"]).Children.Count:
                        raise Exception("not every child could be moved out; the model was left alone")
                Application.DeleteObj(model(ARGS["model"]).FullName)
                result = {"dissolved": full, "children_moved": len(kids)}
            elif action == "delete":
                Application.DeleteObj(full)
                result = {"deleted": full}
            elif action in ("offload", "load", "update", "add_resolution", "make_local"):
                if m.ModelKind != 1:
                    raise Exception(full + " is not a referenced model")
                if action == "offload":
                    Application.SetResolutionOfRefModels(full, 0)
                elif action == "load":
                    Application.SetResolutionOfRefModels(full, int(ARGS.get("resolution", 1)))
                elif action == "update":
                    Application.UpdateReferencedModel(full)
                elif action == "add_resolution":
                    Application.AddRefModelResolution(full, ARGS["resolution_name"], emdl(ARGS["file"], True))
                else:
                    Application.MakeModelLocal(full)
                result = describe(model(ARGS["model"]))
            else:
                raise Exception("unknown action " + action)
    finally:
        undo_end()
'''

PASS = r'''
import os, time
def container():
    return Application.ActiveProject.ActiveScene.PassContainer
def passes():
    return [p for p in Application.ActiveProject.ActiveScene.Passes]
def get_pass(name=None):
    name = name or ARGS.get("pass")
    if not name:
        raise Exception("give pass; the passes are " + ", ".join(p.Name for p in passes()))
    short = name.split(".")[-1]
    for p in passes():
        if p.Name == short:
            return p
    raise Exception("no pass %s; the passes are %s" % (name, ", ".join(p.Name for p in passes())))
def partition(p):
    name = ARGS.get("partition")
    for x in p.Partitions:
        if x.Name == name:
            return x
    raise Exception("%s has no partition %s; it has %s" % (p.Name, name, ", ".join(x.Name for x in p.Partitions)))
def own_property(part_name, kind):
    part = find(part_name)
    for x in part.Properties:
        if x.Type == kind:
            return x
def shorten(v):
    return v if isinstance(v, (bool, int, long, float, type(None))) else unicode(v)
def describe_partition(x):
    out = {"name": x.Name, "members": [m.FullName for m in x.Members][:60]}
    overrides = {}
    try:
        for p in x.Properties:
            if p.Type == "visibility":
                overrides["visibility"] = {"render": p.Parameters("rendvis").Value, "view": p.Parameters("viewvis").Value}
            elif p.Type == "material":
                overrides["material"] = p.Name
            elif p.Type == "#Override":
                overrides["parameters"] = dict((q.ScriptName, shorten(q.Value)) for q in p.Parameters if q.ScriptName != "Name")
            else:
                overrides.setdefault("properties", []).append(p.Name)
    except Exception:
        pass
    if overrides:
        out["overrides"] = overrides
    return out
def describe(p, full=True):
    out = {"name": p.Name, "current": p.FullName == str(Application.GetCurrentPass())}
    if not full:
        return out
    v = lambda n: p.Parameters(n).Value
    out["camera"] = unicode(v("Camera"))
    out["renderer"] = unicode(v("Renderer")) or "(scene default)"
    out["frames"] = {"source": {1: "scene", 2: "timeline", 3: "pass"}.get(v("FrameRangeSource"), v("FrameRangeSource")), "start": v("FrameStart"), "end": v("FrameEnd"), "step": v("FrameStep")}
    out["image_size"] = [v("ImageWidth"), v("ImageHeight")] if v("ImageFormatOverride") else "scene setting"
    current = str(Application.GetCurrentPass())
    if current != p.FullName:
        Application.SetCurrentPass(p.FullName)
    try:
        out["partitions"] = [describe_partition(x) for x in p.Partitions]
    finally:
        if current != p.FullName:
            Application.SetCurrentPass(current)
    out["framebuffers"] = [{"name": f.Name, "enabled": bool(f.Parameters("Enabled").Value), "filename": unicode(f.Parameters("Filename").Value),
                            "format": unicode(f.Parameters("Format").Value)} for f in p.FrameBuffers]
    return out
def object_list():
    return ",".join(find(n).FullName for n in names(ARGS.get("objects")))
def set_params(obj, values):
    for n, v in values.items():
        q = obj.Parameters(n)
        if q is None:
            raise Exception("%s has no parameter %s" % (obj.FullName, n))
        q.Value = v
def set_settings(p):
    if ARGS.get("camera"):
        p.Parameters("Camera").Value = find(ARGS["camera"]).Name
    if ARGS.get("frames"):
        a = ARGS["frames"]
        set_params(p, {"FrameRangeSource": 3, "FrameStart": int(a[0]), "FrameEnd": int(a[1]), "FrameStep": int(a[2]) if len(a) > 2 else 1})
        p.Parameters("FrameSet").Value = "%d-%d" % (int(a[0]), int(a[1]))
    if ARGS.get("size"):
        w, h = int(ARGS["size"][0]), int(ARGS["size"][1])
        set_params(p, {"ImageFormatOverride": True, "ImageLockAspectRatio": False, "ImageWidth": w, "ImageHeight": h})
        p.Parameters("ImageAspectRatio").Value = float(w) * p.Parameters("ImagePixelRatio").Value / h
    if ARGS.get("parameters"):
        set_params(p, ARGS["parameters"])
def options_object():
    wanted = ARGS.get("options_of", "Scene Render Options")
    for x in container().Properties:
        if x.Name.lower() == wanted.lower():
            return x
    raise Exception("no render options %s; there are %s" % (wanted, ", ".join(x.Name for x in container().Properties)))

action = ARGS.get("action", "list")
if action == "list":
    result = {"passes": [describe(p, not ARGS.get("pass") or p.Name == ARGS["pass"].split(".")[-1]) for p in passes()]}
elif action == "options":
    o = options_object()
    if ARGS.get("parameters"):
        undo_begin("MCP render options")
        try:
            set_params(o, ARGS["parameters"])
        finally:
            undo_end()
    query = ARGS.get("query", "").lower()
    found = dict((q.ScriptName, shorten(q.Value)) for q in o.Parameters if query in q.ScriptName.lower() or query in q.Name.lower())
    result = {"options_of": o.Name, "count": len(found), "parameters": dict(sorted(found.items())[:int(ARGS.get("limit", 80))]),
              "other_option_sets": [x.Name for x in container().Properties if x.Name != o.Name]}
elif action == "render":
    p = get_pass()
    main = find(p.FullName + ".Main")
    start = int(ARGS.get("start", p.Parameters("FrameStart").Value))
    end = int(ARGS.get("end", p.Parameters("FrameEnd").Value))
    if end < start or end - start > 500:
        raise Exception("render 1 to 500 frames at a time")
    saved = []
    if ARGS.get("path"):
        saved.append((main.Parameters("Filename"), main.Parameters("Filename").Value))
        main.Parameters("Filename").Value = os.path.normpath(os.path.abspath(ARGS["path"]))
    began = time.time()
    try:
        Application.RenderPasses(p.FullName, start, end, int(ARGS.get("step", 1)))
    finally:
        folder = os.path.dirname(unicode(main.Parameters("ResolvedFilename").Value))
        for q, v in saved:
            q.Value = v
    files = []
    if os.path.isdir(folder):
        files = sorted(os.path.join(folder, n) for n in os.listdir(folder) if os.path.getmtime(os.path.join(folder, n)) >= began - 2 and os.path.isfile(os.path.join(folder, n)))
    result = {"pass": p.Name, "frames": [start, end], "folder": folder, "files_written": len(files), "files": files[:40]}
else:
    undo_begin("MCP pass " + action)
    try:
        if action == "create":
            name = ARGS.get("pass", "Pass")
            before = [p.Name for p in passes()]
            Application.SICreatePass("", name)
            made = [p for p in passes() if p.Name not in before]
            if not made:
                raise Exception("no pass was made")
            p = made[0]
            if ARGS.get("objects"):
                Application.SICreatePartition(p.FullName, ARGS.get("partition", p.Name + "_Partition"), object_list())
            set_settings(p)
            result = describe(get_pass(p.Name))
        elif action == "delete":
            p = get_pass()
            full = p.FullName
            if len(passes()) < 2:
                raise Exception("a scene keeps at least one pass")
            Application.DeleteObj(full)
            result = {"deleted": full}
        else:
            p = get_pass()
            if action == "set_current":
                Application.SetCurrentPass(p.FullName)
            elif action == "rename":
                find(p.FullName).Name = ARGS["new_name"]
                p = get_pass(ARGS["new_name"])
            elif action == "set":
                set_settings(p)
            elif action == "partition_create":
                Application.SICreatePartition(p.FullName, ARGS.get("partition", "Partition"), object_list() or None) if ARGS.get("objects") else \
                    Application.SICreateEmptyPartition(p.FullName, ARGS.get("partition", "Partition"))
            elif action == "partition_move":
                Application.MoveToPartition(partition(p).FullName, object_list())
            elif action == "partition_remove":
                Application.RemoveFromPartition(partition(p).FullName, object_list())
            elif action == "partition_delete":
                Application.DeleteObj(partition(p).FullName)
            elif action in ("override", "clear_override"):
                part = partition(p).FullName
                # overrides are looked at (and changed) with the pass current
                current = str(Application.GetCurrentPass())
                Application.SetCurrentPass(p.FullName)
                try:
                    if action == "clear_override":
                        kinds = {"visibility": "visibility", "material": "material", "parameters": "#Override"}
                        for key in ([ARGS["what"]] if ARGS.get("what") else list(kinds)):
                            x = own_property(part, kinds[key])
                            if x is not None:
                                Application.DeleteObj(x.FullName)
                    else:
                        done = False
                        if ARGS.get("render_visible") is not None or ARGS.get("view_visible") is not None:
                            x = own_property(part, "visibility")
                            if x is None:
                                Application.AddProp("Visibility", part)
                                x = own_property(part, "visibility")
                            if ARGS.get("render_visible") is not None:
                                x.Parameters("rendvis").Value = bool(ARGS["render_visible"])
                            if ARGS.get("view_visible") is not None:
                                x.Parameters("viewvis").Value = bool(ARGS["view_visible"])
                            done = True
                        if ARGS.get("material"):
                            name = ARGS["material"]
                            mat = Application.Dictionary.GetObject(name, False) or find("Sources.Materials.DefaultLib." + name)
                            Application.SIAssignMaterial(part, mat.FullName)
                            done = True
                        if ARGS.get("parameter_values"):
                            if own_property(part, "#Override") is None:
                                find(part).AddProperty("Override")
                            ov = own_property(part, "#Override")
                            members = [m.FullName for m in partition(p).Members]
                            for target, value in ARGS["parameter_values"].items():
                                q = find(target)
                                if not any(q.FullName.startswith(m + ".") for m in members):
                                    raise Exception("%s does not belong to a member of %s (%s)" % (target, part, ", ".join(members)))
                                ov = own_property(part, "#Override")
                                if q.ScriptName not in [x.ScriptName for x in ov.Parameters]:
                                    Application.SIAddParameterEntryToOverride(ov.FullName, q.FullName, value)
                                own_property(part, "#Override").Parameters(q.ScriptName).Value = value
                            done = True
                        if not done:
                            raise Exception("say what to override: render_visible / view_visible, material, or parameter_values")
                finally:
                    Application.SetCurrentPass(current)
            elif action == "framebuffer":
                name = ARGS.get("framebuffer", "Main")
                have = dict((f.Name, f) for f in p.FrameBuffers)
                if ARGS.get("remove"):
                    if name == "Main" or name not in have:
                        raise Exception("cannot remove framebuffer " + name)
                    Application.DeleteObj(have[name].FullName)
                else:
                    if name not in have:
                        Application.CreateFramebuffer(p.FullName, name)
                    f = find(p.FullName + "." + name)
                    if ARGS.get("enabled") is not None:
                        f.Parameters("Enabled").Value = bool(ARGS["enabled"])
                    if ARGS.get("path"):
                        f.Parameters("Filename").Value = ARGS["path"]
                    if ARGS.get("format"):
                        f.Parameters("Format").Value = ARGS["format"]
            else:
                raise Exception("unknown action " + action)
            result = describe(get_pass(p.Name))
    finally:
        undo_end()
'''


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


_NAMES = {"type": "array", "items": {"type": "string"}}
_NUMS = {"type": "array", "items": {"type": "number"}}

SNIPPETS = {"xsi_model": (MODEL, 300), "xsi_pass": (PASS, 900)}

TOOLS = [
    ("xsi_model", "Models (an object inside a model is called Model.object). action: list, create (objects, name), add / remove (model, objects: move into the model, or out to the scene root), dissolve (keep the contents), delete (with contents), "
     "export (model, file .emdl), import (file, name, parent, reference true for a referenced model), instance (model, count, positions [[x,y,z],...], name), "
     "and for referenced models: offload, load (resolution, default 1), update (re-read the file), add_resolution (resolution_name, file), make_local.",
     _o({"action": {"type": "string", "enum": ["list", "create", "add", "remove", "dissolve", "delete", "export", "import", "instance", "offload", "load", "update", "add_resolution", "make_local"]},
         "model": {"type": "string"}, "objects": _NAMES, "name": {"type": "string"}, "file": {"type": "string"}, "parent": {"type": "string"}, "reference": {"type": "boolean"},
         "count": {"type": "integer"}, "positions": {"type": "array", "items": _NUMS}, "resolution": {"type": "integer"}, "resolution_name": {"type": "string"}}, ["action"])),
    ("xsi_pass", "Render passes. action: list (pass = detail of one), create (pass = name, objects go in a new partition; camera, size, frames), delete, rename (new_name), set_current, "
     "set (camera, size [w,h], frames [start,end,step], parameters {pass parameter: value}), partition_create (partition, objects), partition_move / partition_remove (partition, objects), partition_delete, "
     "override (pass, partition: render_visible / view_visible, material, parameter_values {parameter full name of a member: value, which then applies to every member}; only in that pass), clear_override (what visibility|material|parameters, or all), "
     "framebuffer (framebuffer name, enabled, path, format, remove), options (render options: options_of 'Scene Render Options' or a renderer, query to search, parameters to set), "
     "render (pass, start, end, step, path: writes the files; xsi_render returns a single frame as a picture).",
     _o({"action": {"type": "string", "enum": ["list", "create", "delete", "rename", "set_current", "set", "partition_create", "partition_move", "partition_remove", "partition_delete",
                                               "override", "clear_override", "framebuffer", "options", "render"]},
         "pass": {"type": "string"}, "new_name": {"type": "string"}, "partition": {"type": "string"}, "objects": _NAMES, "camera": {"type": "string"}, "size": _NUMS, "frames": _NUMS,
         "parameters": {"type": "object"}, "render_visible": {"type": "boolean"}, "view_visible": {"type": "boolean"}, "material": {"type": "string"}, "parameter_values": {"type": "object"},
         "what": {"type": "string", "enum": ["visibility", "material", "parameters"]}, "framebuffer": {"type": "string"}, "enabled": {"type": "boolean"}, "path": {"type": "string"},
         "format": {"type": "string"}, "remove": {"type": "boolean"}, "options_of": {"type": "string"}, "query": {"type": "string"}, "limit": {"type": "integer"},
         "start": {"type": "integer"}, "end": {"type": "integer"}, "step": {"type": "integer"}}, ["action"])),
]
