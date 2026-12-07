# Rigging and texture tools of the XsiMcp server: envelopes and weights.  Like xsi_extra.py, each tool is a snippet of Python 2.7
# that runs inside Softimage (ARGS, find, names, undo_begin / undo_end are defined by xsi_extra's header).

MESH_COMMON = r'''
def mesh(name):
    o = find(name)
    if o.Type != "polymsh":
        raise Exception(o.FullName + " is not a polygon mesh (it is " + o.Type + ")")
    return o
def rest_geometry(o):
    # the shape before envelopes and animation operators
    try:
        return o.ActivePrimitive.GetGeometry2(Application.GetValue("PlayControl.Current"), K.siConstructionModeModeling)
    except Exception:
        return o.ActivePrimitive.Geometry
def positions(o, world=False):
    x, y, z = rest_geometry(o).Points.PositionArray
    pts = list(zip(x, y, z))
    if world:
        t = o.Kinematics.Global.Transform
        out = []
        for p in pts:
            v = XSIMath.MapObjectPositionToWorldSpace(t, XSIMath.CreateVector3(p[0], p[1], p[2]))
            out.append((v.X, v.Y, v.Z))
        return out
    return pts
def polygons(o):
    import win32com.client.dynamic
    verts, data = win32com.client.dynamic.Dispatch(rest_geometry(o)._oleobj_).Get2()   # the typed wrapper has no Get2
    out, i = [], 0
    while i < len(data):
        n = data[i]
        out.append(list(data[i + 1:i + 1 + n]))
        i += n + 1
    return out
def cluster_points(o, name, kind):
    for cl in o.ActivePrimitive.Geometry.Clusters:
        if cl.Name == name and cl.Type == kind:
            return list(cl.Elements.Array)
    raise Exception("%s has no %s cluster named %s" % (o.FullName, {"pnt": "point", "poly": "polygon"}.get(kind, kind), name))
'''

