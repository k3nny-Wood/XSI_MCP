# GATOR (attribute transfer between meshes) and animation mixer tools of the XsiMcp server.
# Like xsi_extra.py, each tool is a snippet of Python 2.7 that runs inside Softimage.

GATOR = r'''
KINDS = {"uv": "uvspace", "vertex_color": "vertexcolor", "weight_map": "wtmap", "material": "material"}
def mesh(name):
    o = find(name)
    if o.Type != "polymsh":
        raise Exception(o.FullName + " is not a polygon mesh")
    return o
def cluster_props(o, kind):
    return [p.FullName for cl in o.ActivePrimitive.Geometry.Clusters for p in cl.Properties if p.Type == kind]
def deformers(o):
    return [x.Name for e in o.Envelopes for x in e.Deformers]
def describe(o):
    out = {"object": o.FullName, "clusters": {cl.Name: [p.Name for p in cl.Properties] for cl in o.ActivePrimitive.Geometry.Clusters},
           "material": o.Material.Name}
    if o.Envelopes.Count:
        out["envelope_deformers"] = deformers(o)
    return out

target = mesh(ARGS["target"])
sources = [mesh(n) for n in names(ARGS.get("sources") or ARGS.get("source"))]
if not sources:
    raise Exception("give source (or sources)")
what = names(ARGS.get("what")) or ["all"]
unknown = [w for w in what if w not in KINDS and w not in ("all", "envelope")]
if unknown:
    raise Exception("what must be all, envelope or one of " + ", ".join(sorted(KINDS)))
everything = "all" in what
weights = [p for s in sources for p in cluster_props(s, "envweights")]
for w in what:   # fail before changing anything
    if w == "envelope" and not weights:
        raise Exception("no source has an envelope")
    if w in ("uv", "vertex_color", "weight_map") and not any(cluster_props(s, KINDS[w]) for s in sources):
        raise Exception("no source has a " + w.replace("_", " "))
if "envelope" in what and target.Envelopes.Count:
    raise Exception(target.Name + " already has an envelope: remove it first (xsi_envelope remove), or copy weights with xsi_envelope copy")

notes = []
undo_begin("MCP GATOR")
try:
    before = [x.FullName for x in target.ActivePrimitive.ConstructionHistory]
    Application.ApplyGenOp("Gator", "", ";".join([target.FullName] + [s.FullName for s in sources]), 3, "siPersistentOperation", "siKeepGenOpInputs", None)
    new = [x for x in target.ActivePrimitive.ConstructionHistory if x.FullName not in before and x.Type == "TransferAttributes"]
    if not new:
        raise Exception("Softimage added no GATOR operator")
    op = new[0]
    for k, v in (ARGS.get("parameters") or {}).items():
        op.Parameters(k).Value = v
    if everything:
        Application.TransferAllPropertiesAcrossGenOp(op, target.FullName, "", True, True)
    else:
        for w in what:
            if w in KINDS:
                Application.TransferAllPropertiesAcrossGenOp(op, target.FullName, KINDS[w], True, False)
    if weights and (everything or "envelope" in what):
        if target.Envelopes.Count:
            notes.append("envelope weights not transferred: the target already has an envelope")
        else:
            Application.TransferClusterPropertiesAcrossGenOp(op, target.FullName, ",".join(weights), "", False)
    name = op.FullName
    if ARGS.get("freeze"):
        Application.FreezeModeling(target.FullName)
        notes.append("frozen: the target no longer depends on the source")
    else:
        notes.append("live: the GATOR operator (%s) still reads the source; freeze true bakes it" % name)
    result = describe(target)
    result["notes"] = notes
finally:
    undo_end()
'''

