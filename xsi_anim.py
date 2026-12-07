# Animation tools of the XsiMcp server: fcurve editing, shape keys, path animation, plotting.  Like xsi_extra.py, each tool is a
# snippet of Python 2.7 that runs inside Softimage (ARGS, find, names, undo_begin / undo_end are defined by xsi_extra's header).

import xsi_rig

ANIM_COMMON = r'''
import win32com.client.dynamic
def param(name):
    p = find(name)
    if p.Type != "Parameter" and not hasattr(p, "Source"):
        raise Exception(name + " is not a parameter")
    return p
def is_curve(source):
    try:
        win32com.client.dynamic.Dispatch(source._oleobj_).Keys
        return True
    except Exception:
        return False
def curve_of(p):
    s = p.Source
    if s is None:
        return None
    if not is_curve(s):
        raise Exception("%s is driven by %s, not by an fcurve" % (p.FullName, s.Name))
    return win32com.client.dynamic.Dispatch(s._oleobj_)
def time_offset(p):
    # the fcurve of a mixer clip's weight counts from the start of the clip
    full = p.FullName
    if ".actionclip." in full:
        return find(full.split(".actionclip.")[0]).TimeControl.Parameters("startoffset").Value
    return 0.0
def key_now(p, frame, value):
    Application.SaveKey(p.FullName, frame, value)
def read_keys(p, fc):
    off = time_offset(p)
    names_ = {1: "constant", 2: "linear", 3: "cubic"}
    return [{"frame": round(k.Time + off, 4), "value": round(k.Value, 5), "interpolation": names_.get(k.Interpolation, k.Interpolation),
             "in": [round(k.LeftTanX, 4), round(k.LeftTanY, 4)], "out": [round(k.RightTanX, 4), round(k.RightTanY, 4)]} for k in fc.Keys]
'''

