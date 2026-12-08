# Simulation tools of the XsiMcp server: rigid bodies, Syflex cloth and Hair.
# Like xsi_extra.py, each tool is a snippet of Python 2.7 that runs inside Softimage.

# shared by the three tools
SIM = r'''
FORCES = ("gravity", "wind", "fan", "drag", "turbulence", "vortex", "attractor", "eddy")
def d(name):
    return Application.Dictionary.GetObject(name, False)
def numbers(o):
    return dict((p.ScriptName, p.Value) for p in o.Parameters if isinstance(p.Value, (bool, int, float, basestring)))
def set_values(o, values):
    known = numbers(o)
    bad = [k for k in values if k not in known]
    if bad:
        raise Exception("%s has no parameter %s (it has: %s)" % (o.Name, ", ".join(bad), ", ".join(sorted(known))))
    for k, v in values.items():
        o.Parameters(k).Value = v
def with_selection(what, fn):
    # several simulation commands only work on the selection
    old = [s.FullName for s in Application.Selection]
    try:
        if what:
            Application.SelectObj(what)
        else:
            Application.DeselectAll()
        return fn()
    finally:
        kept = [n for n in old if d(n) is not None]
        if kept:
            Application.SelectObj(",".join(kept))
        else:
            Application.DeselectAll()
def place(o, position=None, rotation=None):
    for prefix, v in (("pos", position), ("rot", rotation)):
        if v:
            for axis, x in zip("xyz", v):
                o.Kinematics.Global.Parameters(prefix + axis).Value = x
def where(o):
    k = o.Kinematics.Global.Parameters
    return {"position": [round(k("pos" + a).Value, 3) for a in "xyz"], "rotation": [round(k("rot" + a).Value, 2) for a in "xyz"]}
def new_force(kind, targets=None):
    if kind not in FORCES:
        raise Exception("force must be one of: " + ", ".join(FORCES))
    def make():
        name = Application.CreateForce(kind.capitalize(), targets) if targets else Application.CreateForce(kind.capitalize())
        return d(str(name))
    f = with_selection(None, make)
    if ARGS.get("parameters"):
        set_values(f.ActivePrimitive, ARGS["parameters"])
    place(f, ARGS.get("position"), ARGS.get("rotation"))
    return f
def forces():
    return [{"force": o.FullName, "type": o.Type, "parameters": numbers(o.ActivePrimitive)}
            for o in Application.ActiveSceneRoot.FindChildren("*") if str(o.Type) in FORCES]
def frames():
    start = int(ARGS.get("start", Application.GetValue("PlayControl.In")))
    end = int(ARGS.get("end", Application.GetValue("PlayControl.Out")))
    if end < start:
        raise Exception("end is before start")
    return range(start, end + 1)
def step(evaluate=()):
    # a simulation computes a frame only when something reads it, so every object in `evaluate` is read at each frame
    for f in frames():
        Application.SetValue("PlayControl.Current", f)
        for o in evaluate:
            o.ActivePrimitive.Geometry.Points.PositionArray
        yield f
'''

