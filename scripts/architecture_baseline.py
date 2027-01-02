#!/usr/bin/env python3
import argparse, hashlib, json, os, re, subprocess, sys, tempfile
PIN = "faace4a9443c8550326b4b101224db7cfcfc6c0c"
BLOB_LIMIT = 16 * 1024 * 1024
JS_TS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
SOURCE_EXTS = JS_TS + (".py", ".sh")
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
    ref = subprocess.run(["git", "-C", repo, "symbolic-ref", "--short", "-q", "HEAD"],
                         capture_output=True, text=True).stdout.strip() or "detached"
    dirty_paths = sorted(line[3:] for line in
                         git(repo, "status", "--porcelain", "--untracked-files=no").splitlines() if len(line) > 3)
    timestamp = timestamp or git(repo, "log", "-1", "--format=%cI").strip()
    tracked = sorted(git(repo, "ls-files").splitlines())
    sizes = {}
    for line in git(repo, "ls-tree", "-r", "-l", "HEAD").splitlines():
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if len(parts) == 4 and parts[3].isdigit(): sizes[path] = int(parts[3])
    oversized = sorted(p for p, s in sizes.items() if s > BLOB_LIMIT)
    sources = [p for p in tracked if p.endswith(SOURCE_EXTS)]
    oversized_sources = [p for p in oversized if p.endswith(SOURCE_EXTS)]
    excluded_assets = [{"path": p, "bytes": sizes[p], "reason": "oversized-non-source-asset-not-captured"}
                       for p in oversized if p not in oversized_sources]
    unsupported = []
    if dirty_paths: unsupported.append({"reason": "dirty-working-tree",
                                        "detail": "tracked working tree differs from the captured commit",
                                        "paths": dirty_paths})
    if oversized_sources: unsupported.append({"reason": "capture-limit", "detail": f"source blob over 16MiB: {oversized_sources[0]}", "paths": oversized_sources})
    if not sources: unsupported.append({"reason": "no-sources", "detail": "repo has no JS, TS, Python, or shell sources"})
    findings, findings_prov = parse_findings(findings_value, commit)
    complexity_by_path = {}
    for item in findings:
        if isinstance(item, dict) and str(item.get("rule", item.get("ruleId", ""))).startswith("complexity"):
            path = item.get("path")
            if path: complexity_by_path[path] = complexity_by_path.get(path, 0) + 1
    edges, lines_by_path, confined = set(), {}, []
    tracked_set = set(tracked)
    for path in sources:
        if path in oversized_sources: continue
        full = os.path.join(repo, path)
        real = os.path.realpath(full)
        if os.path.islink(full) or not (real == repo or real.startswith(repo + os.sep)):
            confined.append({"path": path, "reason": "source-symlink-escape"})
            continue
        try:
            with open(full, errors="replace") as f: text = f.read()
        except OSError: continue
        lines_by_path[path] = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        for spec in IMPORT_RE.findall(text) if path.endswith(JS_TS) else []:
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
    config = {"pin": PIN, "blobLimit": BLOB_LIMIT, "sourceExts": list(SOURCE_EXTS), "hotspotFormula": HOTSPOT_FORMULA,
              "constraints": load_json_arg(constraints, "constraints") or []}
    doc = {
        "schema": "akho.architecture-baseline/1",
        "status": "unsupported" if unsupported else "ok",
        "unsupported": unsupported,
        "provenance": {"repoCommit": commit, "ref": ref, "dirty": bool(dirty_paths),
                       "toolCommit": PIN,
                       "configHash": sha(canonical(config)), "timestamp": timestamp},
        "archify": dict(ARCHIFY_CONDITIONS, findingsProvenance=findings_prov),
        "constraints": config["constraints"],
        "coverage": load_json_arg(coverage, "coverage"),
        "ciStatus": load_json_arg(ci_status, "ci-status"),
        "knownIssues": load_json_arg(known_issues, "known-issues") or [],
        "modules": [{"name": k, "files": modules[k]} for k in sorted(modules)],
        "files": tracked,
        "sources": sources,
        "excludedAssets": excluded_assets,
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
        if not isinstance(path, str) or not path.strip():
            fail(f"manifest path for {entry.get('component')} must be a non-empty checkout path, null paths are not a final capture")
        if not os.path.isabs(path): path = os.path.join(manifest_dir, path)
        if not os.path.isdir(path):
            entries.append({"component": entry["component"], "name": entry.get("name"),
                            "status": "not-captured", "commit": None,
                            "reason": "checkout not provided, capture is explicit and never invented"})
            component_map.append({"component": entry["component"], "name": entry.get("name"),
                                  "status": "not-captured", "commit": None, "ref": None})
            continue
        roots.append(path)
        snap = snapshot(path)
        entries.append({"component": entry["component"], "name": entry.get("name"),
                        "status": snap["status"], "commit": snap["provenance"]["repoCommit"],
                        "provenance": snap["provenance"], "unsupported": snap["unsupported"],
                        "modules": snap["modules"], "files": len(snap["files"]),
                        "sources": len(snap["sources"]), "excludedAssets": snap["excludedAssets"],
                        "confinedSources": snap["confinedSources"],
                        "edges": snap["edges"], "cycles": snap["cycles"],
                        "hotspotRanking": snap["hotspotRanking"], "hotspots": snap["hotspots"],
                        "baselineHash": snap["baselineHash"]})
        component_map.append({"component": entry["component"], "name": entry.get("name"),
                              "status": snap["status"], "commit": snap["provenance"]["repoCommit"],
                              "ref": snap["provenance"]["ref"]})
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
                       "registryHash": registry_hash,
                       "manifestHash": sha(canonical([{"component": r.get("component"), "name": r.get("name")}
                                                      for r in repos]))},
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

