import copy, hashlib, json, os, re, shutil, subprocess, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tool = os.path.join(root, "scripts/architecture_baseline.py")
def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL"), name, detail)
    if not ok: sys.exit(1)
def run(*args):
    return subprocess.run([sys.executable, tool, *args], capture_output=True, text=True)
def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                            GIT_AUTHOR_DATE="2027-01-02T00:00:00+01:00",
                            GIT_COMMITTER_DATE="2027-01-02T00:00:00+01:00"))
with tempfile.TemporaryDirectory() as tmp:
    repo = os.path.join(tmp, "repo"); os.makedirs(os.path.join(repo, "src"))
    git(repo, "init", "-q")
    open(os.path.join(repo, "src/a.ts"), "w").write("import {b} from './b';\nexport const a = b;\n")
    open(os.path.join(repo, "src/b.ts"), "w").write("import {a} from './a';\nexport const b = 1;\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "one")
    findings = os.path.join(tmp, "findings.json")
    commit1 = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    json.dump({"provenance": {"repoCommit": commit1, "toolCommit": "faace4a9443c8550326b4b101224db7cfcfc6c0c",
                              "configHash": "c" * 64, "timestamp": "2027-01-02T00:00:00+01:00"},
               "findings": [{"rule": "complexity/function", "path": "src/a.ts"},
                            {"rule": "import-cycle", "path": "src/a.ts"}]}, open(findings, "w"))
    outs = []
    for name in ("out1", "out2"):
        out = os.path.join(tmp, name); outs.append(out)
        r = run("baseline", "--repo", repo, "--out", out, "--findings", findings,
                "--constraints", '["modular monolith"]', "--ci-status", '"unknown"')
        check(f"baseline {name}", r.returncode == 0, r.stderr)
    b1 = open(os.path.join(outs[0], "baseline.json"), "rb").read()
    b2 = open(os.path.join(outs[1], "baseline.json"), "rb").read()
    check("baseline twice byte identical", b1 == b2)
    doc = json.loads(b1)
    check("provenance", all(doc["provenance"].get(k) for k in ("repoCommit", "toolCommit", "configHash", "timestamp")))
    check("cycle detected", doc["cycles"] == [["src/a.ts", "src/b.ts"]], str(doc["cycles"]))
    check("hotspots not complexity noise", "filteredNoiseFindings" not in doc and len(doc["findings"]) == 2
          and doc["hotspotRanking"]["semantics"] == "hotspot ranking, not a complexity score"
          and doc["hotspots"][0] == {"path": "src/a.ts", "lines": 2, "inbound": 1, "outbound": 1,
                                     "complexityFindings": 1, "score": 62, "rank": 1}
          and doc["hotspots"][1]["path"] == "src/b.ts" and doc["hotspots"][1]["rank"] == 2, str(doc.get("hotspots")))
    check("archify findings provenance", doc["archify"]["startDisabled"] is True and doc["archify"]["sandboxed"] is True
          and doc["archify"]["network"] == "none" and doc["archify"]["liveExecution"] == "parked-not-run"
          and doc["archify"]["findingsProvenance"]["repoCommit"] == commit1)
    bad = os.path.join(tmp, "bad-findings.json")
    json.dump({"findings": []}, open(bad, "w"))
    r = run("baseline", "--repo", repo, "--out", os.path.join(tmp, "badout"), "--findings", bad)
    check("archify findings without provenance rejected", r.returncode != 0 and "provenance" in r.stderr, r.stderr)
    r = run("baseline", "--repo", repo, "--out", os.path.join(repo, "inside"))
    check("out inside repo rejected", r.returncode != 0 and "outside" in r.stderr)
    link = os.path.join(tmp, "link"); os.symlink(repo, link)
    r = run("baseline", "--repo", repo, "--out", link)
    check("symlink escape rejected", r.returncode != 0)
    r = run("baseline", "--repo", repo, "--out", os.path.join(tmp, "cap"), "--max-bytes", "10")
    check("output cap enforced", r.returncode != 0 and "cap" in r.stderr)
    open(os.path.join(repo, "src/b.ts"), "w").write("export const b = 1;\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "two")
    out3 = os.path.join(tmp, "out3")
    r = run("baseline", "--repo", repo, "--out", out3)
    check("second baseline", r.returncode == 0, r.stderr)
    drifts = []
    for name in ("drift1", "drift2"):
        out = os.path.join(tmp, name); drifts.append(out)
        r = run("drift", "--old", os.path.join(outs[0], "baseline.json"),
                "--new", os.path.join(out3, "baseline.json"), "--out", out, "--repo", repo)
        check(f"drift {name}", r.returncode == 0, r.stderr)
    d1 = open(os.path.join(drifts[0], "drift.json"), "rb").read()
    check("drift twice byte identical", d1 == open(os.path.join(drifts[1], "drift.json"), "rb").read())
    drift = json.loads(d1)
    check("drift cycle removed", drift["cycles"]["removed"] == [["src/a.ts", "src/b.ts"]])
    plan = os.path.join(tmp, "plan.md"); open(plan, "w").write("Approved plan text")
    pkt = os.path.join(tmp, "packet")
    r = run("packet", "--baseline", os.path.join(outs[0], "baseline.json"),
            "--drift", os.path.join(drifts[0], "drift.json"), "--out", pkt,
            "--repo", repo, "--plan", plan)
    text = open(os.path.join(pkt, "review-packet.md")).read() if r.returncode == 0 else ""
    check("review packet", r.returncode == 0 and "Approved plan text" in text and "Drift analysis" in text, r.stderr)
    empty = os.path.join(tmp, "empty"); os.makedirs(empty); git(empty, "init", "-q")
    open(os.path.join(empty, "README.md"), "w").write("x\n")
    git(empty, "add", "-A"); git(empty, "commit", "-qm", "docs")
    out4 = os.path.join(tmp, "out4")
    r = run("baseline", "--repo", empty, "--out", out4)
    doc4 = json.load(open(os.path.join(out4, "baseline.json")))
    check("no sources unsupported explicit", r.returncode == 0 and doc4["status"] == "unsupported"
          and doc4["unsupported"][0]["reason"] == "no-sources")
    pyrepo = os.path.join(tmp, "pyrepo"); os.makedirs(os.path.join(pyrepo, "scripts")); git(pyrepo, "init", "-q")
    open(os.path.join(pyrepo, "scripts/tool.py"), "w").write("print(1)\n")
    open(os.path.join(pyrepo, "run.sh"), "w").write("echo ok\n")
    git(pyrepo, "add", "-A"); git(pyrepo, "commit", "-qm", "py")
    outpy = os.path.join(tmp, "outpy")
    r = run("baseline", "--repo", pyrepo, "--out", outpy)
    docpy = json.load(open(os.path.join(outpy, "baseline.json")))
    check("python shell sources captured ok", r.returncode == 0 and docpy["status"] == "ok"
          and docpy["sources"] == ["run.sh", "scripts/tool.py"]
          and {h["path"] for h in docpy["hotspots"]} == {"run.sh", "scripts/tool.py"}, r.stderr)
    big = os.path.join(tmp, "big"); os.makedirs(big); git(big, "init", "-q")
    open(os.path.join(big, "a.ts"), "w").write("export const a = 1;\n")
    with open(os.path.join(big, "model.bin"), "wb") as f: f.write(b"x" * (16 * 1024 * 1024 + 1))
    git(big, "add", "-A"); git(big, "commit", "-qm", "big")
    out5 = os.path.join(tmp, "out5")
    r = run("baseline", "--repo", big, "--out", out5)
    doc5 = json.load(open(os.path.join(out5, "baseline.json")))
    check("oversized asset excluded not unsupported", r.returncode == 0 and doc5["status"] == "ok"
          and doc5["unsupported"] == []
          and doc5["excludedAssets"][0]["path"] == "model.bin"
          and doc5["excludedAssets"][0]["bytes"] > 16 * 1024 * 1024, r.stderr)
    bigsrc = os.path.join(tmp, "bigsrc"); os.makedirs(bigsrc); git(bigsrc, "init", "-q")
    with open(os.path.join(bigsrc, "big.ts"), "w") as f: f.write("export const x = 1;\n" * 900000)
    git(bigsrc, "add", "-A"); git(bigsrc, "commit", "-qm", "bigsrc")
    out6 = os.path.join(tmp, "out6")
    r = run("baseline", "--repo", bigsrc, "--out", out6)
    doc6 = json.load(open(os.path.join(out6, "baseline.json")))
    check("capture limit oversized source explicit", r.returncode == 0 and doc6["status"] == "unsupported"
          and doc6["unsupported"][0]["reason"] == "capture-limit"
          and doc6["unsupported"][0]["paths"] == ["big.ts"]
          and all(h["path"] != "big.ts" for h in doc6["hotspots"]), r.stderr)
    outside = os.path.join(tmp, "outside.ts")
    open(outside, "w").write("import {b} from './src/b';\n" + "export const x = 1;\n" * 50)
    linkrepo = os.path.join(tmp, "linkrepo"); os.makedirs(os.path.join(linkrepo, "src"))
    git(linkrepo, "init", "-q")
    open(os.path.join(linkrepo, "src/b.ts"), "w").write("export const b = 1;\n")
    os.symlink(outside, os.path.join(linkrepo, "src/link.ts"))
    os.symlink(os.path.join(tmp, "outside-dir"), os.path.join(linkrepo, "src/dirlink"))
    os.makedirs(os.path.join(tmp, "outside-dir"))
    open(os.path.join(tmp, "outside-dir/deep.ts"), "w").write("import {b} from '../b';\n")
    git(linkrepo, "add", "-A"); git(linkrepo, "commit", "-qm", "links")
    outlink = os.path.join(tmp, "outlink")
    r = run("baseline", "--repo", linkrepo, "--out", outlink)
    docl = json.load(open(os.path.join(outlink, "baseline.json"))) if r.returncode == 0 else {}
    check("source symlink confinement", r.returncode == 0 and docl.get("status") == "unsupported"
          and {c["path"] for c in docl.get("confinedSources", [])} == {"src/link.ts"}
          and all(h["path"] != "src/link.ts" for h in docl.get("hotspots", []))
          and all(e[0] != "src/link.ts" for e in docl.get("edges", []))
          and any(u["reason"] == "source-symlink-escape" for u in docl.get("unsupported", [])), r.stderr + str(docl.get("confinedSources")))
    ledger_doc = {"schema": "akho.ledger-evidence/1",
                  "provenance": {"repoCommit": commit1, "toolCommit": "faace4a9443c8550326b4b101224db7cfcfc6c0c",
                                 "configHash": "d" * 64, "timestamp": "2027-01-02T00:00:00+01:00",
                                 "source": "akho-backend TaskLedger ProgressLedger"},
                  "taskLedger": {"runId": "run-1", "planId": "plan-1", "planVersion": 2,
                                 "facts": [{"claim": "cycle removed", "source": "test",
                                            "references": [{"testName": "drift cycle removed"},
                                                           {"path": "src/b.ts", "line": 1}],
                                            "confidence": "confirmed"}],
                                 "unknowns": ["live Archify execution"],
                                 "assumptions": [{"claim": "hotspot ranked first", "source": "repository-file",
                                                  "references": [{"path": "src/a.ts", "line": 1}],
                                                  "confidence": "partial"}],
                                 "constraints": ["Archify startDisabled"],
                                 "taskGraph": [{"id": "t1", "title": "Capture baseline", "prompt": "capture",
                                                "dependencies": [], "acceptanceCriteria": ["provenance recorded"],
                                                "requiredCapabilities": ["read"], "kind": "read", "status": "completed"},
                                               {"id": "t2", "title": "Review drift", "prompt": "review",
                                                "dependencies": ["t1"], "acceptanceCriteria": ["drift deterministic"],
                                                "requiredCapabilities": ["read"]}]},
                  "progressLedger": {"runId": "run-1", "planId": "plan-1", "planVersion": 2, "lastSeq": 7,
                                     "settled": True,
                                     "workers": [{"workerId": "t1", "status": "completed", "attempt": 1,
                                                  "evidenceCount": 2, "filesRead": ["src/a.ts"], "blockers": []}],
                                     "totals": {"tasks": 2, "completed": 1, "failed": 0, "blocked": 0,
                                                "running": 0, "pending": 1},
                                     "measurableProgress": {"completedTasks": 1, "totalTasks": 2,
                                                            "evidenceItems": 2, "distinctFilesRead": 1},
                                     "stall": {"stalled": False, "signals": [],
                                               "measurableProgress": {"completedTasks": 1, "totalTasks": 2,
                                                                      "evidenceItems": 2},
                                               "recoveryHint": "continue"}}}
    ledger = os.path.join(tmp, "ledger.json")
    json.dump(ledger_doc, open(ledger, "w"))
    pkt2 = os.path.join(tmp, "packet2")
    r = run("packet", "--baseline", os.path.join(outs[0], "baseline.json"),
            "--drift", os.path.join(drifts[0], "drift.json"), "--out", pkt2,
            "--repo", repo, "--ledger", ledger)
    text2 = open(os.path.join(pkt2, "review-packet.md")).read() if r.returncode == 0 else ""
    check("ledger adapter real TaskLedger ProgressLedger", r.returncode == 0
          and "TaskLedger run run-1 plan plan-1 version 2" in text2 and "cycle removed" in text2
          and "source: test" in text2 and "confidence: confirmed" in text2
          and "test drift cycle removed" in text2 and "src/b.ts:1" in text2
          and "Assumption: hotspot ranked first" in text2 and "confidence: partial" in text2
          and "Task t2: Review drift" in text2 and "dependencies: t1" in text2
          and "ProgressLedger run run-1 lastSeq 7 settled true" in text2
          and "Worker t1: completed" in text2 and "Stall: stalled false" in text2
          and commit1 in text2, r.stderr + text2)
    def ledger_rejected(name, mutate):
        bad = copy.deepcopy(ledger_doc); mutate(bad)
        path = os.path.join(tmp, name + ".json"); json.dump(bad, open(path, "w"))
        rr = run("packet", "--baseline", os.path.join(outs[0], "baseline.json"),
                 "--drift", os.path.join(drifts[0], "drift.json"), "--out", os.path.join(tmp, name),
                 "--repo", repo, "--ledger", path)
        check(name, rr.returncode != 0 and "ledger" in rr.stderr, rr.stderr)
    ledger_rejected("ledger synthetic evidence rejected",
                    lambda d: d.update(evidence=[{"claim": "x", "source": "drift.json", "confidence": "high"}]))
    ledger_rejected("ledger assumption confirmed rejected",
                    lambda d: d["taskLedger"]["assumptions"][0].update(confidence="confirmed"))
    ledger_rejected("ledger confidence high rejected",
                    lambda d: d["taskLedger"]["facts"][0].update(confidence="high"))
    ledger_rejected("ledger source drift rejected",
                    lambda d: d["taskLedger"]["facts"][0].update(source="drift.json"))
    ledger_rejected("ledger reference escape rejected",
                    lambda d: d["taskLedger"]["facts"][0].update(references=[{"path": "../outside.ts"}]))
    ledger_rejected("ledger progress run mismatch rejected",
                    lambda d: d["progressLedger"].update(runId="other-run"))
    ledger_rejected("ledger stall kind rejected",
                    lambda d: d["progressLedger"]["stall"].update(
                        signals=[{"kind": "slow", "count": 1, "detail": "x"}]))
    badledger = os.path.join(tmp, "bad-ledger.json")
    json.dump({"evidence": [{"claim": "x"}]}, open(badledger, "w"))
    r = run("packet", "--baseline", os.path.join(outs[0], "baseline.json"),
            "--drift", os.path.join(drifts[0], "drift.json"), "--out", os.path.join(tmp, "packet3"),
            "--repo", repo, "--ledger", badledger)
    check("ledger without provenance rejected", r.returncode != 0 and "ledger" in r.stderr, r.stderr)
    components = [("frontend", "akho-frontend"), ("backend", "akho-backend"), ("editor", "akho-code-editor"),
                  ("plugins", "akho-plugins"), ("inference", "akho-inference")]
    manifest_repos = []
    for comp, name in components:
        rdir = os.path.join(tmp, "cross", name); os.makedirs(os.path.join(rdir, "src"))
        git(rdir, "init", "-q")
        open(os.path.join(rdir, "src/main.ts"), "w").write("export const main = 1;\n")
        git(rdir, "add", "-A"); git(rdir, "commit", "-qm", comp)
        manifest_repos.append({"component": comp, "name": name, "path": rdir})
    manifest = os.path.join(tmp, "manifest.json")
    json.dump({"repos": manifest_repos}, open(manifest, "w"))
    cross_outs = []
    for nm in ("cross1", "cross2"):
        out = os.path.join(tmp, nm); cross_outs.append(out)
        r = run("cross-repo", "--manifest", manifest, "--registry", os.path.join(root, "registry.json"),
                "--out", out, "--timestamp", "2027-01-02T00:00:00+01:00")
        check(f"cross-repo {nm}", r.returncode == 0, r.stderr)
    c1 = open(os.path.join(cross_outs[0], "cross-repo-baseline.json"), "rb").read()
    check("cross-repo twice byte identical", c1 == open(os.path.join(cross_outs[1], "cross-repo-baseline.json"), "rb").read())
    cross = json.loads(c1)
    check("cross-repo named repos registry upstream", cross["schema"] == "akho.cross-repo-baseline/1" and cross["version"] == 1
          and cross["status"] == "complete"
          and [c["component"] for c in cross["componentMap"]] == [c for c, _ in components]
          and all(c["commit"] and c["status"] == "ok" for c in cross["componentMap"])
          and "architecture-baseline" in cross["registry"]["skills"]
          and cross["registry"]["registryHash"]
          and cross["upstream"]["archify"] == {"id": "archify", "pinned": "faace4a9443c8550326b4b101224db7cfcfc6c0c",
                                                "startDisabled": True, "sandboxed": True, "network": "none",
                                                "vendored": False, "liveExecution": "parked-not-run"}
          and any(u["id"] == "archify" for u in cross["upstream"]["pinnedComponents"])
          and all(cross["provenance"].get(k) for k in ("toolCommit", "configHash", "timestamp", "registryHash", "manifestHash")),
          str(cross.get("componentMap")))
    frontend_dir = manifest_repos[0]["path"]
    open(os.path.join(frontend_dir, "src/extra.ts"), "w").write("import {main} from './main';\nexport const extra = main;\n")
    git(frontend_dir, "add", "-A"); git(frontend_dir, "commit", "-qm", "frontend extra")
    cross3 = os.path.join(tmp, "cross3")
    r = run("cross-repo", "--manifest", manifest, "--registry", os.path.join(root, "registry.json"),
            "--out", cross3, "--timestamp", "2027-01-02T01:00:00+01:00")
    check("cross-repo second capture", r.returncode == 0, r.stderr)
    cross_drifts = []
    for nm in ("crossdrift1", "crossdrift2"):
        out = os.path.join(tmp, nm); cross_drifts.append(out)
        r = run("drift", "--old", os.path.join(cross_outs[0], "cross-repo-baseline.json"),
                "--new", os.path.join(cross3, "cross-repo-baseline.json"), "--out", out)
        check(f"cross-repo drift {nm}", r.returncode == 0, r.stderr)
    cd1 = open(os.path.join(cross_drifts[0], "drift.json"), "rb").read()
    check("cross-repo drift twice byte identical", cd1 == open(os.path.join(cross_drifts[1], "drift.json"), "rb").read())
    cross_drift = json.loads(cd1)
    changed = [c["component"] for c in cross_drift["components"] if c["commitChanged"]]
    check("cross-repo drift component commits", cross_drift["schema"] == "akho.cross-repo-drift/1"
          and changed == ["frontend"]
          and cross_drift["components"][0]["files"] == {"old": 1, "new": 2}
          and cross_drift["components"][0]["edges"]["added"] == [["src/extra.ts", "src/main.ts"]]
          and cross_drift["registry"]["skills"] == {"added": [], "removed": []}
          and cross_drift["provenance"]["registryHashChanged"] is False
          and cross_drift["provenance"]["manifestHashChanged"] is False, str(cross_drift.get("components")))
    r = run("drift", "--old", os.path.join(outs[0], "baseline.json"),
            "--new", os.path.join(cross3, "cross-repo-baseline.json"), "--out", os.path.join(tmp, "mixeddrift"))
    check("drift schema mismatch rejected", r.returncode != 0 and "both be" in r.stderr, r.stderr)
    publish_root = os.path.join(tmp, "publish-root"); os.makedirs(os.path.join(publish_root, "architecture"))
    shutil.copy(os.path.join(root, "registry.json"), os.path.join(publish_root, "registry.json"))
    open(os.path.join(publish_root, "architecture/cross-repo-baseline.json"), "w").write("old\n")
    r = run("publish-cross-repo", "--artifact", os.path.join(cross3, "cross-repo-baseline.json"),
            "--registry", os.path.join(publish_root, "registry.json"),
            "--publish-dir", os.path.join(publish_root, "architecture"))
    published = open(os.path.join(publish_root, "architecture/cross-repo-baseline.json"), "rb").read() if r.returncode == 0 else b""
    check("publish cross-repo dedicated architecture dir", r.returncode == 0
          and published == open(os.path.join(cross3, "cross-repo-baseline.json"), "rb").read(), r.stderr)
    r = run("publish-cross-repo", "--artifact", os.path.join(cross3, "cross-repo-baseline.json"),
            "--registry", os.path.join(publish_root, "registry.json"),
            "--publish-dir", os.path.join(publish_root, "elsewhere"))
    check("publish outside dedicated dir rejected", r.returncode != 0 and "dedicated architecture" in r.stderr, r.stderr)
    os.remove(os.path.join(publish_root, "architecture/cross-repo-baseline.json"))
    os.symlink(os.path.join(tmp, "outside-target.json"),
               os.path.join(publish_root, "architecture/cross-repo-baseline.json"))
    r = run("publish-cross-repo", "--artifact", os.path.join(cross3, "cross-repo-baseline.json"),
            "--registry", os.path.join(publish_root, "registry.json"),
            "--publish-dir", os.path.join(publish_root, "architecture"))
    check("publish symlink target rejected", r.returncode != 0 and "symlink" in r.stderr, r.stderr)
    tampered = json.loads(open(os.path.join(cross3, "cross-repo-baseline.json")).read())
    tampered["componentMap"][0]["commit"] = "0" * 40
    tampered_path = os.path.join(tmp, "tampered-cross.json")
    open(tampered_path, "w").write(json.dumps(tampered, indent=2, sort_keys=True) + "\n")
    r = run("drift", "--old", tampered_path, "--new", os.path.join(cross3, "cross-repo-baseline.json"),
            "--out", os.path.join(tmp, "tamperdrift"))
    check("cross-repo tampered hash rejected", r.returncode != 0 and "hash mismatch" in r.stderr, r.stderr)
    partial_repos = copy.deepcopy(manifest_repos)
    partial_repos[4]["path"] = os.path.join(tmp, "missing-inference")
    partial_manifest = os.path.join(tmp, "partial-manifest.json")
    json.dump({"repos": partial_repos}, open(partial_manifest, "w"))
    partial_out = os.path.join(tmp, "partial-cross")
    r = run("cross-repo", "--manifest", partial_manifest, "--registry", os.path.join(root, "registry.json"),
            "--out", partial_out, "--timestamp", "2027-01-02T02:00:00+01:00")
    partial = json.load(open(os.path.join(partial_out, "cross-repo-baseline.json"))) if r.returncode == 0 else {}
    check("cross-repo missing checkout partial explicit", r.returncode == 0 and partial.get("status") == "partial"
          and partial["componentMap"][4]["status"] == "not-captured"
          and partial["componentMap"][4]["commit"] is None, r.stderr)
    os.remove(os.path.join(publish_root, "architecture/cross-repo-baseline.json"))
    r = run("publish-cross-repo", "--artifact", os.path.join(partial_out, "cross-repo-baseline.json"),
            "--registry", os.path.join(publish_root, "registry.json"),
            "--publish-dir", os.path.join(publish_root, "architecture"))
    check("publish partial not-captured rejected", r.returncode != 0 and "partial" in r.stderr
          and not os.path.exists(os.path.join(publish_root, "architecture/cross-repo-baseline.json")), r.stderr)
    null_repos = copy.deepcopy(manifest_repos); null_repos[0]["path"] = None
    null_manifest = os.path.join(tmp, "null-manifest.json")
    json.dump({"repos": null_repos}, open(null_manifest, "w"))
    r = run("cross-repo", "--manifest", null_manifest, "--registry", os.path.join(root, "registry.json"),
            "--out", os.path.join(tmp, "null-cross"), "--timestamp", "2027-01-02T02:00:00+01:00")
    check("cross-repo null path rejected", r.returncode != 0 and "null paths" in r.stderr, r.stderr)
    open(os.path.join(frontend_dir, "src/main.ts"), "a").write("export const dirty = 1;\n")
    dirty_out = os.path.join(tmp, "dirty-baseline")
    r = run("baseline", "--repo", frontend_dir, "--out", dirty_out)
    dirty_doc = json.load(open(os.path.join(dirty_out, "baseline.json"))) if r.returncode == 0 else {}
    check("dirty working tree unsupported explicit", r.returncode == 0 and dirty_doc.get("status") == "unsupported"
          and dirty_doc["provenance"]["dirty"] is True and dirty_doc["provenance"]["ref"]
          and any(u["reason"] == "dirty-working-tree" for u in dirty_doc.get("unsupported", [])), r.stderr)
reg = json.load(open(os.path.join(root, "registry.json")))
check("registry skill", any(s["name"] == "architecture-baseline" for s in reg["skills"]))
check("archify stays startDisabled", next(m for m in reg["mcps"] if m["id"] == "archify")["startDisabled"] is True)
skill = open(os.path.join(root, "skills/architecture-baseline/SKILL.md")).read()
check("skill conditions", all(s in skill for s in ("baseline", "drift", "capture-limit", "code-review-graph",
                                                   "startDisabled", "config hash", "never invent", "cross-repo",
                                                   "hotspot ranking, not a complexity score", "source symlink",
                                                   "TaskLedger", "ProgressLedger", "confirmed", "partial",
                                                   "publish-cross-repo", "dedicated", "Cross-repo drift",
                                                   "PARKED", "live Archify launcher execution: NOT RUN")))
artifact = json.load(open(os.path.join(root, "architecture/cross-repo-baseline.json")))
manifest_doc = json.load(open(os.path.join(root, "architecture/cross-repo-manifest.json")))
check("versioned artifact real component commits", artifact["schema"] == "akho.cross-repo-baseline/1" and artifact["version"] == 1
      and [c["component"] for c in artifact["componentMap"]] == ["frontend", "backend", "editor", "plugins", "inference"]
      and artifact["status"] in ("complete", "unsupported")
      and all(c["status"] in ("ok", "unsupported") and re.fullmatch(r"[0-9a-f]{40,64}", c["commit"] or "")
              for c in artifact["componentMap"])
      and all(r["commit"] == c["commit"] and r["provenance"]["repoCommit"] == c["commit"]
              and r["provenance"]["dirty"] is False
              for r, c in zip(artifact["repos"], artifact["componentMap"]))
      and all(isinstance(r["path"], str) and r["path"] for r in manifest_doc["repos"])
      and artifact["upstream"]["archify"]["startDisabled"] is True
      and artifact["upstream"]["archify"]["vendored"] is False
      and artifact["upstream"]["archify"]["liveExecution"] == "parked-not-run")
artifact_body = {k: v for k, v in artifact.items() if k != "baselineHash"}
artifact_canon = json.dumps(artifact_body, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
check("versioned artifact hash", artifact["baselineHash"] == hashlib.sha256(artifact_canon.encode()).hexdigest())
canon = json.dumps(reg, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
check("artifact registry snapshot current", artifact["registry"]["registryHash"] == hashlib.sha256(canon.encode()).hexdigest()
      and artifact["provenance"]["registryHash"] == artifact["registry"]["registryHash"])
print("PASS architecture baseline gates")
