import hashlib, json, os, re, sys
try:
    import yaml
except ImportError:
    print('FAIL PyYAML is required: python3 -m pip install pyyaml'); sys.exit(1)
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def load(name):
    with open(os.path.join(root, name)) as f: return json.load(f)
errors = []
plugin = load("plugin.json")
if plugin.get("$schema") != "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json": errors.append("plugin $schema")
allowed = {"$schema","name","displayName","version","description","author","homepage","repository","license","privacyPolicyUrl","termsOfServiceUrl","keywords","extensions"}
for k in plugin:
    if k not in allowed: errors.append(f"plugin unknown field {k}")
name = plugin.get("name","")
if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,62}[a-z0-9])?", name) or "--" in name or ".." in name: errors.append("plugin name")
skills = sorted(os.listdir(os.path.join(root,"skills")))
for s in skills:
    p = os.path.join(root,"skills",s,"SKILL.md")
    if not os.path.isfile(p): errors.append(f"skill {s} missing SKILL.md"); continue
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", s) or len(s) > 64: errors.append(f"skill {s} name pattern")
    if re.search(r"(^|[-_])(demo|fixture)([-_]|$)", s, re.I): errors.append(f"skill {s} demo or fixture skills must not ship")
    text = open(p).read()
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---" or "---" not in [line.strip() for line in lines[1:]]:
        errors.append(f"skill {s} frontmatter missing"); continue
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    try:
        frontmatter = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError:
        errors.append(f"skill {s} frontmatter invalid YAML"); continue
    if not isinstance(frontmatter, dict):
        errors.append(f"skill {s} frontmatter not a mapping"); continue
    if frontmatter.get("name") != s: errors.append(f"skill {s} frontmatter name")
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 1024:
        errors.append(f"skill {s} description")
    metadata = frontmatter.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("preload") != "true":
        errors.append(f"skill {s} preload metadata")
    elif any(not isinstance(v, str) for v in metadata.values()):
        errors.append(f"skill {s} metadata values must be strings")
mcp = load("mcp.json")
if set(mcp) != {"$schema","mcpServers"}: errors.append("mcp top-level")
if mcp.get("$schema") != "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json": errors.append("mcp $schema")
for sid, srv in mcp["mcpServers"].items():
    t = srv.get("type")
    if t == "stdio":
        if set(srv) - {"type","command","args","env","cwd","extensions"}: errors.append(f"{sid} fields")
        if not srv.get("command") or " " in srv["command"]: errors.append(f"{sid} command")
        for k, v in srv.get("env", {}).items():
            if re.search(r"authorization|auth|bearer|cookie|password|secret|token|api[-_]?key|credential", k, re.I) and not re.search(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}", str(v)):
                errors.append(f"{sid} env {k} must use com.akho.backend secretEnv")
    elif t in ("streamable-http","sse"):
        if set(srv) - {"type","url","headers","extensions"}: errors.append(f"{sid} fields")
        url = srv.get("url","")
        if not re.match(r"https?://", url): errors.append(f"{sid} url")
        if url.startswith("http://") and not re.match(r"http://(localhost|127\.0\.0\.1|\[::1\])[:/]", url): errors.append(f"{sid} non-loopback http")
        for h, v in srv.get("headers",{}).items():
            if re.search(r"authorization|auth|bearer|cookie|password|secret|token|api[-_]?key|credential", h, re.I) or "${{ secrets." in v:
                errors.append(f"{sid} credential header {h} must use com.akho.backend secretHeaders")
    if t not in ("stdio","streamable-http","sse"): errors.append(f"{sid} type")
    ext = srv.get("extensions", {}).get("com.akho.backend", {})
    if not isinstance(ext, dict): errors.append(f"{sid} com.akho.backend extension")
    else:
        allowed_ext = {"secretEnv","secretHeaders","secretUrl","workingDirectory","localCommand","sessionRecovery","timeout","apiKey"}
        for k in ext:
            if k not in allowed_ext: errors.append(f"{sid} extension field {k}")
        for k in ("secretEnv","secretHeaders"):
            if not isinstance(ext.get(k, {}), dict): errors.append(f"{sid} {k} shape"); continue
            for name, v in ext.get(k, {}).items():
                if not re.search(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}", v): errors.append(f"{sid} {k}.{name} must be a secret reference")
        if "secretUrl" in ext and not re.search(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}", ext["secretUrl"]):
            errors.append(f"{sid} secretUrl must contain a secret reference")
        if "apiKey" in ext and not re.fullmatch(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}", ext["apiKey"]):
            errors.append(f"{sid} apiKey must be a secret reference")
        sr = ext.get("sessionRecovery")
        if sr is not None and not (isinstance(sr, dict) and isinstance(sr.get("initTool"), str) and isinstance(sr.get("sessionBoundTools"), list)):
            errors.append(f"{sid} sessionRecovery shape")
    args = srv.get("args", [])
    for i, arg in enumerate(args):
        m = re.match(r"--?(authorization|auth|bearer|cookie|password|passwd|secret|token|api[-_]?key|credential)(?:=(.*))?$", arg, re.I)
        if m:
            v = m.group(2) if m.group(2) is not None else (args[i+1] if i+1 < len(args) else "")
            if not re.search(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}", v): errors.append(f"{sid} plaintext credential argument {arg}")