RIGID = SIM + r'''
import math
def body(o):
    return o.Properties("Rigid Body Properties")
def bodies():
    return [o for o in Application.ActiveSceneRoot.FindChildren("*", "polymsh") if body(o) is not None]
def describe(o):
    p = body(o)
    out = {"object": o.FullName, "type": "passive" if p.Parameters("passive").Value else "active",
           "friction": p.Parameters("dynfrict").Value, "elasticity": p.Parameters("elasticity").Value}
    mass = o.Properties("Inertial Properties")
    if mass is not None:
        out["mass"] = mass.Parameters("mass").Value
    out.update(where(o))
    return out
def properties(o):
    p = body(o)
    if "friction" in ARGS:
        p.Parameters("statfrict").Value = p.Parameters("dynfrict").Value = float(ARGS["friction"])
    if "elasticity" in ARGS:
        p.Parameters("elasticity").Value = float(ARGS["elasticity"])
    if "mass" in ARGS:
        o.Properties("Inertial Properties").Parameters("mass").Value = float(ARGS["mass"])
    initial = o.Properties("Dynamics Initial State")
    for key, prefix, flag in (("velocity", "linvel", "linvelfromanim"), ("spin", "angvel", "angvelfromanim")):
        if ARGS.get(key):
            initial.Parameters(flag).Value = False
            for axis, v in zip("xyz", ARGS[key]):
                initial.Parameters(prefix + axis).Value = float(v)
    if ARGS.get("parameters") and action == "set":
        set_values(p, ARGS["parameters"])
def target(name):
    o = find(name)
    if body(o) is None:
        raise Exception(o.Name + " is not a rigid body")
    return o

action = ARGS.get("action", "list")
objs = names(ARGS.get("objects") or ARGS.get("object"))
if action == "list":
    result = {"bodies": [describe(o) for o in bodies()], "forces": forces()}
elif action == "simulate":
    watch = [target(n) for n in objs] if objs else [o for o in bodies() if not body(o).Parameters("passive").Value]
    for f in step():
        for o in watch:
            where(o)
    result = {"frame": frames()[-1], "bodies": [describe(o) for o in watch]}
elif action == "bake":
    watch = [target(n) for n in objs] if objs else [o for o in bodies() if not body(o).Parameters("passive").Value]
    if not watch:
        raise Exception("no active rigid body")
    undo_begin("MCP rigid bake")
    try:
        record = {}
        for f in step():
            for o in watch:
                # the parameters carry the simulated pose; the Transform object of a rigid body does not
                record.setdefault(o.FullName, []).append((f, where(o)))
        with_selection(None, lambda: Application.RemoveRigidBody(",".join(o.FullName for o in watch)))
        for o in watch:
            parent = o.Parent.Kinematics.Global.Transform if o.Parent.FullName != Application.ActiveSceneRoot.FullName else None
            before = None
            for f, pose in record[o.FullName]:
                pos, rot = pose["position"], pose["rotation"]
                if parent is not None:
                    world = o.Kinematics.Global.Transform
                    world.SetTranslationFromValues(*pos)
                    world.SetRotationFromXYZAnglesValues(*[math.radians(a) for a in rot])
                    local = XSIMath.MapWorldPoseToObjectSpace(parent, world)
                    pos = (local.PosX, local.PosY, local.PosZ)
                    rot = [local.RotX, local.RotY, local.RotZ]
                rot = list(rot)
                if before:   # keep each angle next to the previous one, so the curves do not jump a full turn
                    rot = [r + 360.0 * round((b - r) / 360.0) for r, b in zip(rot, before)]
                before = rot
                for prefix, values in (("pos", pos), ("rot", rot)):
                    for axis, v in zip("xyz", values):
                        Application.SaveKey(o.FullName + ".kine.local." + prefix + axis, f, v)
    finally:
        undo_end()
    result = {"baked": [o.FullName for o in watch], "start": frames()[0], "end": frames()[-1], "note": "they are keyframed objects now, no longer rigid bodies"}
else:
    undo_begin("MCP rigid " + action)
    try:
        if action == "add":
            if not objs:
                raise Exception("give object or objects")
            kind = ARGS.get("type", "active")
            if kind not in ("active", "passive"):
                raise Exception("type must be active or passive")
            targets = [find(n) for n in objs]
            already = [o.Name for o in targets if body(o) is not None]
            if already:
                raise Exception("already rigid bodies: " + ", ".join(already))
            make = Application.CreateActiveRigidBody if kind == "active" else Application.CreatePassiveRigidBody
            for o in targets:
                with_selection(None, lambda: make(o.FullName))
                properties(o)
            added = None
            if kind == "active" and ARGS.get("gravity", True) and not [f for f in forces() if f["type"] == "gravity"]:
                added = with_selection(None, lambda: str(Application.CreateForce("Gravity")))
            result = {"bodies": [describe(o) for o in targets]}
            if added:
                result["gravity_added"] = added
        elif action == "set":
            result = []
            for n in objs:
                o = target(n)
                properties(o)
                result.append(describe(o))
        elif action == "force":
            result = {"force": new_force(ARGS.get("type", "gravity")).FullName, "forces": forces()}
        elif action == "remove":
            targets = [target(n) for n in objs]
            with_selection(None, lambda: Application.RemoveRigidBody(",".join(o.FullName for o in targets)))
            result = {"removed": [o.FullName for o in targets]}
        else:
            raise Exception("unknown action " + action)
    finally:
        undo_end()
'''

