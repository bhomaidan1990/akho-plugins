import json, os, shutil, subprocess, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pin = "faace4a9443c8550326b4b101224db7cfcfc6c0c"
def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL"), name, detail)
    if not ok: sys.exit(1)
reg = json.load(open(os.path.join(root, "registry.json")))
mcp = json.load(open(os.path.join(root, "mcp.json")))
entry = next(m for m in reg["mcps"] if m["id"] == "archify")
check("disabled by default", entry["startDisabled"] is True and entry["thirdParty"] is True)
check("pinned", entry["pinned"] == pin and entry["secrets"] == [])
srv = mcp["mcpServers"]["archify"]
check("launcher command", srv["command"] == "scripts/run-archify-mcp.sh")
check("update check disabled", srv["env"].get("NO_UPDATE_NOTIFIER") == "1" and srv["env"].get("ARCHIFY_NO_UPDATE_CHECK") == "1")
check("code-review-graph stays default", next(m for m in reg["mcps"] if m["id"] == "code-review-graph")["startDisabled"] is False)
skill = open(os.path.join(root, "skills/archify/SKILL.md")).read()
check("skill conditions", all(s in skill for s in ("startDisabled", "code-review-graph", "complexity", "capture limit", "untrusted", "config hash")))
check("notices", pin in open(os.path.join(root, "THIRD_PARTY_NOTICES.md")).read())
readme = open(os.path.join(root, "README.md")).read()
check("live launcher parked explicit", "PARKED" in skill and "live Archify launcher execution: NOT RUN" in skill and "PARKED" in readme and "live Archify launcher execution: NOT RUN" in readme)
launcher = os.path.join(root, "scripts/run-archify-mcp.sh")
check("shell syntax", subprocess.run(["bash", "-n", launcher]).returncode == 0)
text = open(launcher).read()
check("sandbox flags", all(s in text for s in ("--network none", "--read-only", "--cap-drop ALL", ":/repo:ro", ":/archify:ro", ":/out:rw", "--memory 4g", "node:24.24.0-bookworm-slim", "--tmpfs /tmp:rw,noexec,nosuid")))
def run_launcher(checkout, workspace, artifact, mode="--check", extra=None):
    env = dict(os.environ, AKHO_ARCHIFY_CHECKOUT=checkout, AKHO_ARCHIFY_WORKSPACE=workspace, AKHO_ARCHIFY_ARTIFACT_DIR=artifact)
    if extra: env.update(extra)
    return subprocess.run(["bash", launcher, mode], capture_output=True, text=True, env=env)
