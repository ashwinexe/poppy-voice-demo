"""Wren: Gradium voice and an MCP client for the Poppy airline bridge."""

from __future__ import annotations

import dataclasses
import json
import logging
import pathlib
import time

import fastapi
import gradbot
from mcp import ClientSession

from concierge import mcp_client
from poppy.agent import AgentIdentity

logger = logging.getLogger(__name__)
PROMPT = (pathlib.Path(__file__).parent / "prompts/main.txt").read_text()
IDENTITY = AgentIdentity()
TYPED_WINDOW_S = 20.0

# Gradium catalog voices Wren can use. The first is the default.
VOICES = [
    {"id": "vjFyp2BcCyTlUmYb", "name": "Everly", "note": "US, warm"},
    {"id": "NbpkqMVS3CJeq2j8", "name": "Zoey", "note": "US, bright"},
    {"id": "Bla6SbVMczYnOhfK", "name": "Marlowe", "note": "US, calm"},
    {"id": "6MFfc37kq0sBjBjy", "name": "Sterling", "note": "US, low"},
    {"id": "4rdlkbxRv4m3UQTW", "name": "Tilly", "note": "UK"},
    {"id": "I7GYfpcKbafFrYUv", "name": "Declan", "note": "Irish"},
]
VOICE_IDS = {v["id"] for v in VOICES}


@dataclasses.dataclass
class CallState:
    mcp: ClientSession | None = None
    company: dict = dataclasses.field(default_factory=dict)
    tools: list = dataclasses.field(default_factory=list)
    typed_at: float = 0.0
    voice_id: str = VOICES[0]["id"]

    @property
    def sid(self):
        return self.company.get("sid", "")


async def start(state: CallState, websocket: fastapi.WebSocket):
    listed = await state.mcp.list_tools()
    state.tools = [gradbot.ToolDef(tool.name, tool.description or "", json.dumps(tool.inputSchema))
                   for tool in listed.tools]
    await websocket.send_json({"type": "mcp_log", "method": "tools/list", "status": 200,
                              "note": ", ".join(tool.name for tool in listed.tools)})
    state.company = await mcp_client.session_info(state.mcp)


def prompt(state: CallState):
    excluded = "\n".join(
        f"- {task['task']}"
        + (f" (alternative: {task['alternative'].get('instructions', '')})" if task.get("alternative") else "")
        for task in state.company.get("excluded", [])
    ) or "- none"
    return PROMPT.replace("{excluded}", excluded)


def make_config(state: CallState, *, speaks_first: bool):
    cfg = gradbot.config.from_env()
    lang = gradbot.LANGUAGES["en"]
    return gradbot.SessionConfig(
        voice_id=state.voice_id, instructions=prompt(state), language=lang, tools=state.tools,
        **{"rewrite_rules": lang.rewrite_rules, "assistant_speaks_first": speaks_first}
        | cfg.session_kwargs | {"silence_timeout_s": 0.0},
    )


async def on_tool_call(state, handle, input_handle, websocket):
    del input_handle
    input_type = "typed" if time.monotonic() - state.typed_at < TYPED_WINDOW_S else "voice"
    try:
        result = await state.mcp.call_tool(handle.name, handle.args or {},
                                           meta={"poppy/input_type": input_type})
        await websocket.send_json({"type": "mcp_log", "method": "tools/call",
                                  "status": 400 if result.isError else 200, "note": handle.name})
        await handle.send_json(mcp_client.tool_result(result))
    except Exception:
        logger.exception("MCP tool failed: %s", handle.name)
        await handle.send_error("The airline tool failed. Please try again.")
