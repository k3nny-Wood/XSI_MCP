# Everyday scene tools of the XsiMcp server: scene layers, deformers, expressions and custom parameter sets.
# Like xsi_extra.py, each tool is a snippet of Python 2.7 that runs inside Softimage.

LAYER = r'''
sc = Application.ActiveProject.ActiveScene
FLAGS = (("visible", "viewvis"), ("renderable", "rendvis"), ("selectable", "selectability"), ("ghosting", "ghosting"))
def layer(name):
    if not name:
        raise Exception("give layer")
    for l in sc.Layers:
        if name in (l.Name, l.FullName):
            return l
    raise Exception("no layer named %s (there are: %s)" % (name, ", ".join(l.Name for l in sc.Layers)))
def describe(l):
    members = [m.Name for m in l.Members]
    d = {"name": l.Name, "current": l.Name == sc.ActiveLayer.Name, "count": len(members), "members": members[:60]}
    for key, par in FLAGS:
        d[key] = l.Parameters(par).Value != 0
    return d
def set_flags(l):
    for key, par in FLAGS:
        if key in ARGS:
            l.Parameters(par).Value = 2 if ARGS[key] else 0
def move(l, objs):
    if objs:
        Application.MoveToLayer(l.FullName, ",".join(find(n).FullName for n in objs))

action = ARGS.get("action", "list")
objs = names(ARGS.get("objects"))
if action == "list":
    result = {"layers": [describe(layer(ARGS["layer"]))] if ARGS.get("layer") else [describe(l) for l in sc.Layers]}
else:
    undo_begin("MCP layer " + action)
    try:
        if action == "create":
            name = ARGS.get("layer") or ARGS.get("name") or "Layer"
            if name in [l.Name for l in sc.Layers]:
                raise Exception("there is already a layer named " + name)
            l = layer(str(Application.SICreateLayer2(None, name)))
            move(l, objs)
            set_flags(l)
            if ARGS.get("current"):
                Application.SetCurrentLayer(l.FullName)
            result = describe(l)
        else:
            l = layer(ARGS.get("layer"))
            if action == "set":
                set_flags(l)
                result = describe(l)
            elif action == "move":
                if not objs:
                    raise Exception("give objects")
                move(l, objs)
                result = describe(l)
            elif action == "set_current":
                Application.SetCurrentLayer(l.FullName)
                result = describe(l)
            elif action == "rename":
                l.Name = ARGS["new_name"]
                result = describe(l)
            elif action == "select":
                Application.SelectObj(",".join(m.FullName for m in l.Members))
                result = describe(l)
            elif action == "delete":
                if l.Name == "Layer_Default":
                    raise Exception("the default layer cannot be deleted")
                members = [m.FullName for m in l.Members]
                default = layer("Layer_Default")
                if members:   # keep the objects
                    Application.MoveToLayer(default.FullName, ",".join(members))
                name = l.Name
                Application.DeleteObj(l.FullName)
                result = {"deleted": name, "moved_to_default": len(members)}
            else:
                raise Exception("unknown action " + action)
    finally:
        undo_end()
'''

