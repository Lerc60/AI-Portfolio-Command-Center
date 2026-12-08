# MCP (Model Context Protocol)

The **MCP Auditor** keeps an inventory of MCP servers and checks that they are reachable.

## Registering a server
| Transport | Endpoint example | Audit check |
|---|---|---|
| `stdio` | `npx -y @modelcontextprotocol/server-filesystem C:/data` | executable on PATH |
| `http` / `sse` | `http://localhost:8000/mcp` | HTTP response < 500 |

Servers can also be listed under `mcp.servers` in `config.yaml` for reference.

## Roadmap
- Protocol-level handshake (`initialize`, `tools/list`) using the official `mcp` Python SDK
- Tool inventory and permission review per server
