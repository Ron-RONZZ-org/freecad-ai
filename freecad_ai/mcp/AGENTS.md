# AGENTS.md — mcp Agent Instructions

## Summary

Model Context Protocol support: client connections to external MCP servers,
manager/registry integration, the built-in MCP server exposed by FreeCAD AI,
dual-era protocol helpers, and transports (STDIO, SSE, Streamable HTTP).

## Purpose and Expected Behavior

- **`protocol.py`** — revision table (`PROTOCOL_REVISIONS`: 2026-07-28 is
  `modern`; 2025-11-25, 2025-06-18, 2025-03-26 are `legacy`; legacy default
  is `2025-03-26`), JSON-RPC helpers, `_meta` namespace keys and mirrored
  HTTP header names, error codes (`HEADER_MISMATCH`, `UNSUPPORTED_PROTOCOL_VERSION`, …),
  CacheableResult freshness hints (`ttlMs`, `cacheScope`).
- **`transport.py`** — `StdioClientTransport`, `SSEClientTransport`,
  `StreamableHTTPClientTransport`, `StdioServerTransport`,
  `HTTPServerTransport`; Header validation for the modern era.
- **`client.py`** — `MCPClient` connects to one external MCP server (stdio or
  URL), lists/calls tools, supports deferred parameter loading
  (`MCPToolInfo`, `MCPToolResult`, `make_client_transport`).
- **`manager.py`** — `MCPManager` singleton (`get_mcp_manager()`) owns client
  connections, connects configured servers (skipping disabled, honouring
  `deferred` and `timeout`), registers tools into a `ToolRegistry` lazily,
  and `find_vision_fallback` locates a vision-description tool.
- **`server.py`** — `MCPServer` exposes `ToolRegistry` over STDIO or HTTP/SSE;
  answers both legacy handshake and stateless modern per-request eras.
  `SERVER_INFO` uses `freecad_ai.__version__`; server instructions combine
  an intro with `TOOL_GUIDANCE` (Important rules first, ~1.3k tokens).
- **`gui_server.py`** — single process-wide `ServerController`
  (`get_server_controller()`) so CLI, `exec(...)` and toolbar toggle share one
  server; `resolve_server_address`, `resolve_allowed_hosts`,
  `resolve_auth_token`, `start_from_config`, `autostart_mcp_server`.

## Constraints and Invariants

- **Protocol version literals live only in `protocol.py`** (revision table);
  `transport.py` keeps only the legacy latch literal. Adding a revision is
  one line in `PROTOCOL_REVISIONS`.
- **The built-in server is unauthenticated by default**; keep the loopback
  default, the explicit warning, and the Host-header allowlist. Never allow
  `*` in allowed hosts; `None` (default) vs explicit list is significant
  (wildcard bind rejection). Env overrides config for `MCP_HOST`,
  `MCP_PORT`, `MCP_ALLOWED_HOSTS`, `MCP_AUTH_TOKEN`.
- **Auth token may be `file:`/`cmd:` secret source** via
  `utils/secret_source.py`; resolve at server start; never log the token.
  The Connect tab must show placeholders for file/cmd tokens and not execute
  commands while typing.
- **Cache hints:** both `ttlMs` and `cacheScope` are required on
  `tools/list` CacheableResult (`ttl 0` = no caching); non-integer/negative
  config values are rejected with a warning and fall back to defaults.
- **One controller per process** — never start a second server on the same
  port from another entry point; check the shared controller.
- **No third-party dependencies**: JSON-RPC/HTTP/SSE transports use stdlib.
- **Deferred tools** must resolve parameters on first use/search without
  blocking connect for unrelated servers; connection failures are isolated
  per server and reported, not fatal to the workbench.

## Input/Output Expectations

`MCPToolResult`/`MCPToolInfo` dataclasses; client requests encode/decode JSON-RPC
2.0 via `protocol.py`; manager registers `ToolDefinition`s with
`lazy_params`; server dispatch returns MCP tool result content (text/image
blocks). Config entries: `{"name", "command", "args", "env", "enabled",
"deferred", "timeout"}` for stdio, plus `{"transport": "sse"|"http", "url"}`.

## Documentation Reference

`README.md` §MCP / §Connecting external MCP clients,
`docs/superpowers/specs/` (MCP era/dual-era/server designs),
`docs/superpowers/specs/2026-11-16-external-agent-companion-design.md`,
`freecad_ai/ui/AGENTS.md` (MCP/Connect settings tabs).

## Domain-Specific Rules for Agents

- When changing wire shapes, update `protocol.py` and tests for **both**
  eras; never break the legacy 2025-03-26 default shape.
- Keep `mcp_server_http.py`/`mcp_server_entry.py` entry points aligned with
  `gui_server`/`server` startup behaviour and auth resolution.
- Test transport framing and error mapping in `tests/unit/test_mcp*.py`;
  avoid real network calls in unit tests.