hooks = load("hooks.json")
if set(hooks) != {"$schema","hooks"}: errors.append("hooks top-level")
if hooks.get("$schema") != "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json": errors.append("hooks $schema")
events = {"SessionStart","UserPromptSubmit","PreToolUse","PostToolUse","Stop"}
for ev, handlers in hooks["hooks"].items():
    if ev not in events: errors.append(f"hook event {ev}")
    if not handlers: errors.append(f"hook {ev} empty")
    for h in handlers:
        if set(h) - {"command","args","extensions"}: errors.append(f"hook {ev} fields")
        if not h.get("command") or " " in h["command"]: errors.append(f"hook {ev} command")
registry = load("registry.json")
if registry.get("version") != plugin.get("version"): errors.append("registry/plugin version mismatch")
if registry.get("name") != plugin.get("name"): errors.append("registry/plugin name mismatch")
if [s["name"] for s in registry["skills"]] != skills: errors.append("registry skills mismatch")
for s in registry["skills"]:
    if s.get("path") != f"skills/{s.get('name')}/SKILL.md": errors.append(f"registry skill {s.get('name')} path")
    if re.search(r"(^|[-_])(demo|fixture)([-_]|$)", str(s.get("name", "")), re.I):
        errors.append(f"registry skill {s.get('name')} demo or fixture skills must not ship")
    for field in ("sha256", "hash"):
        if field in s:
            digest = hashlib.sha256(open(os.path.join(root, s["path"]), "rb").read()).hexdigest() if s.get("path") and os.path.isfile(os.path.join(root, s["path"])) else ""
            if not re.fullmatch(r"[0-9a-f]{64}", str(s[field])) or s[field] != digest:
                errors.append(f"registry skill {s.get('name')} {field} mismatch")
if sorted(m["id"] for m in registry["mcps"]) != sorted(mcp["mcpServers"]): errors.append("registry mcps mismatch")
if registry["hooks"] != [] and not hooks["hooks"]: errors.append("registry hooks mismatch")
for m in registry["mcps"]:
    if not m.get("pinned"): errors.append(f"registry {m['id']} unpinned")
    ext_text = json.dumps(mcp["mcpServers"][m["id"]].get("extensions", {}).get("com.akho.backend", {}))
    for secret in m.get("secrets", []):
        if f"secrets.{secret}" not in ext_text: errors.append(f"registry {m['id']} secret {secret} not referenced in com.akho.backend extension")
    for secret in re.findall(r"secrets\.([A-Za-z0-9_]+)", ext_text):
        if secret not in m.get("secrets", []): errors.append(f"registry {m['id']} secret {secret} referenced but not declared")
if errors:
    print("FAIL"); [print(" -", e) for e in errors]; sys.exit(1)
print(f"PASS skills={len(skills)} mcps={len(mcp['mcpServers'])} hooks={sum(len(v) for v in hooks['hooks'].values())}")