MIXER = r'''
EXTRAP = {"none": 0, "hold": 1, "cycle": 2, "bounce": 3}
BACK = dict((v, k) for k, v in EXTRAP.items())
COUNT = {"hold": "timehold", "cycle": "nbcycles", "bounce": "nbbounces"}
model_name = ARGS.get("model") or "Scene_Root"
model = Application.ActiveSceneRoot if model_name == "Scene_Root" else find(model_name)
if model.Type not in ("#model", "root") and model.Name != "Scene_Root":
    raise Exception(model.FullName + " is not a model")
def sources():
    return list(model.Sources)
def source(name):
    for s in sources():
        if name in (s.Name, s.FullName):
            return s
    raise Exception("no action %s on %s (it has: %s)" % (name, model.Name, ", ".join(s.Name for s in sources()) or "none"))
def tracks():
    return list(model.Mixer.Tracks) if model.HasMixer() else []
def track(name):
    for t in tracks():
        if name in (t.Name, t.FullName):
            return t
    raise Exception("no track %s (there are: %s)" % (name, ", ".join(t.Name for t in tracks()) or "none"))
def clip(name):
    found = [c for t in tracks() for c in t.Clips if name in (c.Name, c.FullName, t.Name + "." + c.Name)]
    if len(found) != 1:
        every = [t.Name + "." + c.Name for t in tracks() for c in t.Clips]
        raise Exception("%s clip %s (there are: %s)" % ("more than one" if found else "no", name, ", ".join(every) or "none"))
    return found[0]
def tc(c, key):
    return c.TimeControl.Parameters(key)
def act(c, key):
    return find(c.FullName + ".actionclip." + key)
def source_length(s):
    return s.Parameters("FrameEnd").Value - s.Parameters("FrameStart").Value + 1
def span(c):
    return tc(c, "startoffset").Value, tc(c, "startoffset").Value + tc(c, "duration").Value
def taken(c):   # the frames a clip covers on its track, held / cycled regions included
    return min(tc(c, "resin").Value, span(c)[0]), max(tc(c, "resout").Value, span(c)[1])
def free(t, start, length, ignore=None):
    return all(c.FullName == ignore or start >= taken(c)[1] - 1e-4 or start + length <= taken(c)[0] + 1e-4 for c in t.Clips)
def new_track(name=None):
    return find(str(Application.AddTrack(model.FullName, None, 0, name)))
def place(track_name, start, length):
    # Softimage moves a clip somewhere unexpected when it would overlap another on its track
    if track_name:
        found = [t for t in tracks() if track_name in (t.Name, t.FullName)]
        t = found[0] if found else new_track(track_name)
        if not free(t, start, length):
            raise Exception("frames %g-%g are taken on track %s: give another track or start" % (start, start + length - 1, t.Name))
        return t
    for t in tracks():
        if t.Type == "TrackAnimationType" and free(t, start, length):
            return t
    return new_track()
def clip_info(c):
    d = {"clip": c.Name, "path": c.FullName, "start": round(span(c)[0], 3), "duration": round(tc(c, "duration").Value, 3), "speed": tc(c, "scale").Value,
         "clip_in": tc(c, "clipin").Value, "clip_out": tc(c, "clipout").Value}
    try:
        d["action"] = c.Source.Name
    except Exception:
        pass
    try:
        d["weight"] = round(act(c, "weight").Value, 4)
        d["active"] = act(c, "active").Value
    except Exception:
        pass
    for side, key in (("before", "extrapbef"), ("after", "extrapaft")):
        kind = BACK.get(tc(c, key + "_type").Value)
        if kind and kind != "none":
            d[side] = kind
            d[side + "_count"] = tc(c, key + "_" + COUNT[kind]).Value
    return d
def source_info(s):
    d = {"action": s.Name, "path": s.FullName}
    try:
        d["frames"] = [s.Parameters("FrameStart").Value, s.Parameters("FrameEnd").Value]
        d["parameters"] = [i.Name for i in s.SourceItems][:60]
    except Exception:
        pass
    return d
def overview():
    out = {"model": model.Name, "actions": [source_info(s) for s in sources()],
           "tracks": [{"track": t.Name, "muted": t.Parameters("mute").Value, "solo": t.Parameters("solo").Value, "clips": [clip_info(c) for c in t.Clips]} for t in tracks()]}
    if model.HasMixer():
        out["transitions"] = [x.Name for x in model.Mixer.Transitions]
    return out
def set_clip(c):
    if ARGS.get("clip_in") is not None:
        tc(c, "clipin").Value = ARGS["clip_in"]
    if ARGS.get("clip_out") is not None:
        tc(c, "clipout").Value = ARGS["clip_out"]
    if ARGS.get("speed") is not None:
        tc(c, "scale").Value = float(ARGS["speed"])
    for side, key in (("before", "extrapbef"), ("after", "extrapaft")):
        kind = ARGS.get(side)
        if kind:
            tc(c, key + "_type").Value = EXTRAP[kind]
            if kind in COUNT:
                tc(c, key + "_" + COUNT[kind]).Value = ARGS.get("count", 100 if kind == "hold" else 1)
    if ARGS.get("weight") is not None:
        act(c, "weight").Value = float(ARGS["weight"])
    if ARGS.get("active") is not None:
        act(c, "active").Value = bool(ARGS["active"])
def add_clip(s, start):
    length = source_length(s) / float(ARGS.get("speed") or 1.0)
    t = place(ARGS.get("track"), start, length)
    c = find(str(Application.AddClip(model.FullName, s.FullName, None, t.FullName, start, ARGS.get("clip_name"))))
    set_clip(c)
    return c
def gather():
    out = [find(p).FullName for p in names(ARGS.get("parameters"))]
    for n in names(ARGS.get("objects")):
        o = find(n)
        found = []
        if ARGS.get("pose"):
            found = [o.Kinematics.Local.Parameters(k).FullName for k in ("posx", "posy", "posz", "rotx", "roty", "rotz", "sclx", "scly", "sclz")]
        else:
            for kind in (K.siFCurveSource, K.siExpressionSource):
                found += [p.FullName for p in (o.NodeAnimatedParameters(kind) or [])]
        if not found:
            raise Exception(o.Name + " has no animation to store (pose true stores its current transform)")
        out += found
    if not out:
        raise Exception("give objects or parameters")
    return out

action = ARGS.get("action", "list")
if action == "list":
    result = overview()
else:
    undo_begin("MCP mixer " + action)
    try:
        if action == "store":
            params = gather()
            if not ARGS.get("pose"):
                still = [p for p in params if find(p).Source is None]
                if still:
                    raise Exception("not animated: %s (pose true stores current values)" % ", ".join(still))
            before = [s.FullName for s in sources()]
            remove = bool(ARGS.get("remove_animation", not ARGS.get("pose")))
            Application.SIStoreAction(model.FullName, ",".join(params), 1 if ARGS.get("pose") else 6, ARGS.get("name", "action"), remove, False, 1, 100, False, False)
            new = [s for s in sources() if s.FullName not in before]
            if not new:
                raise Exception("Softimage stored no action (the parameters must belong to the model %s)" % model.Name)
            s = new[0]
            if ARGS.get("start") is not None and ARGS.get("end") is not None:
                s.Parameters("FrameStart").Value = ARGS["start"]
                s.Parameters("FrameEnd").Value = ARGS["end"]
            result = source_info(s)
            if ARGS.get("add_clip"):
                result["clip"] = clip_info(add_clip(s, s.Parameters("FrameStart").Value))
        elif action == "add_clip":
            s = source(ARGS.get("name") or "")
            start = ARGS.get("start")
            result = clip_info(add_clip(s, s.Parameters("FrameStart").Value if start is None else start))
        elif action == "set_clip":
            c = clip(ARGS["clip"])
            set_clip(c)
            if ARGS.get("start") is not None or ARGS.get("track"):
                start = span(c)[0] if ARGS.get("start") is None else ARGS["start"]
                if ARGS.get("track"):
                    found = [t for t in tracks() if ARGS["track"] in (t.Name, t.FullName)]
                    t = found[0] if found else new_track(ARGS["track"])
                else:
                    t = [t for t in tracks() if c.FullName in [x.FullName for x in t.Clips]][0]
                if not free(t, start, tc(c, "duration").Value, c.FullName):
                    raise Exception("those frames are taken on track " + t.Name)
                short = c.Name
                if c.FullName not in [x.FullName for x in t.Clips]:
                    Application.MoveClipToTrack(model.FullName, c.FullName, None, t.FullName, start)
                    c = [x for x in t.Clips if x.Name == short][0]
                tc(c, "startoffset").Value = start   # (MoveClipToTrack counts from the start of a held or cycled region)
            if ARGS.get("new_name"):
                c.Name = ARGS["new_name"]
            result = clip_info(c)
        elif action == "copy_clip":
            c = clip(ARGS["clip"])
            start = ARGS["start"]
            t = place(ARGS.get("track"), start, tc(c, "duration").Value)
            result = clip_info(find(str(Application.CopyClipToTrack(model.FullName, c.FullName, None, t.FullName, start))))
        elif action == "delete_clip":
            c = clip(ARGS["clip"])
            name = c.FullName
            Application.DeleteObj(name)
            result = {"deleted": name}
        elif action == "key_weight":
            c = clip(ARGS["clip"])
            w = act(c, "weight")
            keys = ARGS.get("keys") or []
            if not keys:
                raise Exception("give keys [[frame, weight], ...]")
            for frame, value in keys:
                Application.SaveKey(w.FullName, frame, value)
            result = {"clip": c.FullName, "weight_parameter": w.FullName, "keys": len(keys)}
        elif action == "transition":
            a, b = clip(ARGS["clip"]), clip(ARGS["to_clip"])
            made = Application.AddTransition(a.FullName, b.FullName, 0, ARGS.get("name"))
            result = {"transition": str(made), "from": a.Name, "to": b.Name}
        elif action == "add_track":
            result = {"track": new_track(ARGS.get("track")).FullName}
        elif action == "set_track":
            t = track(ARGS["track"])
            for key, par in (("mute", "mute"), ("solo", "solo")):
                if ARGS.get(key) is not None:
                    t.Parameters(par).Value = bool(ARGS[key])
            if ARGS.get("new_name"):
                t.Name = ARGS["new_name"]
            result = {"track": t.FullName, "muted": t.Parameters("mute").Value, "solo": t.Parameters("solo").Value}
        elif action == "delete_track":
            name = track(ARGS["track"]).FullName
            Application.DeleteObj(name)
            result = {"deleted": name}
        elif action == "apply":   # the action's curves go back onto the parameters
            s = source(ARGS.get("name") or "")
            Application.ApplyAction(s.FullName, model.FullName, False, s.Parameters("FrameStart").Value, s.Parameters("FrameEnd").Value, False, False)
            result = {"applied": s.Name, "note": "clips on the mixer still override these curves until deleted or muted"}
        elif action == "delete_action":
            s = source(ARGS.get("name") or "")
            name = s.FullName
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
_ANY = {"type": "string"}
_NUM = {"type": "number"}
_BOOL = {"type": "boolean"}
_EXTRAP = {"type": "string", "enum": ["none", "hold", "cycle", "bounce"]}

SNIPPETS = {"xsi_gator": (GATOR, 300), "xsi_mixer": (MIXER, 120)}

TOOLS = [
    ("xsi_gator", "GATOR: transfer attributes from one or more meshes onto a mesh with different topology, by position (the meshes should overlap in space). "
     "target, source (or sources), what: ['all'] (default: UVs, vertex colours, weight maps, clusters, materials and envelope weights) or any of uv, vertex_color, weight_map, material, envelope. "
     "freeze true bakes the result so the source can be deleted (it freezes the target's modeling stack); otherwise it stays live. parameters {name: value} sets the GATOR operator.",
     _o({"target": _ANY, "source": _ANY, "sources": _NAMES, "what": _NAMES, "freeze": _BOOL, "parameters": {"type": "object"}}, ["target"])),
    ("xsi_mixer", "Animation mixer (action clips) of a model (model, default Scene_Root; for a model use the model's name). action: list, "
     "store (name, objects = their animation, or parameters = full names; pose true stores current values; start, end set the action's range; remove_animation default true; add_clip true puts a clip on the timeline), "
     "add_clip (name = action, start, track, clip_name), set_clip (clip, start, track, speed, clip_in, clip_out, weight, active, before / after = none|hold|cycle|bounce with count, new_name), copy_clip (clip, start, track), delete_clip, "
     "key_weight (clip, keys [[frame, weight]]: blends overlapping clips on different tracks), transition (clip, to_clip), add_track (track), set_track (track, mute, solo, new_name), delete_track, "
     "apply (name: put the action's curves back on the parameters), delete_action (name).",
     _o({"action": {"type": "string", "enum": ["list", "store", "add_clip", "set_clip", "copy_clip", "delete_clip", "key_weight", "transition", "add_track", "set_track", "delete_track", "apply", "delete_action"]},
         "model": _ANY, "name": _ANY, "objects": _NAMES, "parameters": _NAMES, "pose": _BOOL, "remove_animation": _BOOL, "add_clip": _BOOL, "start": _NUM, "end": _NUM, "clip": _ANY, "to_clip": _ANY,
         "clip_name": _ANY, "new_name": _ANY, "track": _ANY, "speed": _NUM, "clip_in": _NUM, "clip_out": _NUM, "weight": _NUM, "active": _BOOL, "before": _EXTRAP, "after": _EXTRAP, "count": _NUM,
         "keys": {"type": "array", "items": {"type": "array", "items": _NUM}}, "mute": _BOOL, "solo": _BOOL}, ["action"])),
]
