"""MCP server entrypoint for medmcp-anonymize.

Finds and removes identifying information from imaging datasets: DICOM headers,
JSON sidecars, tables and file names, and faces in head scans.
"""

from importlib.resources import files as _pkg_files

from mcp.server.fastmcp import FastMCP

from medmcp_anonymize.tools.anonymize import (
    deface,
    deidentify_dicom,
    deidentify_files,
    scan_identifiers,
)

mcp = FastMCP("medmcp-anonymize")

mcp.add_tool(scan_identifiers)
mcp.add_tool(deidentify_dicom)
mcp.add_tool(deidentify_files)
mcp.add_tool(deface)


def server_config() -> dict[str, object]:
    """Return MCP server metadata for autodiscovery by the local agent."""
    return {
        "name": "medmcp-anonymize",
        "command": "medmcp-anonymize",
        "skills_path": str(_pkg_files("medmcp_anonymize") / "skills"),
        "tool_timeout_sec": 3600.0,
    }


def main() -> None:
    """Launch the MCP server over stdio (JSON-RPC)."""
    mcp.run(transport="stdio")
