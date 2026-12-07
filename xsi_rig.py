# Rigging and texture tools of the XsiMcp server: envelopes and weights, UVs.  Like xsi_extra.py, each tool is a snippet of Python 2.7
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

UVW = MESH_COMMON + r'''
import math, win32com.client.dynamic
def uv_sets(o):
    out = []
    for cl in o.ActivePrimitive.Geometry.Clusters:
        if cl.Type == "sample":
            for p in cl.Properties:
                if p.Type == "uvspace":
                    out.append((cl, p))
    return out
def pick_set(o, name):
    sets = uv_sets(o)
    if not sets:
        raise Exception(o.FullName + " has no UVs (use action project or unwrap)")
    if name:
        for cl, p in sets:
            if p.Name == name or p.FullName == name:
                return cl, p
        raise Exception("no UV set %s; there are %s" % (name, ", ".join(p.Name for c, p in sets)))
    if len(sets) > 1:
        raise Exception("say which UV set (uv_set): " + ", ".join(p.Name for c, p in sets))
    return sets[0]
def elements(p):
    return win32com.client.dynamic.Dispatch(p._oleobj_).Elements      # the typed wrapper calls it a plain Property
class UVs(object):
    # the UVs of one set, per polygon corner
    def __init__(self, o, name):
        self.cluster, self.prop = pick_set(o, name)
        self.name = self.prop.Name
        self.data = [list(c) for c in elements(self.prop).Array]
        where = dict((s, k) for k, s in enumerate(self.cluster.Elements.Array))
        self.faces, self.corner = [], []
        for poly in o.ActivePrimitive.Geometry.Polygons:
            self.faces.append([v.Index for v in poly.Vertices])
            self.corner.append([where[s.Index] for s in poly.Samples])
    def get(self, f, i):
        k = self.corner[f][i]
        return (self.data[0][k], self.data[1][k])
    def put(self, f, i, u, v):
        k = self.corner[f][i]
        self.data[0][k], self.data[1][k] = u, v
    def write(self):
        elements(self.prop).Array = self.data
    def islands(self, faces=None):
        parent = list(range(len(self.faces)))
        def root(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        seen = {}
        use = range(len(self.faces)) if faces is None else faces
        for f in use:
            for i, v in enumerate(self.faces[f]):
                u = self.get(f, i)
                key = (v, round(u[0], 4), round(u[1], 4))
                if key in seen:
                    parent[root(f)] = root(seen[key])
                else:
                    seen[key] = f
        out = {}
        for f in use:
            out.setdefault(root(f), []).append(f)
        return list(out.values())
    def bounds(self, faces):
        pts = [self.get(f, i) for f in faces for i in range(len(self.faces[f]))]
        return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]
    def info(self):
        return {"uv_set": self.name, "islands": len(self.islands()), "bounds": [round(x, 4) for x in self.bounds(range(len(self.faces)))]}
def freeze(o, name):
    Application.FreezeObj(pick_set(o, name)[1].FullName)
def chosen_faces(o, count):
    if ARGS.get("polygons") is not None:
        out = [int(i) for i in ARGS["polygons"]]
    elif ARGS.get("cluster"):
        out = cluster_points(o, ARGS["cluster"], "poly")
    else:
        return list(range(count))
    if not out or min(out) < 0 or max(out) >= count:
        raise Exception("polygon index out of range (the mesh has %d polygons)" % count)
    return out
def new_set(o, name, kind):
    before = [p.FullName for c, p in uv_sets(o)]
    Application.CreateProjection(o.FullName, kind, "", "", name)
    made = [p for c, p in uv_sets(o) if p.FullName not in before]
    if not made:
        raise Exception("Softimage made no UV set")
    return made[0]
def seam_list(o):
    if ARGS.get("seam_cluster"):
        return cluster_points(o, ARGS["seam_cluster"], "edge")
    return [int(i) for i in ARGS.get("seam_edges") or []]

# ---- unwrapping ----
def vsub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def vdot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def vcross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def vunit(a):
    d = math.sqrt(vdot(a, a))
    return (a[0] / d, a[1] / d, a[2] / d) if d > 1e-12 else (0.0, 0.0, 0.0)
def face_normal(P, f):
    n = [0.0, 0.0, 0.0]
    for i in range(len(f)):
        c = vcross(P[f[i]], P[f[(i + 1) % len(f)]])
        n = [n[0] + c[0], n[1] + c[1], n[2] + c[2]]
    return (n[0] / 2, n[1] / 2, n[2] / 2)      # its length is the area
def make_pieces(P, F, seams, angle):
    normals = [face_normal(P, f) for f in F]
    unit = [vunit(n) for n in normals]
    edges = {}
    for fi, f in enumerate(F):
        for i in range(len(f)):
            edges.setdefault(frozenset((f[i], f[(i + 1) % len(f)])), []).append(fi)
    near = [[] for f in F]
    for e, fs in edges.items():
        if len(fs) == 2 and e not in seams:
            near[fs[0]].append((fs[1], e))
            near[fs[1]].append((fs[0], e))
    limit = math.cos(math.radians(angle)) if angle is not None else -2.0
    piece = [None] * len(F)
    pieces = []
    for seed in sorted(range(len(F)), key=lambda i: -vdot(normals[i], normals[i])):
        if piece[seed] is not None:
            continue
        piece[seed] = len(pieces)
        members, todo = [seed], [seed]
        while todo:
            a = todo.pop(0)
            for b, e in near[a]:
                if piece[b] is None and vdot(unit[b], unit[seed]) >= limit - 1e-6:
                    piece[b] = len(pieces)
                    members.append(b)
                    todo.append(b)
        pieces.append(members)
    return pieces, near, piece, normals
def flatten(P, F, members, near, piece):
    # least squares conformal map of one piece.  Corners joined across edges that are not cut become one flat vertex
    parent = {}
    def root(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for a in members:
        for v in F[a]:
            root((a, v))
        for b, e in near[a]:
            if piece[b] == piece[a]:
                for v in e:
                    ra, rb = root((a, v)), root((b, v))
                    if ra != rb:
                        parent[ra] = rb
    ids, where, corner = {}, [], {}
    for a in members:
        for v in F[a]:
            r = root((a, v))
            if r not in ids:
                ids[r] = len(where)
                where.append(P[v])
            corner[(a, v)] = ids[r]
    n = len(where)
    rows = []      # one complex equation per triangle: sum W_j U_j = 0
    for a in members:
        f = F[a]
        for i in range(1, len(f) - 1):
            t = (f[0], f[i], f[i + 1])
            p0, p1, p2 = P[t[0]], P[t[1]], P[t[2]]
            x = vunit(vsub(p1, p0))
            nrm = vcross(vsub(p1, p0), vsub(p2, p0))
            area2 = math.sqrt(vdot(nrm, nrm))
            if area2 < 1e-12:
                continue
            y = vunit(vcross(nrm, x))
            z = [complex(0, 0), complex(vdot(vsub(p1, p0), x), vdot(vsub(p1, p0), y)), complex(vdot(vsub(p2, p0), x), vdot(vsub(p2, p0), y))]
            s = math.sqrt(area2)
            rows.append(([corner[(a, v)] for v in t], [(z[2] - z[1]) / s, (z[0] - z[2]) / s, (z[1] - z[0]) / s]))
    if not rows or n < 3:
        return corner, [complex(0, 0)] * n
    def dist2(i, j): return vdot(vsub(where[i], where[j]), vsub(where[i], where[j]))
    first = max(range(n), key=lambda i: dist2(i, 0))
    second = max(range(n), key=lambda i: dist2(i, first))
    # start from a flat projection, turned so that the two pinned vertices sit on the u axis
    total = [0.0, 0.0, 0.0]
    for a in members:
        nn = face_normal(P, F[a])
        total = [total[0] + nn[0], total[1] + nn[1], total[2] + nn[2]]
    nrm = vunit(total)
    if nrm == (0.0, 0.0, 0.0):
        nrm = vunit(face_normal(P, F[members[0]]))
    axis = vsub(where[second], where[first])
    along = vdot(axis, nrm)
    x = vunit(vsub(axis, (nrm[0] * along, nrm[1] * along, nrm[2] * along)))
    if x == (0.0, 0.0, 0.0):
        x = vunit(axis)
    y = vunit(vcross(nrm, x))
    U = [complex(vdot(vsub(p, where[first]), x), vdot(vsub(p, where[first]), y)) for p in where]
    U[second] = complex(math.sqrt(dist2(first, second)), 0.0)
    U[first] = complex(0.0, 0.0)
    # conjugate gradient on the normal equations (preconditioned by the diagonal), the pins held still
    diag = [1e-12] * n
    for vs, ws in rows:
        for v, w in zip(vs, ws):
            diag[v] += abs(w) ** 2
    def forward(X):
        return [ws[0] * X[vs[0]] + ws[1] * X[vs[1]] + ws[2] * X[vs[2]] for vs, ws in rows]
    def back(R):
        out = [complex(0, 0)] * n
        for (vs, ws), r in zip(rows, R):
            for v, w in zip(vs, ws):
                out[v] += w.conjugate() * r
        out[first] = out[second] = complex(0, 0)
        return out
    def inner(a, b): return sum((p.conjugate() * q).real for p, q in zip(a, b))
    r = [-v for v in back(forward(U))]
    z = [v / d for v, d in zip(r, diag)]
    d = list(z)
    rz = start = inner(r, z)
    steps = 0
    while steps < min(4000, 4 * n + 50) and rz > 1e-14 * max(start, 1e-12):
        q = back(forward(d))
        dq = inner(d, q)
        if dq <= 0:
            break
        alpha = rz / dq
        U = [u + alpha * v for u, v in zip(U, d)]
        r = [a - alpha * b for a, b in zip(r, q)]
        z = [v / g for v, g in zip(r, diag)]
        rz, old = inner(r, z), rz
        d = [a + (rz / old) * b for a, b in zip(z, d)]
        steps += 1
    return corner, U
def pack_boxes(sizes, margin):
    # shelves, tallest first; -> positions and the side of the square that holds them
    order = sorted(range(len(sizes)), key=lambda i: -sizes[i][1])
    area = sum(w * h for w, h in sizes)
    gap = margin * math.sqrt(area)
    widest = max(w for w, h in sizes)
    best = None
    for k in range(20):
        width = max(widest, math.sqrt(area) * (0.8 + k * 0.1))
        x = y = shelf = used = 0.0
        pos = [None] * len(sizes)
        for i in order:
            w, h = sizes[i]
            if x > 0 and x + w > width + 1e-9:
                x, y, shelf = 0.0, y + shelf + gap, 0.0
            pos[i] = (x, y)
            x += w + gap
            used = max(used, x - gap)
            shelf = max(shelf, h)
        side = max(used, y + shelf)
        if best is None or side < best[0]:
            best = (side, pos)
    return best[1], max(best[0], 1e-9)
def hull_angles(pts):
    # the directions of the convex hull's edges: the smallest box around a piece lies along one of them
    p = sorted(set((z.real, z.imag) for z in pts))
    if len(p) < 3:
        return [0.0]
    def half(seq):
        out = []
        for q in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (q[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(q)
        return out[:-1]
    h = half(p) + half(p[::-1])
    return [math.atan2(h[(i + 1) % len(h)][1] - h[i][1], h[(i + 1) % len(h)][0] - h[i][0]) for i in range(len(h))]
def pack_pieces(pieces, margin, turn=True):
    # pieces: lists of complex numbers; -> the same moved into the unit square
    laid = []
    for pts in pieces:
        best = None
        for angle in (hull_angles(pts) if turn else [0.0]):
            angle %= math.pi / 2                       # the smallest turn that gives the same box
            if angle > math.pi / 4:
                angle -= math.pi / 2
            rot = complex(math.cos(-angle), math.sin(-angle))
            q = [p * rot for p in pts]
            lo = complex(min(p.real for p in q), min(p.imag for p in q))
            w, h = max(p.real for p in q) - lo.real, max(p.imag for p in q) - lo.imag
            if best is None or w * h < best[0] - 1e-9:
                best = (w * h, [p - lo for p in q], w, h)
        laid.append(best)
    pos, side = pack_boxes([(b[2], b[3]) for b in laid], margin)
    edge = margin * 0.5
    scale = (1.0 - 2 * edge) / side
    return [[complex(edge, edge) + (p + complex(*pos[i])) * scale for p in laid[i][1]] for i in range(len(laid))]

action = ARGS.get("action", "list")
o = mesh(ARGS["mesh"])
name = ARGS.get("uv_set")
if action == "list":
    result = {"uv_sets": [UVs(o, p.FullName).info() for c, p in uv_sets(o)], "polygons": o.ActivePrimitive.Geometry.Polygons.Count}
elif action == "get":
    u = UVs(o, name)
    faces = chosen_faces(o, len(u.faces))
    limit = int(ARGS.get("limit", 30))
    result = dict(u.info(), count=len(faces), polygons=dict((f, [[round(x, 4) for x in u.get(f, i)] for i in range(len(u.faces[f]))]) for f in faces[:limit]))
elif action == "layout":
    u = UVs(o, name)
    result = {"uv_set": u.name, "layout": [[[round(x, 4) for x in u.get(f, i)] for i in range(len(u.faces[f]))] for f in chosen_faces(o, len(u.faces))], "size": int(ARGS.get("size", 800))}
else:
    undo_begin("MCP uv " + action)
    try:
        extra = {}
        if action == "project":
            kinds = {"planar_xy": K.siTxtPlanarXY, "planar_xz": K.siTxtPlanarXZ, "planar_yz": K.siTxtPlanarYZ, "cylindrical": K.siTxtCylindrical,
                     "spherical": K.siTxtSpherical, "cubic": K.siTxtCubic, "uv": K.siTxtUV, "lollipop": K.siTxtLollipop}
            kind = ARGS.get("type", "planar_xz")
            children = [c.FullName for c in o.Children]
            if kind == "unique":
                before = [p.FullName for c, p in uv_sets(o)]
                gap = float(ARGS.get("margin", 0.005))
                Application.GenerateUniqueUVs(o.FullName, name or "unique", 0, 0, 1, 1, gap, gap)
                p = [p for c, p in uv_sets(o) if p.FullName not in before][0]
            else:
                if kind not in kinds:
                    raise Exception("type is one of unique, " + ", ".join(sorted(kinds)))
                p = new_set(o, name or kind, kinds[kind])
            supports = [c for c in o.Children if c.FullName not in children]
            if supports:
                extra["support"] = supports[0].FullName
                for key, prefix in (("support_position", "pos"), ("support_rotation", "rot"), ("support_scale", "scl")):
                    if ARGS.get(key):
                        for axis, value in zip("xyz", ARGS[key]):
                            supports[0].Kinematics.Local.Parameters(prefix + axis).Value = float(value)
            name = p.Name
            if ARGS.get("freeze"):
                freeze(o, name)
                extra.pop("support", None)
        elif action == "freeze":
            name = pick_set(o, name)[1].Name
            freeze(o, name)
        elif action == "delete":
            Application.DeleteObj(pick_set(o, name)[1].FullName)
        elif action == "rename":
            p = pick_set(o, name)[1]
            Application.Dictionary.GetObject(p.FullName).Name = ARGS["new_name"]
            name = ARGS["new_name"]
        elif action == "use":
            name = pick_set(o, name)[1].Name
            mat = find(ARGS["material"]) if ARGS.get("material") else o.Material
            found = []
            def walk(x, depth):
                if depth > 8:
                    return
                for sh in x.Shaders:
                    if sh.Parameters("tspace_id") is not None and sh.FullName not in found:
                        found.append(sh.FullName)
                    try:
                        walk(sh, depth + 1)
                    except Exception:
                        pass
            walk(mat, 0)
            if not found:
                raise Exception("no texture (Image) shader in " + mat.FullName + " to point at the UV set")
            for sh in found:
                Application.SetInstanceDataValue("", sh + ".tspace_id", name)
            extra["textures_now_using_it"] = found
        elif action == "unfold":
            # Softimage's own Unfold.  It works from seams: edges marked as cuts
            edges = seam_list(o)
            if not edges:
                raise Exception("Unfold needs seams: give seam_edges or seam_cluster")
            def unfold_property():
                for cl in o.ActivePrimitive.Geometry.Clusters:
                    if cl.Type == "sample":
                        for p in cl.Properties:
                            if p.Type == "UnfoldProperty":
                                return p
            if unfold_property() is None:
                Application.UnfoldApply(o.FullName)
            up = unfold_property()
            if up is None:
                raise Exception("Softimage made no Unfold property")
            Application.UnfoldClearCut(up.FullName)
            Application.UnfoldSetCut(up.FullName, "%s.edge[%s]" % (o.FullName, ",".join(str(i) for i in edges)))
            Application.UnfoldUpdate(up.FullName)
            made = [p for c, p in uv_sets(o) if p.Name.startswith("Unfold")]
            if not made:
                raise Exception("Softimage made no Unfold UV set")
            name = made[-1].Name
            b = UVs(o, name).bounds(range(o.ActivePrimitive.Geometry.Polygons.Count))
            extra["seam_edges"] = len(edges)
            if b[2] - b[0] < 1e-6 and b[3] - b[1] < 1e-6:
                extra["warning"] = "the seams are set, but Softimage's Unfold has produced no UVs yet: update it in the Texture Editor, or use action unwrap with the same seams"
        elif action == "unwrap":
            P = positions(o)
            F = [[v.Index for v in poly.Vertices] for poly in o.ActivePrimitive.Geometry.Polygons]
            if len(F) > 20000:
                raise Exception("unwrap is written in Python and meant for meshes up to 20000 polygons (this one has %d)" % len(F))
            seams = set(frozenset(v.Index for v in o.ActivePrimitive.Geometry.Edges(i).Vertices) for i in seam_list(o))
            angle = ARGS.get("angle")
            if angle is None and not seams:
                angle = 66.0
            pieces, near, piece, normals = make_pieces(P, F, seams, float(angle) if angle is not None else None)
            flat, owners, folded = [], [], 0
            for members in pieces:
                corner, U = flatten(P, F, members, near, piece)
                signs, area3 = [], 0.0
                for a in members:
                    q = [U[corner[(a, v)]] for v in F[a]]
                    signs.append(sum((q[i].conjugate() * q[(i + 1) % len(q)]).imag for i in range(len(q))) / 2)
                    area3 += math.sqrt(vdot(normals[a], normals[a]))
                signed = sum(signs)
                if signed < 0:
                    U = [z.conjugate() for z in U]
                    signs = [-s for s in signs]
                    signed = -signed
                if signed < 1e-9 or any(s < -1e-6 * signed for s in signs):
                    folded += 1
                k = math.sqrt(area3 / signed) if signed > 1e-9 else 1.0     # the same texels per unit of surface everywhere
                flat.append([z * k for z in U])
                owners.append((members, corner))
            flat = pack_pieces(flat, float(ARGS.get("margin", 0.01)))
            name = name or "unwrap"
            if name not in [p.Name for c, p in uv_sets(o)]:
                name = new_set(o, name, K.siTxtPlanarXZ).Name
            freeze(o, name)
            u = UVs(o, name)
            for (members, corner), U in zip(owners, flat):
                for a in members:
                    for i, v in enumerate(u.faces[a]):
                        z = U[corner[(a, v)]]
                        u.put(a, i, z.real, z.imag)
            u.write()
            extra["pieces"] = len(pieces)
            if folded:
                extra["warning"] = "%d piece(s) fold over themselves or are closed: add seams there or use a smaller angle" % folded
        elif action in ("transform", "fit", "flip", "set", "pack"):
            name = pick_set(o, name)[1].Name
            freeze(o, name)           # a live projection would overwrite the edit
            u = UVs(o, name)
            faces = chosen_faces(o, len(u.faces))
            if action == "set":
                for f, uvs in ARGS["corners"].items():
                    f = int(f)
                    if len(uvs) != len(u.faces[f]):
                        raise Exception("polygon %d has %d corners" % (f, len(u.faces[f])))
                    for i, (x, y) in enumerate(uvs):
                        u.put(f, i, float(x), float(y))
            elif action == "pack":
                keys = [[(f, i) for f in isl for i in range(len(u.faces[f]))] for isl in u.islands(faces)]
                laid = pack_pieces([[complex(*u.get(f, i)) for f, i in k] for k in keys], float(ARGS.get("margin", 0.01)), bool(ARGS.get("rotate", True)))
                for k, pts in zip(keys, laid):
                    for (f, i), z in zip(k, pts):
                        u.put(f, i, z.real, z.imag)
            else:
                b = u.bounds(faces)
                pivot = ARGS.get("pivot") or [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
                move, scale, rot = [0.0, 0.0], [1.0, 1.0], 0.0
                if action == "flip":
                    scale = [-1.0, 1.0] if ARGS.get("axis", "u") == "u" else [1.0, -1.0]
                elif action == "transform":
                    scale = ARGS.get("scale", [1.0, 1.0])
                    if not isinstance(scale, list):
                        scale = [scale, scale]
                    move, rot = ARGS.get("offset", [0.0, 0.0]), math.radians(float(ARGS.get("rotate_degrees", 0.0)))
                else:
                    rect = ARGS.get("rect", [0, 0, 1, 1])
                    scale = [(rect[2] - rect[0]) / max(b[2] - b[0], 1e-9), (rect[3] - rect[1]) / max(b[3] - b[1], 1e-9)]
                    if ARGS.get("keep_aspect", True):
                        scale = [min(scale)] * 2
                    pivot = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
                    move = [(rect[0] + rect[2]) / 2.0 - pivot[0], (rect[1] + rect[3]) / 2.0 - pivot[1]]
                c, s = math.cos(rot), math.sin(rot)
                done = set()
                for f in faces:
                    for i in range(len(u.faces[f])):
                        k = u.corner[f][i]
                        if k not in done:
                            done.add(k)
                            x, y = u.get(f, i)
                            x, y = (x - pivot[0]) * scale[0], (y - pivot[1]) * scale[1]
                            u.put(f, i, pivot[0] + x * c - y * s + move[0], pivot[1] + x * s + y * c + move[1])
            u.write()
        elif action == "copy":
            src = mesh(ARGS["source"])
            su = UVs(src, ARGS.get("source_set"))
            name = name or su.name
            if name not in [p.Name for c, p in uv_sets(o)]:
                name = new_set(o, name, K.siTxtPlanarXZ).Name
            freeze(o, name)
            u = UVs(o, name)
            SP, TP = positions(src, True), positions(o, True)
            # a whole target polygon takes its UVs from the one source polygon nearest to its middle, so seams stay sharp
            tris, owner = [], {}
            for f, face in enumerate(su.faces):
                for i in range(1, len(face) - 1):
                    t = (face[0], face[i], face[i + 1])
                    tris.append(list(t))
                    owner[t] = f
            look = surface_lookup(SP, tris)
            worst = 0.0
            for f in chosen_faces(o, len(u.faces)):
                middle = [sum(TP[v][a] for v in u.faces[f]) / len(u.faces[f]) for a in range(3)]
                tri, bary, d = look(middle)
                worst = max(worst, d)
                sf = owner[tuple(tri)]
                face = su.faces[sf]
                for i, v in enumerate(u.faces[f]):
                    q = [TP[v][a] * 0.999 + middle[a] * 0.001 for a in range(3)]
                    best = None
                    for k in range(1, len(face) - 1):
                        d2, w = closest_on_triangle(q, SP[face[0]], SP[face[k]], SP[face[k + 1]])
                        if best is None or d2 < best[0]:
                            best = (d2, w, (0, k, k + 1))
                    uvs = [su.get(sf, j) for j in best[2]]
                    u.put(f, i, sum(best[1][j] * uvs[j][0] for j in range(3)), sum(best[1][j] * uvs[j][1] for j in range(3)))
            u.write()
            extra["farthest_from_source"] = round(worst, 4)
        else:
            raise Exception("unknown action " + action)
    finally:
        undo_end()
    result = {"done": action} if action == "delete" else dict(UVs(o, name).info(), **extra)
'''

