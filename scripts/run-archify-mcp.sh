#!/usr/bin/env bash
set -eu
PIN="faace4a9443c8550326b4b101224db7cfcfc6c0c"
CHECKOUT="${AKHO_ARCHIFY_CHECKOUT:-$HOME/.local/share/akho/archify}"
WORKSPACE="${AKHO_ARCHIFY_WORKSPACE:-$PWD}"
ARTIFACT="${AKHO_ARCHIFY_ARTIFACT_DIR:-$HOME/.cache/akho/archify-artifacts}"
IMAGE="${AKHO_ARCHIFY_IMAGE:-node:24.24.0-bookworm-slim}"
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
case "$ARTIFACT_R/" in
  "$CHECKOUT_R/"*) fail "artifact directory must be outside the Archify checkout" ;;
esac
git_dir() {
  if [ -d "$1/.git" ]; then real "$1/.git";
  elif [ -f "$1/.git" ]; then
    GD="$(sed -n 's/^gitdir:[[:space:]]*//p' "$1/.git" | head -1)"
    case "$GD" in /*) real "$GD" ;; *) real "$1/$GD" ;; esac
  else return 1; fi
}
resolve_head() {
  GD="$(git_dir "$1")" || return 1
  [ -f "$GD/HEAD" ] || return 1
  [ "$(real "$GD/HEAD")" = "$GD/HEAD" ] || return 1
  HEAD="$(tr -d ' \n\r' < "$GD/HEAD")"
  case "$HEAD" in
    ref:*)
      REF="${HEAD#ref:}"
      case "$REF" in refs/*) ;; *) return 1 ;; esac
      case "$REF" in *..*|*//*|*/|*.) return 1 ;; esac
      COMMON="$GD"
      if [ -f "$GD/commondir" ]; then
        CD="$(tr -d ' \n\r' < "$GD/commondir")"
        case "$CD" in /*) COMMON="$(real "$CD")" ;; *) COMMON="$(real "$GD/$CD")" ;; esac
      fi
      REF_FILE=""
      if [ -f "$GD/$REF" ]; then REF_FILE="$GD/$REF"
      elif [ -f "$COMMON/$REF" ]; then REF_FILE="$COMMON/$REF"
      fi
      if [ -n "$REF_FILE" ]; then
        REF_R="$(real "$REF_FILE")"
        case "$REF_R/" in "$GD/"*|"$COMMON/"*) ;; *) return 1 ;; esac
        HEAD="$(tr -d ' \n\r' < "$REF_R")"
      elif [ -f "$COMMON/packed-refs" ] || [ -f "$GD/packed-refs" ]; then
        PACKED="$COMMON/packed-refs"
        [ -f "$PACKED" ] || PACKED="$GD/packed-refs"
        PACKED_R="$(real "$PACKED")"
        case "$PACKED_R/" in "$GD/"*|"$COMMON/"*) ;; *) return 1 ;; esac
        HEAD="$(awk -v r="$REF" '$2 == r {print $1}' "$PACKED_R" | head -1)"
      else return 1; fi
      ;;
  esac
  case "$HEAD" in *[!0-9a-f]*|'') return 1 ;; esac
  [ "${#HEAD}" -ge 40 ] && [ "${#HEAD}" -le 64 ] || return 1
  printf '%s' "$HEAD"
}
HEAD="$(resolve_head "$CHECKOUT_R")" || fail "checkout HEAD cannot be resolved to a commit, pin cannot be verified"
[ "$HEAD" = "$PIN" ] || fail "pin mismatch: checkout is $HEAD, required $PIN"
[ -f "$CHECKOUT_R/archify/bin/archify.mjs" ] || fail "archify/bin/archify.mjs missing in pinned checkout"
case "$MAX_BYTES" in *[!0-9]*|'') fail "AKHO_ARCHIFY_MAX_ARTIFACT_BYTES must be a positive integer" ;; *[!0]*) ;; *) fail "AKHO_ARCHIFY_MAX_ARTIFACT_BYTES must be a positive integer" ;; esac
case "$TIMEOUT" in *[!0-9]*|'') fail "AKHO_ARCHIFY_TIMEOUT_SECONDS must be a positive integer" ;; *[!0]*) ;; *) fail "AKHO_ARCHIFY_TIMEOUT_SECONDS must be a positive integer" ;; esac
RUN_ID="${AKHO_ARCHIFY_RUN_ID:-}"
case "$RUN_ID" in *[!A-Za-z0-9._-]*|.*|*..*) fail "AKHO_ARCHIFY_RUN_ID must be a plain run name" ;; esac
if [ "$MODE" = "run" ] && [ -z "$RUN_ID" ]; then
  RUN_ID="run-$(date -u +%Y%m%dT%H%M%SZ)-$$"
fi
if [ "$MODE" = "--cleanup" ] && [ -z "$RUN_ID" ]; then
  fail "AKHO_ARCHIFY_RUN_ID is required for --cleanup, cleanup is scoped to one run and never deletes other runs"
fi
RUN_DIR="$ARTIFACT_R"
if [ -n "$RUN_ID" ]; then
  RUN_DIR="$ARTIFACT_R/$RUN_ID"
  [ ! -L "$RUN_DIR" ] || fail "run directory must not be a symlink"
  if [ "$MODE" != "--check" ]; then mkdir -p "$RUN_DIR"; fi
  if [ -d "$RUN_DIR" ]; then
    RUN_DIR="$(real "$RUN_DIR")"
    case "$RUN_DIR/" in "$ARTIFACT_R/"*) ;; *) fail "run directory escapes the artifact directory" ;; esac
  fi
fi
cleanup() {
  find "$RUN_DIR" -type f \( -name 'raw-facts.json' -o -name '*.html' \) -delete 2>/dev/null || true
  SIZE="$(du -sb "$RUN_DIR" | awk '{print $1}')"
  if [ "$SIZE" -gt "$MAX_BYTES" ]; then
    echo "archify launcher: run artifact size $SIZE exceeds cap $MAX_BYTES after raw-facts and HTML cleanup" >&2
    return 3
  fi
}
config_hash() {
  ROOT="$(dirname "$(dirname "$(real "$0")")")"
  cat "$ROOT/mcp.json" "$ROOT/registry.json" "$0" 2>/dev/null | sha256sum | awk '{print $1}'
}
repo_commit() {
  resolve_head "$WORKSPACE_R" || echo unsupported
}
if [ "$MODE" = "--check" ]; then
  echo "archify pin ok $PIN workspace $WORKSPACE_R artifact $ARTIFACT_R runDir $RUN_DIR repoCommit $(repo_commit) config $(config_hash)"
  exit 0
fi
if [ "$MODE" = "--cleanup" ]; then
  cleanup
  echo "archify cleanup ok run $RUN_ID runDir $RUN_DIR"
  exit 0
fi
[ "$MODE" = "run" ] || fail "unknown mode $MODE"
command -v docker >/dev/null 2>&1 || fail "docker is required for the sandboxed Archify launcher"
docker image inspect "$IMAGE" >/dev/null 2>&1 || fail "sandbox image $IMAGE is not present locally, pre-pull it, launcher never pulls"
NODE_MAJOR="$(docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint node "$IMAGE" -p 'process.versions.node.split(".")[0]')"
case "$NODE_MAJOR" in *[!0-9]*|'') fail "cannot read sandbox Node version" ;; esac
[ "$NODE_MAJOR" -ge 18 ] || fail "sandbox Node $NODE_MAJOR is below required 18"
printf '{"runId":"%s","repoCommit":"%s","toolCommit":"%s","configHash":"%s","timestamp":"%s"}\n' "$RUN_ID" "$(repo_commit)" "$PIN" "$(config_hash)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$RUN_DIR/archify-run.json"
set +e
timeout "$TIMEOUT" docker run -i --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 4g --cpus 4 --pids-limit 256 \
  --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,noexec,nosuid,size=256m \
  -e HOME=/tmp -e CI=1 -e NO_UPDATE_NOTIFIER=1 -e ARCHIFY_NO_UPDATE_CHECK=1 \
  -e NODE_OPTIONS=--max-old-space-size=3072 \
  -v "$CHECKOUT_R:/archify:ro" -v "$WORKSPACE_R:/repo:ro" -v "$RUN_DIR:/out:rw" \
  -w /out --entrypoint node "$IMAGE" /archify/archify/bin/archify.mjs mcp
RC=$?
set -e
cleanup || RC=3
exit "$RC"