DEFORM = r'''
SINGLE = {"bend": "Bend", "twist": "Twist", "taper": "Taper", "push": "Push", "smooth": "Smooth", "randomize": "Randomize",
          "bulge": "Bulge", "shear": "Shear", "fold": "Fold", "qstretch": "QStretch"}
PAIRED = {"shrinkwrap": "ShrinkWrap", "curve": "CrvDeform", "surface": "SrfDeform", "wave": "Wave", "lattice": "Lattice"}
REGIONS = {"modeling": "modelingmarker", "shape": "shapemarker", "animation": "animationmarker", "secondary_shape": "secondaryshapemarker"}
def stack(o):
    return [op for op in o.ActivePrimitive.ConstructionHistory if "marker" not in op.Type]
def listing(o, full):
    # top of the stack first; the operators of a region are listed under its marker
    out, region = [], None
    for op in o.ActivePrimitive.ConstructionHistory:
        if "marker" in op.Type:
            region = ([k for k, v in REGIONS.items() if v == op.Type] or [str(op.Type).replace("marker", "")])[0]
            continue
        d = describe(op, full and op.Type != "geom")
        if op.Type != "geom":
            d["region"] = region
        out.append(d)
    return out
def values(op):
    out = {}
    for p in op.Parameters:
        v = p.Value
        if isinstance(v, (bool, int, float, basestring)):
            out[p.ScriptName] = v
    return out
def describe(op, full=False):
    d = {"operator": op.FullName, "name": op.Name, "type": op.Type}
    if full:
        d["parameters"] = values(op)
    return d
def set_values(op, params):
    known = values(op)
    bad = [k for k in params if k not in known]
    if bad:
        raise Exception("%s has no parameter %s (it has: %s)" % (op.Name, ", ".join(bad), ", ".join(sorted(known))))
    for k, v in params.items():
        op.Parameters(k).Value = v
def operator(name):
    op = Application.Dictionary.GetObject(name, False)
    if op is None and ARGS.get("object"):
        for x in stack(find(ARGS["object"])):
            if name in (x.Name, x.Type, x.FullName.split(".")[-1]):
                return x
    if op is None:
        raise Exception("no operator " + name + " (action list shows the stack)")
    return op
def shape(name):
    o = find(name)
    try:
        o.ActivePrimitive.Geometry.Points
    except Exception:
        raise Exception(name + " is not a lattice, mesh or curve object (give the name apply returned in 'created')")
    return o
def target(o):
    # the object itself, or a cluster of some of its points
    if ARGS.get("cluster"):
        for cl in o.ActivePrimitive.Geometry.Clusters:
            if cl.Name == ARGS["cluster"]:
                return cl.FullName
        raise Exception("no cluster %s on %s" % (ARGS["cluster"], o.Name))
    if ARGS.get("points"):
        cl = o.ActivePrimitive.Geometry.AddCluster("pnt", "Deform_Points", [int(i) for i in ARGS["points"]])
        return cl.FullName
    return o.FullName

action = ARGS.get("action", "list")
if action == "list":
    o = find(ARGS["object"])
    result = {"object": o.FullName, "stack": listing(o, bool(ARGS.get("parameters_too", True)))}
else:
    undo_begin("MCP deform " + action)
    try:
        if action == "apply":
            o = find(ARGS["object"])
            kind = ARGS.get("type", "")
            before = [op.FullName for op in stack(o)]
            created = None
            deformer = find(ARGS["deformer"]) if ARGS.get("deformer") else None
            region = ARGS.get("region", "modeling")
            if region not in REGIONS:
                raise Exception("region must be one of: " + ", ".join(sorted(REGIONS)))
            mode = ("siPersistentOperation", None, ["modeling", "shape", "animation", "secondary_shape"].index(region))
            controls = []
            if kind in SINGLE:
                Application.ApplyOp(SINGLE[kind], target(o), 3, *mode)
            elif kind == "lattice" and deformer is None:
                had = [x.FullName for x in o.FindChildren("*", "lattice")]
                if ARGS.get("points") or ARGS.get("cluster"):
                    Application.GetPrimLattice("Lattice", target(o))
                else:
                    Application.GetPrimLattice("Lattice", o.FullName)
                new = [x for x in Application.ActiveSceneRoot.FindChildren("*", "lattice") if x.FullName not in had]
                mine = [x for x in new if x.Parent.FullName == o.FullName]
                created = (mine or new)[-1]
            elif kind in PAIRED:
                if deformer is None and kind == "wave":
                    Application.GetPrimWave("Wave", None, "wave")
                    deformer = created = Application.Selection(0)
                if deformer is None:
                    raise Exception("give deformer (the %s object)" % kind)
                Application.ApplyOp(PAIRED[kind], target(o) + ";" + deformer.FullName, 3, *mode)
            elif kind == "volume":
                if deformer is None:
                    Application.GetPrimVolumeDeform("SphereVolume", target(o))
                    deformer = created = Application.Selection(0)
                else:
                    if deformer.Type != "volume_deform":
                        raise Exception(deformer.Name + " is not a volume deformer")
                    Application.ApplyPropVolumeOp("PropVolume", target(o) + ";" + deformer.FullName)
                if ARGS.get("center") or ARGS.get("radius"):
                    # in edit mode the volume can be placed without dragging the points along
                    Application.TogglePropVolume(deformer.FullName)
                    try:
                        if ARGS.get("radius"):
                            deformer.ActivePrimitive.Parameters("radius").Value = float(ARGS["radius"])
                        if ARGS.get("center"):
                            for par, val in zip(("posx", "posy", "posz"), ARGS["center"]):
                                deformer.Kinematics.Global.Parameters(par).Value = val
                        o.ActivePrimitive.Geometry.Points.PositionArray   # evaluate while still in edit mode
                    finally:
                        Application.TogglePropVolume(deformer.FullName)
            elif kind == "spine":
                if deformer is None:
                    raise Exception("give deformer (the spine curve)")
                if ARGS.get("points") or ARGS.get("cluster"):
                    raise Exception("a spine deforms the whole object; leave points and cluster out")
                Application.ApplyDeformBySpine(o.FullName + ";" + deformer.FullName)
                if ARGS.get("controls"):   # a null per curve point, clustered in the animation region
                    geo = deformer.ActivePrimitive.Geometry
                    pos = geo.Points.PositionArray
                    for i in range(len(pos[0])):
                        v = XSIMath.CreateVector3(pos[0][i], pos[1][i], pos[2][i])
                        v.MulByTransformationInPlace(deformer.Kinematics.Global.Transform)
                        null = Application.ActiveSceneRoot.AddNull("%s_ctl%d" % (deformer.Name, i))
                        for par, val in zip(("posx", "posy", "posz"), (v.X, v.Y, v.Z)):
                            null.Kinematics.Global.Parameters(par).Value = val
                        cl = geo.AddCluster("pnt", "Ctl%d" % i, [i])
                        Application.ApplyOp("ClusterCenter", cl.FullName + ";" + null.FullName, 3, "siPersistentOperation", None, 2)
                        controls.append(null.FullName)
            elif kind == "cage":
                if deformer is None:
                    raise Exception("give deformer (the cage mesh)")
                Application.ApplyDeformByCage(target(o) + ";" + deformer.FullName, 0)
            elif kind == "cluster_center":
                if not (ARGS.get("points") or ARGS.get("cluster")):
                    raise Exception("give points or cluster")
                what = target(o)
                if deformer is None:   # a null at the middle of the points
                    cl = Application.Dictionary.GetObject(what)
                    pos = o.ActivePrimitive.Geometry.Points.PositionArray
                    ids = [int(i) for i in cl.Elements.Array] if ARGS.get("cluster") else [int(i) for i in ARGS["points"]]
                    mid = [sum(pos[a][i] for i in ids) / float(len(ids)) for a in range(3)]
                    v = XSIMath.CreateVector3(*mid)
                    v.MulByTransformationInPlace(o.Kinematics.Global.Transform)
                    deformer = created = Application.ActiveSceneRoot.AddNull(o.Name + "_handle")
                    for par, val in zip(("posx", "posy", "posz"), (v.X, v.Y, v.Z)):
                        deformer.Kinematics.Global.Parameters(par).Value = val
                Application.ApplyOp("ClusterCenter", what + ";" + deformer.FullName, 3, *mode)
            else:
                raise Exception("type must be one of: " + ", ".join(sorted(list(SINGLE) + list(PAIRED) + ["cage", "cluster_center", "volume", "spine"])))
            new = [op for op in stack(o) if op.FullName not in before]
            if not new:
                raise Exception("Softimage added no operator")
            op = new[0]
            if kind == "shrinkwrap":   # Softimage's own default (along normals) leaves points where their normals miss
                op.Parameters("proj").Value = 2
            if ARGS.get("parameters"):
                set_values(op, ARGS["parameters"])
            result = describe(op, True)
            if created is not None:
                result["created"] = created.FullName
            if kind == "volume":
                result["radius"] = deformer.ActivePrimitive.Parameters("radius").Value
            if controls:
                result["controls"] = controls
        elif action == "reorder":
            o = find(ARGS["object"])
            op = operator(ARGS["operator"])
            where = [k for k in ("before", "after", "region") if ARGS.get(k)]
            if len(where) != 1:
                raise Exception("give one of before, after or region")
            where = where[0]
            history = dict((x.Type, x) for x in o.ActivePrimitive.ConstructionHistory if "marker" in x.Type)
            if where == "region":
                if ARGS["region"] not in REGIONS:
                    raise Exception("region must be one of: " + ", ".join(sorted(REGIONS)))
                ref = history[REGIONS[ARGS["region"]]]
            else:
                ref = operator(ARGS[where])
            mine = [x.FullName for x in stack(o)]
            for x in [op] + ([] if where == "region" else [ref]):
                if x.FullName not in mine:
                    raise Exception("%s is not in the stack of %s" % (x.FullName, o.Name))
                if x.Type == "geom":
                    raise Exception("the geometry stays at the bottom of the stack")
            if op.FullName == ref.FullName:
                raise Exception("give two different operators")
            move = Application.MoveOperatorAfter if where == "after" else Application.MoveOperatorBefore
            move(o.ActivePrimitive.FullName, op.FullName, ref.FullName)
            result = {"object": o.FullName, "stack": listing(o, False)}
        elif action == "set":
            op = operator(ARGS["operator"])
            set_values(op, ARGS.get("parameters") or {})
            result = describe(op, True)
        elif action in ("mute", "unmute"):
            op = operator(ARGS["operator"])
            op.Parameters("mute").Value = action == "mute"
            result = describe(op, True)
        elif action == "delete":
            op = operator(ARGS["operator"])
            name = op.FullName
            Application.DeleteObj(name)
            result = {"deleted": name}
        elif action == "move_points":   # reshape a lattice, cage or deforming curve
            o = shape(ARGS["object"])
            geo = o.ActivePrimitive.Geometry
            arr = [list(a) for a in geo.Points.PositionArray]
            count = len(arr[0])
            ids = [int(i) for i in ARGS.get("points") or []]
            if not ids:
                raise Exception("give points")
            if any(i < 0 or i >= count for i in ids):
                raise Exception("point numbers run from 0 to %d" % (count - 1))
            offsets, positions = ARGS.get("offsets"), ARGS.get("positions")
            if not offsets and not positions:
                raise Exception("give offsets or positions")
            given = offsets or positions
            if len(given) not in (1, len(ids)):
                raise Exception("give one vector, or one per point")
            for n, i in enumerate(ids):
                vec = given[n if len(given) > 1 else 0]
                for a in range(3):
                    arr[a][i] = arr[a][i] + vec[a] if offsets else vec[a]
            geo.Points.PositionArray = arr
            result = {"object": o.FullName, "moved": len(ids), "points": count}
        elif action == "points":   # where the points of a lattice, cage or curve are
            o = shape(ARGS["object"])
            arr = o.ActivePrimitive.Geometry.Points.PositionArray
            limit = int(ARGS.get("limit", 200))
            result = {"object": o.FullName, "count": len(arr[0]), "positions": [[round(arr[a][i], 4) for a in range(3)] for i in range(min(limit, len(arr[0])))]}
        elif action == "freeze":
            o = find(ARGS["object"])
            if ARGS.get("modeling_only"):
                Application.FreezeModeling(o.FullName)
            else:
                Application.FreezeObj(o.FullName)
            result = {"object": o.FullName, "stack": [describe(op) for op in stack(o)]}
        else:
            raise Exception("unknown action " + action)
    finally:
        undo_end()
'''