with tempfile.TemporaryDirectory() as tmp:
    checkout = os.path.join(tmp, "archify"); workspace = os.path.join(tmp, "repo"); artifact = os.path.join(tmp, "out")
    os.makedirs(os.path.join(checkout, ".git")); os.makedirs(os.path.join(checkout, "archify/bin")); os.makedirs(workspace)
    open(os.path.join(checkout, "archify/bin/archify.mjs"), "w").write("// test double, never executed in check mode\n")
    open(os.path.join(checkout, ".git/HEAD"), "w").write(pin + "\n")
    r = run_launcher(checkout, workspace, artifact)
    check("pin check passes", r.returncode == 0, r.stderr)
    open(os.path.join(checkout, ".git/HEAD"), "w").write("0" * 40 + "\n")
    r = run_launcher(checkout, workspace, artifact)
    check("pin mismatch fails closed", r.returncode != 0 and "pin mismatch" in r.stderr)
    open(os.path.join(checkout, ".git/HEAD"), "w").write(pin + "\n")
    inside = os.path.join(workspace, "artifacts")
    r = run_launcher(checkout, workspace, inside)
    check("artifact inside repo rejected", r.returncode != 0 and "outside" in r.stderr)
    link = os.path.join(tmp, "link-out"); os.symlink(workspace, link)
    r = run_launcher(checkout, workspace, link)
    check("symlink escape rejected", r.returncode != 0 and "outside" in r.stderr)
    r = run_launcher(checkout, workspace, os.path.join(checkout, "artifacts"))
    check("artifact inside checkout rejected", r.returncode != 0 and "outside the Archify checkout" in r.stderr, r.stdout + r.stderr)
    r = run_launcher(checkout, workspace, artifact, "--check", {"AKHO_ARCHIFY_TIMEOUT_SECONDS": "0"})
    check("zero timeout rejected", r.returncode != 0 and "positive integer" in r.stderr, r.stdout + r.stderr)
    r = run_launcher(checkout, workspace, artifact, "--check", {"AKHO_ARCHIFY_MAX_ARTIFACT_BYTES": "000"})
    check("zero artifact cap rejected", r.returncode != 0 and "positive integer" in r.stderr, r.stdout + r.stderr)
    r = run_launcher(checkout, workspace, artifact)
    check("unresolved provenance explicit unsupported", r.returncode == 0 and "repoCommit unsupported" in r.stdout, r.stdout + r.stderr)
    commit = "a" * 40
    os.makedirs(os.path.join(workspace, ".git/refs/heads"), exist_ok=True)
    open(os.path.join(workspace, ".git/HEAD"), "w").write("ref: refs/heads/main\n")
    open(os.path.join(workspace, ".git/refs/heads/main"), "w").write(commit + "\n")
    r = run_launcher(checkout, workspace, artifact, "--check", {"AKHO_ARCHIFY_RUN_ID": "run-1"})
    check("symbolic HEAD provenance resolved", r.returncode == 0 and f"repoCommit {commit}" in r.stdout and "runDir " + os.path.join(os.path.realpath(artifact), "run-1") in r.stdout, r.stdout + r.stderr)
    os.remove(os.path.join(workspace, ".git/refs/heads/main"))
    open(os.path.join(workspace, ".git/packed-refs"), "w").write(commit + " refs/heads/main\n")
    r = run_launcher(checkout, workspace, artifact)
    check("packed-refs provenance resolved", r.returncode == 0 and f"repoCommit {commit}" in r.stdout, r.stdout + r.stderr)
    wt_git = os.path.join(tmp, "main-git/worktrees/wt"); os.makedirs(wt_git)
    open(os.path.join(wt_git, "HEAD"), "w").write("ref: refs/heads/feature\n")
    open(os.path.join(wt_git, "commondir"), "w").write("../..\n")
    os.makedirs(os.path.join(tmp, "main-git/refs/heads"), exist_ok=True)
    open(os.path.join(tmp, "main-git/refs/heads/feature"), "w").write(commit + "\n")
    wt = os.path.join(tmp, "wt"); os.makedirs(wt)
    open(os.path.join(wt, ".git"), "w").write("gitdir: " + wt_git + "\n")
    r = run_launcher(checkout, wt, artifact)
    check("worktree provenance resolved", r.returncode == 0 and f"repoCommit {commit}" in r.stdout, r.stdout + r.stderr)
    co_git = os.path.join(tmp, "co-git/worktrees/co"); os.makedirs(co_git)
    open(os.path.join(co_git, "HEAD"), "w").write("ref: refs/heads/pinned\n")
    open(os.path.join(co_git, "commondir"), "w").write("../..\n")
    os.makedirs(os.path.join(tmp, "co-git/refs/heads"), exist_ok=True)
    open(os.path.join(tmp, "co-git/refs/heads/pinned"), "w").write(pin + "\n")
    os.remove(os.path.join(checkout, ".git/HEAD")); os.rmdir(os.path.join(checkout, ".git"))
    open(os.path.join(checkout, ".git"), "w").write("gitdir: " + co_git + "\n")
    r = run_launcher(checkout, workspace, artifact)
    check("worktree checkout pin resolved", r.returncode == 0, r.stdout + r.stderr)
    open(os.path.join(tmp, "outside-ref"), "w").write("b" * 40 + "\n")
    open(os.path.join(workspace, ".git/HEAD"), "w").write("ref: ../../outside-ref\n")
    r = run_launcher(checkout, workspace, artifact)
    check("ref traversal rejected unsupported", r.returncode == 0 and "repoCommit unsupported" in r.stdout and "b" * 40 not in r.stdout, r.stdout + r.stderr)
    os.symlink(os.path.join(tmp, "outside-ref"), os.path.join(workspace, ".git/refs/heads/link"))
    open(os.path.join(workspace, ".git/HEAD"), "w").write("ref: refs/heads/link\n")
    r = run_launcher(checkout, workspace, artifact)
    check("ref symlink escape rejected unsupported", r.returncode == 0 and "repoCommit unsupported" in r.stdout and "b" * 40 not in r.stdout, r.stdout + r.stderr)
    open(os.path.join(workspace, ".git/HEAD"), "w").write("ref: refs/heads/main\n")
    for run_id in ("current-run", "other-run"):
        os.makedirs(os.path.join(artifact, run_id, "analysis"), exist_ok=True)
        open(os.path.join(artifact, run_id, "analysis/raw-facts.json"), "w").write("{}")
        open(os.path.join(artifact, run_id, "analysis/repo.analysis.html"), "w").write("<html></html>")
        open(os.path.join(artifact, run_id, "analysis/findings.json"), "w").write("{}")
    r = run_launcher(checkout, workspace, artifact, "--cleanup")
    check("cleanup without run id fails closed", r.returncode != 0 and "AKHO_ARCHIFY_RUN_ID" in r.stderr and os.path.exists(os.path.join(artifact, "current-run/analysis/raw-facts.json")), r.stdout + r.stderr)
    open(os.path.join(artifact, "other-run/big.bin"), "wb").write(b"x" * 65536)
    r = run_launcher(checkout, workspace, artifact, "--cleanup", {"AKHO_ARCHIFY_RUN_ID": "current-run", "AKHO_ARCHIFY_MAX_ARTIFACT_BYTES": "32768"})
    check("cleanup scoped to current run", r.returncode == 0 and not os.path.exists(os.path.join(artifact, "current-run/analysis/raw-facts.json")) and not os.path.exists(os.path.join(artifact, "current-run/analysis/repo.analysis.html")) and os.path.exists(os.path.join(artifact, "current-run/analysis/findings.json")) and os.path.exists(os.path.join(artifact, "other-run/analysis/raw-facts.json")) and os.path.exists(os.path.join(artifact, "other-run/analysis/repo.analysis.html")), r.stdout + r.stderr)
    open(os.path.join(artifact, "current-run/big.bin"), "wb").write(b"x" * 65536)
    r = run_launcher(checkout, workspace, artifact, "--cleanup", {"AKHO_ARCHIFY_RUN_ID": "current-run", "AKHO_ARCHIFY_MAX_ARTIFACT_BYTES": "32768"})
    check("output cap scoped to current run", r.returncode != 0 and "exceeds cap" in r.stderr, r.stdout + r.stderr)
    r = run_launcher(checkout, workspace, artifact, "--cleanup", {"AKHO_ARCHIFY_RUN_ID": "../escape"})
    check("run id escape rejected", r.returncode != 0 and os.path.exists(os.path.join(artifact, "other-run/analysis/raw-facts.json")), r.stdout + r.stderr)
    image = os.environ.get("AKHO_ARCHIFY_IMAGE", "node:24.24.0-bookworm-slim")
    docker_ok = bool(shutil.which("docker")) and subprocess.run(
        ["docker", "image", "inspect", image], capture_output=True).returncode == 0
    if not docker_ok:
        print(f"SKIP sandboxed launcher run test double, docker or pre-pulled image {image} unavailable, launcher never pulls")
    else:
        sb_checkout = os.path.join(tmp, "sandbox-checkout")
        sb_workspace = os.path.join(tmp, "sandbox-repo")
        sb_artifact = os.path.join(tmp, "sandbox-out")
        os.makedirs(os.path.join(sb_checkout, ".git"))
        os.makedirs(os.path.join(sb_checkout, "archify/bin"))
        os.makedirs(os.path.join(sb_workspace, ".git"))
        os.makedirs(os.path.join(sb_artifact, "other-run"))
        open(os.path.join(sb_checkout, ".git/HEAD"), "w").write(pin + "\n")
        open(os.path.join(sb_workspace, ".git/HEAD"), "w").write(commit + "\n")
        open(os.path.join(sb_artifact, "other-run/raw-facts.json"), "w").write("{}")
        open(os.path.join(sb_checkout, "archify/bin/archify.mjs"), "w").write(
            "import fs from 'node:fs';\n"
            "const result = {cwd: process.cwd(), home: process.env.HOME, repoWrite: false,"
            " checkoutWrite: false, rootWrite: false, network: false, tmpWrite: false};\n"
            "for (const [path, key] of [['/repo/escape', 'repoWrite'],"
            " ['/archify/escape', 'checkoutWrite'], ['/escape', 'rootWrite']])"
            " { try { fs.writeFileSync(path, 'x'); result[key] = true; } catch {} }\n"
            "try { fs.writeFileSync('/tmp/tmp-escape', 'x'); result.tmpWrite = true; } catch {}\n"
            "try { await fetch('https://example.com'); result.network = true; } catch {}\n"
            "fs.writeFileSync('/out/raw-facts.json', '{}');\n"
            "fs.writeFileSync('/out/page.html', '<html></html>');\n"
            "fs.writeFileSync('/out/result.json', JSON.stringify(result));\n")
        r = run_launcher(sb_checkout, sb_workspace, sb_artifact, "run",
                         {"AKHO_ARCHIFY_RUN_ID": "sandbox-run", "AKHO_ARCHIFY_IMAGE": image,
                          "AKHO_ARCHIFY_TIMEOUT_SECONDS": "120"})
        run_dir = os.path.join(sb_artifact, "sandbox-run")
        result = json.load(open(os.path.join(run_dir, "result.json"))) if r.returncode == 0 else {}
        meta = json.load(open(os.path.join(run_dir, "archify-run.json"))) if r.returncode == 0 else {}
        check("sandboxed launcher run test double network none read-only mounts writable artifact only",
              r.returncode == 0 and result.get("cwd") == "/out" and result.get("home") == "/tmp"
              and result.get("repoWrite") is False and result.get("checkoutWrite") is False
              and result.get("rootWrite") is False and result.get("network") is False
              and result.get("tmpWrite") is True
              and not os.path.exists(os.path.join(sb_workspace, "escape"))
              and not os.path.exists(os.path.join(sb_checkout, "escape"))
              and not os.path.exists(os.path.join(run_dir, "raw-facts.json"))
              and not os.path.exists(os.path.join(run_dir, "page.html"))
              and os.path.exists(os.path.join(sb_artifact, "other-run/raw-facts.json"))
              and meta.get("runId") == "sandbox-run" and meta.get("repoCommit") == commit
              and meta.get("toolCommit") == pin and len(meta.get("configHash", "")) == 64,
              r.stdout + r.stderr + str(result) + str(meta))
print("PASS archify gates")
