"""Local MCP-to-Poppy bridge. One stdio process owns one user's airline session.

Run with `uv run python -m concierge.mcp_server`. stdout is MCP JSON-RPC only.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.stdio import stdio_server

from concierge import airline
from poppy.agent import AgentIdentity, PoppyClient

SESSION_URI = "poppy://skyline/session"


@asynccontextmanager
async def lifespan(server):
    runtime = {"state": None, "lock": asyncio.Lock(), "sink": None, "tool_lock": asyncio.Lock()}
    try:
        yield runtime
    finally:
        if state := runtime["state"]:
            if state.sign_in_task:
                state.sign_in_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await state.sign_in_task
            await state.client.close()


server = Server(
    "Skyline Air · Poppy bridge", version="0.2.0", lifespan=lifespan,
    instructions="Search flights without signing in. For bookings, have the user sign in on "
    "Skyline's page. Read exact change terms and wait for the user's answer before answer_approval. "
    "Respect excluded tasks in poppy://skyline/session. Never ask for the user's password.",
)


class EventSink:
    def __init__(self, session):
        self.session = session
        self.company = None

    async def send_json(self, message: dict) -> None:
        if message.get("type") == "company":
            self.company = message
        await self.session.send_log_message(level="info", logger="poppy-demo", data=message)


async def get_state():
    context = server.request_context
    runtime = context.lifespan_context
    async with runtime["lock"]:
        if runtime["state"] is None:
            sink = EventSink(context.session)

            async def log(entry):
                await sink.send_json({"type": "poppy_log", **entry})

            state = airline.CallState(client=PoppyClient(AgentIdentity(), log))
            try:
                await airline.start(state, sink)
            except BaseException:
                await state.client.close()
                raise
            runtime.update(state=state, sink=sink)
    return runtime["state"], runtime["sink"]


@server.list_tools()
async def list_tools():
    return airline.TOOLS


@server.list_resources()
async def list_resources():
    return [types.Resource(uri=SESSION_URI, name="Skyline session and task coverage",
                           description="Company, sign-in scopes, and tasks agents must not perform.",
                           mimeType="application/json")]


@server.read_resource()
async def read_resource(uri):
    if str(uri) != SESSION_URI:
        raise ValueError("Unknown resource")
    _, sink = await get_state()
    return [ReadResourceContents(json.dumps(sink.company), mime_type="application/json")]


class Reply:
    def __init__(self, name, args):
        self.name, self.args = name, args
        self.result = None
        self.error = False

    async def send_json(self, result):
        self.result = result

    async def send_error(self, message):
        self.error = True
        self.result = {"error": message}


@server.call_tool()
async def call_tool(name, arguments):
    if name not in {tool.name for tool in airline.TOOLS}:
        raise ValueError(f"Unknown tool: {name}")
    state, sink = await get_state()
    # This metadata is a host declaration, not independently verified proof of speech.
    meta = server.request_context.meta
    input_type = (meta.model_extra or {}).get("poppy/input_type", "typed") if meta else "typed"
    if input_type not in {"voice", "typed"}:
        raise ValueError("poppy/input_type must be voice or typed")
    async with server.request_context.lifespan_context["tool_lock"]:
        state.input_type = input_type
        reply = Reply(name, arguments)
        await airline.on_tool_call(state, reply, sink)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(reply.result))],
            structuredContent=reply.result, isError=reply.error,
        )


async def main():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main())
