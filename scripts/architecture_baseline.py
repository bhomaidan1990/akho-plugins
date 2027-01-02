#!/usr/bin/env python3
import argparse, hashlib, json, os, re, subprocess, sys
PIN = "faace4a9443c8550326b4b101224db7cfcfc6c0c"
BLOB_LIMIT = 16 * 1024 * 1024
JS_TS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
IMPORT_RE = re.compile(r"""(?:from\s+|import\s*\(\s*|require\s*\(\s*)['"](\.[^'"]+)['"]""")
HOTSPOT_FORMULA = "lines + 25*(inbound+outbound) + 10*complexityFindings"
REQUIRED_COMPONENTS = ["frontend", "backend", "editor", "plugins", "inference"]
ARCHIFY_CONDITIONS = {"id": "archify", "pinned": PIN, "startDisabled": True, "sandboxed": True,
                      "network": "none", "vendored": False, "liveExecution": "parked-not-run"}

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
    roots = [repo] if isinstance(repo, str) else list(repo)
    out_r = os.path.realpath(out)
    for root_path in roots:
        repo_r = os.path.realpath(root_path)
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

def parse_findings(value, commit):
    if not value: return [], None
    raw = load_json_arg(value, "findings")
    if not isinstance(raw, dict) or not isinstance(raw.get("findings"), list):
        fail("archify findings must be an object with provenance and findings")
    prov = raw.get("provenance") or {}
    if not all(prov.get(k) for k in ("repoCommit", "toolCommit", "configHash", "timestamp")):
        fail("archify findings without provenance are invalid")
    if prov["toolCommit"] != PIN:
        fail(f"archify findings toolCommit {prov['toolCommit']} is not the pin {PIN}")
    if prov["repoCommit"] != commit:
        fail("archify findings repoCommit does not match the analyzed repo commit")
    findings = sorted(raw["findings"], key=lambda x: canonical(x))
    return findings, prov

def snapshot(repo, findings_value=None, constraints=None, coverage=None, ci_status=None,
             known_issues=None, timestamp=None):
    repo = os.path.realpath(repo)
    if not os.path.isdir(repo): fail(f"repo missing at {repo}")
    commit = git(repo, "rev-parse", "HEAD").strip()
    timestamp = timestamp or git(repo, "log", "-1", "--format=%cI").strip()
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
    findings, findings_prov = parse_findings(findings_value, commit)
    complexity_by_path = {}
    for item in findings:
        if isinstance(item, dict) and str(item.get("rule", item.get("ruleId", ""))).startswith("complexity"):
            path = item.get("path")
            if path: complexity_by_path[path] = complexity_by_path.get(path, 0) + 1
    edges, lines_by_path, confined = set(), {}, []
    tracked_set = set(tracked)
    for path in sources:
        full = os.path.join(repo, path)
        real = os.path.realpath(full)
        if os.path.islink(full) or not (real == repo or real.startswith(repo + os.sep)):
            confined.append({"path": path, "reason": "source-symlink-escape"})
            continue
        try:
            with open(full, errors="replace") as f: text = f.read()
        except OSError: continue
        lines_by_path[path] = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        for spec in IMPORT_RE.findall(text):
            target = resolve_edge(path, spec, tracked_set)
            if target and target != path: edges.add((path, target))
    if confined:
        unsupported.append({"reason": "source-symlink-escape",
                            "detail": "symlink sources are confined and never read",
                            "paths": sorted(c["path"] for c in confined)})
    inbound, outbound = {}, {}
    for a, b in edges:
        outbound[a] = outbound.get(a, 0) + 1
        inbound[b] = inbound.get(b, 0) + 1
    hotspots = []
    for path, lines in lines_by_path.items():
        entry = {"path": path, "lines": lines, "inbound": inbound.get(path, 0),
                 "outbound": outbound.get(path, 0),
                 "complexityFindings": complexity_by_path.get(path, 0)}
        entry["score"] = lines + 25 * (entry["inbound"] + entry["outbound"]) + 10 * entry["complexityFindings"]
        hotspots.append(entry)
    hotspots.sort(key=lambda h: (-h["score"], -h["lines"], h["path"]))
    hotspots = [dict(h, rank=i + 1) for i, h in enumerate(hotspots[:20])]
    modules = {}
    for path in tracked:
        top = path.split("/")[0] if "/" in path else "(root)"
        modules[top] = modules.get(top, 0) + 1
    config = {"pin": PIN, "blobLimit": BLOB_LIMIT, "hotspotFormula": HOTSPOT_FORMULA,
              "constraints": load_json_arg(constraints, "constraints") or []}
    doc = {
        "schema": "akho.architecture-baseline/1",
        "status": "unsupported" if unsupported else "ok",
        "unsupported": unsupported,
        "provenance": {"repoCommit": commit, "toolCommit": PIN,
                       "configHash": sha(canonical(config)), "timestamp": timestamp},
        "archify": dict(ARCHIFY_CONDITIONS, findingsProvenance=findings_prov),
        "constraints": config["constraints"],
        "coverage": load_json_arg(coverage, "coverage"),
        "ciStatus": load_json_arg(ci_status, "ci-status"),
        "knownIssues": load_json_arg(known_issues, "known-issues") or [],
        "modules": [{"name": k, "files": modules[k]} for k in sorted(modules)],
        "files": tracked,
        "sources": sources,
        "confinedSources": sorted(confined, key=lambda c: c["path"]),
        "edges": [list(e) for e in sorted(edges)],
        "cycles": cycles(sorted(edges)),
        "hotspotRanking": {"semantics": "hotspot ranking, not a complexity score",
                           "formula": HOTSPOT_FORMULA,
                           "tieBreak": "score desc, lines desc, path asc"},
        "hotspots": hotspots,
        "findings": findings,
    }
    doc["baselineHash"] = sha(canonical(doc))
    return doc

