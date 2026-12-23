"""Entry point for the FL Studio MCP Claude plugin (stdio MCP server)."""

import os

from fl_studio_mcp.server import main

if __name__ == "__main__":
    os.environ.setdefault("FLSTUDIO_MCP_PROFILE", "compact")
    main()
