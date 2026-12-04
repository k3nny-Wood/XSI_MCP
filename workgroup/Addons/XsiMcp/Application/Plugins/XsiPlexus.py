# XsiPlexus: a plexus effect (moving nodes joined by lines while they are close) as one polygon mesh driven by a custom operator.
#
# Command: Plexus(ObjName, Nodes, MaxLines) builds the mesh and connects the operator. Its settings (Distance, Speed, Spread, NodeSize, LineWidth,
# Seed) are parameters of the operator, so they can be changed (and animated) in the property editor or by script.
# The mesh holds a small tetrahedron per node and a pool of thin triangles for the lines; each frame the operator moves the nodes, finds the
# pairs closer than Distance (closest first, at most MaxLines) and lays one line triangle on each; unused lines collapse to a point.
# Written for Softimage 2015 SP2's Python 2.7.
import math

import win32com.client

null = None
false = 0
true = 1


def XSILoadPlugin(in_reg):
    in_reg.Author = "XsiMcp"
    in_reg.Name = "XsiPlexus"
    in_reg.Major = 1
    in_reg.Minor = 0
    in_reg.RegisterOperator("PlexusOp")
    in_reg.RegisterCommand("Plexus", "Plexus")
    return true


def XSIUnloadPlugin(in_reg):
    return true


# ---- the operator ------------------------------------------------------------------------------------------------------------------

def PlexusOp_Define(ctx):
    K = win32com.client.constants
    op = ctx.Source
    op.AlwaysEvaluate = true   # depends on the current frame, which it reads itself
    for name, default, low, high in (("Distance", 3.0, 0.05, 100.0), ("Speed", 1.0, 0.0, 50.0), ("Spread", 6.0, 0.2, 200.0),
                                     ("NodeSize", 0.08, 0.002, 5.0), ("LineWidth", 0.02, 0.0005, 2.0)):
        op.AddParameter(XSIFactory.CreateParamDef2(name, K.siFloat, default, low, high))
    op.AddParameter(XSIFactory.CreateParamDef2("Seed", K.siInt4, 1, 0, 100000))
    op.AddParameter(XSIFactory.CreateParamDef2("Nodes", K.siInt4, 60, 1, 5000))
    op.AddParameter(XSIFactory.CreateParamDef2("MaxLines", K.siInt4, 220, 1, 100000))
    return true


def PlexusOp_Init(ctx):
    return true


def PlexusOp_Term(ctx):
    return true


def _node(i, seed, t, spread):
    """Position of node i at time t: a fixed pseudo-random home inside a flattened box, wandering around it."""
    def r(k):
        v = math.sin((i + seed * 17) * 12.9898 + k * 78.233) * 43758.5453
        return v - math.floor(v)
    f = 0.4 + r(4) * 0.8
    a = spread * 0.25
    return ((r(1) * 2 - 1) * spread + a * math.sin(f * t + r(5) * 6.2832),
            (r(2) * 2 - 1) * spread * 0.6 + a * math.sin(f * 1.3 * t + r(6) * 6.2832),
            (r(3) * 2 - 1) * spread + a * math.sin(f * 0.7 * t + r(7) * 6.2832))


