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
context. PARKED: live Archify launcher execution: NOT RUN, the pinned
upstream code has not been executed through this launcher. Launcher
check and cleanup modes are fixture tested and the sandboxed run
mode is tested with an Akho test double (network none, read-only
mounts, writable per-run artifact directory only), which proves
adapter confinement, not upstream behavior. Each run uses its own
run directory under the artifact directory and cleanup is scoped to
that run. Archify stays startDisabled, parked optional, never a
default.

Validate: `python3 scripts/validate.py`
Test validator gates: `python3 scripts/test_validate.py`

Architecture baseline: `scripts/architecture_baseline.py` captures a
single repo baseline, deterministic drift, cross-repo drift between
`akho.cross-repo-baseline/1` artifacts, a reviewer packet with the
real backend TaskLedger and ProgressLedger adapter, and a cross-repo
baseline covering frontend, backend, editor, plugins, and inference
plus the registry and pinned upstream snapshot. The versioned
artifact is `architecture/cross-repo-baseline.json` with captured
component commits, generated outside the analyzed repos from
`architecture/cross-repo-manifest.json` sibling checkout paths and
copied in only by `publish-cross-repo` into the dedicated
`architecture/` directory, never hand edited. A partial
not-captured artifact is rejected by publish and is not final.
Hotspots use deterministic hotspot ranking, not a complexity score.
See `skills/architecture-baseline/SKILL.md`.