ENVELOPE = MESH_COMMON + r'''
def envelope(o, needed=True):
    if o.Envelopes.Count:
        return o.Envelopes(0)
    if needed:
        raise Exception(o.FullName + " has no envelope (use action apply)")
    return None
def weight_property(o):
    for cl in o.ActivePrimitive.Geometry.Clusters:
        for p in cl.Properties:
            if p.Type == "envweights":
                return p
    raise Exception("no envelope weight property on " + o.FullName)
def deformer_names(env):
    return [d.FullName for d in env.Deformers]
def read_weights(env):
    return [list(column) for column in env.Weights.Array]     # [deformer][point], 0 to 100
def write_weights(o, w):
    weight_property(o).Elements.Array = w
def which(env, name):
    full = deformer_names(env)
    if name in full:
        return full.index(name)
    short = [i for i, d in enumerate(env.Deformers) if d.Name == name]
    if len(short) == 1:
        return short[0]
    raise Exception("%s is %s of this envelope; its deformers are %s" % (name, "ambiguous as a deformer" if short else "not a deformer", ", ".join(full)))
def expand(list_):
    # a chain root stands for its bones
    out = []
    for n in list_:
        d = find(n)
        if d.Type == "root":
            out += [b.FullName for b in d.Bones]
        else:
            out.append(d.FullName)
    return out
def chosen_points(o, required=False):
    # -> {point: falloff 0..1}
    pts = positions(o, ARGS.get("space", "local") == "global")
    n = len(pts)
    sel = None
    if ARGS.get("points") is not None:
        sel = dict((int(i), 1.0) for i in ARGS["points"])
    elif ARGS.get("cluster"):
        sel = dict((i, 1.0) for i in cluster_points(o, ARGS["cluster"], "pnt"))
    elif ARGS.get("box"):
        lo, hi = ARGS["box"]["min"], ARGS["box"]["max"]
        sel = dict((i, 1.0) for i, p in enumerate(pts) if all(lo[a] <= p[a] <= hi[a] for a in range(3)))
    elif ARGS.get("sphere"):
        c, r = ARGS["sphere"]["center"], float(ARGS["sphere"]["radius"])
        inner = float(ARGS["sphere"].get("inner", r))
        sel = {}
        for i, p in enumerate(pts):
            d = sum((p[a] - c[a]) ** 2 for a in range(3)) ** 0.5
            if d <= r:
                sel[i] = 1.0 if d <= inner or r <= inner else (r - d) / (r - inner)
    if sel is None:
        if required:
            raise Exception("say which points: points, cluster, box or sphere (or points of the whole mesh with box)")
        sel = dict((i, 1.0) for i in range(n))
    if not sel:
        raise Exception("no points match")
    if min(sel) < 0 or max(sel) >= n:
        raise Exception("point index out of range (the mesh has %d points)" % n)
    return sel
def apply_values(w, point, values, held, normalize):
    # sets values {deformer index: weight} on one point; with normalize the others are scaled so that the total stays 100
    for d, v in values.items():
        w[d][point] = max(0.0, min(100.0, v))
    if not normalize:
        return
    fixed = sum(w[d][point] for d in held if d not in values)
    room = max(0.0, 100.0 - fixed)
    asked = sum(w[d][point] for d in values)
    if asked > room and asked > 0:
        for d in values:
            w[d][point] *= room / asked
        asked = room
    others = [d for d in range(len(w)) if d not in values and d not in held]
    total = sum(w[d][point] for d in others)
    rest = room - asked
    if total > 1e-6:
        for d in others:
            w[d][point] *= rest / total
    elif rest > 1e-6 and asked > 1e-6:
        for d in values:                 # nothing else to give the remainder to
            w[d][point] *= room / asked
def normalise_point(w, point):
    total = sum(c[point] for c in w)
    if total > 1e-6:
        for c in w:
            c[point] *= 100.0 / total
def info(o):
    env = envelope(o)
    w = read_weights(env)
    n = len(w[0]) if w else 0
    totals = [sum(c[p] for c in w) for p in range(n)]
    used = [sum(1 for c in w if c[p] > 1e-3) for p in range(n)]
    return {"mesh": o.FullName, "points": n,
            "deformers": [{"name": d, "points": sum(1 for v in w[i] if v > 1e-3), "average": round(sum(w[i]) / max(1, n), 2)} for i, d in enumerate(deformer_names(env))],
            "most_influences_on_a_point": max(used) if used else 0, "unweighted_points": sum(1 for t in totals if t < 1e-3),
            "points_not_summing_to_100": sum(1 for t in totals if t >= 1e-3 and abs(t - 100) > 0.5)}
def swap_side(name):
    import re
    table = {"l": "r", "r": "l", "lf": "rt", "rt": "lf", "left": "right", "right": "left"}
    def same_case(src, new):
        return new.upper() if src.isupper() else new.capitalize() if src[0].isupper() else new
    parts = re.split(r"([_.\- ])", name)
    out = [same_case(p, table[p.lower()]) if p.lower() in table else p for p in parts]
    s = "".join(out)
    if s == name:
        s = re.sub("Left|Right|left|right", lambda m: same_case(m.group(0), table[m.group(0).lower()]), name)
    return s
def closest_on_triangle(p, a, b, c):
    # -> (squared distance, barycentric weights); Ericson, Real-Time Collision Detection 5.1.5
    def sub(u, v): return (u[0] - v[0], u[1] - v[1], u[2] - v[2])
    def dot(u, v): return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
    def done(wa, wb, wc):
        q = [wa * a[i] + wb * b[i] + wc * c[i] for i in range(3)]
        return (dot(sub(p, q), sub(p, q)), (wa, wb, wc))
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0: return done(1, 0, 0)
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3: return done(0, 1, 0)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3) if d1 != d3 else 0.0
        return done(1 - v, v, 0)
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6: return done(0, 0, 1)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        v = d2 / (d2 - d6) if d2 != d6 else 0.0
        return done(1 - v, 0, v)
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        s = (d4 - d3) + (d5 - d6)
        v = (d4 - d3) / s if s else 0.0
        return done(0, 1 - v, v)
    s = va + vb + vc
    if not s: return done(1, 0, 0)
    return done(va / s, vb / s, vc / s)
def surface_lookup(pts, polys):
    # -> function point -> ((i, j, k), weights, distance) on the nearest triangle, with a grid to keep it quick
    tris = [(f[0], f[i], f[i + 1]) for f in polys for i in range(1, len(f) - 1)]
    lo = [min(p[a] for p in pts) for a in range(3)]
    hi = [max(p[a] for p in pts) for a in range(3)]
    cell = max(max(hi[a] - lo[a] for a in range(3)) / max(1.0, len(tris) ** 0.5), 1e-4)
    grid = {}
    def key(p): return tuple(int((p[a] - lo[a]) // cell) for a in range(3))
    for t in tris:
        k0 = key([min(pts[i][a] for i in t) for a in range(3)])
        k1 = key([max(pts[i][a] for i in t) for a in range(3)])
        for x in range(k0[0], k1[0] + 1):
            for y in range(k0[1], k1[1] + 1):
                for z in range(k0[2], k1[2] + 1):
                    grid.setdefault((x, y, z), []).append(t)
    def look(p):
        k = key(p)
        best, seen, ring = None, set(), 0
        while True:
            if ring > 12 or (2 * ring + 1) ** 3 > 4 * len(grid):
                found = tris          # far from the surface: look at everything
            else:
                found = []
                r = range(-ring, ring + 1)
                for x in r:
                    for y in r:
                        for z in r:
                            if max(abs(x), abs(y), abs(z)) == ring:
                                found += grid.get((k[0] + x, k[1] + y, k[2] + z), [])
            for t in found:
                if t in seen:
                    continue
                seen.add(t)
                d2, bary = closest_on_triangle(p, pts[t[0]], pts[t[1]], pts[t[2]])
                if best is None or d2 < best[0]:
                    best = (d2, t, bary)
            if found is tris or (best is not None and best[0] <= (ring * cell) ** 2):
                return best[1], best[2], best[0] ** 0.5
            ring += 1
    return look

action = ARGS.get("action", "info")
o = mesh(ARGS["mesh"])
if action == "info":
    result = info(o)
elif action == "get":
    env = envelope(o)
    w = read_weights(env)
    full = deformer_names(env)
    limit = int(ARGS.get("limit", 50))
    sel = chosen_points(o)
    if ARGS.get("deformer"):
        d = which(env, ARGS["deformer"])
        found = [(p, round(w[d][p], 2)) for p in sorted(sel) if w[d][p] > 1e-3]
        result = {"deformer": full[d], "count": len(found), "point_weights": found[:limit]}
    else:
        result = {"count": len(sel), "points": dict((p, dict((full[d], round(w[d][p], 2)) for d in range(len(w)) if w[d][p] > 1e-3)) for p in sorted(sel)[:limit])}
else:
    undo_begin("MCP envelope " + action)
    try:
        if action == "apply":
            if o.Envelopes.Count:
                raise Exception(o.FullName + " already has an envelope (use add_deformers)")
            Application.ApplyFlexEnv(o.FullName + ";" + ",".join(expand(ARGS["deformers"])), False)
            envelope(o)
        elif action == "add_deformers":
            envelope(o)
            Application.ApplyFlexEnv(o.FullName + ";" + ",".join(expand(ARGS["deformers"])), True)
        elif action == "remove_deformers":
            env = envelope(o)
            gone = [deformer_names(env)[which(env, n)] for n in ARGS["deformers"]]
            if len(gone) >= env.Deformers.Count:
                raise Exception("that would remove every deformer (use action remove)")
            # hand their weight to the deformers that stay; a point they owned alone goes to the nearest one
            full = deformer_names(env)
            kept = [d for d in range(len(full)) if full[d] not in gone]
            w = read_weights(env)
            t = o.Kinematics.Global.Transform
            places = {}
            for d in kept:
                v = XSIMath.MapWorldPositionToObjectSpace(t, env.Deformers(d).Kinematics.Global.Transform.Translation)
                places[d] = (v.X, v.Y, v.Z)
            pts = positions(o)
            new = dict((full[d], list(w[d])) for d in kept)
            for p in range(len(w[0])):
                total = sum(w[d][p] for d in kept)
                if total > 1e-3:
                    for d in kept:
                        new[full[d]][p] = w[d][p] * 100.0 / total
                else:
                    near = min(kept, key=lambda d: sum((places[d][i] - pts[p][i]) ** 2 for i in range(3)))
                    for d in kept:
                        new[full[d]][p] = 100.0 if d == near else 0.0
            prop = weight_property(o)
            for n in gone:
                Application.RemoveFlexEnvDeformer(prop.FullName + ";" + n, False)
            write_weights(o, [new[n] for n in deformer_names(envelope(o))])
        elif action == "remove":
            envelope(o)
            Application.RemoveFlexEnv(o.FullName)
        elif action == "ref_pose":
            envelope(o)
            Application.SetEnvelopeRefPoses(o.FullName)
        elif action == "set":
            env = envelope(o)
            w = read_weights(env)
            if ARGS.get("weights"):
                values = dict((which(env, n), float(v)) for n, v in ARGS["weights"].items())
            else:
                values = {which(env, ARGS["deformer"]): float(ARGS.get("value", 100.0))}
            held = set(which(env, n) for n in names(ARGS.get("hold")))
            mode = ARGS.get("mode", "replace")
            normalize = bool(ARGS.get("normalize", True))
            for p, fall in chosen_points(o, True).items():
                new = {}
                for d, v in values.items():
                    old = w[d][p]
                    target = v if mode == "replace" else old + v if mode == "add" else old * v if mode == "scale" else None
                    if target is None:
                        raise Exception("mode is replace, add or scale")
                    new[d] = old + (target - old) * fall
                apply_values(w, p, new, held, normalize)
            write_weights(o, w)
        elif action in ("normalize", "prune", "limit"):
            env = envelope(o)
            w = read_weights(env)
            for p in chosen_points(o):
                if action == "prune":
                    keep = max(c[p] for c in w)
                    for c in w:
                        if c[p] < float(ARGS.get("threshold", 1.0)) and c[p] < keep:
                            c[p] = 0.0
                elif action == "limit":
                    best = sorted(range(len(w)), key=lambda d: -w[d][p])[:max(1, int(ARGS.get("max", 4)))]
                    for d in range(len(w)):
                        if d not in best:
                            w[d][p] = 0.0
                normalise_point(w, p)
            write_weights(o, w)
        elif action == "smooth":
            env = envelope(o)
            w = read_weights(env)
            sel = chosen_points(o)
            near = {}
            for f in polygons(o):
                for i, a in enumerate(f):
                    b = f[(i + 1) % len(f)]
                    near.setdefault(a, set()).add(b)
                    near.setdefault(b, set()).add(a)
            strength = float(ARGS.get("strength", 0.5))
            for it in range(max(1, int(ARGS.get("iterations", 1)))):
                old = [list(c) for c in w]
                for p, fall in sel.items():
                    ring = near.get(p)
                    if ring:
                        for d in range(len(w)):
                            w[d][p] = old[d][p] + (sum(old[d][q] for q in ring) / float(len(ring)) - old[d][p]) * strength * fall
                        normalise_point(w, p)
            write_weights(o, w)
        elif action == "mirror":
            env = envelope(o)
            w = read_weights(env)
            full = deformer_names(env)
            axis = {"x": 0, "y": 1, "z": 2}[ARGS.get("axis", "x")]
            sign = 1.0 if ARGS.get("from", "+") == "+" else -1.0
            pts = positions(o)
            def flipped(p):
                q = list(p)
                q[axis] = -q[axis]
                return q
            # where each deformer sits in the mesh's space
            t = o.Kinematics.Global.Transform
            places = [XSIMath.MapWorldPositionToObjectSpace(t, d.Kinematics.Global.Transform.Translation) for d in env.Deformers]
            places = [(v.X, v.Y, v.Z) for v in places]
            def dist2(a, b): return sum((a[i] - b[i]) ** 2 for i in range(3))
            given = dict((which(env, a), which(env, b)) for a, b in (ARGS.get("map") or {}).items())
            given.update(dict((b, a) for a, b in given.items() if b not in given))
            other = []
            for d, name in enumerate(full):
                if d in given:
                    other.append(given[d])
                elif swap_side(name) != name and swap_side(name) in full:
                    other.append(full.index(swap_side(name)))
                else:
                    q = flipped(places[d])
                    other.append(min(range(len(full)), key=lambda e: (dist2(places[e], q), e != d)))
            eps = 1e-4
            source = [i for i, p in enumerate(pts) if p[axis] * sign > -eps]
            targets = [i for i, p in enumerate(pts) if p[axis] * sign < eps]
            old = [list(c) for c in w]
            worst = 0.0
            for i in targets:
                q = flipped(pts[i])
                j = min(source, key=lambda s: dist2(pts[s], q))
                worst = max(worst, dist2(pts[j], q) ** 0.5)
                for d in range(len(w)):
                    w[d][i] = 0.0
                for d in range(len(w)):
                    w[other[d]][i] += old[d][j]
                if abs(pts[i][axis]) <= eps:       # on the middle: half of each side
                    for d in range(len(w)):
                        w[d][i] = 0.5 * (old[d][i] + old[other[d]][i])
                normalise_point(w, i)
            write_weights(o, w)
        elif action == "copy":
            src = mesh(ARGS["source"])
            senv = envelope(src)
            sw = read_weights(senv)
            sfull = deformer_names(senv)
            env = envelope(o, False)
            if env is None:
                Application.ApplyFlexEnv(o.FullName + ";" + ",".join(sfull), False)
            else:
                missing = [d for d in sfull if d not in deformer_names(env)]
                if missing:
                    Application.ApplyFlexEnv(o.FullName + ";" + ",".join(missing), True)
            env = envelope(o)
            full = deformer_names(env)
            w = read_weights(env)
            look = surface_lookup(positions(src, True), polygons(src))
            pts = positions(o, True)
            worst = 0.0
            for p in chosen_points(o):
                tri, bary, d = look(pts[p])
                worst = max(worst, d)
                for c in w:
                    c[p] = 0.0
                for k, name in enumerate(sfull):
                    w[full.index(name)][p] = sum(bary[i] * sw[k][tri[i]] for i in range(3))
                normalise_point(w, p)
            write_weights(o, w)
        else:
            raise Exception("unknown action " + action)
    finally:
        undo_end()
    result = {"done": action} if action == "remove" else info(o)
    if action == "mirror":
        result["deformer_pairs"] = [(full[d], full[e]) for d, e in enumerate(other) if d != e]
        result["worst_point_mismatch"] = round(worst, 4)
    if action == "copy":
        result["farthest_from_source"] = round(worst, 4)
'''