EXPRESSION = r'''
def parameter(name):
    p = find(name)
    if not hasattr(p, "Value"):
        raise Exception(name + " is not a parameter (give one like cube.kine.local.posx)")
    return p
def current(p):
    s = p.Source
    if s is None:
        return None, None
    if str(s.Type) == "Expression":
        return "expression", s.Parameters("definition").Value
    return "animation", None
def loose(text):
    return "".join((text or "").split()).lower()
def describe(p):
    kind, text = current(p)
    d = {"parameter": p.FullName, "value": p.Value}
    if kind == "expression":
        d["expression"] = text
    elif kind:
        d["driven_by"] = "animation or another source"
    return d

action = ARGS.get("action", "set")
targets = names(ARGS.get("targets") or ARGS.get("target"))
if action == "list":
    o = find(ARGS["object"])
    found = o.NodeAnimatedParameters(K.siExpressionSource)
    result = {"object": o.FullName, "expressions": [describe(p) for p in found]}
elif action == "get":
    result = [describe(parameter(t)) for t in targets]
else:
    if not targets:
        raise Exception("give target (a parameter full name)")
    undo_begin("MCP expression " + action)
    try:
        result = []
        for t in targets:
            p = parameter(t)
            kind, old = current(p)
            if action == "remove":
                if kind != "expression":
                    raise Exception(p.FullName + " has no expression")
                Application.DeleteObj(p.Source.FullName)
            elif action == "set":
                text = ARGS["expression"]
                if kind == "animation":
                    if not ARGS.get("replace"):
                        raise Exception(p.FullName + " is already animated; pass replace true to remove that animation")
                    Application.RemoveAnimation(p.FullName, None, "", "", "", "")
                Application.AddExpr(p.FullName, text, True)
                kind, now = current(parameter(t))
                # Softimage ignores an expression it cannot read without raising: check that it took
                if kind != "expression" or (now == old and loose(now) != loose(text)):
                    raise Exception("Softimage rejected the expression for %s: %s (check object and parameter names)" % (p.FullName, text))
            else:
                raise Exception("unknown action " + action)
            result.append(describe(parameter(t)))
    finally:
        undo_end()
'''

