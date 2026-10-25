"""Minimal MCP client for driving content-writer's own server over localhost -
lets Claude act as the "chat client" directly instead of needing ChatGPT+ngrok.

Usage: python drive_client.py <tool_name> '<json_args>'
Example: python drive_client.py list_notes '{"specialisation": "MD", "status": "pending", "limit": 5}'
"""

import asyncio
import json
import os
import sys

import httpx
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

load_dotenv()

HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = os.environ.get("MCP_PORT", "8420")
API_KEY = os.environ.get("MCP_API_KEY")
URL = f"http://{HOST}:{PORT}/mcp"


def _http_client():
    headers = {"x-api-key": API_KEY} if API_KEY else {}
    return httpx.AsyncClient(headers=headers, timeout=120.0)


async def call_tool(name: str, args: dict):
    async with streamable_http_client(URL, http_client=_http_client()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(name, args)
            return result


async def list_tools():
    async with streamable_http_client(URL, http_client=_http_client()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return tools


def main():
    if len(sys.argv) < 2:
        print("Usage: python drive_client.py <tool_name|--list-tools> ['<json_args>']", file=sys.stderr)
        sys.exit(1)

    if sys.argv[1] == "--list-tools":
        result = asyncio.run(list_tools())
        for t in result.tools:
            print(t.name)
        return

    tool_name = sys.argv[1]
    if len(sys.argv) > 2:
        raw = sys.argv[2]
        if raw.startswith("@"):
            with open(raw[1:], "r", encoding="utf-8") as f:
                raw = f.read()
        args = json.loads(raw)
    else:
        args = {}
    result = asyncio.run(call_tool(tool_name, args))
    for block in result.content:
        if hasattr(block, "text"):
            print(block.text)
        else:
            print(block)


if __name__ == "__main__":
    main()