def load_cross_repo(path):
    with open(path) as f: text = f.read()
    try: doc = json.loads(text)
    except json.JSONDecodeError: fail(f"not a cross-repo baseline: {path}")
    if not isinstance(doc, dict) or doc.get("schema") != "akho.cross-repo-baseline/1" or doc.get("version") != 1:
        fail(f"not a cross-repo baseline: {path}")
    prov = doc.get("provenance", {})
    if not all(prov.get(k) for k in ("toolCommit", "configHash", "timestamp", "registryHash", "manifestHash")):
        fail(f"cross-repo baseline without provenance is invalid: {path}")
    components = doc.get("componentMap")
    if not isinstance(components, list) or [c.get("component") for c in components] != REQUIRED_COMPONENTS:
        fail(f"cross-repo baseline components must be in order: {', '.join(REQUIRED_COMPONENTS)}")
    for comp in components:
        commit = comp.get("commit")
        if comp.get("status") == "not-captured":
            if commit is not None: fail(f"cross-repo {comp['component']} not-captured must carry a null commit")
        elif not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            fail(f"cross-repo {comp['component']} captured commit must be a full commit hash")
    body = {k: v for k, v in doc.items() if k != "baselineHash"}
    if doc.get("baselineHash") != sha(canonical(body)):
        fail(f"cross-repo baseline hash mismatch, generated artifact was edited or corrupted: {path}")
    return doc, text