FCURVE = ANIM_COMMON + r'''
INTERP = {"constant": 1, "linear": 2, "cubic": 3}
EXTRAP = {"constant": 1, "linear": 2, "cycle": 3, "relative_cycle": 4}
def targets():
    out = []
    for n in names(ARGS.get("target")):
        head, _, last = n.rpartition(".")
        if last in ("pos", "rot", "scl") and head:
            out += [n + a for a in "xyz"]
        else:
            out.append(n)
    if not out:
        raise Exception("give target: a parameter full name such as cube.kine.local.posx (or ...local.pos for the three)")
    return out
def in_range(p, fc):
    off = time_offset(p)
    keys = list(fc.Keys)
    if ARGS.get("frames") is not None:
        want = [float(f) - off for f in ARGS["frames"]]
        return [k for k in keys if any(abs(k.Time - w) < 1e-4 for w in want)]
    if ARGS.get("range"):
        a, b = float(ARGS["range"][0]) - off, float(ARGS["range"][1]) - off
        return [k for k in keys if a - 1e-4 <= k.Time <= b + 1e-4]
    return keys
def animated(p):
    fc = curve_of(p)
    if fc is None:
        raise Exception(p.FullName + " has no animation (use action set)")
    return fc

action = ARGS.get("action", "get")
if action == "list":
    out = {}
    for n in names(ARGS.get("target")):
        o = find(n)
        pools = [o.Kinematics.Local] if hasattr(o, "Kinematics") else [o]
        try:
            pools += list(o.LocalProperties)
        except Exception:
            pass
        try:
            pools += [o.ActivePrimitive] + list(o.Kinematics.Constraints)
        except Exception:
            pass
        for pool in pools:
            try:
                for p in pool.Parameters:
                    s = p.Source
                    if s is not None:
                        out[p.FullName] = len(list(curve_of(p).Keys)) if is_curve(s) else s.Name
            except Exception:
                pass
    result = {"animated": out}
elif action == "get":
    result = {}
    for n in targets():
        p = param(n)
        fc = curve_of(p)
        if fc is None:
            result[n] = {"animated": False, "value": p.Value}
        else:
            ex = dict((v, k) for k, v in EXTRAP.items())
            result[n] = {"keys": read_keys(p, fc), "extrapolation": ex.get(fc.Extrapolation, fc.Extrapolation)}
elif action == "sample":
    if ARGS.get("frames") is not None:
        frames = [float(f) for f in ARGS["frames"]]
    else:
        a, b = ARGS.get("range") or [Application.GetValue("PlayControl.In"), Application.GetValue("PlayControl.Out")]
        step = float(ARGS.get("step", 1))
        frames = [a + i * step for i in range(int((b - a) / step + 1e-6) + 1)]
    result = dict((n, [(f, round(param(n).GetValue2(f), 5)) for f in frames[:500]]) for n in targets())
else:
    undo_begin("MCP fcurve " + action)
    try:
        result = {}
        for n in targets():
            p = param(n)
            if action == "set":
                keys = sorted([float(f), float(v)] for f, v in ARGS["keys"])
                fc = curve_of(p)
                if fc is None:
                    key_now(p, keys[0][0], keys[0][1])
                    fc = animated(p)
                off = time_offset(p)
                if ARGS.get("replace"):
                    for k in [k.Time for k in fc.Keys]:
                        fc.RemoveKey(k)
                for f, v in keys:
                    fc.AddKey(f - off, v)
                if ARGS.get("interpolation"):
                    value = INTERP[ARGS["interpolation"]]
                    for k in fc.Keys:
                        if any(abs(k.Time + off - f) < 1e-4 for f, v in keys):
                            k.Interpolation = value
            elif action == "delete":
                if ARGS.get("frames") is None and not ARGS.get("range"):
                    Application.RemoveAnimation(p.FullName)
                else:
                    fc = animated(p)
                    for t in [k.Time for k in in_range(p, fc)]:
                        fc.RemoveKey(t)
            elif action == "interpolation":
                fc = animated(p)
                value = INTERP[ARGS["interpolation"]]
                for k in in_range(p, fc):
                    k.Interpolation = value
                if ARGS.get("frames") is None and not ARGS.get("range"):
                    fc.Interpolation = value
            elif action == "extrapolation":
                animated(p).Extrapolation = EXTRAP[ARGS["extrapolation"]]
            elif action == "tangents":
                fc = animated(p)
                for k in in_range(p, fc):
                    k.Interpolation = 3
                    if ARGS.get("style") == "flat":
                        k.LeftTanY = 0.0
                        k.RightTanY = 0.0
                    if ARGS.get("in_slope") is not None:
                        k.LeftTanY = float(ARGS["in_slope"]) * k.LeftTanX
                    if ARGS.get("out_slope") is not None:
                        k.RightTanY = float(ARGS["out_slope"]) * k.RightTanX
            elif action == "move":
                fc = animated(p)
                off = time_offset(p)
                chosen = in_range(p, fc)
                st, sv = float(ARGS.get("scale_time", 1)), float(ARGS.get("scale_value", 1))
                if st <= 0:
                    raise Exception("scale_time must be positive")
                tp = float(ARGS.get("pivot_frame", chosen[0].Time + off if chosen else 0)) - off
                vp = float(ARGS.get("pivot_value", 0))
                saved = [(k.Time, k.Value, k.Interpolation, k.LeftTanX, k.LeftTanY, k.RightTanX, k.RightTanY) for k in chosen]
                for s in saved:
                    fc.RemoveKey(s[0])
                for t, v, interp, lx, ly, rx, ry in saved:
                    nt = tp + (t - tp) * st + float(ARGS.get("offset_frames", 0))
                    fc.AddKey(nt, vp + (v - vp) * sv + float(ARGS.get("offset_value", 0)))
                    for k in fc.Keys:
                        if abs(k.Time - nt) < 1e-4:
                            k.Interpolation = interp
                            k.LeftTanX, k.LeftTanY = lx * st, ly * sv
                            k.RightTanX, k.RightTanY = rx * st, ry * sv
            else:
                raise Exception("unknown action " + action)
            fc = curve_of(p)
            result[n] = {"keys": [(k["frame"], k["value"]) for k in read_keys(p, fc)]} if fc is not None else {"animated": False}
    finally:
        undo_end()
'''

