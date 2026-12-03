# XsiMcp: drive Softimage from an AI

An add-on for Softimage 2015 SP2 plus an MCP server, so an AI such as Claude can look at and change a running Softimage.

```
Claude  <--stdio MCP-->  mcp_server.py  <--127.0.0.1 + token-->  XsiMcp.py (plugin inside Softimage)
```

## Set up

1. Install `dist/XsiMcp-1.0.xsiaddon` (File > Add-on > Manager), or point a workgroup at `workgroup/`.
2. In Softimage run `XsiMcpStart` (Script Editor: `Application.XsiMcpStart()`). `XsiMcpStart(True)` also starts it with Softimage from now on.
   `XsiMcpStop` turns it off; `XsiMcpStatus` tells where it stands.
3. Register the server with Claude Code: `claude mcp add softimage -- python "E:\CLAUDE PROJECTS\XSI_MCP\mcp_server.py"`.

Python 3 (standard library only) is needed for `mcp_server.py`; the plugin runs in Softimage's own Python 2.7.

## Tools

| tool | what it does |
|---|---|
| `xsi_status` | reachable? process id, how long the main thread has been idle (a big number: busy or a dialog is open) |
| `xsi_run` | run Python in Softimage: `Application`, `XSIFactory`, `XSIMath`, `XSIUtils`, `c`, `json`, `os` are defined, `print` is returned, assign `result` to return a value; variables persist between calls |
| `xsi_scene` | the scene tree with types and mesh sizes, selection marked `*` |
| `xsi_get` / `xsi_set` | read the parameters of an object, or set one |
| `xsi_select` | select by name |
| `xsi_scene_file` | new / open / save |
| `xsi_import_export` | FBX, glTF and GLB through the XsiFbx add-on |
| `xsi_dialog` | list the dialogs open in Softimage, or press a button in one |
| `xsi_create` / `xsi_create_mesh` | a primitive (Cube, Sphere, Cylinder, ... or a Null) with optional parameters and transform, or a mesh from raw points and polygons |
| `xsi_mesh_info` | counts, bounding box, operators, clusters; optionally the points and polygon vertex lists |
| `xsi_transform` / `xsi_set_points` | set or offset position, rotation, scale (local or global); move mesh points |
| `xsi_modify` | topology operators on components: extrude, extrude_axis, bevel, subdivide_polygon, subdivide_edge, split_edge, split_polygon, delete, weld, bridge, triangulate, quadrangulate. Operator parameters are passed by name; the operator is frozen by default |
| `xsi_object` | delete, duplicate, rename, parent, freeze, merge meshes, boolean union / difference / intersection (the result is on the first object; the second stays) |
| `xsi_screenshot` | PNG of Softimage's own window (never the desktop) |

Anything else is a script: `xsi_run` reaches the whole Softimage object model and every command (`Application.ExecuteCommand("Name", [args])`).

## How it works, and what to know

* The SDK is not thread-safe, so requests are queued by a server thread and run by a timer event (every 100 ms) on Softimage's main thread, a few at a time.
* **A modal dialog freezes Softimage**, so a request just times out. The timeout message then names the open dialogs, and `xsi_dialog` can press their buttons. `xsi_status` shows the idle time without needing the main thread.
* Security: the server listens on 127.0.0.1 only, on a random port, and every request carries a token from `%APPDATA%\XsiMcp\server.json` (`XSIMCP_DIR` moves it). A program of the same Windows user that can read that file can run code in Softimage: that is the point, and why it is off until `XsiMcpStart`.
* Softimage loads a plugin file more than once and drops the first copy, so the server lives in one object kept on `sys` (see the comment at the top of `XsiMcp.py`).
* `SaveSceneAs` with a read-only project (Softimage's sample project) opens its own Save browser: use a project you can write to.
* Not built yet: undo grouping per request, a log tail, per-tool dedicated material / ICE / render helpers, VBScript or JScript in `xsi_run` (Python only), streaming progress.

## Test

With a Softimage that has run `XsiMcpStart`: `python tools/smoke.py` (29 checks: tools, scripts and errors, scene, parameters, selection, screenshot, a blocking dialog named and dismissed). `python tools/xsirun.py "result = 1 + 1"` runs one snippet.
