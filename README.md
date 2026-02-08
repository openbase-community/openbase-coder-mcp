# Openbase Coder Mcp MCP Server

A test MCP server

## Requirements

- Python 3.12+
- API credentials (if applicable)

## Development

```bash
uv run mcp dev openbase_coder_mcp.py
```

## Installation

Add to your MCP client config:

```json
{
  "mcpServers": {
    "openbase-coder-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/openbase-coder-mcp",
        "run",
        "python",
        "-m",
        "openbase_coder_mcp"
      ],
      "env": {
        "API_KEY": "your-api-key"
      }
    }
  }
}
```
