# MCP registry

Server definitions live in `../mcp.json` per Agent Plugins 1.1.0.
`../registry.json` carries the pinned version, homepage, secret names, and
start-disabled default for each entry. Third-party code is fetched by the
client at the pinned version, never vendored here.
