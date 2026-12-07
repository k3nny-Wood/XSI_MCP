"""MCP server (stdio) that lets an AI drive Softimage through the XsiMcp plugin.

Register it with Claude Code:   claude mcp add softimage -- python "E:\\CLAUDE PROJECTS\\XSI_MCP\\mcp_server.py"
The plugin starts the Softimage side by itself; XsiMcpStart starts it by hand, XsiMcpStop(True) keeps it off.
Standard library only. Environment: XSIMCP_DIR overrides where the plugin writes server.json.
"""
import base64
import ctypes
import json
import os
import socket
import struct
import sys
import threading
import time
import zlib

import xsi_extra

PROTOCOL = "2024-11-05"
MAX_TEXT = 60000


def config_path():
    return os.path.join(os.environ.get("XSIMCP_DIR") or os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "XsiMcp"), "server.json")


def load_config():
    try:
        with open(config_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


NOT_RUNNING = ("Softimage is not listening. Start Softimage (the plugin starts with it), or run the command XsiMcpStart (Script Editor: Application.XsiMcpStart()) "
               "if it was stopped (XsiMcpStop(True) turns the automatic start off).")


def call(op, timeout=60.0, **fields):
    """One request to the plugin; returns its reply dict, or {'ok': False, 'error': ...}."""
    config = load_config()
    if not config:
        return {"ok": False, "error": NOT_RUNNING}
    request = dict(fields, op=op, token=config["token"], timeout=timeout)
    try:
        with socket.create_connection(("127.0.0.1", config["port"]), timeout=5) as s:
            s.settimeout(timeout + 10)
            s.sendall((json.dumps(request) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as e:
        return {"ok": False, "error": "could not reach Softimage (%s). It may have closed: %s" % (e, NOT_RUNNING)}


def run_code(code, timeout=60.0, undo=False):
    return call("run", timeout=timeout, code=code, undo=undo)


def args_header(args):
    """Python that makes ARGS (a dict) available to a snippet run inside Softimage."""
    return "ARGS = json.loads(%r)\n" % json.dumps(args)


def text_of(reply):
    """What a run reply says, as text."""
    parts = []
    if not reply.get("ok"):
        parts.append("ERROR: " + str(reply.get("error", "failed")))
    if reply.get("output"):
        parts.append(reply["output"].rstrip())
    if reply.get("log"):
        parts.append("LOG (Application.LogMessage):" + chr(10) + chr(10).join("  " + l for l in reply["log"]))
    if "result" in reply:
        r = reply["result"]
        parts.append(r if isinstance(r, str) else json.dumps(r, indent=1))
    text = "\n".join(p for p in parts if p) or "(done, no output)"
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "\n[cut at %d characters]" % MAX_TEXT


# ---- snippets that run inside Softimage ----------------------------------------------------------------------------------------

SCENE = r'''
root = Application.ActiveSceneRoot
if ARGS.get("root"):
    root = Application.Dictionary.GetObject(ARGS["root"], False)
depth = int(ARGS.get("depth", 3))
selected = set(o.FullName for o in Application.Selection)
lines = []
def walk(o, level):
    mark = "*" if o.FullName in selected else " "
    extra = ""
    try:
        if o.Type == "polymsh":
            g = o.ActivePrimitive.Geometry
            extra = "  %d polys %d points" % (g.Polygons.Count, g.Points.Count)
    except Exception:
        pass
    kids = o.Children
    lines.append("%s%s%s [%s]%s%s" % (mark, "  " * level, o.Name, o.Type, extra, "  (%d children)" % kids.Count if level >= depth and kids.Count else ""))
    if level < depth:
        for k in kids:
            walk(k, level + 1)
for k in root.Children:
    walk(k, 0)
result = "scene %s, frame %s, %d selected (marked *)\n" % (Application.ActiveProject.ActiveScene.Name, Application.GetValue("PlayControl.Current"), len(selected)) + "\n".join(lines)
'''

PARAMS = r'''
obj = Application.Dictionary.GetObject(ARGS["target"], False)
if obj is None:
    raise Exception("no object named " + ARGS["target"])
needle = ARGS.get("filter", "").lower()
rows = []
for p in obj.Parameters:
    if needle and needle not in p.ScriptName.lower():
        continue
    try:
        rows.append("%s = %s" % (p.ScriptName, p.Value))
    except Exception:
        rows.append("%s = <unreadable>" % p.ScriptName)
result = "%s [%s]\n" % (obj.FullName, obj.Type) + "\n".join(rows[:int(ARGS.get("limit", 200))])
'''

SET = r'''
Application.SetValue(ARGS["target"], ARGS["value"])
result = "%s = %s" % (ARGS["target"], Application.GetValue(ARGS["target"]))
'''

SELECT = r'''
names = ARGS.get("names") or []
Application.DeselectAll()
if names:
    Application.SelectObj(",".join(names))
result = "selected: " + ", ".join(o.FullName for o in Application.Selection)
'''

SCENE_FILE = r'''
op, path = ARGS["op"], ARGS.get("path", "")
if op == "new":
    Application.NewScene("", False)
elif op == "open":
    Application.OpenScene(path, False)
elif op == "save":
    if path:
        Application.SaveSceneAs(path)
    else:
        Application.SaveScene()
result = "%s done; scene is now %s" % (op, Application.ActiveProject.ActiveScene.Name)
'''

TRANSFER = r'''
path = ARGS["path"]
n = None
if ARGS["direction"] == "import":
    n = Application.XsiImport(path)
    result = "imported %s: %s object(s)" % (path, n)
else:
    ok = Application.XsiExport(path, bool(ARGS.get("selection_only", True)), True)
    result = "export to %s: %s" % (path, "written" if ok else "failed")
'''


# ---- modeling snippets ------------------------------------------------------------------------------------------------------------

MODEL_COMMON = r'''
import win32com.client
K = win32com.client.constants
def find(name):
    o = Application.Dictionary.GetObject(name, False)
    if o is None:
        raise Exception("no object named " + name)
    return o
def geo(o):
    return o.ActivePrimitive.Geometry
def counts(o):
    g = geo(o)
    return {"points": g.Points.Count, "edges": g.Edges.Count, "polygons": g.Polygons.Count}
def comps(o, kind, idx):
    key = {"polygon": "poly", "poly": "poly", "edge": "edge", "point": "pnt", "pnt": "pnt", "vertex": "pnt"}[kind]
    if idx in (None, "all", "*"):
        return "%s.%s[*]" % (o.FullName, key)
    return "%s.%s[%s]" % (o.FullName, key, ",".join(str(int(i)) for i in idx))
def opobj(r):
    try:
        return Application.Dictionary.GetObject(str(r), False)
    except Exception:
        return None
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

CREATE = r'''
parent = find(ARGS["parent"]) if ARGS.get("parent") else Application.ActiveSceneRoot
kind = ARGS.get("type", "Cube")
name = ARGS.get("name") or kind
undo_begin("MCP create " + kind)
try:
    if kind.lower() == "null":
        o = parent.AddNull(name)
    else:
        o = parent.AddGeometry(kind, "MeshSurface", name)
    for k, v in (ARGS.get("parameters") or {}).items():   # e.g. {"subdivu": 20, "radius": 2}
        o.Parameters(k).Value = v
    t = o.Kinematics.Local
    for key, names in (("position", ("posx", "posy", "posz")), ("rotation", ("rotx", "roty", "rotz")), ("scale", ("sclx", "scly", "sclz"))):
        vals = ARGS.get(key)
        if vals:
            for n, v in zip(names, vals):
                t.Parameters(n).Value = v
finally:
    undo_end()
info = {"name": o.FullName}
try:
    info.update(counts(o))
except Exception:
    pass
result = info
'''

CREATE_MESH = r'''
pts = ARGS["points"]
polys = ARGS["polygons"]
xs = tuple(float(p[0]) for p in pts)
ys = tuple(float(p[1]) for p in pts)
zs = tuple(float(p[2]) for p in pts)
flat = []
for poly in polys:
    for i in poly:
        if i < 0 or i >= len(pts):
            raise Exception("polygon uses point %d but there are only %d points" % (i, len(pts)))
    flat.append(len(poly))
    flat.extend(int(i) for i in poly)
parent = find(ARGS["parent"]) if ARGS.get("parent") else Application.ActiveSceneRoot
undo_begin("MCP create mesh")
try:
    o = parent.AddPolygonMesh((xs, ys, zs), tuple(flat), ARGS.get("name") or "mesh")
finally:
    undo_end()
info = {"name": o.FullName}
info.update(counts(o))
result = info
'''

MESH_INFO = r'''
o = find(ARGS["target"])
g = geo(o)
info = counts(o)
pa = g.Points.PositionArray
n = len(pa[0])
if n:
    info["bbox_min"] = [round(min(pa[i]), 5) for i in range(3)]
    info["bbox_max"] = [round(max(pa[i]), 5) for i in range(3)]
what = ARGS.get("detail", "summary")
limit = int(ARGS.get("limit", 200))
if what in ("points", "all"):
    info["points_xyz"] = [[round(pa[0][i], 5), round(pa[1][i], 5), round(pa[2][i], 5)] for i in range(min(n, limit))]
if what in ("polygons", "all"):
    polys = []
    for i in range(min(g.Polygons.Count, limit)):
        polys.append([v.Index for v in g.Polygons(i).Vertices])
    info["polygons_points"] = polys
try:
    info["operators"] = [p.Name for p in o.ActivePrimitive.ConstructionHistory]
except Exception:
    pass
try:
    info["clusters"] = [cl.Name + " (" + cl.Type + ")" for cl in g.Clusters]
except Exception:
    pass
result = info
'''

TRANSFORM = r'''
o = find(ARGS["target"])
use_global = ARGS.get("space", "local") == "global"
t = o.Kinematics.Global if use_global else o.Kinematics.Local
rel = bool(ARGS.get("relative", False))
undo_begin("MCP transform")
try:
    for key, names in (("position", ("posx", "posy", "posz")), ("rotation", ("rotx", "roty", "rotz")), ("scale", ("sclx", "scly", "sclz"))):
        vals = ARGS.get(key)
        if vals:
            for n, v in zip(names, vals):
                if v is None:
                    continue
                p = t.Parameters(n)
                p.Value = (p.Value + v) if (rel and key != "scale") else ((p.Value * v) if rel else v)
finally:
    undo_end()
now = {}
for key, names in (("position", ("posx", "posy", "posz")), ("rotation", ("rotx", "roty", "rotz")), ("scale", ("sclx", "scly", "sclz"))):
    now[key] = [round(t.Parameters(n).Value, 5) for n in names]
result = {"name": o.FullName, "space": "global" if use_global else "local", "transform": now}
'''

SET_POINTS = r'''
o = find(ARGS["target"])
g = geo(o)
idx = ARGS["indices"]
pos = ARGS["positions"]
if len(idx) != len(pos):
    raise Exception("indices and positions must have the same length")
n = g.Points.Count
rel = bool(ARGS.get("relative", False))
undo_begin("MCP move points")
try:
    for i, p in zip(idx, pos):
        if i < 0 or i >= n:
            raise Exception("point %d does not exist (0..%d)" % (i, n - 1))
        Application.Translate("%s.pnt[%d]" % (o.FullName, i), p[0], p[1], p[2], K.siRelative if rel else K.siAbsolute, K.siParent, K.siObj, K.siXYZ)
finally:
    undo_end()
result = {"moved": len(idx), "name": o.FullName}
'''

# operation -> (command preset, default component kind, what a result can be checked against)
MODEL_OPS = {
    "extrude": ("ExtrudeComponentNormal", "polygon"),
    "extrude_axis": ("ExtrudeComponentAxis", "polygon"),
    "bevel": ("BevelComponent", "edge"),
    "subdivide_polygon": ("SubdividePolygon", "polygon"),
    "subdivide_edge": ("SubdivideEdge", "edge"),
    "split_edge": ("SplitEdge", "edge"),
    "split_polygon": ("SplitPolygon", "polygon"),
    "delete": ("DeleteComponent", "polygon"),
    "weld": ("WeldPoints", "point"),
    "bridge": ("BridgePolygon", "polygon"),
    "triangulate": ("TriangulatePolygons", "polygon"),
    "quadrangulate": ("Quadrangulate", "polygon"),
}

MODIFY = r'''
OPS = json.loads(%r)
name = ARGS["operation"]
if name not in OPS:
    raise Exception("unknown operation %%r; choose from %%s" %% (name, ", ".join(sorted(OPS))))
preset, default_kind = OPS[name]
o = find(ARGS["target"])
before = counts(o)
kind = ARGS.get("component_type") or default_kind
sel = comps(o, kind, ARGS.get("indices", "all"))
undo_begin("MCP " + name)
try:
    r = Application.ApplyTopoOp(preset, sel)
    op = opobj(r)
    applied = {}
    for k, v in (ARGS.get("parameters") or {}).items():
        try:
            op.Parameters(k).Value = v
            applied[k] = v
        except Exception as e:
            raise Exception("operator %%s has no parameter %%r (it has: %%s)" %% (preset, k, ", ".join(p.ScriptName for p in op.Parameters)))
    if ARGS.get("freeze", True):
        Application.FreezeObj(o.FullName)
finally:
    undo_end()
result = {"operation": name, "before": before, "after": counts(o), "parameters_set": applied}
'''

OBJECT_OP = r'''
action = ARGS["action"]
names = ARGS.get("names") or ([ARGS["target"]] if ARGS.get("target") else [])
if action != "merge" and action != "boolean" and not names:
    raise Exception("give target or names")
undo_begin("MCP " + action)
try:
    if action == "delete":
        Application.DeleteObj(",".join(find(n).FullName for n in names))
        result = "deleted " + ", ".join(names)
    elif action == "duplicate":
        out = []
        for n in names:
            r = Application.Duplicate(find(n).FullName, ARGS.get("count", 1), 2, 1, 0, 0, 0, 0, 0, 0)
            out.append(str(r))
        result = "duplicated: " + "; ".join(out)
    elif action == "rename":
        o = find(names[0])
        o.Name = ARGS["new_name"]
        result = "renamed to " + o.FullName
    elif action == "parent":
        newp = find(ARGS["parent"]) if ARGS.get("parent") else Application.ActiveSceneRoot
        for n in names:
            newp.AddChild(find(n))
        result = "parented %d object(s) under %s" % (len(names), newp.FullName)
    elif action == "freeze":
        for n in names:
            Application.FreezeObj(find(n).FullName)
        result = "froze " + ", ".join(names)
    elif action == "merge":
        if len(names) < 2:
            raise Exception("merge needs at least two names")
        r = Application.ApplyGenOp("MeshMerge", "", ",".join(find(n).FullName for n in names), 3, "siPersistentOperation")
        result = "merged: " + str(r) + " ; children now: " + ", ".join(c.Name for c in Application.ActiveSceneRoot.Children)
    elif action == "boolean":
        if len(names) != 2:
            raise Exception("boolean needs exactly two names: [first, second]")
        mode = {"union": "BooleanUnion", "difference": "BooleanDifference", "intersection": "BooleanIntersection"}[ARGS.get("mode", "union")]
        r = Application.ApplyGenOp(mode, "", ",".join(find(n).FullName for n in names), 3, "siPersistentOperation")
        result = "boolean %s applied: %s" % (ARGS.get("mode", "union"), r)
    else:
        raise Exception("unknown action " + action)
finally:
    undo_end()
'''


def snippet(body, args):
    return args_header(args) + body


# ---- screenshot of Softimage's own window (never the desktop) ----------------------------------------------------------------------

def png_bytes(width, height, bgra):
    rows = []
    stride = width * 4
    for y in range(height):
        row = bgra[y * stride:(y + 1) * stride]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        rows.append(b"\x00" + bytes(rgb))
    raw = zlib.compress(b"".join(rows), 6)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def render_image(info):
    """PNG bytes of the file xsi_render wrote (PNG as is; 24/32-bit BMP converted), or None."""
    candidates = [str(info["file"])] if info.get("file") else []
    for path in candidates:
        try:
            if not os.path.isfile(path):
                continue
            data = open(path, "rb").read()
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                return data
            if data[:2] == b"BM":
                offset, = struct.unpack_from("<I", data, 10)
                width, height, planes, bits = struct.unpack_from("<iiHH", data, 18)
                if bits in (24, 32):
                    flip = height > 0
                    height = abs(height)
                    bpp = bits // 8
                    stride = (width * bpp + 3) // 4 * 4
                    out = bytearray(width * height * 4)
                    for y in range(height):
                        src = (height - 1 - y if flip else y) * stride + offset
                        for x in range(width):
                            b, g, r = data[src + x * bpp], data[src + x * bpp + 1], data[src + x * bpp + 2]
                            i = (y * width + x) * 4
                            out[i], out[i + 1], out[i + 2], out[i + 3] = b, g, r, 255
                    return png_bytes(width, height, bytes(out))
        except Exception:
            continue
    return None


def uv_picture(faces, size):
    """PNG of UV polygons: the 0-1 square (lighter) with its grid, polygon edges drawn over it."""
    size = max(64, min(2048, size))
    lo_u = min([0.0] + [p[0] for f in faces for p in f])
    lo_v = min([0.0] + [p[1] for f in faces for p in f])
    span = max([1.0 - lo_u, 1.0 - lo_v] + [max(p[0] - lo_u, p[1] - lo_v) for f in faces for p in f])
    scale = (size - 1) / span
    out = bytearray(bytes((48, 48, 48, 255)) * (size * size))

    def at(u, v):
        return int(round((u - lo_u) * scale)), size - 1 - int(round((v - lo_v) * scale))

    def line(a, b, colour):
        (x0, y0), (x1, y1) = a, b
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(n + 1):
            x, y = x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n
            if 0 <= x < size and 0 <= y < size:
                out[(y * size + x) * 4:(y * size + x) * 4 + 4] = colour

    (left, bottom), (right, top) = at(0, 0), at(1, 1)
    for y in range(max(0, top), min(size, bottom + 1)):
        out[(y * size + left) * 4:(y * size + right + 1) * 4] = bytes((72, 72, 72, 255)) * (right - left + 1)
    for k in range(11):
        c = bytes((150, 150, 150, 255)) if k in (0, 10) else bytes((92, 92, 92, 255))
        line(at(k / 10.0, 0), at(k / 10.0, 1), c)
        line(at(0, k / 10.0), at(1, k / 10.0), c)
    for f in faces:
        for i in range(len(f)):
            line(at(*f[i]), at(*f[(i + 1) % len(f)]), bytes((80, 220, 255, 255)))     # BGRA: amber
    return png_bytes(size, size, bytes(out))


def capture_window(pid):
    """PNG bytes of Softimage's main window (PrintWindow: only that window's own pixels), or a message."""
    from ctypes import wintypes as W
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    proc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    found = []

    def top(h, _):
        owner = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(owner))
        title = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(h, title, 200)
        if owner.value == pid and title.value.startswith("Autodesk Softimage") and u.IsWindowVisible(h):
            found.append(h)
        return True
    u.EnumWindows(proc(top), 0)
    if not found:
        return None, "Softimage's window was not found"
    h = found[0]
    r = W.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    w, ht = r.right - r.left, r.bottom - r.top
    if w <= 0 or ht <= 0:
        return None, "Softimage's window is minimised"
    for f, res, a in [(u.GetWindowDC, W.HDC, [W.HWND]), (u.ReleaseDC, ctypes.c_int, [W.HWND, W.HDC]), (g.CreateCompatibleDC, W.HDC, [W.HDC]),
                      (g.CreateCompatibleBitmap, W.HBITMAP, [W.HDC, ctypes.c_int, ctypes.c_int]), (g.SelectObject, W.HGDIOBJ, [W.HDC, W.HGDIOBJ]),
                      (g.DeleteObject, W.BOOL, [W.HGDIOBJ]), (g.DeleteDC, W.BOOL, [W.HDC]), (u.PrintWindow, W.BOOL, [W.HWND, W.HDC, W.UINT]),
                      (g.GetDIBits, ctypes.c_int, [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT])]:
        f.restype, f.argtypes = res, a
    wdc = u.GetWindowDC(h)
    dc = g.CreateCompatibleDC(wdc)
    bm = g.CreateCompatibleBitmap(wdc, w, ht)
    g.SelectObject(dc, bm)
    ok = u.PrintWindow(h, dc, 2)
    header = (ctypes.c_int32 * 11)(40, w, -ht, 1 | 32 << 16, 0, 0, 0, 0, 0, 0, 0)
    px = ctypes.create_string_buffer(w * ht * 4)
    g.GetDIBits(dc, bm, 0, ht, px, header, 0)
    g.DeleteObject(bm)
    g.DeleteDC(dc)
    u.ReleaseDC(h, wdc)
    if not ok:
        return None, "PrintWindow failed"
    return png_bytes(w, ht, px.raw), "%dx%d" % (w, ht)


# ---- dialogs: a modal window stops Softimage's main thread, so a request never finishes ---------------------------------------------

def open_dialogs(pid):
    """The visible windows of Softimage other than its main one: [{'hwnd', 'title', 'buttons': [text, ...]}]."""
    from ctypes import wintypes as W
    u = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    found = []

    def text_of_window(h):
        buffer = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(h, buffer, 200)
        return buffer.value

    def top(h, _):
        owner = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(owner))
        title = text_of_window(h)
        if owner.value == pid and u.IsWindowVisible(h) and title and not title.startswith("Autodesk Softimage") and title != "XSIFloatingView":
            buttons = []

            def child(c, _):
                cls = ctypes.create_unicode_buffer(40)
                u.GetClassNameW(c, cls, 40)
                label = text_of_window(c).replace("&", "")
                if cls.value == "Button" and label:
                    buttons.append(label)
                return True
            u.EnumChildWindows(h, proc(child), 0)
            found.append({"hwnd": h, "title": title, "buttons": buttons})
        return True
    u.EnumWindows(proc(top), 0)
    return found


def press(pid, title, button):
    """Clicks a button of the dialog with that title (or closes it when the button is 'close'); returns a message."""
    from ctypes import wintypes as W
    u = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    for d in open_dialogs(pid):
        if title and d["title"].lower() != title.lower():
            continue
        if button.lower() == "close":
            u.PostMessageW(d["hwnd"], 0x0010, 0, 0)   # WM_CLOSE
            return "closed '%s'" % d["title"]
        clicked = []

        def child(c, _):
            label = ctypes.create_unicode_buffer(100)
            u.GetWindowTextW(c, label, 100)
            if label.value.replace("&", "").lower() == button.lower():
                u.PostMessageW(c, 0x00F5, 0, 0)   # BM_CLICK
                clicked.append(c)
            return True
        u.EnumChildWindows(d["hwnd"], proc(child), 0)
        if clicked:
            return "pressed '%s' in '%s'" % (button, d["title"])
        return "'%s' has no button '%s' (it has: %s)" % (d["title"], button, ", ".join(d["buttons"]) or "none")
    return "no such dialog open"


def main_window(pid):
    """The handle of Softimage's main window, or None."""
    from ctypes import wintypes as W
    u = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    found = []

    def top(h, _):
        owner = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(h):
            buffer = ctypes.create_unicode_buffer(200)
            u.GetWindowTextW(h, buffer, 200)
            if buffer.value.startswith("Autodesk Softimage"):
                found.append(h)
        return True
    u.EnumWindows(proc(top), 0)
    return found[0] if found else None


def post_escape(pid):
    """Presses Esc in Softimage's main window (ends a pick session without moving the mouse or needing focus). True if sent."""
    h = main_window(pid)
    if h is None:
        return False
    u = ctypes.windll.user32
    u.PostMessageW(h, 0x0100, 0x1B, 0x00010001)   # WM_KEYDOWN VK_ESCAPE
    u.PostMessageW(h, 0x0101, 0x1B, 0xC0010001)   # WM_KEYUP
    return True


def stuck_report(auto_cancel=True):
    """After a request timed out: is a script still running while Softimage keeps answering its timer (a pick session or another
    modal command)? If so press Esc once. Returns a sentence for the error message."""
    r = call("ping", timeout=5)
    if not r.get("ok"):
        return ""
    running = r.get("running") or []
    if not running:
        return ""
    note = " Still running in Softimage: " + "; ".join("'%s' for %.0f s" % (j.get("code", ""), j.get("seconds", 0)) for j in running) + "."
    if r.get("idle_seconds", 99) > 2:
        return note + " Softimage is not answering its timer, so it is busy with a long operation or a dialog (see xsi_dialog)."
    if auto_cancel and post_escape(int(r["pid"])):
        time.sleep(2.5)
        again = call("ping", timeout=5)
        if again.get("ok") and not again.get("running"):
            return note + " Softimage was waiting for input (a pick session?): I pressed Esc and it is free again, so the command did not complete."
        return note + " I pressed Esc but it is still running."
    return note + " Softimage keeps answering, so it is probably waiting for a pick: xsi_cancel presses Esc."


def dialogs_note():
    """A sentence about open dialogs, for an error message (empty when there are none or Softimage cannot be found)."""
    config = load_config()
    if not config:
        return ""
    try:
        found = open_dialogs(int(config["pid"]))
    except Exception:
        return ""
    if not found:
        return ""
    return " Open dialog(s): " + "; ".join("'%s' [buttons: %s]" % (d["title"], ", ".join(d["buttons"])) for d in found) + ". Use xsi_dialog to press a button."


# ---- the tools --------------------------------------------------------------------------------------------------------------------

def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


TOOLS = [
    ("xsi_status", "Is Softimage reachable? Reports its process, how long its main thread has been idle (a big number means a dialog is open or it is busy) and the queue.",
     obj({})),
    ("xsi_run", "Run Python code inside Softimage (2015 SP2, Python 2.7 syntax) on its main thread. `Application`, `XSIFactory`, `XSIMath`, `XSIUtils`, `c` "
     "(win32com constants), `json` and `os` are defined. print() output is returned; assign `result` to return a value (JSON-able). "
     "State persists between calls (variables stay). Example: result = [o.Name for o in Application.ActiveSceneRoot.Children]",
     obj({"code": {"type": "string"}, "timeout": {"type": "number", "description": "seconds to wait (default 60)"},
          "undo": {"type": "boolean", "description": "make the whole script one undo step (default true; not used when the code opens or creates a scene)"}}, ["code"])),
    ("xsi_cancel", "Press Esc in Softimage: ends a pick session or other interactive prompt that a command started and that is holding up requests. "
     "(A request that times out while Softimage keeps answering does this by itself.)", obj({})),
    ("xsi_scene", "The scene tree: names, types, mesh sizes; `*` marks selected objects.",
     obj({"root": {"type": "string", "description": "full name of the object to start at (default: scene root)"}, "depth": {"type": "integer", "description": "levels shown (default 3)"}})),
    ("xsi_get", "Read the parameters of an object, property or shader (name = value).",
     obj({"target": {"type": "string", "description": "full name, e.g. cube.kine.local or Sources.Materials.DefaultLib.Scene_Material"},
          "filter": {"type": "string", "description": "only parameters whose name contains this"}, "limit": {"type": "integer"}}, ["target"])),
    ("xsi_set", "Set one parameter value, e.g. target 'cube.kine.local.posx', value 3.",
     obj({"target": {"type": "string"}, "value": {}}, ["target", "value"])),
    ("xsi_select", "Select objects by name (replaces the selection; empty list clears it).",
     obj({"names": {"type": "array", "items": {"type": "string"}}})),
    ("xsi_scene_file", "New, open or save a scene. `open` discards the current scene without asking: save first if it matters.",
     obj({"op": {"type": "string", "enum": ["new", "open", "save"]}, "path": {"type": "string", "description": ".scn path for open or save as; save without a path saves in place"}}, ["op"])),
    ("xsi_import_export", "Import or export FBX, glTF or GLB files with the XsiFbx add-on (it must be installed).",
     obj({"direction": {"type": "string", "enum": ["import", "export"]}, "path": {"type": "string"}, "selection_only": {"type": "boolean", "description": "export only the selection (default true)"}},
         ["direction", "path"])),
    ("xsi_dialog", "List the dialogs open in Softimage (a modal dialog freezes it: requests then time out), or press a button in one. Use action 'list', "
     "or 'press' with the dialog's title and a button name such as OK, Cancel, Yes, No (button 'close' closes it).",
     obj({"action": {"type": "string", "enum": ["list", "press"]}, "title": {"type": "string"}, "button": {"type": "string"}}, ["action"])),
    ("xsi_screenshot", "A picture of Softimage's main window (only that window, never the desktop).", obj({})),
    ("xsi_create", "Create a primitive mesh (Cube, Sphere, Cylinder, Cone, Torus, Grid, Disc, Capsule... as in Softimage's Get > Primitive > Polygon Mesh) or a Null. "
     "Optional parameters are the primitive's own (e.g. {\"radius\": 2, \"subdivu\": 24}), position/rotation/scale are [x,y,z] (degrees).",
     obj({"type": {"type": "string"}, "name": {"type": "string"}, "parent": {"type": "string"}, "parameters": {"type": "object"},
          "position": {"type": "array", "items": {"type": "number"}}, "rotation": {"type": "array", "items": {"type": "number"}}, "scale": {"type": "array", "items": {"type": "number"}}})),
    ("xsi_create_mesh", "Create a polygon mesh from raw data: points as [[x,y,z],...], polygons as lists of point indices ([[0,1,2,3],...]; counter-clockwise seen from outside).",
     obj({"points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}, "polygons": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
          "name": {"type": "string"}, "parent": {"type": "string"}}, ["points", "polygons"])),
    ("xsi_mesh_info", "Describe a mesh: point/edge/polygon counts, bounding box, operators on it, clusters; detail 'points', 'polygons' or 'all' also lists them (up to limit).",
     obj({"target": {"type": "string"}, "detail": {"type": "string", "enum": ["summary", "points", "polygons", "all"]}, "limit": {"type": "integer"}}, ["target"])),
    ("xsi_transform", "Set or offset an object's position, rotation (degrees) and scale as [x,y,z] (use null to leave one axis alone). relative=true adds to position/rotation and multiplies scale. space: local (default) or global.",
     obj({"target": {"type": "string"}, "position": {"type": "array"}, "rotation": {"type": "array"}, "scale": {"type": "array"},
          "relative": {"type": "boolean"}, "space": {"type": "string", "enum": ["local", "global"]}}, ["target"])),
    ("xsi_set_points", "Move mesh points: indices [i,...] with positions [[x,y,z],...] (absolute, or offsets with relative=true), in the mesh's local space.",
     obj({"target": {"type": "string"}, "indices": {"type": "array", "items": {"type": "integer"}}, "positions": {"type": "array"}, "relative": {"type": "boolean"}}, ["target", "indices", "positions"])),
    ("xsi_modify", "Edit mesh topology on components. operation: " + ", ".join(sorted(MODEL_OPS)) + ". indices: list of component numbers or 'all' (components are polygons, "
     "edges or points depending on the operation; override with component_type). parameters are the operator's own, e.g. extrude {length, inset, subdivs}, "
     "bevel {ratio, nbsubdivs}, subdivide_polygon {subdivisions}. freeze (default true) bakes the operator so the mesh keeps no history. Returns counts before and after; "
     "use xsi_mesh_info to find indices.",
     obj({"target": {"type": "string"}, "operation": {"type": "string", "enum": sorted(MODEL_OPS)}, "indices": {}, "component_type": {"type": "string", "enum": ["polygon", "edge", "point"]},
          "parameters": {"type": "object"}, "freeze": {"type": "boolean"}}, ["target", "operation"])),
    ("xsi_object", "Object-level modeling: delete, duplicate (count), rename (new_name), parent, freeze, merge (names: 2+ meshes into one), boolean (names: [a, b], mode union|difference|intersection).",
     obj({"action": {"type": "string", "enum": ["delete", "duplicate", "rename", "parent", "freeze", "merge", "boolean"]}, "target": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}},
          "new_name": {"type": "string"}, "parent": {"type": "string"}, "count": {"type": "integer"}, "mode": {"type": "string", "enum": ["union", "difference", "intersection"]}}, ["action"])),
]
TOOLS += xsi_extra.TOOLS


def tool_result(text, image=None, error=False):
    content = [{"type": "text", "text": text}]
    if image:
        content.append({"type": "image", "data": base64.b64encode(image).decode("ascii"), "mimeType": "image/png"})
    return {"content": content, "isError": error}


def call_tool(name, args):
    if name == "xsi_status":
        r = call("ping", timeout=5)
        if not r.get("ok"):
            return tool_result(r.get("error", "no answer"), error=True)
        idle = r.get("idle_seconds", 0)
        note = "" if idle < 3 else "  WARNING: the main thread has not looked at requests for %.0f s: a dialog may be open." % idle
        busy = r.get("running") or []
        if busy:
            note += "  Running now: " + "; ".join("'%s' for %.0f s" % (j.get("code", ""), j.get("seconds", 0)) for j in busy) + (
                ". Softimage still answers its timer, so if this has gone on for a while it is probably waiting for a pick: use xsi_cancel." if idle < 2 else ".")
        return tool_result("Softimage pid %s, main thread idle for %.1f s, %s queued, %s done.%s" % (r.get("pid"), idle, r.get("queued"), r.get("done"), note))
    if name == "xsi_dialog":
        config = load_config()
        if not config:
            return tool_result(NOT_RUNNING, error=True)
        pid = int(config["pid"])
        if args.get("action") == "press":
            return tool_result(press(pid, args.get("title", ""), args.get("button", "Cancel")))
        found = open_dialogs(pid)
        return tool_result("\n".join("'%s'  buttons: %s" % (d["title"], ", ".join(d["buttons"])) for d in found) or "no dialog is open")
    if name == "xsi_cancel":
        r = call("ping", timeout=5)
        if not r.get("ok"):
            return tool_result(r.get("error", "no answer"), error=True)
        before = r.get("running") or []
        sent = post_escape(int(r["pid"]))
        time.sleep(2.0)
        after = call("ping", timeout=5).get("running") or []
        return tool_result(("Esc sent. " if sent else "Softimage's window was not found. ") + "%d script(s) were running, %d still running." % (len(before), len(after)))
    if name == "xsi_screenshot":
        r = call("ping", timeout=5)
        if not r.get("ok"):
            return tool_result(r.get("error", "no answer"), error=True)
        png, note = capture_window(int(r["pid"]))
        return tool_result(note, png, error=png is None)
    table = {
        "xsi_run": lambda: (args["code"], float(args.get("timeout", 60))),
        "xsi_scene": lambda: (snippet(SCENE, args), 60.0),
        "xsi_get": lambda: (snippet(PARAMS, args), 60.0),
        "xsi_set": lambda: (snippet(SET, args), 60.0),
        "xsi_select": lambda: (snippet(SELECT, args), 60.0),
        "xsi_scene_file": lambda: (snippet(SCENE_FILE, args), 300.0),
        "xsi_import_export": lambda: (snippet(TRANSFER, args), 600.0),
        "xsi_create": lambda: (snippet(MODEL_COMMON + CREATE, args), 60.0),
        "xsi_create_mesh": lambda: (snippet(MODEL_COMMON + CREATE_MESH, args), 60.0),
        "xsi_mesh_info": lambda: (snippet(MODEL_COMMON + MESH_INFO, args), 60.0),
        "xsi_transform": lambda: (snippet(MODEL_COMMON + TRANSFORM, args), 60.0),
        "xsi_set_points": lambda: (snippet(MODEL_COMMON + SET_POINTS, args), 60.0),
        "xsi_modify": lambda: (snippet(MODEL_COMMON + MODIFY % json.dumps(MODEL_OPS), args), 120.0),
        "xsi_object": lambda: (snippet(MODEL_COMMON + OBJECT_OP, args), 120.0),
    }
    extra = xsi_extra.build(name, args)
    if extra is not None:
        reply = run_code(extra[0], extra[1], False)
        if not reply.get("ok") and "did not answer" in str(reply.get("error", "")):
            reply["error"] += stuck_report() + dialogs_note()
        image = None
        if name == "xsi_render" and reply.get("ok"):
            image = render_image(reply.get("result") or {})
        if name == "xsi_uv" and args.get("action") == "layout" and reply.get("ok"):
            result = reply.get("result") or {}
            image = uv_picture(result.get("layout") or [], int(result.get("size", 800)))
            reply["result"] = {"uv_set": result.get("uv_set"), "polygons_drawn": len(result.get("layout") or [])}
        return tool_result(text_of(reply), image, error=not reply.get("ok"))
    if name not in table:
        return tool_result("unknown tool " + name, error=True)
    code, timeout = table[name]()
    undo = False
    if name == "xsi_run":
        undo = bool(args.get("undo", True)) and not any(w in code for w in ("NewScene", "OpenScene", "SaveScene", "Quit", "Exit"))
    reply = run_code(code, timeout, undo)
    if not reply.get("ok") and "did not answer" in str(reply.get("error", "")):
        reply["error"] += stuck_report() + dialogs_note()
    return tool_result(text_of(reply), error=not reply.get("ok"))


# ---- JSON-RPC over stdio -----------------------------------------------------------------------------------------------------------

_send_lock = threading.Lock()


def send(message):
    with _send_lock:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def handle(message):
    method, ident = message.get("method"), message.get("id")
    if method == "initialize":
        wanted = message.get("params", {}).get("protocolVersion", PROTOCOL)
        send({"jsonrpc": "2.0", "id": ident, "result": {"protocolVersion": wanted, "capabilities": {"tools": {}},
                                                       "serverInfo": {"name": "softimage", "version": "0.1"},
                                                       "instructions": "Drives a running Softimage 2015 SP2. If a call says Softimage is not listening, ask the user to run XsiMcpStart in Softimage."}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": ident, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": ident, "result": {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}})
    elif method == "tools/call":
        params = message.get("params", {})

        def work():   # on a thread of its own: a call that waits for Softimage must not hold up xsi_cancel or xsi_status
            try:
                result = call_tool(params.get("name", ""), params.get("arguments") or {})
            except Exception as e:   # a bad call must not end the server
                result = tool_result("tool failed: %r" % (e,), error=True)
            send({"jsonrpc": "2.0", "id": ident, "result": result})
        threading.Thread(target=work, daemon=True).start()
    elif ident is not None:
        send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "method not found: %s" % method}})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except ValueError:
            continue


if __name__ == "__main__":
    main()