CLOTH = SIM + r'''
SYFORCES = {"gravity": "SyCreateGravity", "wind": "SyCreateWind", "damp": "SyCreateDamp", "air": "SyCreateAir", "turbulence": "SyCreateTurbulence"}
def cloth_op(o):
    for x in o.ActivePrimitive.ConstructionHistory:
        if str(x.Type) == "syCloth":
            return x
    return None
def cloth(name):
    o = find(name)
    if cloth_op(o) is None:
        raise Exception(o.Name + " is not a cloth (action create makes one)")
    return o
def parts(o):
    return [x for x in cloth_op(o).NestedObjects if str(x.Type).startswith("sy")]
def describe(o):
    root = cloth_op(o)
    return {"cloth": o.FullName, "operator": root.FullName, "parameters": numbers(root),
            "parts": [{"name": x.Name, "type": x.Type, "parameters": numbers(x)} for x in parts(o)]}
def height(o):
    pa = o.ActivePrimitive.Geometry.Points.PositionArray
    m = o.Kinematics.Global.Transform
    ys = []
    for i in range(len(pa[0])):
        v = XSIMath.CreateVector3(pa[0][i], pa[1][i], pa[2][i])
        v.MulByTransformationInPlace(m)
        ys.append(v.Y)
    return {"lowest": round(min(ys), 3), "highest": round(max(ys), 3)}
def run(o, command, also=()):
    before = [x.Name for x in parts(o)]
    with_selection(",".join([o.FullName] + list(also)), getattr(Application, command))
    new = [x for x in parts(o) if x.Name not in before]
    if not new:
        raise Exception("Syflex added nothing (see the script log)")
    return new[0]
def point_list(o):
    count = o.ActivePrimitive.Geometry.Points.Count
    ids = [int(i) for i in ARGS.get("points") or []]
    if not ids or any(i < 0 or i >= count for i in ids):
        raise Exception("give points (numbers 0 to %d)" % (count - 1))
    return ids
def nail(o):
    ids = point_list(o)
    had = [n.FullName for n in Application.ActiveSceneRoot.FindChildren("*", "null")]
    before = [x.Name for x in parts(o)]
    old = [s.FullName for s in Application.Selection]
    try:
        Application.SelectGeometryComponents("%s.pnt[%s]" % (o.FullName, ",".join(str(i) for i in ids)))
        Application.SyCreateNail()
    finally:
        Application.SelectObj(",".join(old)) if old else Application.DeselectAll()
    new = [x for x in parts(o) if x.Name not in before]
    handles = [n.FullName for n in Application.ActiveSceneRoot.FindChildren("*", "null") if n.FullName not in had]
    if not new or not handles:
        raise Exception("Syflex made no nail")
    return {"nail": new[0].FullName, "handle": handles[0], "points": ids}
def pin(o, mesh):
    ids = point_list(o)
    cl = o.ActivePrimitive.Geometry.AddCluster("pnt", "Pin_Points", ids)
    before = [x.Name for x in parts(o)]
    with_selection(mesh.FullName + "," + cl.FullName, Application.SyCreatePin)
    new = [x for x in parts(o) if x.Name not in before]
    if not new:
        raise Exception("Syflex made no pin")
    return {"pin": new[0].FullName, "to": mesh.FullName, "points": ids}
def collide(o, colliders):
    made = []
    for n in colliders:
        mesh = find(n)
        if mesh.Type != "polymsh":
            raise Exception(mesh.Name + " is not a polygon mesh")
        made.append(run(o, "SyCreateCollideMesh", [mesh.FullName]).FullName)
    return made

action = ARGS.get("action", "list")
name = ARGS.get("object")
if action == "list":
    found = [cloth(name)] if name else [o for o in Application.ActiveSceneRoot.FindChildren("*", "polymsh") if cloth_op(o) is not None]
    result = {"cloths": [describe(o) for o in found]}
elif action == "simulate":
    o = cloth(name)
    samples = []
    span = frames()
    every = max(1, len(span) // 6)
    for f in step([o]):
        if (f - span[0]) % every == 0 or f == span[-1]:
            samples.append(dict(height(o), frame=f))
    result = {"cloth": o.FullName, "samples": samples}
else:
    undo_begin("MCP cloth " + action)
    try:
        if action == "create":
            o = find(name)
            if o.Type != "polymsh":
                raise Exception("cloth needs a polygon mesh")
            if cloth_op(o) is not None:
                raise Exception(o.Name + " is already a cloth")
            with_selection(o.FullName, Application.SyCreateCloth)
            root = cloth_op(o)
            if root is None:
                raise Exception("Syflex made no cloth (see the script log)")
            # without sub-sampling falling cloth passes straight through colliders
            root.Parameters("SubSampling").Value = float(ARGS.get("subsampling", 1.0))
            if ARGS.get("gravity", True):
                run(o, "SyCreateGravity")
            out = {}
            if ARGS.get("colliders"):
                out["collisions"] = collide(o, names(ARGS["colliders"]))
            if ARGS.get("points"):
                out["nail"] = nail(o)
            if ARGS.get("parameters"):
                set_values([x for x in parts(o) if x.Type == "syProperties"][0], ARGS["parameters"])
            result = dict(describe(o), **out)
        else:
            o = cloth(name)
            if action == "collide":
                result = {"collisions": collide(o, names(ARGS.get("colliders")))}
            elif action == "floor":
                had = [n.FullName for n in Application.ActiveSceneRoot.FindChildren("*", "null")]
                op = run(o, "SyCreateCollidePla")
                handle = [n for n in Application.ActiveSceneRoot.FindChildren("*", "null") if n.FullName not in had][0]
                place(handle, [0, float(ARGS.get("height", 0.0)), 0], [0, 0, 0])
                result = {"floor": op.FullName, "handle": handle.FullName}
            elif action == "self_collide":
                result = {"self_collide": run(o, "SyCreateSelfCollide").FullName}
            elif action == "nail":
                result = nail(o)
            elif action == "pin":
                result = pin(o, find(ARGS["to"]))
            elif action == "force":
                kind = ARGS.get("type", "gravity")
                if kind not in SYFORCES:
                    raise Exception("force must be one of: " + ", ".join(sorted(SYFORCES)))
                op = run(o, SYFORCES[kind])
                if ARGS.get("parameters"):
                    set_values(op, ARGS["parameters"])
                result = {"force": op.FullName, "parameters": numbers(op)}
            elif action == "set":
                part = ARGS.get("part", "syProperties")
                found = [x for x in [cloth_op(o)] + parts(o) if part in (x.Name, x.FullName)]
                if not found:
                    raise Exception("no part named %s (there are: %s)" % (part, ", ".join([cloth_op(o).Name] + [x.Name for x in parts(o)])))
                set_values(found[0], ARGS.get("parameters") or {})
                result = {"part": found[0].FullName, "parameters": numbers(found[0])}
            elif action == "remove":
                part = ARGS.get("part")
                if part:
                    found = [x for x in parts(o) if part in (x.Name, x.FullName)]
                    if not found:
                        raise Exception("no part named " + part)
                    gone = found[0].FullName
                    Application.DeleteObj(gone)
                    result = {"removed": gone}
                else:
                    handles = [n.FullName for n in o.FindChildren("sy*", "null")]
                    Application.DeleteObj(cloth_op(o).FullName)
                    left = [c.FullName for c in o.ActivePrimitive.Geometry.Clusters if c.Name.startswith(("ClothCls", "sy", "Pin_Points"))]
                    for x in left + handles:
                        if d(x) is not None:
                            Application.DeleteObj(x)
                    result = {"removed": o.FullName, "also": handles + left}
            else:
                raise Exception("unknown action " + action)
    finally:
        undo_end()
'''

