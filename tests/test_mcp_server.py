"""Tests for the zero-dependency MCP stdio JSON-RPC 2.0 server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from jlc_dfm_agent.mcp_server import handle_mcp_request

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_mcp_initialize_and_tools_list() -> None:
    init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "jlc-dfm-agent"
    assert "tools" in init_resp["result"]["capabilities"]

    assert handle_mcp_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    list_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "inspect_circuit_context",
        "inspect_drc_root_cause",
        "scan_board",
        "apply_dfm_fix",
        "propose_craft_upgrade",
        "verify_native_drc",
        "rollback_snapshot",
    }.issubset(names)


def test_mcp_tools_call_scan_and_context() -> None:
    proj = str((EXAMPLES / "01_ne555_breathing_led").resolve())
    scan_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "scan_board", "arguments": {"project_dir": proj}},
        }
    )
    assert scan_resp is not None
    assert scan_resp["result"]["isError"] is False
    payload = json.loads(scan_resp["result"]["content"][0]["text"])
    assert payload["passed"] is True

    ctx_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "inspect_circuit_context", "arguments": {"project_dir": proj}},
        }
    )
    assert ctx_resp is not None
    assert ctx_resp["result"]["isError"] is False
    ctx = json.loads(ctx_resp["result"]["content"][0]["text"])
    assert ctx["net_count"] > 0
    assert len(ctx["components"]) > 0


def test_mcp_stdio_subprocess_roundtrip() -> None:
    reqs = [
        {"jsonrpc": "2.0", "id": 10, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 11, "method": "ping"},
        {"jsonrpc": "2.0", "id": 12, "method": "tools/list"},
    ]
    stdin_text = "\n".join(json.dumps(r) for r in reqs) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "jlc_dfm_agent.cli", "mcp"],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=True,
    )
    lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
    assert [r["id"] for r in lines] == [10, 11, 12]
    assert len(lines[2]["result"]["tools"]) == 7
