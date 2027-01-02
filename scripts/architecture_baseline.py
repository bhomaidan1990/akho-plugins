#!/usr/bin/env python3
import argparse, hashlib, json, os, re, subprocess, sys
PIN = "faace4a9443c8550326b4b101224db7cfcfc6c0c"
BLOB_LIMIT = 16 * 1024 * 1024
JS_TS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
IMPORT_RE = re.compile(r"""(?:from\s+|import\s*\(\s*|require\s*\(\s*)['"](\.[^'"]+)['"]""")
NOISE_RULES = {"complexity", "complexity/function", "function-complexity"}

def fail(msg):
    print(f"architecture-baseline: {msg}", file=sys.stderr); sys.exit(2)

def canonical(obj):
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()

def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if r.returncode: fail(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout

def confined_out(repo, out):
    repo_r, out_r = os.path.realpath(repo), os.path.realpath(out)
    if out_r == repo_r or out_r.startswith(repo_r + os.sep):
        fail("output directory must be outside the analyzed repo")
    if os.path.lexists(out) and os.path.islink(out):
        fail("output directory must not be a symlink")
    if os.path.isdir(out_r) and os.listdir(out_r):
        fail("output directory must be new or empty, existing files are never replaced")
    os.makedirs(out_r, exist_ok=True)
    return out_r

def write_capped(path, text, max_bytes):
    if len(text.encode()) > max_bytes:
        fail(f"output size {len(text.encode())} exceeds cap {max_bytes}")
    with open(path, "x") as f: f.write(text)

def resolve_edge(src, spec, tracked):
    base = os.path.normpath(os.path.join(os.path.dirname(src), spec))
    for cand in [base] + [base + e for e in JS_TS] + [os.path.join(base, "index" + e) for e in JS_TS]:
        if cand in tracked: return cand
    return None

def cycles(edges):
    graph = {}
    for a, b in edges: graph.setdefault(a, set()).add(b); graph.setdefault(b, set())
    index, stack, on_stack, low, ids, result, counter = {}, [], set(), {}, {}, [], [0]
    sys.setrecursionlimit(100000)
    def visit(v):
        ids[v] = low[v] = counter[0]; counter[0] += 1
        stack.append(v); on_stack.add(v)
        for w in sorted(graph.get(v, ())):
            if w not in ids: visit(w); low[v] = min(low[v], low[w])
            elif w in on_stack: low[v] = min(low[v], ids[w])
        if low[v] == ids[v]:
            comp = []
            while True:
                w = stack.pop(); on_stack.discard(w); comp.append(w)
                if w == v: break
            if len(comp) > 1 or v in graph.get(v, ()): result.append(sorted(comp))
    for v in sorted(graph):
        if v not in ids: visit(v)
    return sorted(result)

def load_json_arg(value, label):
    if value is None: return None
    try: return json.loads(value)
    except json.JSONDecodeError:
        if os.path.isfile(value):
            with open(value) as f: return json.load(f)
        fail(f"{label} is neither JSON nor a JSON file")

def baseline(args):
    repo = os.path.realpath(args.repo)
    if not os.path.isdir(repo): fail(f"repo missing at {repo}")
    out = confined_out(repo, args.out)
    commit = git(repo, "rev-parse", "HEAD").strip()
    timestamp = args.timestamp or git(repo, "log", "-1", "--format=%cI").strip()
    tracked = sorted(git(repo, "ls-files").splitlines())
    sizes = {}
    for line in git(repo, "ls-tree", "-r", "-l", "HEAD").splitlines():
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if len(parts) == 4 and parts[3].isdigit(): sizes[path] = int(parts[3])
    oversized = sorted(p for p, s in sizes.items() if s > BLOB_LIMIT)
    sources = [p for p in tracked if p.endswith(JS_TS)]
    unsupported = []
    if oversized: unsupported.append({"reason": "capture-limit", "detail": f"tracked blob over 16MiB: {oversized[0]}", "paths": oversized})
    if not sources: unsupported.append({"reason": "no-js-ts-sources", "detail": "repo has no JS or TS sources"})
    edges, hotspots = set(), []
    tracked_set = set(tracked)
    for path in sources:
        try:
            with open(os.path.join(repo, path), errors="replace") as f: text = f.read()
        except OSError: continue
        hotspots.append({"path": path, "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0)})
        for spec in IMPORT_RE.findall(text):
            target = resolve_edge(path, spec, tracked_set)
            if target and target != path: edges.add((path, target))
    modules = {}
    for path in tracked:
        top = path.split("/")[0] if "/" in path else "(root)"
        modules[top] = modules.get(top, 0) + 1
    findings, noise = [], 0
    if args.findings:
        raw = load_json_arg(args.findings, "findings")
        items = raw.get("findings", raw) if isinstance(raw, dict) else raw
        for item in items if isinstance(items, list) else []:
            rule = str(item.get("rule", item.get("ruleId", ""))) if isinstance(item, dict) else ""
            if rule in NOISE_RULES or rule.startswith("complexity"):
                noise += 1; continue
            findings.append(item)
        findings.sort(key=lambda x: canonical(x))
    config = {"pin": PIN, "blobLimit": BLOB_LIMIT, "noiseRules": sorted(NOISE_RULES),
              "constraints": load_json_arg(args.constraints, "constraints") or []}
    doc = {
        "schema": "akho.architecture-baseline/1",
        "status": "unsupported" if unsupported else "ok",
        "unsupported": unsupported,
        "provenance": {"repoCommit": commit, "toolCommit": PIN,
                       "configHash": sha(canonical(config)), "timestamp": timestamp},
        "constraints": config["constraints"],
        "coverage": load_json_arg(args.coverage, "coverage"),
        "ciStatus": load_json_arg(args.ci_status, "ci-status"),
        "knownIssues": load_json_arg(args.known_issues, "known-issues") or [],
        "modules": [{"name": k, "files": modules[k]} for k in sorted(modules)],
        "files": tracked,
        "sources": sources,
        "edges": [list(e) for e in sorted(edges)],
        "cycles": cycles(sorted(edges)),
        "hotspots": sorted(hotspots, key=lambda h: (-h["lines"], h["path"]))[:20],
        "findings": findings,
        "filteredNoiseFindings": noise,
    }
    doc["baselineHash"] = sha(canonical(doc))
    write_capped(os.path.join(out, "baseline.json"), canonical(doc), args.max_bytes)
    print(f"baseline {doc['status']} commit {commit} hash {doc['baselineHash']} out {out}")
    return 0

def load_baseline(path):
    with open(path) as f: doc = json.load(f)
    if doc.get("schema") != "akho.architecture-baseline/1": fail(f"not a baseline: {path}")
    prov = doc.get("provenance", {})
    if not all(prov.get(k) for k in ("repoCommit", "toolCommit", "configHash", "timestamp")):
        fail(f"baseline without provenance is invalid: {path}")
    return doc

def diff_sets(old, new):
    old_s, new_s = {canonical(x) for x in old}, {canonical(x) for x in new}
    return {"added": [json.loads(x) for x in sorted(new_s - old_s)],
            "removed": [json.loads(x) for x in sorted(old_s - new_s)]}

def drift(args):
    old, new = load_baseline(args.old), load_baseline(args.new)
    out = confined_out(os.path.dirname(os.path.realpath(args.old)), args.out) if args.repo is None else confined_out(args.repo, args.out)
    unsupported = old.get("unsupported", []) + new.get("unsupported", [])
    doc = {
        "schema": "akho.architecture-drift/1",
        "status": "unsupported" if unsupported else "ok",
        "unsupported": unsupported,
        "provenance": {"old": old["provenance"], "new": new["provenance"],
                       "toolCommitChanged": old["provenance"]["toolCommit"] != new["provenance"]["toolCommit"],
                       "configHashChanged": old["provenance"]["configHash"] != new["provenance"]["configHash"]},
        "modules": diff_sets(old["modules"], new["modules"]),
        "files": diff_sets(old["files"], new["files"]),
        "edges": diff_sets(old["edges"], new["edges"]),
        "cycles": diff_sets(old["cycles"], new["cycles"]),
        "hotspots": diff_sets(old["hotspots"], new["hotspots"]),
        "findings": diff_sets(old["findings"], new["findings"]),
        "filteredNoiseFindings": {"old": old["filteredNoiseFindings"], "new": new["filteredNoiseFindings"]},
    }
    doc["driftHash"] = sha(canonical(doc))
    write_capped(os.path.join(out, "drift.json"), canonical(doc), args.max_bytes)
    print(f"drift {doc['status']} hash {doc['driftHash']} out {out}")
    return 0

def packet(args):
    base, dr = load_baseline(args.baseline), None
    with open(args.drift) as f: dr = json.load(f)
    if dr.get("schema") != "akho.architecture-drift/1": fail("not a drift document")
    out = confined_out(args.repo, args.out) if args.repo else confined_out(os.path.dirname(os.path.realpath(args.baseline)), args.out)
    def read_opt(path):
        if not path: return "(not provided)"
        with open(path) as f: return f.read().strip()
    lines = ["# Architecture review packet", "",
             "## Original architecture",
             f"- Repo commit: {base['provenance']['repoCommit']}",
             f"- Tool commit: {base['provenance']['toolCommit']}",
             f"- Config hash: {base['provenance']['configHash']}",
             f"- Baseline hash: {base.get('baselineHash', 'unknown')}",
             f"- Modules: {len(base['modules'])}, edges: {len(base['edges'])}, cycles: {len(base['cycles'])}", "",
             "## Approved plan", read_opt(args.plan), "",
             "## Implemented changes", read_opt(args.changes), "",
             "## New snapshot",
             f"- Repo commit: {dr['provenance']['new']['repoCommit']}",
             f"- Drift hash: {dr.get('driftHash', 'unknown')}", "",
             "## Drift analysis",
             f"- Status: {dr['status']}",
             f"- Unsupported: {canonical(dr['unsupported']).strip()}",
             f"- Edges added: {len(dr['edges']['added'])}, removed: {len(dr['edges']['removed'])}",
             f"- Cycles added: {len(dr['cycles']['added'])}, removed: {len(dr['cycles']['removed'])}",
             f"- Findings added: {len(dr['findings']['added'])}, removed: {len(dr['findings']['removed'])}", "",
             "## Ledger evidence", read_opt(args.ledger), "",
             "## Final review",
             "Reviewer interprets this deterministic diff. Drift numbers above are computed, never invented. "
             "Akho remains source of truth for plan, worker, model, tool authorization, GPU capacity, and workspace permissions.", ""]
    write_capped(os.path.join(out, "review-packet.md"), "\n".join(lines), args.max_bytes)
    print(f"packet out {out}")
    return 0

def main():
    p = argparse.ArgumentParser(prog="architecture_baseline")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline"); b.add_argument("--repo", required=True); b.add_argument("--out", required=True)
    b.add_argument("--findings"); b.add_argument("--constraints"); b.add_argument("--coverage")
    b.add_argument("--ci-status"); b.add_argument("--known-issues"); b.add_argument("--timestamp")
    b.add_argument("--max-bytes", type=int, default=67108864); b.set_defaults(fn=baseline)
    d = sub.add_parser("drift"); d.add_argument("--old", required=True); d.add_argument("--new", required=True)
    d.add_argument("--out", required=True); d.add_argument("--repo"); d.add_argument("--max-bytes", type=int, default=67108864)
    d.set_defaults(fn=drift)
    k = sub.add_parser("packet"); k.add_argument("--baseline", required=True); k.add_argument("--drift", required=True)
    k.add_argument("--out", required=True); k.add_argument("--repo"); k.add_argument("--plan")
    k.add_argument("--changes"); k.add_argument("--ledger"); k.add_argument("--max-bytes", type=int, default=67108864)
    k.set_defaults(fn=packet)
    args = p.parse_args()
    if args.max_bytes <= 0: fail("--max-bytes must be positive")
    return args.fn(args)

if __name__ == "__main__":
    sys.exit(main())
