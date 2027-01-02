# Third party notices

## Archify

- Project: tt-a1i/archify, optional external MCP and CLI, never vendored
  into Akho and never installed from npm.
- Pinned commit: faace4a9443c8550326b4b101224db7cfcfc6c0c.
- License: root Apache-2.0 with NOTICE. Historical MIT grants are
  preserved in upstream LICENSE-MIT. The code-analysis module is MIT,
  including Pyright portions under MIT with upstream provenance files.
  Bundled vendor code is recorded in upstream vendor/LICENSES.txt.
- Brand marks: upstream THIRD_PARTY_NOTICES.md records Simple Icons and
  individual brand mark licenses, including CC-BY-NC-SA and CC-BY-SA
  assets, plus font subsets. Keep the Archify checkout and its brand
  assets external and optional. Do not redistribute the checkout or
  rendered brand assets inside proprietary Akho without separate legal
  review. Disable brand mark rendering if configurable.
- Update procedure: a new pin requires repeat static audit, sandboxed
  execution tests, and license diff in its own PR.

Akho code remains under its proprietary license. This notice does not
relicense Akho code.