CUSTOM = r'''
TYPES = {"float": 5, "int": 3, "bool": 11, "string": 8}
BACK = {5: "float", 4: "float", 3: "int", 2: "int", 11: "bool", 8: "string"}
def sets_of(o):
    return [p for p in o.Properties if p.Type == "customparamset"]
def pset(name):
    p = find(name)
    if p.Type != "customparamset":
        found = sets_of(p) if hasattr(p, "Properties") else []
        if len(found) == 1:
            return found[0]
        raise Exception(name + " is not a custom parameter set (give object.SetName)")
    return p
def par(ps, name):
    for q in ps.Parameters:
        if q.ScriptName == name:
            return q
    raise Exception("no parameter %s in %s (it has: %s)" % (name, ps.FullName, ", ".join(q.ScriptName for q in ps.Parameters)))
def one(q):
    d = {"name": q.ScriptName, "path": q.FullName, "type": BACK.get(q.ValueType, q.ValueType), "value": q.Value}
    if d["type"] in ("float", "int"):
        d["min"], d["max"] = q.Min, q.Max
    if q.Name != q.ScriptName:
        d["label"] = q.Name
    return d
def describe(ps):
    return {"set": ps.FullName, "parameters": [one(q) for q in ps.Parameters]}
def add(ps, spec):
    name = spec["name"]
    if name in [q.ScriptName for q in ps.Parameters]:
        raise Exception("%s already has a parameter %s" % (ps.FullName, name))
    kind = spec.get("type")
    if not kind:
        v = spec.get("value")
        kind = "bool" if isinstance(v, bool) else "int" if isinstance(v, (int, long)) else "string" if isinstance(v, basestring) else "float"
    vt = TYPES[kind]
    if kind in ("float", "int"):
        conv = float if kind == "float" else int
        value = conv(spec.get("value", 0))
        lo = conv(spec.get("min", min(0 if kind == "int" else 0.0, value)))
        hi = conv(spec.get("max", max(10 if kind == "int" else 1.0, value)))
        q = ps.AddParameter2(name, vt, value, lo, hi, conv(spec.get("slider_min", lo)), conv(spec.get("slider_max", hi)), 0, 5, spec.get("label", name))
    else:
        value = bool(spec.get("value", False)) if kind == "bool" else unicode(spec.get("value", ""))
        q = ps.AddParameter3(name, vt, value)

action = ARGS.get("action", "list")
if action == "list":
    if ARGS.get("set"):
        result = describe(pset(ARGS["set"]))
    else:
        result = {"sets": [describe(p) for p in sets_of(find(ARGS["object"]))]}
else:
    undo_begin("MCP custom parameters " + action)
    try:
        if action == "create":
            o = find(ARGS["object"])
            name = ARGS.get("name", "Controls")
            if name in [p.Name for p in o.Properties]:
                raise Exception("%s already has %s" % (o.Name, name))
            ps = o.AddProperty("Custom_parameter_list", False, name)
            for spec in ARGS.get("parameters") or []:
                add(ps, spec)
            result = describe(ps)
        else:
            ps = pset(ARGS.get("set") or ARGS.get("object"))
            if action == "add":
                for spec in ARGS.get("parameters") or []:
                    add(ps, spec)
                result = describe(ps)
            elif action == "set":
                for k, v in (ARGS.get("values") or {}).items():
                    par(ps, k).Value = v
                result = describe(ps)
            elif action == "remove":
                for n in names(ARGS.get("names")):
                    Application.RemoveCustomParam(par(ps, n).FullName)
                result = describe(ps)
            elif action == "proxy":   # sliders that are the parameters of other objects
                for t in names(ARGS.get("targets")):
                    p = find(t)
                    label = ARGS.get("name") if len(names(ARGS.get("targets"))) == 1 else None
                    ps.AddProxyParameter(p.FullName, label or p.FullName.replace(".", "_"))
                result = describe(ps)
            elif action == "delete":
                name = ps.FullName
                Application.DeleteObj(name)
                result = {"deleted": name}
            else:
                raise Exception("unknown action " + action)
    finally:
        undo_end()
'''


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


