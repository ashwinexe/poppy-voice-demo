# Poppy voice demo

Wren is a voice personal agent and MCP client built on Gradium's [gradbot](https://github.com/gradium-ai/gradbot). It talks to Skyline Air, a made-up airline, over [Personal Agent Protocol](https://personalagentprotocol.org) 1.0 ("Poppy"). Wren discovers and calls airline tools over a local MCP stdio bridge. The bridge handles Poppy sessions, sign-in and approvals when talking to Skyline. Everything runs on your machine.

What the demo shows:

<img width="1582" height="940" alt="Screenshot 2026-11-25 at 1 59 16 PM" src="https://github.com/user-attachments/assets/1c6fad3b-760b-4f34-aa6c-889ce9ddc6b1" />


1. **Anonymous search.** "Any flights from Paris to Lisbon on Friday?" Skyline only sees a pseudonymous user ID.
2. **Device Sign-In.** "Move my booking to the evening flight." Wren reads out a code, you approve on Skyline's own page, and Wren never sees your password.
3. **Exact terms, spoken yes.** Skyline returns an operation with the exact price. Wren reads it aloud and sends your approval only after you say yes (`input_type: voice`).
4. **Refusal.** "Upgrade me with miles." Skyline lists that as a task agents can't do, so Wren says no and points to the app.

## Run it

Needs `uv` and `just`. macOS, Chrome.

```bash
echo "GRADIUM_API_KEY=..." >> .env   # plus OPENAI_API_KEY=... (or LLM_API_KEY and LLM_BASE_URL)
just trust                          # once: trusts the local HTTPS certificate
just demo
```

Open https://wren.localhost:8444 and press the mic, or type. Typed messages are spoken by a second Gradium voice and mixed into the call, so Wren hears them like any other turn and still answers out loud; an approval you type goes to Skyline as `input_type: typed`. Pick Wren's voice at the top, even mid-call. Open https://skyline.localhost:8443/console beside it to see what the airline sees. Restart `just demo` to reset the booking.

`just smoke` runs all four steps directly over Poppy without voice. `just mcp-smoke` exercises the MCP path used by Wren, including tool discovery, sign-in, approval and decline, schema validation, and isolation between connections. Run each against a freshly started Skyline server. Neither smoke script calls Gradium or an LLM.

## Layout

- `poppy/`: the protocol code. `agent.py` is the personal agent side (discovery, Session JWTs with delegated keys, Device Sign-In, approvals), `verify.py` is the company side, `jose.py` signs and verifies JWTs.
- `skyline/`: the mock airline (FastAPI), its sign-in pages and the console.
- `concierge/`: Wren (gradbot), its prompt and web UI. `mcp_client.py` connects Wren to MCP; `mcp_server.py` serves airline tools; `airline.py` implements those tools through Poppy.

Skyline passes the official [company kit](https://personalagentprotocol.org/kit/company) validator's foundation checks and the interface checks for what it offers. Sign-in and Operations were checked with `just smoke`, since the validator doesn't cover them yet.

## Shortcuts

This is a demo, not a reference implementation. Skyline keeps everything in memory, uses 6-digit sign-in codes so they're easy to say, offers only Device Sign-In, and has no company-side MCP endpoint, Poppy conversations or browser join. Its OpenAPI API is exposed to Wren through the local MCP bridge described below. `POPPY_ALLOW_LOOPBACK=1` (set by the `just` recipes) lets both sides talk to loopback addresses, which Poppy otherwise forbids.

## MCP support

```text
Microphone → Gradium STT → Wren / LLM
                              ↓ MCP tools/list and tools/call (stdio)
                         Local Poppy bridge
                              ↓ Poppy 1.0 + Skyline OpenAPI
                         Skyline Air
Speaker ← Gradium TTS ← tool result
```

Wren learns all four tool schemas from MCP rather than defining another copy:

| MCP tool | Behavior |
| --- | --- |
| `search_flights` | Search while signed out |
| `get_my_bookings` | Start Device Sign-In if needed; return bookings after consent |
| `change_booking` | Request the exact terms; does not apply the change |
| `answer_approval` | Decline or submit the user's answer for the pending operation |

The `poppy://skyline/session` MCP resource describes the company, scopes and excluded tasks. MCP logging notifications carry Poppy activity and UI updates back to Wren. The browser's wire log also shows `tools/list` and `tools/call` so the MCP path is visible during a demo.

Each voice call starts its own bridge process with its own Poppy session, account tokens and pending approval. OAuth tokens stay in that process. The bridge inherits local Poppy settings, not Gradium or LLM API keys. It is a local stdio adapter; it does not advertise a company-side MCP API in `poppy.json` or implement MCP HTTP authorization.

### Use from another MCP host

Start `just demo` first: Skyline serves the airline and Wren serves the client identity documents that Skyline verifies. Then configure a stdio MCP host with this server, substituting your absolute checkout path:

```json
{
  "mcpServers": {
    "skyline-poppy": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/poppy-voice-demo", "run", "python", "-m", "concierge.mcp_server"],
      "env": {"POPPY_ALLOW_LOOPBACK": "1"}
    }
  }
}
```

The host should read the session resource and honor its excluded tasks. Sign-in results include a Skyline link; the person signs in and grants access on that page. For a booking change, the host must read the returned summary and obtain the person's answer before calling `answer_approval`. The bridge cannot independently prove that the host waited for a human. Poppy approvals retain the demo's original trust in the personal-agent host.

Other hosts default to `input_type: typed`. Wren sets `poppy/input_type` in MCP request metadata from its voice/typed input tracking; the model cannot set it through tool arguments. This is a host declaration rather than proof of speech, and the existing 20-second typed-input heuristic remains.

### Gradium MCP and the AAIF contribution

The accurate description is **a Gradium voice agent using MCP tools and Poppy for user-authorized airline actions**. This is an MCP integration built with the official Python SDK. Gradium STT/TTS run through gradbot; they do not run through the separate [hosted Gradium MCP](https://docs.gradium.ai/integrations/mcp), which provides voice browsing, speech generation and credit tools to coding agents.

For a recording of the MCP version: start `just demo`, show `MCP /tools/list` in the wire log, search flights, sign in, then decline and approve booking terms. Show the corresponding `MCP /tools/call` rows and Skyline's console. The existing [video](https://x.com/ashwinexe/status/2125510323751063687) predates MCP support and should be described as the original Poppy voice demo.

## License

MIT. See [LICENSE](LICENSE).