def plexus_positions(frame, n, lines, dist, speed, spread, size, width, seed):
    t = frame / 24.0 * speed
    pts = [_node(i, seed, t, spread) for i in range(n)]
    xs, ys, zs = [], [], []
    for (x, y, z) in pts:   # a tetrahedron per node
        for (dx, dy, dz) in ((size, size, size), (size, -size, -size), (-size, size, -size), (-size, -size, size)):
            xs.append(x + dx)
            ys.append(y + dy)
            zs.append(z + dz)
    limit = dist * dist
    pairs = []
    for i in range(n):
        xi, yi, zi = pts[i]
        for j in range(i + 1, n):
            dx, dy, dz = pts[j][0] - xi, pts[j][1] - yi, pts[j][2] - zi
            q = dx * dx + dy * dy + dz * dz
            if q < limit:
                pairs.append((q, i, j))
    pairs.sort()
    del pairs[lines:]
    for k in range(lines):
        if k < len(pairs):
            q, i, j = pairs[k]
            a, b = pts[i], pts[j]
            dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            if abs(dy) < (abs(dx) + abs(dz)) * 0.9:   # a sideways step that is not parallel to the line
                nx, ny, nz = 0.0, dz, -dy
            else:
                nx, ny, nz = -dz, 0.0, dx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nx, ny, nz = nx / length * width, ny / length * width, nz / length * width
            xs += [a[0], b[0], b[0] + nx]
            ys += [a[1], b[1], b[1] + ny]
            zs += [a[2], b[2], b[2] + nz]
        else:
            xs += [0.0, 0.0, 0.0]
            ys += [0.0, 0.0, 0.0]
            zs += [0.0, 0.0, 0.0]
    return (tuple(xs), tuple(ys), tuple(zs))


def PlexusOp_Update(ctx):
    try:
        points = ctx.OutputTarget.Geometry.Points
        count = points.Count   # the mesh's topology is fixed when it is built: 4 points per node, then 3 per line
        n = min(int(ctx.GetParameterValue("Nodes")), count // 4)   # a Nodes / MaxLines value that no longer fits the mesh is clamped, not an error
        lines = max(0, min(int(ctx.GetParameterValue("MaxLines")), (count - 4 * n) // 3))
        xs, ys, zs = plexus_positions(Application.Dictionary.GetObject("PlayControl.Current").Value, n, lines,
                                      ctx.GetParameterValue("Distance"), ctx.GetParameterValue("Speed"), ctx.GetParameterValue("Spread"),
                                      ctx.GetParameterValue("NodeSize"), ctx.GetParameterValue("LineWidth"), int(ctx.GetParameterValue("Seed")))
        pad = (0.0,) * (count - len(xs))   # points the settings do not use stay at the origin
        points.PositionArray = (xs + pad, ys + pad, zs + pad)
    except Exception:
        import os
        import traceback
        f = open(os.path.join(os.environ.get("TEMP", "."), "XsiPlexus.log"), "a")
        f.write(traceback.format_exc() + chr(10))
        f.close()
        raise
    return true


# ---- the command ---------------------------------------------------------------------------------------------------------------------

def Plexus_Init(in_ctxt):
    cmd = in_ctxt.Source
    cmd.Description = "Creates a plexus effect: moving nodes joined by lines while they are close"
    cmd.ReturnValue = true
    cmd.Arguments.Add("ObjName", 2, "plexus")
    cmd.Arguments.Add("Nodes", 2, 60)
    cmd.Arguments.Add("MaxLines", 2, 220)
    return true


def _log(text):
    import os
    f = open(os.path.join(os.environ.get("TEMP", "."), "XsiPlexus.log"), "a")
    f.write(text + chr(10))
    f.close()


def Plexus_Execute(ObjName="plexus", Nodes=60, MaxLines=220):
    try:
        return _build(ObjName, Nodes, MaxLines)
    except Exception:
        import traceback
        _log(traceback.format_exc())
        raise


def _build(ObjName, Nodes, MaxLines):
    n, lines = int(Nodes), int(MaxLines)
    flat = ([0.0] * (4 * n + 3 * lines), [0.0] * (4 * n + 3 * lines), [0.0] * (4 * n + 3 * lines))
    polys = []
    for i in range(n):
        b = 4 * i
        for tri in ((0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)):
            polys += [3, b + tri[0], b + tri[1], b + tri[2]]
    for k in range(lines):
        b = 4 * n + 3 * k
        polys += [3, b, b + 1, b + 2]
    mesh = Application.ActiveSceneRoot.AddPolygonMesh(flat, tuple(polys), ObjName)
    op = XSIFactory.CreateObject("PlexusOp")
    op.AddOutputPort(mesh.ActivePrimitive)
    op.Parameters("Nodes").Value = n
    op.Parameters("MaxLines").Value = lines
    op.Connect()
    return mesh.FullName
