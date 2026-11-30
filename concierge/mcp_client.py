"""MCP client used by Wren and the end-to-end smoke check."""

from __future__ import annotations

import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from poppy.common import ROOT

SESSION_URI = "poppy://skyline/session"


@asynccontextmanager
async def connect(events):
    """Keep the subprocess and SDK task groups in the caller's async context."""
    async def log(message):
        if message.logger == "poppy-demo" and isinstance(message.data, dict):
            await events(message.data)

    # The bridge only needs local Poppy settings. Never inherit voice/LLM API keys.
    env = {key: value for key, value in os.environ.items()
           if key in {"POPPY_ALLOW_LOOPBACK", "SKYLINE_URL", "CONCIERGE_URL"}}
    params = StdioServerParameters(command=sys.executable,
                                  args=["-m", "concierge.mcp_server"], cwd=str(ROOT), env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write, logging_callback=log,
                                 read_timeout_seconds=timedelta(seconds=30),
                                 client_info=types.Implementation(name="Wren", version="0.2.0")) as session:
            await session.initialize()
            yield session


async def session_info(session):
    resource = await session.read_resource(SESSION_URI)
    return json.loads(resource.contents[0].text)


def tool_result(result):
    if result.isError:
        raise RuntimeError("; ".join(item.text for item in result.content
                                     if isinstance(item, types.TextContent)))
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)