SHAPE = xsi_rig.MESH_COMMON + ANIM_COMMON + r'''
SHAPE_TRACK = 1
o = mesh(ARGS["mesh"])
model = o.Model
prefix = o.Name + "__"
def clips():
    out = {}
    if model.HasMixer():
        for t in model.Mixer.Tracks:
            for c in t.Clips:
                if c.Name.startswith(prefix):
                    out[c.Name[len(prefix):]] = (t, c)
    return out
def clip(name):
    have = clips()
    if name not in have:
        raise Exception("%s has no shape %s; its shapes are: %s" % (o.FullName, name, ", ".join(sorted(have)) or "none"))
    return have[name]
def weight(name):
    return clip(name)[1].Parameters("weight")
def listing():
    out = {}
    frame = Application.GetValue("PlayControl.Current")
    for name, (t, c) in clips().items():
        w = c.Parameters("weight")
        fc = curve_of(w)
        entry = {"weight": round(w.GetValue2(frame) if fc is not None else w.Value, 4), "parameter": w.FullName}
        if fc is not None:
            entry["keys"] = [(k["frame"], k["value"]) for k in read_keys(w, fc)]
        out[name] = entry
    return {"mesh": o.FullName, "shapes": out}
def sources():
    try:
        return [s for s in model.Sources]
    except Exception:
        return []

action = ARGS.get("action", "list")
if action == "list":
    result = listing()
else:
    undo_begin("MCP shape " + action)
    try:
        if action == "add":
            name = ARGS["shape"]
            if name in clips():
                raise Exception("there is a shape called " + name + " already")
            made = None
            if ARGS.get("target"):
                target = mesh(ARGS["target"])
                if target.ActivePrimitive.Geometry.Points.Count != o.ActivePrimitive.Geometry.Points.Count:
                    raise Exception("the target needs the same points as the mesh (%d, not %d)" % (o.ActivePrimitive.Geometry.Points.Count, target.ActivePrimitive.Geometry.Points.Count))
            else:
                offsets = ARGS.get("offsets")
                if not offsets:
                    raise Exception("give target (a mesh with the same points) or offsets {point: [dx,dy,dz]}")
                xyz = [list(v) for v in rest_geometry(o).Points.PositionArray]
                for i, d in offsets.items():
                    for a in range(3):
                        xyz[a][int(i)] += float(d[a])
                data = []
                for f in polygons(o):
                    data += [len(f)] + f
                made = target = Application.ActiveSceneRoot.AddPolygonMesh(xyz, data, "shapetarget")
            quiet = [c for t, c in clips().values() if c.Parameters("active").Value]
            for c in quiet:                     # the new shape is measured against the neutral mesh
                c.Parameters("active").Value = False
            try:
                before = [s.FullName for s in sources()]
                Application.SelectShapeKey(o.FullName, target.FullName, K.siShapeObjectReferenceMode, False)   # not relational: the target can be deleted
                new = [s for s in sources() if s.FullName not in before]
                if not new:
                    raise Exception("Softimage stored no shape")
                new[0].Name = prefix + name + "_source"      # the clip gets the plain name
                track = find(str(Application.AddTrack(model, None, SHAPE_TRACK)))
                made_clip = find(str(Application.AddClip(model, new[0], None, track, 1)))
                made_clip.Name = prefix + name
                tc = made_clip.TimeControl
                for side in ("bef", "aft"):     # hold the shape over the whole timeline
                    tc.Parameters("extrap%s_type" % side).Value = 1
                    tc.Parameters("extrap%s_timehold" % side).Value = 1000000
                made_clip.Parameters("weight").Value = float(ARGS.get("value", 0.0))
            finally:
                for c in quiet:
                    c.Parameters("active").Value = True
            if made is not None:
                Application.DeleteObj(made.FullName)
            elif ARGS.get("delete_target"):
                Application.DeleteObj(target.FullName)
        elif action in ("set", "key"):
            w = weight(ARGS["shape"])
            value = float(ARGS["value"])
            fc = curve_of(w)
            if action == "set" and fc is None:
                w.Value = value
            else:
                frame = float(ARGS.get("frame", Application.GetValue("PlayControl.Current")))
                if fc is None:
                    key_now(w, frame, value)
                else:
                    fc.AddKey(frame - time_offset(w), value)
        elif action == "remove":
            t, c = clip(ARGS["shape"])
            Application.DeleteObj(c.FullName)
            if t.Clips.Count == 0:
                Application.DeleteObj(t.FullName)
            for s in sources():
                if s.Name == prefix + ARGS["shape"] + "_source":
                    Application.DeleteObj(s.FullName)
        else:
            raise Exception("unknown action " + action)
    finally:
        undo_end()
    result = listing()
'''