_NAMES = {"type": "array", "items": {"type": "string"}}


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


SNIPPETS = {"xsi_envelope": (ENVELOPE, 300)}

TOOLS = [
    ("xsi_envelope", "Envelopes and weights of a polygon mesh (weights are percentages 0-100). action: apply (deformers = bones, nulls or chain roots), add_deformers, remove_deformers, remove, ref_pose, "
     "info (deformers, influences, unweighted points), get (weights of the chosen points, or with deformer the points it moves), set (deformer + value, or weights {deformer: value}; mode replace|add|scale; "
     "the other deformers are scaled so each point stays at 100 unless normalize false; hold = deformers not to touch), smooth (iterations, strength), normalize, prune (threshold), limit (max influences), "
     "mirror (axis x|y|z, from + or -, map {left: right} when names and positions do not pair them), copy (source = an enveloped mesh: weights from its nearest surface). "
     "Choose points with points [indices], cluster (a point cluster), box {min,max} or sphere {center, radius, inner (full strength inside, falls off to radius)}; space local (default) or global for box/sphere.",
     _o({"action": {"type": "string", "enum": ["apply", "add_deformers", "remove_deformers", "remove", "ref_pose", "info", "get", "set", "smooth", "normalize", "prune", "limit", "mirror", "copy"]},
         "mesh": {"type": "string"}, "deformers": _NAMES, "deformer": {"type": "string"}, "value": {"type": "number"}, "weights": {"type": "object"},
         "mode": {"type": "string", "enum": ["replace", "add", "scale"]}, "normalize": {"type": "boolean"}, "hold": _NAMES,
         "points": {"type": "array", "items": {"type": "integer"}}, "cluster": {"type": "string"}, "box": {"type": "object"}, "sphere": {"type": "object"},
         "space": {"type": "string", "enum": ["local", "global"]}, "limit": {"type": "integer"}, "iterations": {"type": "integer"}, "strength": {"type": "number"},
         "threshold": {"type": "number"}, "max": {"type": "integer"}, "axis": {"type": "string", "enum": ["x", "y", "z"]}, "from": {"type": "string", "enum": ["+", "-"]},
         "map": {"type": "object"}, "source": {"type": "string"}}, ["action", "mesh"])),
]