def baseline(args):
    out = confined_out(args.repo, args.out)
    doc = snapshot(args.repo, args.findings, args.constraints, args.coverage,
                   args.ci_status, args.known_issues, args.timestamp)
    write_capped(os.path.join(out, "baseline.json"), canonical(doc), args.max_bytes)
    print(f"baseline {doc['status']} commit {doc['provenance']['repoCommit']} hash {doc['baselineHash']} out {out}")
    return 0

def cross_repo(args):
    with open(args.manifest) as f: manifest = json.load(f)
    repos = manifest.get("repos") if isinstance(manifest, dict) else None
    if not isinstance(repos, list) or [r.get("component") for r in repos] != REQUIRED_COMPONENTS:
        fail(f"manifest repos must cover components in order: {', '.join(REQUIRED_COMPONENTS)}")
    with open(args.registry) as f: registry = json.load(f)
    registry_hash = sha(canonical(registry))
    manifest_dir = os.path.dirname(os.path.realpath(args.manifest))
    roots = [os.path.dirname(os.path.realpath(args.registry))]
    entries, component_map = [], []
    for entry in repos:
        path = entry.get("path")
        if path and not os.path.isabs(path): path = os.path.join(manifest_dir, path)
        if not path or not os.path.isdir(path):
            entries.append({"component": entry["component"], "name": entry.get("name"),
                            "status": "not-captured", "commit": None,
                            "reason": "checkout not provided, capture is explicit and never invented"})
            component_map.append({"component": entry["component"], "name": entry.get("name"),
                                  "status": "not-captured", "commit": None})
            continue
        roots.append(path)
        snap = snapshot(path)
        entries.append({"component": entry["component"], "name": entry.get("name"),
                        "status": snap["status"], "commit": snap["provenance"]["repoCommit"],
                        "provenance": snap["provenance"], "unsupported": snap["unsupported"],
                        "modules": snap["modules"], "files": len(snap["files"]),
                        "sources": len(snap["sources"]), "confinedSources": snap["confinedSources"],
                        "edges": snap["edges"], "cycles": snap["cycles"],
                        "hotspotRanking": snap["hotspotRanking"], "hotspots": snap["hotspots"],
                        "baselineHash": snap["baselineHash"]})
        component_map.append({"component": entry["component"], "name": entry.get("name"),
                              "status": snap["status"], "commit": snap["provenance"]["repoCommit"]})
    out = confined_out(roots, args.out)
    mcps = [{"id": m.get("id"), "pinned": m.get("pinned"), "startDisabled": m.get("startDisabled"),
             "thirdParty": m.get("thirdParty")} for m in registry.get("mcps", [])]
    archify_entry = next((m for m in mcps if m["id"] == "archify"), None)
    if not archify_entry or archify_entry["pinned"] != PIN or archify_entry["startDisabled"] is not True:
        fail("registry archify entry must be pinned and startDisabled")
    timestamp = args.timestamp or max([e["provenance"]["timestamp"] for e in entries if e.get("provenance")],
                                      default=None)
    if not timestamp: fail("--timestamp is required when no repo is captured")
    config = {"pin": PIN, "components": REQUIRED_COMPONENTS, "hotspotFormula": HOTSPOT_FORMULA,
              "archify": ARCHIFY_CONDITIONS}
    if any(e["status"] == "not-captured" for e in entries): status = "partial"
    elif any(e["status"] != "ok" for e in entries): status = "unsupported"
    else: status = "complete"
    doc = {
        "schema": "akho.cross-repo-baseline/1",
        "version": 1,
        "status": status,
        "generatedBy": "scripts/architecture_baseline.py cross-repo, generated, never hand edited",
        "provenance": {"toolCommit": PIN, "configHash": sha(canonical(config)), "timestamp": timestamp,
                       "registryHash": registry_hash, "manifestHash": sha(canonical(manifest))},
        "componentMap": component_map,
        "repos": entries,
        "registry": {"name": registry.get("name"), "version": registry.get("version"),
                     "spec": registry.get("spec"), "registryHash": registry_hash,
                     "skills": sorted(s.get("name") for s in registry.get("skills", [])),
                     "mcps": sorted(mcps, key=lambda m: m["id"] or "")},
        "upstream": {"archify": ARCHIFY_CONDITIONS,
                     "pinnedComponents": sorted([m for m in mcps if m.get("thirdParty")],
                                                key=lambda m: m["id"] or "")},
    }
    doc["baselineHash"] = sha(canonical(doc))
    write_capped(os.path.join(out, "cross-repo-baseline.json"), canonical(doc), args.max_bytes)
    print(f"cross-repo {status} hash {doc['baselineHash']} out {out}")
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
        "confinedSources": diff_sets(old.get("confinedSources", []), new.get("confinedSources", [])),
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
    def read_ledger(path):
        if not path: return "(not provided)"
        try:
            with open(path) as f: ledger = json.load(f)
        except (OSError, json.JSONDecodeError):
            fail("ledger evidence must be a JSON file with provenance and evidence")
        prov = ledger.get("provenance") or {} if isinstance(ledger, dict) else {}
        if ledger.get("schema") != "akho.ledger-evidence/1" or not all(
                prov.get(k) for k in ("repoCommit", "toolCommit", "configHash", "timestamp", "source")):
            fail("ledger evidence without provenance is invalid")
        evidence = ledger.get("evidence")
        if not isinstance(evidence, list) or any(
                not isinstance(e, dict) or not all(e.get(k) for k in ("claim", "source", "confidence"))
                for e in evidence):
            fail("ledger evidence entries need claim, source, and confidence")
        lines = [f"- Ledger source: {prov['source']}", f"- Repo commit: {prov['repoCommit']}",
                 f"- Tool commit: {prov['toolCommit']}", f"- Config hash: {prov['configHash']}",
                 f"- Timestamp: {prov['timestamp']}"]
        for e in sorted(evidence, key=lambda x: canonical(x)):
            lines.append(f"- {e['claim']} (source: {e['source']}, confidence: {e['confidence']})")
        return "\n".join(lines)
    lines = ["# Architecture review packet", "",
             "## Original architecture",
             f"- Repo commit: {base['provenance']['repoCommit']}",
             f"- Tool commit: {base['provenance']['toolCommit']}",
             f"- Config hash: {base['provenance']['configHash']}",
             f"- Baseline hash: {base.get('baselineHash', 'unknown')}",
             f"- Modules: {len(base['modules'])}, edges: {len(base['edges'])}, cycles: {len(base['cycles'])}",
             f"- Hotspots: {canonical(base.get('hotspots', [])[:5]).strip()}",
             "- Hotspot ranking, not a complexity score.", "",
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
             "## Ledger evidence", read_ledger(args.ledger), "",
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
    c = sub.add_parser("cross-repo"); c.add_argument("--manifest", required=True)
    c.add_argument("--registry", required=True); c.add_argument("--out", required=True)
    c.add_argument("--timestamp"); c.add_argument("--max-bytes", type=int, default=67108864)
    c.set_defaults(fn=cross_repo)
    args = p.parse_args()
    if args.max_bytes <= 0: fail("--max-bytes must be positive")
    return args.fn(args)

if __name__ == "__main__":
    sys.exit(main())