def publish_cross_repo(args):
    doc, text = load_cross_repo(args.artifact)
    if text != canonical(doc):
        fail("publish artifact must be the canonical generated cross-repo baseline, never hand edited")
    if len(text.encode()) > args.max_bytes:
        fail(f"output size {len(text.encode())} exceeds cap {args.max_bytes}")
    if doc.get("status") == "partial" or any(c.get("status") == "not-captured" or not c.get("commit")
                                             for c in doc["componentMap"]):
        fail("publish requires captured component commits for frontend, backend, editor, plugins, and inference, a partial not-captured artifact is not final")
    with open(args.registry) as f: registry = json.load(f)
    registry_hash = sha(canonical(registry))
    if doc["provenance"].get("registryHash") != registry_hash or doc.get("registry", {}).get("registryHash") != registry_hash:
        fail("publish artifact registry snapshot is not current against registry.json, regenerate cross-repo first")
    archify = doc.get("upstream", {}).get("archify", {})
    if archify.get("pinned") != PIN or archify.get("startDisabled") is not True or archify.get("vendored") is not False:
        fail("publish artifact upstream Archify must stay pinned, startDisabled, and not vendored")
    registry_dir = os.path.dirname(os.path.realpath(args.registry))
    expected = os.path.join(registry_dir, "architecture")
    if os.path.islink(args.publish_dir) or os.path.realpath(args.publish_dir) != expected:
        fail("publish directory must be the dedicated architecture directory in akho-plugins")
    if os.path.lexists(expected) and not os.path.isdir(expected):
        fail("publish directory must be a directory")
    os.makedirs(expected, exist_ok=True)
    target = os.path.join(expected, "cross-repo-baseline.json")
    if os.path.islink(target) or (os.path.lexists(target) and not os.path.isfile(target)):
        fail("publish target must be a regular file, never a symlink")
    fd, tmp_path = tempfile.mkstemp(dir=expected, prefix=".cross-repo-baseline.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, target)
    except BaseException:
        if os.path.lexists(tmp_path): os.unlink(tmp_path)
        raise
    print(f"publish-cross-repo {doc['status']} hash {doc['baselineHash']} target {target}")
    return 0

def diff_sets(old, new):
    old_s, new_s = {canonical(x) for x in old}, {canonical(x) for x in new}
    return {"added": [json.loads(x) for x in sorted(new_s - old_s)],
            "removed": [json.loads(x) for x in sorted(old_s - new_s)]}

def drift(args):
    with open(args.old) as f: old_schema = json.load(f).get("schema")
    with open(args.new) as f: new_schema = json.load(f).get("schema")
    if old_schema != new_schema or old_schema not in ("akho.architecture-baseline/1", "akho.cross-repo-baseline/1"):
        fail("drift inputs must both be akho.architecture-baseline/1 or both be akho.cross-repo-baseline/1")
    if old_schema == "akho.cross-repo-baseline/1":
        old, _ = load_cross_repo(args.old); new, _ = load_cross_repo(args.new)
    else:
        old, new = load_baseline(args.old), load_baseline(args.new)
    roots = [os.path.dirname(os.path.realpath(args.old)), os.path.dirname(os.path.realpath(args.new))]
    if args.repo: roots.append(args.repo)
    out = confined_out(roots, args.out)
    if old_schema == "akho.cross-repo-baseline/1":
        old_repos = {r["component"]: r for r in old.get("repos", [])}
        new_repos = {r["component"]: r for r in new.get("repos", [])}
        components = []
        for comp in REQUIRED_COMPONENTS:
            o, n = old_repos.get(comp, {}), new_repos.get(comp, {})
            components.append({
                "component": comp, "name": n.get("name") or o.get("name"),
                "oldCommit": o.get("commit"), "newCommit": n.get("commit"),
                "commitChanged": o.get("commit") != n.get("commit"),
                "oldStatus": o.get("status"), "newStatus": n.get("status"),
                "statusChanged": o.get("status") != n.get("status"),
                "oldRef": (o.get("provenance") or {}).get("ref"),
                "newRef": (n.get("provenance") or {}).get("ref"),
                "files": {"old": o.get("files"), "new": n.get("files")},
                "sources": {"old": o.get("sources"), "new": n.get("sources")},
                "modules": diff_sets(o.get("modules", []), n.get("modules", [])),
                "edges": diff_sets(o.get("edges", []), n.get("edges", [])),
                "cycles": diff_sets(o.get("cycles", []), n.get("cycles", [])),
                "hotspots": diff_sets(o.get("hotspots", []), n.get("hotspots", [])),
                "confinedSources": diff_sets(o.get("confinedSources", []), n.get("confinedSources", [])),
                "unsupported": {"old": o.get("unsupported", []), "new": n.get("unsupported", [])},
                "baselineHash": {"old": o.get("baselineHash"), "new": n.get("baselineHash")},
            })
        unsupported = [{"component": c["component"], "side": side, **u}
                       for c in components for side in ("old", "new")
                       for u in c["unsupported"][side]]
        if old.get("status") == "partial" or new.get("status") == "partial":
            unsupported.append({"reason": "partial-cross-repo-baseline",
                                "detail": "a partial not-captured cross-repo baseline cannot prove drift"})
        doc = {
            "schema": "akho.cross-repo-drift/1",
            "status": "unsupported" if unsupported or old.get("status") != "complete" or new.get("status") != "complete" else "ok",
            "unsupported": unsupported,
            "provenance": {"old": old["provenance"], "new": new["provenance"],
                           "toolCommitChanged": old["provenance"]["toolCommit"] != new["provenance"]["toolCommit"],
                           "configHashChanged": old["provenance"]["configHash"] != new["provenance"]["configHash"],
                           "registryHashChanged": old["provenance"]["registryHash"] != new["provenance"]["registryHash"],
                           "manifestHashChanged": old["provenance"]["manifestHash"] != new["provenance"]["manifestHash"]},
            "baselineHash": {"old": old.get("baselineHash"), "new": new.get("baselineHash")},
            "components": components,
            "registry": {"hash": {"old": old.get("registry", {}).get("registryHash"),
                                  "new": new.get("registry", {}).get("registryHash")},
                         "skills": diff_sets(old.get("registry", {}).get("skills", []),
                                             new.get("registry", {}).get("skills", [])),
                         "mcps": diff_sets(old.get("registry", {}).get("mcps", []),
                                           new.get("registry", {}).get("mcps", []))},
            "upstream": {"archify": {"old": old.get("upstream", {}).get("archify"),
                                     "new": new.get("upstream", {}).get("archify")},
                         "pinnedComponents": diff_sets(old.get("upstream", {}).get("pinnedComponents", []),
                                                       new.get("upstream", {}).get("pinnedComponents", []))},
        }
        doc["driftHash"] = sha(canonical(doc))
        write_capped(os.path.join(out, "drift.json"), canonical(doc), args.max_bytes)
        print(f"cross-repo drift {doc['status']} hash {doc['driftHash']} out {out}")
        return 0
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

LEDGER_SOURCES = {"user-request", "repository-file", "test", "ci", "external-reference"}
STALL_KINDS = {"repeated-file-reads", "repeated-tool-result", "repeated-error",
               "no-new-evidence", "near-complete-without-progress"}

def ledger_text(value, max_chars=1000):
    return isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= max_chars

def ledger_int(value, minimum=0):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum

def ledger_str_list(value, label):
    if not isinstance(value, list) or len(value) > 64 or any(not ledger_text(v) for v in value):
        fail(f"ledger {label} must be a list of at most 64 non-empty bounded strings")
    return value

def validate_evidence(items, label):
    if not isinstance(items, list) or len(items) > 64:
        fail(f"ledger TaskLedger {label} must be a list of at most 64 EvidenceItem entries")
    for item in items:
        if not isinstance(item, dict) or not ledger_text(item.get("claim")):
            fail(f"ledger TaskLedger {label} EvidenceItem claim must be non-empty bounded text")
        if item.get("source") not in LEDGER_SOURCES:
            fail(f"ledger TaskLedger {label} EvidenceItem source must be one of {sorted(LEDGER_SOURCES)}")
        if item.get("confidence") not in ("confirmed", "partial"):
            fail(f"ledger TaskLedger {label} EvidenceItem confidence must be confirmed or partial")
        refs = item.get("references")
        if not isinstance(refs, list) or not refs or len(refs) > 16:
            fail(f"ledger TaskLedger {label} EvidenceItem requires 1 to 16 references")
        for ref in refs:
            if not isinstance(ref, dict) or not any(ref.get(k) for k in ("path", "url", "testName")):
                fail(f"ledger TaskLedger {label} EvidenceReference requires path, url, or testName")
            if "path" in ref and (not ledger_text(ref["path"], 300) or ref["path"].startswith("/")
                                  or ".." in ref["path"].split("/")):
                fail(f"ledger TaskLedger {label} EvidenceReference path must stay workspace relative")
            if "testName" in ref and not ledger_text(ref["testName"], 300):
                fail(f"ledger TaskLedger {label} EvidenceReference testName must be bounded text")
            if "line" in ref and (not ref.get("path") or not ledger_int(ref["line"], 1)):
                fail(f"ledger TaskLedger {label} EvidenceReference line requires a path and a positive integer")
            if "url" in ref:
                url = ref["url"]
                if not isinstance(url, str) or not re.match(r"https?://[^/@\s]+", url) or "@" in url.split("://", 1)[-1].split("/", 1)[0]:
                    fail(f"ledger TaskLedger {label} EvidenceReference url must be http or https without credentials")
    return items

def validate_task_ledger(task):
    if not isinstance(task, dict):
        fail("ledger taskLedger must be the backend TaskLedger object")
    if not ledger_text(task.get("runId"), 200) or not ledger_text(task.get("planId"), 200):
        fail("ledger TaskLedger requires non-empty runId and planId")
    if not ledger_int(task.get("planVersion"), 1):
        fail("ledger TaskLedger planVersion must be a positive integer")
    facts = validate_evidence(task.get("facts"), "facts")
    assumptions = validate_evidence(task.get("assumptions"), "assumptions")
    if any(a["confidence"] != "partial" for a in assumptions):
        fail("ledger TaskLedger assumptions must stay partial confidence")
    ledger_str_list(task.get("unknowns"), "TaskLedger unknowns")
    ledger_str_list(task.get("constraints"), "TaskLedger constraints")
    graph = task.get("taskGraph")
    if not isinstance(graph, list) or not graph:
        fail("ledger TaskLedger requires a non-empty taskGraph")
    ids = set()
    for node in graph:
        if not isinstance(node, dict) or not ledger_text(node.get("id"), 200) \
                or not ledger_text(node.get("title")) or not ledger_text(node.get("prompt"), 100000):
            fail("ledger TaskLedger taskGraph AgentTask requires id, title, and prompt")
        if node["id"] in ids: fail(f"ledger TaskLedger taskGraph duplicate task id {node['id']}")
        ids.add(node["id"])
        for field in ("dependencies", "acceptanceCriteria", "requiredCapabilities"):
            ledger_str_list(node.get(field), f"taskGraph {field}")
        if "writeCapabilities" in node: ledger_str_list(node["writeCapabilities"], "taskGraph writeCapabilities")
        if "kind" in node and node["kind"] not in ("read", "write"):
            fail("ledger TaskLedger taskGraph kind must be read or write")
        if "status" in node and node["status"] not in ("pending", "completed"):
            fail("ledger TaskLedger taskGraph status must be pending or completed")
    for node in graph:
        unknown = [d for d in node["dependencies"] if d not in ids]
        if unknown: fail(f"ledger TaskLedger taskGraph dependency is not a task id: {unknown[0]}")
    return facts, assumptions

def validate_progress_ledger(progress, task):
    if not isinstance(progress, dict):
        fail("ledger progressLedger must be the backend ProgressLedger object")
    if progress.get("runId") != task["runId"]:
        fail("ledger ProgressLedger runId must match TaskLedger runId")
    if "planId" in progress and progress["planId"] != task["planId"]:
        fail("ledger ProgressLedger planId must match TaskLedger planId")
    if "planVersion" in progress and progress["planVersion"] != task["planVersion"]:
        fail("ledger ProgressLedger planVersion must match TaskLedger planVersion")
    if not ledger_int(progress.get("lastSeq")) or not isinstance(progress.get("settled"), bool):
        fail("ledger ProgressLedger requires lastSeq and settled")
    workers = progress.get("workers")
    if not isinstance(workers, list):
        fail("ledger ProgressLedger workers must be a list")
    for worker in workers:
        if not isinstance(worker, dict) or not ledger_text(worker.get("workerId"), 200) \
                or not ledger_text(worker.get("status"), 200) or not ledger_int(worker.get("attempt")) \
                or not ledger_int(worker.get("evidenceCount")):
            fail("ledger ProgressLedger worker requires workerId, status, attempt, and evidenceCount")
        ledger_str_list(worker.get("filesRead"), "ProgressLedger filesRead")
        ledger_str_list(worker.get("blockers"), "ProgressLedger blockers")
    for label, fields in (("totals", ("tasks", "completed", "failed", "blocked", "running", "pending")),
                          ("measurableProgress", ("completedTasks", "totalTasks", "evidenceItems", "distinctFilesRead"))):
        section = progress.get(label)
        if not isinstance(section, dict) or any(not ledger_int(section.get(f)) for f in fields):
            fail(f"ledger ProgressLedger {label} requires non-negative integer {', '.join(fields)}")
    stall = progress.get("stall")
    if not isinstance(stall, dict) or not isinstance(stall.get("stalled"), bool) \
            or stall.get("recoveryHint") not in ("continue", "replan") \
            or not isinstance(stall.get("signals"), list):
        fail("ledger ProgressLedger stall requires stalled, signals, measurableProgress, and recoveryHint")
    for signal in stall["signals"]:
        if not isinstance(signal, dict) or signal.get("kind") not in STALL_KINDS \
                or not ledger_int(signal.get("count")) or not ledger_text(signal.get("detail")):
            fail("ledger ProgressLedger stall signal requires a backend kind, count, and detail")
    stall_progress = stall.get("measurableProgress")
    if not isinstance(stall_progress, dict) or any(
            not ledger_int(stall_progress.get(f)) for f in ("completedTasks", "totalTasks", "evidenceItems")):
        fail("ledger ProgressLedger stall measurableProgress requires completedTasks, totalTasks, and evidenceItems")

def format_reference(ref):
    parts = []
    if ref.get("path"): parts.append(ref["path"] + (f":{ref['line']}" if ref.get("line") else ""))
    if ref.get("url"): parts.append(ref["url"])
    if ref.get("testName"): parts.append(f"test {ref['testName']}")
    return ", ".join(parts)

def render_ledger(ledger):
    prov = ledger.get("provenance") or {} if isinstance(ledger, dict) else {}
    if not isinstance(ledger, dict) or ledger.get("schema") != "akho.ledger-evidence/1" or not all(
            prov.get(k) for k in ("repoCommit", "toolCommit", "configHash", "timestamp", "source")):
        fail("ledger evidence without provenance is invalid")
    if "evidence" in ledger or "taskLedger" not in ledger or "progressLedger" not in ledger:
        fail("ledger evidence must carry backend taskLedger and progressLedger, synthetic evidence entries are invalid")
    task, progress = ledger["taskLedger"], ledger["progressLedger"]
    facts, assumptions = validate_task_ledger(task)
    validate_progress_ledger(progress, task)
    lines = [f"- Ledger source: {prov['source']}", f"- Repo commit: {prov['repoCommit']}",
             f"- Tool commit: {prov['toolCommit']}", f"- Config hash: {prov['configHash']}",
             f"- Timestamp: {prov['timestamp']}",
             f"- TaskLedger run {task['runId']} plan {task['planId']} version {task['planVersion']}"]
    for label, items in (("Fact", facts), ("Assumption", assumptions)):
        for item in items:
            refs = "; ".join(format_reference(r) for r in item["references"])
            lines.append(f"- {label}: {item['claim']} (source: {item['source']}, "
                         f"confidence: {item['confidence']}, references: {refs})")
    for unknown in task["unknowns"]: lines.append(f"- Unknown: {unknown}")
    for constraint in task["constraints"]: lines.append(f"- Constraint: {constraint}")
    for node in task["taskGraph"]:
        lines.append(f"- Task {node['id']}: {node['title']} "
                     f"(dependencies: {', '.join(node['dependencies']) or 'none'}, "
                     f"acceptance: {'; '.join(node['acceptanceCriteria']) or 'none'}, "
                     f"capabilities: {', '.join(node['requiredCapabilities']) or 'none'})")
    totals, measured = progress["totals"], progress["measurableProgress"]
    lines.append(f"- ProgressLedger run {progress['runId']} lastSeq {progress['lastSeq']} "
                 f"settled {str(progress['settled']).lower()}")
    lines.append(f"- Progress totals: tasks {totals['tasks']}, completed {totals['completed']}, "
                 f"failed {totals['failed']}, blocked {totals['blocked']}, "
                 f"running {totals['running']}, pending {totals['pending']}")
    lines.append(f"- Measurable progress: completedTasks {measured['completedTasks']}, "
                 f"totalTasks {measured['totalTasks']}, evidenceItems {measured['evidenceItems']}, "
                 f"distinctFilesRead {measured['distinctFilesRead']}")
    for worker in progress["workers"]:
        lines.append(f"- Worker {worker['workerId']}: {worker['status']} attempt {worker['attempt']} "
                     f"evidenceCount {worker['evidenceCount']} "
                     f"filesRead {', '.join(worker['filesRead']) or 'none'} "
                     f"blockers {'; '.join(worker['blockers']) or 'none'}")
    stall = progress["stall"]
    lines.append(f"- Stall: stalled {str(stall['stalled']).lower()}, recoveryHint {stall['recoveryHint']}")
    for signal in stall["signals"]:
        lines.append(f"- Stall signal {signal['kind']} count {signal['count']}: {signal['detail']}")
    return "\n".join(lines)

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
            fail("ledger evidence must be a JSON file with provenance, taskLedger, and progressLedger")
        return render_ledger(ledger)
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
    u = sub.add_parser("publish-cross-repo"); u.add_argument("--artifact", required=True)
    u.add_argument("--registry", required=True); u.add_argument("--publish-dir", required=True)
    u.add_argument("--max-bytes", type=int, default=67108864)
    u.set_defaults(fn=publish_cross_repo)
    args = p.parse_args()
    if args.max_bytes <= 0: fail("--max-bytes must be positive")
    return args.fn(args)

if __name__ == "__main__":
    sys.exit(main())
