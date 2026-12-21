"""Entry point using a psycopg-compatible event loop on Windows."""

import asyncio
import os
import sys

import uvicorn
from dotenv import load_dotenv


def main():
    load_dotenv()
    port = int(os.getenv("PORT", "8077"))
    os.environ["MCP_URL"] = f"http://127.0.0.1:{port}/mcp"
    config = uvicorn.Config(
        "app.main:app", host=os.getenv("HOST", "127.0.0.1"), port=port, access_log=False
    )
    server = uvicorn.Server(config)
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        asyncio.run(server.serve(), loop_factory=loop)
    except KeyboardInterrupt:
        return
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
