# XsiMcp: lets an AI (through the MCP server in mcp_server.py) drive Softimage.
#
# This plugin runs a small server on 127.0.0.1 inside Softimage. Requests arrive on threads of their own and are queued; a timer
# event (which runs on Softimage's main thread, the only one the SDK allows) executes them one at a time and hands back the result.
# The port and a random token are written to <dir>\server.json (dir: %XSIMCP_DIR%, else %APPDATA%\XsiMcp); every request must carry
# the token, so only programs of the same user can use it.
#
# It starts with Softimage. XsiMcpStop turns it off for this session; XsiMcpStop(True) also keeps it off from now on (a file called
# "disabled" in the folder above), and XsiMcpStart turns it back on (and removes that file).
#
# Softimage loads a plugin file more than once, into separate namespaces, and drops the first: so everything that must live on
# (the socket, the threads, the queue) is one Server object kept on `sys`, whose methods use nothing from the module's globals.
# Written for Softimage 2015 SP2's Python 2.7 (and valid Python 3).
import binascii
import json
import os
import socket
import sys
import threading
import time
import traceback

try:
    from StringIO import StringIO
except ImportError:
    from io import StringIO

null = None
false = 0
true = 1


class Server(object):
    MAX_OUTPUT = 200000

    def __init__(self):
        # modules, kept here: the module's own globals may be cleared when Softimage drops the namespace this class came from
        self.json, self.os, self.socket, self.sys, self.threading, self.time = json, os, socket, sys, threading, time
        self.traceback, self.binascii, self.StringIO = traceback, binascii, StringIO
        self.queue = []
        self.lock = threading.Lock()
        self.listener = None
        self.running = False
        self.port = 0
        self.token = ""
        self.done = 0
        self.last_pump = time.time()
        self.env = {}
        self.pumps = 0
        self.jobs = []   # jobs being executed now (a pick session or other modal command keeps one here while the timer still runs)
        self.log = []       # messages sent with Application.LogMessage by the script being executed

        server = self

        class AppProxy(object):
            """Stands in for Application inside scripts: LogMessage is recorded and returned to the caller, everything else passes through."""
            def __init__(self, app):
                object.__setattr__(self, "_app", app)

            def LogMessage(self, message="", severity=None):
                names = {1: "FATAL", 2: "ERROR", 4: "WARNING", 8: "INFO", 16: "VERBOSE", 32: "COMMENT"}
                try:
                    level = names.get(int(severity), "INFO") if severity is not None else "INFO"
                except Exception:
                    level = "INFO"
                server.log.append("%s: %s" % (level, message))
                if severity is None:
                    return self._app.LogMessage(message)
                return self._app.LogMessage(message, severity)

            def __getattr__(self, name):
                return getattr(self._app, name)

            def __setattr__(self, name, value):
                setattr(self._app, name, value)

        self.AppProxy = AppProxy

    # -- files
    def directory(self):
        d = self.os.environ.get("XSIMCP_DIR") or self.os.path.join(self.os.environ.get("APPDATA", self.os.path.expanduser("~")), "XsiMcp")
        if not self.os.path.isdir(d):
            self.os.makedirs(d)
        return d

    def trace(self, text):   # a file beside server.json, for finding out why something stopped
        try:
            with open(self.os.path.join(self.directory(), "trace.log"), "a") as f:
                f.write("%s %s\n" % (self.time.strftime("%H:%M:%S"), text))
        except Exception:
            pass

    # -- start and stop
    def start(self):
        if self.running:
            return "already running on port %d" % self.port
        listener = self.socket.socket(self.socket.AF_INET, self.socket.SOCK_STREAM)
        listener.setsockopt(self.socket.SOL_SOCKET, self.socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))   # any free port, this machine only
        listener.listen(5)
        listener.settimeout(0.5)
        self.listener = listener
        self.port = listener.getsockname()[1]
        self.token = self.binascii.hexlify(self.os.urandom(16)).decode("ascii")
        self.running = True
        self.last_pump = self.time.time()
        path = self.os.path.join(self.directory(), "server.json")
        with open(path, "w") as f:
            self.json.dump({"port": self.port, "token": self.token, "pid": self.os.getpid(), "version": 1}, f)
        thread = self.threading.Thread(target=self.accept_loop, args=(listener,))
        thread.daemon = True
        thread.start()
        self.trace("start on port %d" % self.port)
        return "running on port %d" % self.port

    def stop(self):
        self.trace("stop")
        self.running = False
        listener, self.listener = self.listener, None
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
        try:
            self.os.remove(self.os.path.join(self.directory(), "server.json"))
        except Exception:
            pass
        with self.lock:
            for job in self.queue:
                job["cancelled"] = True
                job["event"].set()
            del self.queue[:]

    def status(self):
        if self.running:
            return "running on 127.0.0.1:%d, %d request(s) done, config %s" % (self.port, self.done, self.os.path.join(self.directory(), "server.json"))
        return "stopped"

    # -- the network side (its own threads; they never touch Softimage)
    def accept_loop(self, listener):
        while self.running and self.listener is listener:
            try:
                client, _ = listener.accept()
            except self.socket.timeout:
                continue
            except Exception:
                self.trace("accept failed: " + self.traceback.format_exc())
                break
            thread = self.threading.Thread(target=self.serve, args=(client,))
            thread.daemon = True
            thread.start()

    def serve(self, client):
        try:
            client.settimeout(600)
            buffer = b""
            while self.running:
                while b"\n" not in buffer:
                    chunk = client.recv(65536)
                    if not chunk:
                        return
                    buffer += chunk
                line, buffer = buffer.split(b"\n", 1)
                if not line.strip():
                    continue
                reply = self.handle(line)
                client.sendall((self.json.dumps(reply, ensure_ascii=True) + "\n").encode("ascii"))
        except Exception:
            self.trace("connection failed: " + self.traceback.format_exc())
        finally:
            try:
                client.close()
            except Exception:
                pass

    def handle(self, line):
        try:
            request = self.json.loads(line.decode("utf-8"))
        except Exception as e:
            return {"ok": False, "error": "bad request: %s" % e}
        if request.get("token") != self.token:
            return {"ok": False, "error": "bad token"}
        op = request.get("op")
        if op == "ping":   # answered here, so it works while the main thread is busy: how long since it last looked at the queue
            now = self.time.time()
            return {"ok": True, "pid": self.os.getpid(), "idle_seconds": round(now - self.last_pump, 1), "queued": len(self.queue), "done": self.done,
                    "running": [{"seconds": round(now - j["began"], 1), "code": j["code"].strip().splitlines()[0][:100] if j["code"].strip() else ""} for j in list(self.jobs)]}
        if op != "run":
            return {"ok": False, "error": "unknown op %r" % op}
        job = {"code": request.get("code", ""), "event": self.threading.Event(), "reply": None, "cancelled": False, "started": False, "undo": bool(request.get("undo", False)), "began": 0}
        with self.lock:
            self.queue.append(job)
        timeout = float(request.get("timeout", 60))
        if not job["event"].wait(timeout):
            job["cancelled"] = True   # skipped if it has not started yet
            late = job["started"]
            return {"ok": False, "error": "Softimage did not answer within %g s%s (a dialog may be open, or the script is still running)" %
                    (timeout, "; the script had started and may still finish" if late else "")}
        return job["reply"] or {"ok": False, "error": "cancelled"}

    # -- the main thread (called from the timer event)
    def execute(self, job, env):
        out = self.StringIO()
        old = self.sys.stdout, self.sys.stderr
        self.sys.stdout = self.sys.stderr = out
        reply = {"ok": True}
        began = self.time.time()
        job["began"] = began
        env.pop("result", None)
        real = env.get("Application")
        mark = len(self.log)
        undo = job.get("undo") and real is not None
        self.jobs.append(job)
        if real is not None and not isinstance(real, self.AppProxy):
            env["Application"] = self.AppProxy(real)
        try:
            if undo:
                try:
                    real.BeginUndo("MCP script")
                except Exception:
                    undo = False
            try:
                exec(compile(job["code"], "<xsimcp>", "exec"), env)
                if "result" in env:
                    try:
                        reply["result"] = self.json.loads(self.json.dumps(env["result"], default=str))
                    except Exception:
                        reply["result"] = str(env["result"])
            finally:
                if undo:
                    try:
                        real.EndUndo()
                    except Exception:
                        pass
        except Exception:
            reply["ok"] = False
            reply["error"] = self.traceback.format_exc()
        finally:
            self.sys.stdout, self.sys.stderr = old
            if job in self.jobs:
                self.jobs.remove(job)
        text = out.getvalue()
        reply["output"] = text if len(text) <= self.MAX_OUTPUT else text[:self.MAX_OUTPUT] + chr(10) + "[output cut at %d characters]" % self.MAX_OUTPUT
        reply["log"] = self.log[mark:][:200]
        del self.log[mark:]
        reply["seconds"] = round(self.time.time() - began, 3)
        return reply

    def pump(self, make_env):
        self.last_pump = self.time.time()
        self.pumps += 1
        if not self.running:
            return
        for _ in range(8):   # a few at a time: the interface stays alive
            with self.lock:
                job = self.queue.pop(0) if self.queue else None
            if job is None:
                break
            if job["cancelled"]:
                continue
            job["started"] = True
            if not self.env:
                self.env.update(make_env())
            job["reply"] = self.execute(job, self.env)
            self.done += 1
            job["event"].set()
        self.last_pump = self.time.time()


