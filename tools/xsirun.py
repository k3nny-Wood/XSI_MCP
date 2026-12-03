"""Runs Python code inside Softimage through the XsiMcp plugin and prints what comes back.
    python tools/xsirun.py "result = 1 + 1"        (or: python tools/xsirun.py -f script.py)"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mcp_server

code = open(sys.argv[2], encoding="utf-8").read() if sys.argv[1] == "-f" else sys.argv[1]
print(mcp_server.text_of(mcp_server.run_code(code, 120)))
