"""MCP server (stdio) that lets an AI drive Softimage through the XsiMcp plugin.

Register it with Claude Code:   claude mcp add softimage -- python "E:\\CLAUDE PROJECTS\\XSI_MCP\\mcp_server.py"
In Softimage run the command XsiMcpStart (once; XsiMcpStart(True) also starts it with Softimage from now on).
Standard library only. Environment: XSIMCP_DIR overrides where the plugin writes server.json.
"""
import base64
import ctypes
import json
import os
import socket
import struct
import sys
import time
import zlib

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


NOT_RUNNING = ("Softimage is not listening. Start Softimage and run the command XsiMcpStart (Script Editor: Application.XsiMcpStart()), "
               "or XsiMcpStart(True) to start it with Softimage from now on.")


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


def run_code(code, timeout=60.0):
    return call("run", timeout=timeout, code=code)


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
     obj({"code": {"type": "string"}, "timeout": {"type": "number", "description": "seconds to wait (default 60)"}}, ["code"])),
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
]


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
    }
    if name not in table:
        return tool_result("unknown tool " + name, error=True)
    code, timeout = table[name]()
    reply = run_code(code, timeout)
    if not reply.get("ok") and "did not answer" in str(reply.get("error", "")):
        reply["error"] += dialogs_note()
    return tool_result(text_of(reply), error=not reply.get("ok"))


# ---- JSON-RPC over stdio -----------------------------------------------------------------------------------------------------------

def send(message):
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
        try:
            result = call_tool(params.get("name", ""), params.get("arguments") or {})
        except Exception as e:   # a bad call must not end the server
            result = tool_result("tool failed: %r" % (e,), error=True)
        send({"jsonrpc": "2.0", "id": ident, "result": result})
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
