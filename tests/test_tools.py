"""The MCP tools are registered under the right names, with the right functions behind them."""
import asyncio

from prusa_workbench import mcp_server


def _tools():
    return {t.name: t for t in asyncio.run(mcp_server.server.list_tools())}


def test_slice_tool_slices_beds():
    # Regression: @tool(name="slice") once sat on the mirror helper, so "slice" took no arguments and did nothing.
    props = _tools()["slice"].input_schema["properties"]
    assert "beds" in props and "open_viewer" in props


def test_mirror_helper_is_not_a_tool():
    assert all("mirror" not in name for name in _tools())