def _server():
    s = getattr(sys, "_xsimcp_server", None)
    if s is None:
        s = sys._xsimcp_server = Server()
    return s


def _make_env():
    env = {}
    for name in ("Application", "XSIFactory", "XSIMath", "XSIUtils", "XSIUIToolkit"):
        try:
            env[name] = eval(name)
        except Exception:
            pass
    env["json"] = json
    env["os"] = os
    try:
        import win32com.client
        env["c"] = win32com.client.constants   # the SDK's si... constants (Softimage's own `c` is a COM object that lacks them)
    except Exception:
        pass
    return env


# ---- plugin registration -------------------------------------------------------------------------------------------------------

def XSILoadPlugin(in_reg):
    in_reg.Author = "XsiMcp"
    in_reg.Name = "XsiMcp"
    in_reg.Major = 1
    in_reg.Minor = 0
    in_reg.RegisterCommand("XsiMcpStart", "XsiMcpStart")
    in_reg.RegisterCommand("XsiMcpStop", "XsiMcpStop")
    in_reg.RegisterCommand("XsiMcpStatus", "XsiMcpStatus")
    in_reg.RegisterTimerEvent("XsiMcpPump", 100, 0)
    server = _server()
    if not os.path.exists(os.path.join(server.directory(), "disabled")):
        server.start()
    return true