_NAMES = {"type": "array", "items": {"type": "string"}}


def _o(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


SNIPPETS = {"xsi_envelope": (ENVELOPE, 300), "xsi_uv": (UVW, 600)}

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
    ("xsi_uv", "UVs of a polygon mesh. action: list, layout (a picture of the UVs), get, project (type planar_xy|planar_xz|planar_yz|cylindrical|spherical|cubic|uv|lollipop|unique; live, with a support object "
     "you can place with support_position / support_rotation / support_scale; freeze true to bake), unwrap (cuts at seam_edges or seam_cluster, otherwise where the surface turns by more than angle (66); flattens and packs), "
     "unfold (Softimage's own Unfold; needs seam_edges or seam_cluster), pack (margin), transform (offset, scale, rotate_degrees, pivot), fit (rect [u0,v0,u1,v1], keep_aspect), flip (axis u|v), "
     "set (corners {polygon: [[u,v],...]}), copy (source mesh, source_set), use (point the textures of the object's material, or of material, at this UV set), freeze, rename (new_name), delete. "
     "uv_set names the set when there are several; polygons or cluster limit an action to those polygons. Editing a live projection freezes it first.",
     _o({"action": {"type": "string", "enum": ["list", "layout", "get", "project", "unwrap", "unfold", "pack", "transform", "fit", "flip", "set", "copy", "use", "freeze", "rename", "delete"]},
         "mesh": {"type": "string"}, "uv_set": {"type": "string"}, "type": {"type": "string"}, "freeze": {"type": "boolean"}, "support_position": {"type": "array", "items": {"type": "number"}},
         "support_rotation": {"type": "array", "items": {"type": "number"}}, "support_scale": {"type": "array", "items": {"type": "number"}}, "seam_edges": {"type": "array", "items": {"type": "integer"}},
         "seam_cluster": {"type": "string"}, "angle": {"type": "number"}, "margin": {"type": "number"}, "polygons": {"type": "array", "items": {"type": "integer"}}, "cluster": {"type": "string"},
         "offset": {"type": "array", "items": {"type": "number"}}, "scale": {}, "rotate_degrees": {"type": "number"}, "pivot": {"type": "array", "items": {"type": "number"}},
         "rect": {"type": "array", "items": {"type": "number"}}, "keep_aspect": {"type": "boolean"}, "rotate": {"type": "boolean"}, "axis": {"type": "string", "enum": ["u", "v"]},
         "corners": {"type": "object"}, "source": {"type": "string"}, "source_set": {"type": "string"}, "material": {"type": "string"}, "new_name": {"type": "string"}, "limit": {"type": "integer"},
         "size": {"type": "integer"}}, ["action", "mesh"])),
]