HAIR = SIM + r'''
PER_GUIDE = 14   # points of one guide hair
def hairs():
    return list(Application.ActiveSceneRoot.FindChildren("*", "hair"))
def hair(name):
    o = find(name)
    if o.Type == "hair":
        return o
    mine = [h for h in hairs() if h.Parent.FullName == o.FullName]
    if len(mine) != 1:
        raise Exception("%s has %d hair objects; give the hair's name" % (o.Name, len(mine)))
    return mine[0]
def op(h, kind):
    found = [x for x in h.ActivePrimitive.ConstructionHistory if str(x.Type) == kind]
    return found[0] if found else None
def guides(h):
    # (mean guide length, mean y of the points)
    pa = h.ActivePrimitive.Geometry.Points.PositionArray
    n = len(pa[0])
    total, count = 0.0, 0
    for first in range(0, n - PER_GUIDE + 1, PER_GUIDE):
        for i in range(first, first + PER_GUIDE - 1):
            total += sum((pa[a][i + 1] - pa[a][i]) ** 2 for a in range(3)) ** 0.5
        count += 1
    return total / max(count, 1), sum(pa[1]) / max(n, 1)
def describe(h):
    p = h.ActivePrimitive.Parameters
    length, mean_y = guides(h)
    return {"hair": h.FullName, "on": h.Parent.FullName, "hairs": p("TotalHairs").Value, "length": round(length, 3), "guide_mean_y": round(mean_y, 3),
            "thickness": p("Thickness").Value, "stiffness": p("Stiffness").Value,
            "operators": [x.Name for x in h.ActivePrimitive.ConstructionHistory if "marker" not in x.Type]}
def colour(h, name, rgb):
    shader = h.Material.Shaders(0)
    for channel, v in zip(("red", "green", "blue"), rgb):
        shader.Parameters(name).Parameters(channel).Value = float(v)
def change(h):
    p = h.ActivePrimitive
    if "count" in ARGS:
        p.Parameters("TotalHairs").Value = int(ARGS["count"])
    for key, par in (("thickness", "Thickness"), ("stiffness", "Stiffness")):
        if key in ARGS:
            p.Parameters(par).Value = float(ARGS[key])
    if "length" in ARGS:
        # the Length slider does nothing once the guides exist; a scale operator does
        scale = op(h, "ScaleOp")
        if scale is None:
            with_selection(None, lambda: Application.ApplyHairScaleOp(h.FullName))
            scale = op(h, "ScaleOp")
        now = guides(h)[0]
        scale.Parameters("scale").Value = scale.Parameters("scale").Value * float(ARGS["length"]) / now
    if ARGS.get("color"):
        colour(h, "DiffuseRoot", ARGS["color"])
        colour(h, "DiffuseTipA", ARGS.get("tip_color") or ARGS["color"])
        colour(h, "DiffuseTipB", ARGS.get("tip_color") or ARGS["color"])
    elif ARGS.get("tip_color"):
        colour(h, "DiffuseTipA", ARGS["tip_color"])
        colour(h, "DiffuseTipB", ARGS["tip_color"])
    if ARGS.get("parameters") and action in ("add", "set"):
        set_values(p, ARGS["parameters"])

action = ARGS.get("action", "list")
name = ARGS.get("object")
if action == "list":
    result = {"hairs": [describe(hair(name))] if name else [describe(h) for h in hairs()]}
elif action == "simulate":
    h = hair(name)
    for f in step([h]):
        pass
    result = dict(describe(h), frame=frames()[-1])
else:
    undo_begin("MCP hair " + action)
    try:
        if action == "add":
            o = find(name)
            if o.Type != "polymsh":
                raise Exception("hair needs a polygon mesh")
            where_ = o.FullName
            if ARGS.get("polygons"):
                where_ = "%s.poly[%s]" % (o.FullName, ",".join(str(int(i)) for i in ARGS["polygons"]))
            had = [h.FullName for h in hairs()]
            with_selection(None, lambda: Application.ApplyHairOp(where_))
            new = [h for h in hairs() if h.FullName not in had]
            if not new:
                raise Exception("Softimage made no hair")
            h = new[0]
            change(h)
            result = describe(h)
        else:
            h = hair(name)
            if action == "set":
                change(h)
                result = describe(h)
            elif action == "comb":
                if ARGS.get("normal"):
                    with_selection(None, lambda: Application.ApplyHairCombNormalOp(h.FullName))
                else:
                    x, y, z = ARGS.get("direction") or (0, -1, 0)
                    with_selection(None, lambda: Application.ApplyHairCombOp(h.FullName, x, y, z))
                result = describe(h)
            elif action == "dynamics":
                if op(h, "hairDynamicsOp") is None:
                    with_selection(None, lambda: Application.ApplyHairDynamicsOp(h.FullName))
                if "stiffness" in ARGS:
                    h.ActivePrimitive.Parameters("Stiffness").Value = float(ARGS["stiffness"])
                made = new_force(ARGS.get("type", "gravity"), h.FullName)
                result = dict(describe(h), force=made.FullName)
            elif action == "delete":
                gone = h.FullName
                Application.DeleteObj(gone)
                result = {"deleted": gone}
            else:
                raise Exception("unknown action " + action)
    finally:
        undo_end()
'''


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