_NAMES = {"type": "array", "items": {"type": "string"}}
_INTS = {"type": "array", "items": {"type": "integer"}}
_VECS = {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}
_ANY = {"type": "string"}

SNIPPETS = {"xsi_layer": (LAYER, 60), "xsi_deform": (DEFORM, 120), "xsi_expression": (EXPRESSION, 60), "xsi_custom_params": (CUSTOM, 60)}

TOOLS = [
    ("xsi_layer", "Scene layers. action: list (layer = just one), create (layer = name, objects, current true to make it current), move (layer, objects), set (layer, visible / renderable / selectable / ghosting), "
     "set_current (new objects go there), rename (new_name), select (its objects), delete (its objects go to the default layer).",
     _o({"action": {"type": "string", "enum": ["list", "create", "move", "set", "set_current", "rename", "select", "delete"]}, "layer": _ANY, "name": _ANY, "new_name": _ANY,
         "objects": _NAMES, "visible": {"type": "boolean"}, "renderable": {"type": "boolean"}, "selectable": {"type": "boolean"}, "ghosting": {"type": "boolean"}, "current": {"type": "boolean"}}, ["action"])),
    ("xsi_deform", "Deformers and the operator stack. action: apply (object, type bend|twist|taper|push|smooth|randomize|bulge|shear|fold|qstretch, or with a deformer object: shrinkwrap (target surface; every point goes to the closest surface unless parameters.proj says otherwise: 0 along normals), curve, surface, cage; "
     "lattice (made around the object unless deformer is given), wave (made unless given), cluster_center (points or cluster; a handle null is made unless deformer is given). parameters {name: value} sets the operator; "
     "points or cluster limits it to part of the mesh), type volume (a sphere of influence is made unless deformer is an existing volume_deform; center [x,y,z] and radius place it without moving anything, then move / rotate / scale that volume to deform), type spine (deformer = a curve; the mesh follows what is animated on the curve - editing the curve points directly only changes its rest shape, so pass controls true to get one null per curve point to move), region modeling|shape|animation|secondary_shape picks the construction region (default modeling). reorder (object, operator, then before or after = another operator, in evaluation order (after = higher in the stack), or region = move to the top of that region), list (object: its stack with parameters), set (operator, parameters), mute / unmute / delete (operator), "
     "points / move_points (object = a lattice, cage or curve: points [indices], offsets or positions [[x,y,z],...]), freeze (object; modeling_only keeps animation operators).",
     _o({"action": {"type": "string", "enum": ["apply", "reorder", "list", "set", "mute", "unmute", "delete", "points", "move_points", "freeze"]}, "object": _ANY, "type": _ANY, "deformer": _ANY, "operator": _ANY,
         "parameters": {"type": "object"}, "points": _INTS, "cluster": _ANY, "offsets": _VECS, "positions": _VECS, "limit": {"type": "integer"}, "modeling_only": {"type": "boolean"},
         "before": _ANY, "after": _ANY, "region": _ANY, "center": {"type": "array", "items": {"type": "number"}}, "radius": {"type": "number"}, "controls": {"type": "boolean"}}, ["action"])),
    ("xsi_expression", "Expressions on parameters. action: set (default; target or targets = parameter full names like cube.kine.local.posx, expression e.g. 'sphere.kine.local.posy * 2' or 'sin(fc * 10)'; replace true if the parameter is already animated), "
     "get (target), list (object: all its expressions), remove (target).",
     _o({"action": {"type": "string", "enum": ["set", "get", "list", "remove"]}, "target": _ANY, "targets": _NAMES, "expression": _ANY, "object": _ANY, "replace": {"type": "boolean"}})),
    ("xsi_custom_params", "Custom parameter sets (control sliders). action: create (object, name, parameters [{name, type float|int|bool|string, value, min, max, slider_min, slider_max, label}]), add (set = object.SetName, parameters), "
     "set (set, values {name: value}), remove (set, names), proxy (set, targets = parameters of other objects to show here; name for a single one), list (object or set), delete (set). "
     "Drive other things from them with xsi_expression.",
     _o({"action": {"type": "string", "enum": ["create", "add", "set", "remove", "proxy", "list", "delete"]}, "object": _ANY, "set": _ANY, "name": _ANY,
         "parameters": {"type": "array", "items": {"type": "object"}}, "values": {"type": "object"}, "names": _NAMES, "targets": _NAMES}, ["action"])),
]
