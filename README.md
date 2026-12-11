# XsiMcp: drive Softimage from an AI

An add-on for Softimage 2015 SP2 plus an MCP server, so an AI such as Claude can look at and change a running Softimage.

```
Claude  <--stdio MCP-->  mcp_server.py  <--127.0.0.1 + token-->  XsiMcp.py (plugin inside Softimage)
```

## Set up

1. Install `dist/XsiMcp-1.0.xsiaddon` (File > Add-on > Manager), or point a workgroup at `workgroup/`.
2. Nothing else to do in Softimage: the server starts with it. `XsiMcpStop(True)` stops it and keeps it off from then on; `XsiMcpStart` turns it back on.
   `XsiMcpStop` alone stops it for the session; `XsiMcpStatus` tells where it stands.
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
| `xsi_cancel` | press Esc in Softimage: ends a pick session or other prompt that is holding up requests (a timed-out request does this by itself) |
| `xsi_undo` | undo / redo steps; every `xsi_run` script and modeling tool is one undo step |
| `xsi_material` | create (Phong, Lambert, ...), set colour / specular / shininess / reflectivity / transparency, image texture as diffuse, assign to objects |
| `xsi_light` / `xsi_camera` / `xsi_view` | point / spot / infinite lights (colour, intensity, cone, aim at an object); cameras (fov, aim); frame, display mode, view camera |
| `xsi_render` | render a frame (or a range start..end, in order, which ICE simulations need) of a pass to PNG and return the image |
| `xsi_curve` | NURBS curves from points or primitives, revolve (around world Y), extrude, loft |
| `xsi_components` | select polygons / edges / points, make or list clusters |
| `xsi_animate` | key / remove / list keys on parameters, current frame, frame range |
| `xsi_constrain` / `xsi_group` / `xsi_chain` / `xsi_symmetry` | constraints, groups, bone chains, mirrored copies |
| `xsi_find` / `xsi_command_info` / `xsi_project` | find objects by pattern and type, look up commands and their arguments, scene overview |
| `xsi_shader` | Render Tree: list shader presets, add shaders to a material and plug them into parameters (also the material's own diffuse etc.), connect / disconnect, set values, load image files as clips, dump the whole tree as nested shaders |
| `xsi_ice` | ICE: compounds (list, apply, add, bind, params, mute, remove), particles (an emitting point cloud, wired up) with simulate / sim_state, hand-built trees (tree, node, get_data, set_data, connect, disconnect, ports, delete_node, clean, graph, comment), compounds (create, explode, properties, expose ports, export, add), custom attributes (add / remove / rename / list), read attribute data, transfer / promote trees, build (a whole graph from one description: nodes, connections, constants, attribute writers), inspect (step a simulation in order and report real values per frame) |
| `xsi_strands` | ICE strands (grass, fur, wires) on a mesh: count, length, segments, root and tip width, direction or surface normal, bend; optional real mesh tubes for rendering |
| `xsi_ice_layout` | tidy the node layout of ICE trees (Softimage's own rearrange) |
| `xsi_cache` | .icecache files for simulations and deforming meshes: write, play back, remove, list; a simulation is never deleted (a `<name>_cache` cloud stands in) |
| `xsi_envelope` | envelopes and weights: apply, add / remove deformers, read, set (replace / add / scale on chosen points, kept at 100%), smooth, normalize, prune, limit influences, mirror, copy from another mesh, reference pose |
| `xsi_genmodel` | drive the XsiGenModel add-on: picture, views, mesh, status, cancel, import |
| `xsi_uv` | UVs: projections, unwrap at seams or by angle (its own flattening, up to 20,000 polygons), Softimage's Unfold with seams, pack, move / scale / rotate / fit / flip, set, copy from another mesh, point textures at a set, a picture of the layout |
| `xsi_fcurve` | read and edit animation curves: keys, interpolation, tangents, extrapolation, move / scale in time and value, delete, sample |
| `xsi_shape` | shape keys (blend shapes) with additive weight sliders on mixer tracks: add from a target mesh or point offsets, set, key, remove |
| `xsi_path` / `xsi_plot` | path animation on a curve; bake constraints and paths into transform keys |
| `xsi_model` | models: create, move objects in and out, dissolve, export, import or reference, instances, offload / reload / update referenced models |
| `xsi_pass` | render passes: create, camera / size / frames, partitions, per-pass visibility, material and parameter overrides, framebuffers, render options, render a frame range |
| `xsi_layer` | scene layers: create, move objects, visible / renderable / selectable / ghosting, current layer, rename, delete |
| `xsi_deform` | bend, twist, taper, push, smooth, randomize, bulge, shear, fold, quick stretch, shrinkwrap, curve, surface, wave, cage, lattice, cluster centre, volume, spine; construction regions and reordering the operator stack; operator settings, mute, delete, freeze; move lattice / cage / curve points |
| `xsi_expression` | set, read, list and remove expressions (a rejected expression is reported as an error) |
| `xsi_custom_params` | custom parameter sets (control sliders) and proxy parameters |
| `xsi_gator` | GATOR: transfer UVs, vertex colours, weight maps, clusters, materials and envelope weights between meshes, live or frozen |
| `xsi_mixer` | animation mixer: store actions, add / move / retime / cycle / copy clips, weights, transitions, tracks |
| `xsi_rigid` | rigid bodies: active and passive bodies, mass, friction, bounce, start velocity, forces (gravity, wind, fan, drag, turbulence, vortex, attractor, eddy), simulate, bake to keyframes |
| `xsi_cloth` | Syflex cloth: create, collide with meshes or a floor, self-collision, nail or pin points, forces, settings, simulate |
| `xsi_hair` | Softimage Hair: add, count / length / thickness / stiffness / colour, comb, dynamics, simulate, delete (no brush styling) |
| `xsi_screenshot` | PNG of Softimage's own window (never the desktop) |

Anything else is a script: `xsi_run` reaches the whole Softimage object model and every command (`Application.ExecuteCommand("Name", [args])`).

## How it works, and what to know

* The SDK is not thread-safe, so requests are queued by a server thread and run by a timer event (every 100 ms) on Softimage's main thread, a few at a time.
* **A modal dialog freezes Softimage**, so a request just times out. The timeout message then names the open dialogs, and `xsi_dialog` can press their buttons. `xsi_status` shows the idle time without needing the main thread.
* Security: the server listens on 127.0.0.1 only, on a random port, and every request carries a token from `%APPDATA%\XsiMcp\server.json` (`XSIMCP_DIR` moves it). A program of the same Windows user that can read that file can run code in Softimage: that is the point, and why it is off until `XsiMcpStart`.
* Softimage loads a plugin file more than once and drops the first copy, so the server lives in one object kept on `sys` (see the comment at the top of `XsiMcp.py`).
* `SaveSceneAs` with a read-only project (Softimage's sample project) opens its own Save browser: use a project you can write to.
* **Pick sessions**: a command that opens an interactive pick (e.g. `AssignMaterial`) blocks that request while Softimage keeps running its timer; `xsi_status` shows what is running, `xsi_cancel` presses Esc. Prefer commands with explicit targets (`SIAssignMaterial`).
* `Application.LogMessage` calls made by a script are returned with its output (a `LOG` section); scripts run as one undo step.
* Not built yet: VBScript or JScript in `xsi_run` (Python only), streaming progress.

## Test

With a Softimage that has run `XsiMcpStart`: `python tools/smoke.py` ( tools, scripts and errors, scene, parameters, selection, screenshot, a blocking dialog named and dismissed). `python tools/xsirun.py "result = 1 + 1"` runs one snippet.