def XSIUnloadPlugin(in_reg):
    return true   # the server (kept on sys) is stopped by XsiMcpStop, or ends with Softimage


# ---- commands --------------------------------------------------------------------------------------------------------------------

def XsiMcpStart_Init(in_ctxt):
    cmd = in_ctxt.Source
    cmd.Description = "Starts the AI (MCP) server inside Softimage"
    cmd.ReturnValue = true
    return true


def XsiMcpStart_Execute():
    server = _server()
    marker = os.path.join(server.directory(), "disabled")
    if os.path.exists(marker):
        os.remove(marker)   # it starts with Softimage again
    return server.start()


def XsiMcpStop_Init(in_ctxt):
    in_ctxt.Source.Description = "Stops the AI (MCP) server (Keep=true: and does not start it with Softimage any more)"
    in_ctxt.Source.Arguments.Add("Keep", false)
    return true


def XsiMcpStop_Execute(Keep=false):
    server = _server()
    if Keep:
        marker = os.path.join(server.directory(), "disabled")
        if not os.path.exists(marker):
            open(marker, "w").close()
    server.stop()
    return "stopped"


def XsiMcpStatus_Init(in_ctxt):
    in_ctxt.Source.Description = "Tells whether the AI (MCP) server is running"
    in_ctxt.Source.ReturnValue = true
    return true


def XsiMcpStatus_Execute():
    return _server().status()


# ---- the timer ---------------------------------------------------------------------------------------------------------------------

def XsiMcpPump_OnEvent(in_ctxt):
    _server().pump(_make_env)
    return false
