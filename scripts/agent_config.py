#!/usr/bin/env python3
"""Print an MCP stdio config using absolute paths, without modifying any client."""
import argparse
import json
from pathlib import Path
import shutil
import sys

p = argparse.ArgumentParser()
p.add_argument("--binary", default="bloodproof")
args = p.parse_args()
binary = shutil.which(args.binary)
if not binary:
    p.error("BloodProof executable not found; run sh scripts/install.sh or pass --binary")
server = Path(__file__).resolve().parents[1] / "integrations" / "mcp_server.py"
print(json.dumps({"mcpServers": {"bloodproof": {
    "command": sys.executable,
    "args": [str(server), "--binary", str(Path(binary).resolve())]
}}}, indent=2))
