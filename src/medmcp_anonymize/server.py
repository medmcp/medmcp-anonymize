"""MCP server entrypoint for medmcp-anonymize.

Finds and removes identifying information from imaging datasets: DICOM headers,
JSON sidecars, tables and file names, and faces in head scans.
"""

import multiprocessing
import os
import sys
from importlib.resources import files as _pkg_files
from typing import TextIO

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.stdio import stdio_server

from medmcp_anonymize import __version__
from medmcp_anonymize.effects import tool_effect
from medmcp_anonymize.tools.anonymize import (
    deface,
    deidentify_dicom,
    deidentify_files,
    scan_identifiers,
)

mcp = FastMCP("medmcp-anonymize")

# Report this stack's own version in the MCP handshake (serverInfo.version). FastMCP
# takes no version argument and otherwise reports the mcp library's version.
mcp._mcp_server.version = __version__  # pyright: ignore[reportPrivateUsage]

# All four write only new files: identifiers_found.csv; a copy into an empty
# output_dir (refused when not empty or inside the input); a defaced image that may
# not be the input. The originals are only read.
mcp.add_tool(scan_identifiers, **tool_effect("writes_new"))
mcp.add_tool(deidentify_dicom, **tool_effect("writes_new"))
mcp.add_tool(deidentify_files, **tool_effect("writes_new"))
mcp.add_tool(deface, **tool_effect("writes_new"))


def server_config() -> dict[str, object]:
    """Return MCP server metadata for autodiscovery by the local agent."""
    return {
        "name": "medmcp-anonymize",
        "command": "medmcp-anonymize",
        "skills_path": str(_pkg_files("medmcp_anonymize") / "skills"),
        "tool_timeout_sec": 3600.0,
    }


async def _serve(protocol: TextIO) -> None:
    async with stdio_server(stdout=anyio.wrap_file(protocol)) as (read, write):
        server = mcp._mcp_server  # pyright: ignore[reportPrivateUsage]
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    """Launch the MCP server over stdio (JSON-RPC)."""
    # Worker processes (nnU-Net's preprocessing, PyTorch DataLoader workers) are
    # started fresh, never forked: a forked child inherits stdin's lock while the
    # stdio transport's reader thread holds it, and hangs closing stdin at start.
    multiprocessing.set_start_method("spawn", force=True)
    # JSON-RPC gets its own copy of the agent's pipe; fd 1 itself goes to the log,
    # so what libraries and worker processes print cannot reach the protocol.
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8")
    sys.stdout.flush()
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    anyio.run(_serve, protocol)