PATH = ANIM_COMMON + r'''
def path_constraint(o):
    for c in o.Kinematics.Constraints:
        if c.Type == "pathcns":
            return c
    raise Exception(o.FullName + " is not on a path (use action apply)")
def info(o):
    c = path_constraint(o)
    perc = c.Parameters("perc")
    fc = curve_of(perc)
    return {"constraint": c.FullName, "tangent": bool(c.Parameters("tangent").Value), "percent_parameter": perc.FullName,
            "percent_keys": [(k["frame"], k["value"]) for k in read_keys(perc, fc)] if fc is not None else perc.Value}

action = ARGS.get("action", "apply")
objs = [find(n) for n in names(ARGS.get("objects"))]
if not objs:
    raise Exception("give objects")
if action == "info":
    result = dict((o.FullName, info(o)) for o in objs)
else:
    undo_begin("MCP path " + action)
    try:
        for o in objs:
            if action == "apply":
                curve = find(ARGS["curve"])
                start = float(ARGS.get("start", Application.GetValue("PlayControl.In")))
                end = float(ARGS.get("end", Application.GetValue("PlayControl.Out")))
                Application.ApplyPath(o.FullName, curve.FullName, start, end, 2, False, bool(ARGS.get("tangent", True)))
                if ARGS.get("constant_speed", False):
                    fc = curve_of(path_constraint(o).Parameters("perc"))
                    for k in fc.Keys:
                        k.Interpolation = 2
            if action == "remove":
                Application.DeleteObj(path_constraint(o).FullName)
                continue
            c = path_constraint(o)
            if ARGS.get("percent_keys"):
                perc = c.Parameters("perc")
                fc = curve_of(perc)
                keys = sorted([float(f), float(v)] for f, v in ARGS["percent_keys"])
                if fc is None:
                    key_now(perc, keys[0][0], keys[0][1])
                    fc = curve_of(perc)
                for t in [k.Time for k in fc.Keys]:
                    fc.RemoveKey(t)
                for f, v in keys:
                    fc.AddKey(f, v)
            if ARGS.get("tangent") is not None:
                c.Parameters("tangent").Value = bool(ARGS["tangent"])
            if ARGS.get("direction"):
                for axis, v in zip("xyz", ARGS["direction"]):
                    c.Parameters("dir" + axis).Value = float(v)
            if ARGS.get("roll") is not None:
                c.Parameters("roll").Value = float(ARGS["roll"])
    finally:
        undo_end()
    result = {"done": action} if action == "remove" else dict((o.FullName, info(o)) for o in objs)
'''

PLOT = ANIM_COMMON + r'''
objs = [find(n) for n in names(ARGS.get("objects"))]
if not objs:
    raise Exception("give objects")
def depth(o):
    d = 0
    while o.FullName != Application.ActiveSceneRoot.FullName and d < 200:
        o = o.Parent
        d += 1
    return d
objs.sort(key=depth)                 # parents first
start = float(ARGS.get("start", Application.GetValue("PlayControl.In")))
end = float(ARGS.get("end", Application.GetValue("PlayControl.Out")))
step = float(ARGS.get("step", 1))
if step <= 0 or end < start:
    raise Exception("need start <= end and step > 0")
frames = [start + i * step for i in range(int((end - start) / step + 1e-6) + 1)]
if len(frames) * len(objs) > 20000:
    raise Exception("too much to plot at once (%d frames x %d objects)" % (len(frames), len(objs)))
sampled = [[o.Kinematics.Global.GetTransform2(f) for f in frames] for o in objs]
before = Application.GetValue("PlayControl.Current")
CHANNELS = [a + b for a in ("pos", "rot", "scl") for b in "xyz"]
def near(angle, ref):
    return angle + 360.0 * round((ref - angle) / 360.0)
undo_begin("MCP plot")
try:
    removed = []
    for o in objs:
        for c in list(o.Kinematics.Constraints):
            removed.append(c.FullName)
            Application.DeleteObj(c.FullName)
        for ch in CHANNELS:
            p = o.Kinematics.Local.Parameters(ch)
            if p.Source is not None:
                Application.RemoveAnimation(p.FullName)
    for i, f in enumerate(frames):
        Application.SetValue("PlayControl.Current", f)
        for o, poses in zip(objs, sampled):
            o.Kinematics.Global.Transform = poses[i]
            local = [o.Kinematics.Local.Parameters(ch).Value for ch in CHANNELS]
            for ch, v in zip(CHANNELS, local):
                Application.SaveKey(o.Kinematics.Local.Parameters(ch).FullName, f, v)
    # keep the rotation curves from jumping between the two ways of writing the same rotation
    for o in objs:
        curves = [curve_of(o.Kinematics.Local.Parameters("rot" + a)) for a in "xyz"]
        values = [[k.Value for k in fc.Keys] for fc in curves]
        times = [k.Time for k in curves[0].Keys]
        xyz_order = o.Kinematics.Local.Parameters("rotorder") is None or o.Kinematics.Local.Parameters("rotorder").Value == 0
        previous = None
        for i, t in enumerate(times):
            r = [values[a][i] for a in range(3)]
            if previous is not None:
                options = [r] + ([[r[0] + 180.0, 180.0 - r[1], r[2] + 180.0]] if xyz_order else [])
                options = [[near(v, p) for v, p in zip(option, previous)] for option in options]
                r = min(options, key=lambda option: sum(abs(v - p) for v, p in zip(option, previous)))
                for a in range(3):
                    if abs(r[a] - values[a][i]) > 1e-3:
                        curves[a].AddKey(t, r[a])
            previous = r
finally:
    Application.SetValue("PlayControl.Current", before)      # inside the undo step, so one undo takes the whole plot back
    undo_end()
result = {"plotted": [o.FullName for o in objs], "frames": [start, end, step], "keys_per_channel": len(frames), "constraints_removed": removed}
'''


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


