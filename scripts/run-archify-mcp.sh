#!/usr/bin/env bash
set -eu
PIN="faace4a9443c8550326b4b101224db7cfcfc6c0c"
CHECKOUT="${AKHO_ARCHIFY_CHECKOUT:-$HOME/.local/share/akho/archify}"
WORKSPACE="${AKHO_ARCHIFY_WORKSPACE:-$PWD}"
ARTIFACT="${AKHO_ARCHIFY_ARTIFACT_DIR:-$HOME/.cache/akho/archify-artifacts}"
IMAGE="${AKHO_ARCHIFY_IMAGE:-node:24-bookworm-slim}"
MAX_BYTES="${AKHO_ARCHIFY_MAX_ARTIFACT_BYTES:-67108864}"
TIMEOUT="${AKHO_ARCHIFY_TIMEOUT_SECONDS:-900}"
MODE="${1:-run}"
fail() { echo "archify launcher: $1" >&2; exit 2; }
real() { python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1"; }
[ -d "$CHECKOUT" ] || fail "pinned checkout missing at $CHECKOUT, clone tt-a1i/archify at $PIN outside Akho and set AKHO_ARCHIFY_CHECKOUT"
[ -d "$WORKSPACE" ] || fail "workspace missing at $WORKSPACE"
CHECKOUT_R="$(real "$CHECKOUT")"
WORKSPACE_R="$(real "$WORKSPACE")"
mkdir -p "$ARTIFACT"
ARTIFACT_R="$(real "$ARTIFACT")"
case "$ARTIFACT_R/" in
  "$WORKSPACE_R/"*) fail "artifact directory must be outside the analyzed repo" ;;
esac
case "$WORKSPACE_R/" in
  "$CHECKOUT_R/"*) fail "workspace must not be inside the Archify checkout" ;;
esac
HEAD_FILE="$CHECKOUT_R/.git/HEAD"
[ -f "$HEAD_FILE" ] || fail "checkout has no .git/HEAD, pin cannot be verified"
HEAD="$(tr -d ' \n\r' < "$HEAD_FILE")"
case "$HEAD" in
  ref:*)
    REF="${HEAD#ref:}"
    if [ -f "$CHECKOUT_R/.git/$REF" ]; then
      HEAD="$(tr -d ' \n\r' < "$CHECKOUT_R/.git/$REF")"
    elif [ -f "$CHECKOUT_R/.git/packed-refs" ]; then
      HEAD="$(awk -v r="$REF" '$2 == r {print $1}' "$CHECKOUT_R/.git/packed-refs" | head -1)"
    else
      fail "checkout ref $REF cannot be resolved, pin cannot be verified"
    fi
    ;;
esac
[ "$HEAD" = "$PIN" ] || fail "pin mismatch: checkout is $HEAD, required $PIN"
[ -f "$CHECKOUT_R/archify/bin/archify.mjs" ] || fail "archify/bin/archify.mjs missing in pinned checkout"
case "$MAX_BYTES" in *[!0-9]*|'') fail "AKHO_ARCHIFY_MAX_ARTIFACT_BYTES must be a positive integer" ;; esac
case "$TIMEOUT" in *[!0-9]*|'') fail "AKHO_ARCHIFY_TIMEOUT_SECONDS must be a positive integer" ;; esac
cleanup() {
  find "$ARTIFACT_R" -type f \( -name 'raw-facts.json' -o -name '*.html' \) -delete 2>/dev/null || true
  SIZE="$(du -sb "$ARTIFACT_R" | awk '{print $1}')"
  if [ "$SIZE" -gt "$MAX_BYTES" ]; then
    echo "archify launcher: artifact size $SIZE exceeds cap $MAX_BYTES after raw-facts and HTML cleanup" >&2
    return 3
  fi
}
config_hash() {
  ROOT="$(dirname "$(dirname "$(real "$0")")")"
  cat "$ROOT/mcp.json" "$ROOT/registry.json" "$0" 2>/dev/null | sha256sum | awk '{print $1}'
}
repo_commit() {
  if [ -f "$WORKSPACE_R/.git/HEAD" ]; then tr -d ' \n\r' < "$WORKSPACE_R/.git/HEAD"; else echo unknown; fi
}
if [ "$MODE" = "--check" ]; then
  echo "archify pin ok $PIN workspace $WORKSPACE_R artifact $ARTIFACT_R config $(config_hash)"
  exit 0
fi
if [ "$MODE" = "--cleanup" ]; then
  cleanup
  echo "archify cleanup ok artifact $ARTIFACT_R"
  exit 0
fi
[ "$MODE" = "run" ] || fail "unknown mode $MODE"
command -v docker >/dev/null 2>&1 || fail "docker is required for the sandboxed Archify launcher"
docker image inspect "$IMAGE" >/dev/null 2>&1 || fail "sandbox image $IMAGE is not present locally, pre-pull it, launcher never pulls"
NODE_MAJOR="$(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint node "$IMAGE" -p 'process.versions.node.split(".")[0]')"
case "$NODE_MAJOR" in *[!0-9]*|'') fail "cannot read sandbox Node version" ;; esac
[ "$NODE_MAJOR" -ge 18 ] || fail "sandbox Node $NODE_MAJOR is below required 18"
printf '{"repoCommit":"%s","toolCommit":"%s","configHash":"%s","timestamp":"%s"}\n' "$(repo_commit)" "$PIN" "$(config_hash)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$ARTIFACT_R/archify-run.json"
set +e
timeout "$TIMEOUT" docker run -i --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 4g --cpus 4 --pids-limit 256 \
  --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,noexec,nosuid,size=256m \
  -e HOME=/tmp -e CI=1 -e NO_UPDATE_NOTIFIER=1 -e ARCHIFY_NO_UPDATE_CHECK=1 \
  -e NODE_OPTIONS=--max-old-space-size=3072 \
  -v "$CHECKOUT_R:/archify:ro" -v "$WORKSPACE_R:/repo:ro" -v "$ARTIFACT_R:/out:rw" \
  -w /out --entrypoint node "$IMAGE" /archify/archify/bin/archify.mjs mcp
RC=$?
set -e
cleanup || RC=3
exit "$RC"