_ANY = {"type": "string"}
_INT = {"type": "integer"}
_NUM = {"type": "number"}
_BOOL = {"type": "boolean"}
_NAMES = {"type": "array", "items": {"type": "string"}}
_INTS = {"type": "array", "items": {"type": "integer"}}
_VEC = {"type": "array", "items": {"type": "number"}}
_DICT = {"type": "object"}


def _actions(*names):
    return {"type": "string", "enum": list(names)}


SNIPPETS = {"xsi_rigid": (RIGID, 900), "xsi_cloth": (CLOTH, 900), "xsi_hair": (HAIR, 900)}

TOOLS = [
    ("xsi_rigid", "Rigid body simulation. action: add (object or objects, type active|passive; mass, friction, elasticity, velocity [x,y,z], spin [x,y,z]; gravity is added if the scene has none), "
     "set (same properties, or raw parameters), force (type gravity|wind|fan|drag|turbulence|vortex|attractor|eddy, parameters, position, rotation), simulate (start, end: where the bodies end up), "
     "bake (start, end: turns the motion into keyframes and removes the rigid body), remove (objects), list. Objects must be where you want them to start.",
     _o({"action": _actions("add", "set", "force", "simulate", "bake", "remove", "list"), "object": _ANY, "objects": _NAMES, "type": _ANY, "mass": _NUM, "friction": _NUM, "elasticity": _NUM,
         "velocity": _VEC, "spin": _VEC, "gravity": _BOOL, "parameters": _DICT, "position": _VEC, "rotation": _VEC, "start": _INT, "end": _INT}, ["action"])),
    ("xsi_cloth", "Syflex cloth on a polygon mesh (give it enough subdivisions). action: create (object; colliders = meshes to hit, points = vertices to nail; gravity default true; parameters of syProperties), "
     "collide (object, colliders), floor (object, height: an endless plane), self_collide, nail (object, points: held by a null that can be moved or animated), pin (object, points, to = mesh they follow), "
     "force (type gravity|wind|damp|air|turbulence, parameters), set (part e.g. syProperties|syCloth|syGravity|syCollide, parameters), simulate (start, end: lowest and highest point over time), "
     "remove (the whole cloth, or one part), list.",
     _o({"action": _actions("create", "collide", "floor", "self_collide", "nail", "pin", "force", "set", "simulate", "remove", "list"), "object": _ANY, "colliders": _NAMES, "points": _INTS,
         "to": _ANY, "type": _ANY, "part": _ANY, "parameters": _DICT, "height": _NUM, "gravity": _BOOL, "subsampling": _NUM, "start": _INT, "end": _INT}, ["action"])),
    ("xsi_hair", "Softimage Hair. action: add (object, polygons to limit it; count, length in scene units, thickness, stiffness, color [r,g,b], tip_color, raw parameters such as FrizzTip or Kink), "
     "set (the same), comb (direction [x,y,z], or normal true), dynamics (stiffness, lower = softer; type of force, default gravity), simulate (start, end), delete, list. "
     "object = the hair or the mesh carrying it. Brush styling is not available.",
     _o({"action": _actions("add", "set", "comb", "dynamics", "simulate", "delete", "list"), "object": _ANY, "polygons": _INTS, "count": _INT, "length": _NUM, "thickness": _NUM,
         "stiffness": _NUM, "color": _VEC, "tip_color": _VEC, "direction": _VEC, "normal": _BOOL, "type": _ANY, "parameters": _DICT, "position": _VEC, "rotation": _VEC,
         "start": _INT, "end": _INT}, ["action"])),
]
