# Hooks trust boundary

Hook handlers execute local commands at agent-loop events, so they carry
the highest trust risk in this repo. Rules:

- No handler ships enabled by default. `../hooks.json` is empty until a
  handler is reviewed and added deliberately.
- A client must require explicit user trust before running any handler.
- Handler commands must be plugin-relative (`./hooks/<name>`) or a bare
  executable name, never a shell string, per Agent Plugins 1.1.0.
- Handlers must not read secrets or write outside the workspace and the
  plugin data directory.
