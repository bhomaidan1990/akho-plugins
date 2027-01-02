# Akho Plugins

Skills, MCP server registry, and hooks for Akho, packaged per
[Agent Plugins 1.1.0](https://agent-plugins.org).

Layout: `plugin.json` manifest, `skills/` Agent Skills, `mcp.json` MCP
server entries, `hooks.json` hook handlers, `registry.json` index with
pinned versions, secret names, and start-disabled defaults.

MCP entries are pinned third-party servers, not vendored code. Secrets are
never stored here; `com.akho.backend` extensions hold secret references
only and clients resolve the named secrets at connect time.
Servers start disabled unless `registry.json` says otherwise, and workspace
trust still gates starting.

Hooks execute local commands. No handler is enabled by default; see
`hooks/README.md`.

This repo is the only source of shipped Akho skills. Other Akho repos
must not carry fixture or demo skills; their tests generate temporary
skills at runtime or read this repo through `AKHO_PLUGINS_DIR`. Demo
and fixture skills are never added to `skills/` or `registry.json`.

Archify is an optional startDisabled external MCP, see
`skills/archify/SKILL.md`, `scripts/run-archify-mcp.sh`, and
`THIRD_PARTY_NOTICES.md`. code-review-graph stays the default review
context. PARKED: live Archify launcher execution: NOT RUN, only the
launcher check and cleanup modes are fixture tested. Each run uses
its own run directory under the artifact directory and cleanup is
scoped to that run.

Validate: `python3 scripts/validate.py`
Test validator gates: `python3 scripts/test_validate.py`
