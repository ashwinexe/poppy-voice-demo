"""Exercise Wren's MCP adapter against the running local demo, without voice keys.

Needs `just demo` and a fresh Skyline server. Uses the fixture's fake account.
"""

import asyncio
import json
import pathlib
import sys
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from concierge import agent, mcp_client
from poppy.common import SKYLINE_URL, http_client
from scripts.smoke import approve_as_user


class Browser:
    def __init__(self):
        self.events = []

    async def send_json(self, message):
        self.events.append(message)


class Handle:
    def __init__(self, name, args):
        self.name, self.args, self.result = name, args, None

    async def send_json(self, result):
        self.result = result

    async def send_error(self, message):
        raise AssertionError(message)


async def main():
    browser = Browser()
    state = agent.CallState()
    async with mcp_client.connect(browser.send_json) as session:
        state.mcp = session
        await agent.start(state, browser)
        names = {tool.name for tool in (await session.list_tools()).tools}
        assert names == {"search_flights", "get_my_bookings", "change_booking", "answer_approval"}
        assert {tool.name for tool in state.tools} == names
        resources = await session.list_resources()
        assert str(resources.resources[0].uri) == mcp_client.SESSION_URI
        assert any("miles" in task["task"].lower() for task in state.company["excluded"])
        assert agent.make_config(state, speaks_first=False)
        print("PASS MCP initialization, tools/list, resource discovery and Wren tool configuration")

        async def call(name, **arguments):
            handle = Handle(name, arguments)
            await agent.on_tool_call(state, handle, None, browser)
            return handle.result

        flights = await call("search_flights", origin="Paris", destination="Lisbon")
        assert len(flights["flights"]) >= 2
        assert "pseudonymous" in flights["note"]
        await call("search_flights", origin="Paris&destination=Rome", destination="Lisbon")
        request = next(event for event in reversed(browser.events)
                       if event.get("type") == "poppy_log" and "/api/flights?" in event["url"])
        assert parse_qs(urlsplit(request["url"]).query) == {
            "origin": ["Paris&destination=Rome"], "destination": ["Lisbon"]}
        print("PASS anonymous MCP flight search and encoded search parameters")

        invalid = await session.call_tool("answer_approval", {"approved": "yes", "user_words": "yes"})
        assert invalid.isError
        unknown = await session.call_tool("invented_tool", {})
        assert unknown.isError
        no_pending = await session.call_tool("answer_approval", {"approved": True, "user_words": "yes"})
        assert no_pending.isError
        print("PASS MCP schema validation, unknown tools and approval without pending terms")

        sign_in = await call("get_my_bookings")
        assert sign_in["status"] == "user_must_sign_in"
        assert sign_in["verification_uri_complete"].startswith(SKYLINE_URL)
        await approve_as_user(sign_in["verification_uri_complete"])
        for _ in range(100):
            if any(event.get("type") == "sign_in" and event.get("status") == "approved"
                   for event in browser.events):
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("Device Sign-In did not complete")
        bookings = await call("get_my_bookings")
        booking = bookings["bookings"][0]
        booking_id = booking["booking_id"]
        original = next(event["bookings"][0]["flight"] for event in reversed(browser.events)
                        if event.get("type") == "bookings")
        target = "SK422" if original != "SK422" else "SK420"
        print("PASS sign-in URL returned over MCP, consent on Skyline and authenticated bookings")

        terms = await call("change_booking", booking_id=booking_id, new_flight=target)
        assert terms["status"] == "needs_user_approval"
        unchanged = await call("get_my_bookings")
        assert unchanged["bookings"][0]["flight"] == original
        declined = await call("answer_approval", approved=False, user_words="no")
        assert declined["status"] == "not_changed"
        unchanged = await call("get_my_bookings")
        assert unchanged["bookings"][0]["flight"] == original
        print("PASS requesting terms and declining them leaves the booking unchanged")

        await call("change_booking", booking_id=booking_id, new_flight=target)
        changed = await call("answer_approval", approved=True, user_words="yes")
        assert changed["status"] == "changed" and changed["new_flight"] == target
        sent = next(event for event in reversed(browser.events)
                    if event.get("type") == "approval" and event.get("status") == "sending")
        assert sent["approval"]["input_type"] == "voice"
        repeat = await session.call_tool("answer_approval", {"approved": True, "user_words": "yes"})
        assert repeat.isError
        print("PASS host-declared voice approval and duplicate approval rejected")

        await call("change_booking", booking_id=booking_id, new_flight=original)
        # Ordinary MCP hosts default to typed unless they explicitly declare speech.
        typed = await session.call_tool("answer_approval", {"approved": True, "user_words": "yes"})
        assert mcp_client.tool_result(typed)["status"] == "changed"
        sent = next(event for event in reversed(browser.events)
                    if event.get("type") == "approval" and event.get("status") == "sending")
        assert sent["approval"]["input_type"] == "typed"
        print("PASS default typed approval; restored the original flight")

        other_browser = Browser()
        async with mcp_client.connect(other_browser.send_json) as other:
            other_info = await mcp_client.session_info(other)
            assert other_info["sid"] != state.sid
            other_booking = await other.call_tool("get_my_bookings", {})
            assert mcp_client.tool_result(other_booking)["status"] == "user_must_sign_in"
        print("PASS a second MCP connection does not inherit account tokens or pending approvals")

        assert any(event.get("type") == "mcp_log" and event.get("method") == "tools/call"
                   for event in browser.events)
        # Only results and UI events cross MCP; token values stay in the bridge.
        assert '"access_token"' not in json.dumps(browser.events)
        assert '"refresh_token"' not in json.dumps(browser.events)
        async with http_client() as http:
            activity = (await http.get(f"{SKYLINE_URL}/console/activity.json")).json()
        assert activity
        print("PASS MCP/Poppy UI events and no OAuth token fields in browser events")
    print("All MCP checks passed. No Gradium or LLM API calls were made.")


if __name__ == "__main__":
    asyncio.run(main())
