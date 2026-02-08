"""Openbase Coder Mcp MCP Server."""

import logging
import os

from mcp.server.fastmcp import FastMCP

from openbase_coder_mcp import tools
from openbase_coder_mcp.mcp_utils import register_tools_from_module

MCP_TRANSPORT = os.environ.get("MCP_TRANSPORT", "stdio")

# Configure logging (never use print for STDIO-based servers)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize MCP server
mcp = FastMCP("openbase-coder-mcp")

# Register tools from modules
register_tools_from_module(mcp, tools)


def run_mcp_server():
    mcp.run(transport=MCP_TRANSPORT)