_NAMES = {"type": "array", "items": {"type": "string"}}
_NUMS = {"type": "array", "items": {"type": "number"}}

SNIPPETS = {"xsi_fcurve": (FCURVE, 120), "xsi_shape": (SHAPE, 180), "xsi_path": (PATH, 120), "xsi_plot": (PLOT, 600)}

TOOLS = [
    ("xsi_fcurve", "Edit animation curves. target = parameter full name(s), e.g. cube.kine.local.posx, or cube.kine.local.pos for x y z. action: list (target = object names: what is animated), get (keys, tangents), "
     "sample (values at frames or range, step), set (keys [[frame,value],...], replace true to drop the others, interpolation), delete (frames or range; neither: remove the animation), "
     "interpolation (constant|linear|cubic), tangents (style flat, or in_slope / out_slope in value per frame), extrapolation (constant|linear|cycle|relative_cycle), "
     "move (offset_frames, offset_value, scale_time, scale_value, pivot_frame, pivot_value). frames or range [a,b] limit an edit to those keys.",
     _o({"action": {"type": "string", "enum": ["list", "get", "sample", "set", "delete", "interpolation", "tangents", "extrapolation", "move"]}, "target": {},
         "keys": {"type": "array", "items": _NUMS}, "replace": {"type": "boolean"}, "frames": _NUMS, "range": _NUMS, "step": {"type": "number"},
         "interpolation": {"type": "string", "enum": ["constant", "linear", "cubic"]}, "extrapolation": {"type": "string", "enum": ["constant", "linear", "cycle", "relative_cycle"]},
         "style": {"type": "string", "enum": ["flat"]}, "in_slope": {"type": "number"}, "out_slope": {"type": "number"}, "offset_frames": {"type": "number"}, "offset_value": {"type": "number"},
         "scale_time": {"type": "number"}, "scale_value": {"type": "number"}, "pivot_frame": {"type": "number"}, "pivot_value": {"type": "number"}}, ["action", "target"])),
    ("xsi_shape", "Shape keys (blend shapes) of a polygon mesh, each with a weight slider that adds to the others (a clip on its own mixer shape track). action: add (shape = name; target = a mesh with the "
     "same points, delete_target to remove it afterwards; or offsets {point: [dx,dy,dz]}), list, set (shape, value), key (shape, value, frame), remove (shape). 1.0 is the full shape.",
     _o({"action": {"type": "string", "enum": ["add", "list", "set", "key", "remove"]}, "mesh": {"type": "string"}, "shape": {"type": "string"}, "target": {"type": "string"}, "delete_target": {"type": "boolean"},
         "offsets": {"type": "object"}, "value": {"type": "number"}, "frame": {"type": "number"}}, ["action", "mesh"])),
    ("xsi_path", "Path animation: apply (objects, curve, start, end frames; tangent = turn along the curve; constant_speed), set (percent_keys [[frame, percent]], tangent, direction [x,y,z], roll), info, remove.",
     _o({"action": {"type": "string", "enum": ["apply", "set", "info", "remove"]}, "objects": _NAMES, "curve": {"type": "string"}, "start": {"type": "number"}, "end": {"type": "number"},
         "tangent": {"type": "boolean"}, "constant_speed": {"type": "boolean"}, "percent_keys": {"type": "array", "items": _NUMS}, "direction": _NUMS, "roll": {"type": "number"}}, ["action", "objects"])),
    ("xsi_plot", "Bake what constraints, paths, expressions or parents-driven animation do into position / rotation / scale keys: samples the objects over the frames (start, end, step), "
     "removes their constraints and transform animation and keys the result.",
     _o({"objects": _NAMES, "start": {"type": "number"}, "end": {"type": "number"}, "step": {"type": "number"}}, ["objects"])),
]
