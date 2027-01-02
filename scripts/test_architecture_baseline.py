import json, os, subprocess, sys, tempfile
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
    json.dump({"findings": [{"rule": "complexity/function", "path": "src/a.ts"},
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
    check("complexity noise filtered", doc["filteredNoiseFindings"] == 1 and len(doc["findings"]) == 1)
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
    check("no JS TS unsupported explicit", r.returncode == 0 and doc4["status"] == "unsupported"
          and doc4["unsupported"][0]["reason"] == "no-js-ts-sources")
    big = os.path.join(tmp, "big"); os.makedirs(big); git(big, "init", "-q")
    open(os.path.join(big, "a.ts"), "w").write("export const a = 1;\n")
    with open(os.path.join(big, "model.bin"), "wb") as f: f.write(b"x" * (16 * 1024 * 1024 + 1))
    git(big, "add", "-A"); git(big, "commit", "-qm", "big")
    out5 = os.path.join(tmp, "out5")
    r = run("baseline", "--repo", big, "--out", out5)
    doc5 = json.load(open(os.path.join(out5, "baseline.json")))
    check("capture limit unsupported explicit", r.returncode == 0 and doc5["status"] == "unsupported"
          and doc5["unsupported"][0]["reason"] == "capture-limit")
reg = json.load(open(os.path.join(root, "registry.json")))
check("registry skill", any(s["name"] == "architecture-baseline" for s in reg["skills"]))
check("archify stays startDisabled", next(m for m in reg["mcps"] if m["id"] == "archify")["startDisabled"] is True)
skill = open(os.path.join(root, "skills/architecture-baseline/SKILL.md")).read()
check("skill conditions", all(s in skill for s in ("baseline", "drift", "capture-limit", "code-review-graph",
                                                   "startDisabled", "config hash", "never invent")))
print("PASS architecture baseline gates")
