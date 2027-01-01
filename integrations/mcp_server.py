#!/usr/bin/env python3
"""Local stdio MCP transport. All verification is delegated to the Blood binary."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MAX_BYTES = 8_000_000
PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
TOOLS = {
    "bloodproof_verify": ("verify", "Evaluate declared business rules against an explicitly complete or partial sequence of observed events."),
    "bloodproof_diff": ("diff", "Compare complete baseline and candidate event multisets, optionally in observed sequence order."),
    "bloodproof_explore": ("explore", "Explore a supplied finite state graph and return a shortest counterexample to a forbidden state, or a bounded verdict."),
}

def tool_descriptions():
    return [
        {"name": name, "description": desc,
         "inputSchema": {"type": "object", "properties": {"input": {"type": "object"}}, "required": ["input"], "additionalProperties": False},
         "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}}
        for name, (_, desc) in TOOLS.items()
    ]

def call_tool(binary, name, args):
    if name not in TOOLS or not isinstance(args, dict) or set(args) != {"input"} or not isinstance(args["input"], dict):
        raise ValueError("unknown tool or invalid arguments")
    payload = json.dumps(args["input"], ensure_ascii=True, allow_nan=False).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("input exceeds 8 MB")
    with tempfile.TemporaryDirectory(prefix="bloodproof-") as temp:
        path = Path(temp) / "input.json"
        path.write_bytes(payload)
        result = subprocess.run([binary, TOOLS[name][0], str(path)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
    expected = {0: "pass", 1: "fail", 2: "invalid", 3: "inconclusive"}
    if result.returncode not in expected or len(result.stdout) > MAX_BYTES:
        raise RuntimeError("BloodProof process failed or output exceeded limit")
    try:
        report = json.loads(result.stdout)
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("BloodProof did not return a report") from exc
    if not isinstance(report, dict) or report.get("verdict") != expected[result.returncode]:
        raise RuntimeError("exit code and report disagree")
    return {"content": [{"type": "text", "text": json.dumps(report, ensure_ascii=True)}],
            "isError": result.returncode == 2}

def response(binary, req):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in req:
        return None
    rid = req["id"]
    method = req.get("method")
    params = req.get("params", {})
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params"}}
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in PROTOCOLS else "2025-11-25",
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "bloodproof", "version": "0.1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_descriptions()}
    elif method == "tools/call":
        try:
            result = call_tool(binary, params.get("name"), params.get("arguments", {}))
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, RecursionError):
            result = {"isError": True, "content": [{"type": "text", "text": "Invalid tool request, unavailable verifier, or timeout. Check configuration and input."}]}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", default=os.environ.get("BLOODPROOF_BIN", "bloodproof"))
    args = p.parse_args()
    resolved = shutil.which(args.binary)
    if not resolved:
        p.error("BloodProof binary not found; run scripts/install.sh or set --binary")
    binary = str(Path(resolved).resolve())
    while True:
        line = sys.stdin.buffer.readline(MAX_BYTES + 1)
        if not line:
            return
        if len(line) > MAX_BYTES:
            print("MCP frame exceeded limit; closing transport", file=sys.stderr)
            return
        try:
            req = json.loads(line)
            result = response(binary, req)
        except (ValueError, TypeError, RecursionError):
            result = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if result is not None:
            print(json.dumps(result, ensure_ascii=True), flush=True)

if __name__ == "__main__":
    main()
