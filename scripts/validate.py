import hashlib, json, os, re, sys
try:
    import yaml
except ImportError:
    print('FAIL PyYAML is required: python3 -m pip install pyyaml'); sys.exit(1)
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
errors = []

def load(name):
    try:
        with open(os.path.join(root, name)) as f:
            value = json.load(f)
    except FileNotFoundError:
        errors.append(f"{name} missing"); return {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"{name} invalid JSON: {exc}"); return {}
    if not isinstance(value, dict):
        errors.append(f"{name} must be an object"); return {}
    return value

def mapping(value, label):
    if isinstance(value, dict):
        return value
    errors.append(f"{label} must be an object")
    return {}

def string_map(value, label):
    value = mapping(value, label)
    result = {}
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str):
            errors.append(f"{label}.{k} must be a string")
        else:
            result[k] = v
    return result

def string_list(value, label):
    if not isinstance(value, list):
        errors.append(f"{label} must be a list of strings")
        return []
    result = []
    for i, item in enumerate(value):
        if isinstance(item, str):
            result.append(item)
        else:
            errors.append(f"{label}[{i}] must be a string")
    return result

def optional_string(obj, field, label):
    if field in obj and not isinstance(obj[field], str):
        errors.append(f"{label}.{field} must be a string")

def extensions_map(value, label):
    value = mapping(value, label)
    for namespace, extension in value.items():
        mapping(extension, f"{label}.{namespace}")
    return value

plugin = load("plugin.json")
if plugin.get("$schema") != "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json": errors.append("plugin $schema")
allowed = {"$schema","name","displayName","version","description","author","homepage","repository","license","privacyPolicyUrl","termsOfServiceUrl","keywords","extensions"}
for k in plugin:
    if k not in allowed: errors.append(f"plugin unknown field {k}")
for field in ("name","displayName","version","description","homepage","repository","license","privacyPolicyUrl","termsOfServiceUrl"):
    optional_string(plugin, field, "plugin")
if "author" in plugin:
    author = mapping(plugin["author"], "plugin.author")
    for field in ("name","url","email"):
        optional_string(author, field, "plugin.author")
if "keywords" in plugin: string_list(plugin["keywords"], "plugin.keywords")
if "extensions" in plugin: extensions_map(plugin["extensions"], "plugin.extensions")
name = plugin.get("name", "")
if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,62}[a-z0-9])?", name) or "--" in name or ".." in name: errors.append("plugin name")

skills_dir = os.path.join(root, "skills")
try:
    skills = sorted(os.listdir(skills_dir))
except OSError as exc:
    errors.append(f"skills directory unreadable: {exc}")
    skills = []
for s in skills:
    p = os.path.join(skills_dir, s, "SKILL.md")
    if not os.path.isfile(p): errors.append(f"skill {s} missing SKILL.md"); continue
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", s) or len(s) > 64: errors.append(f"skill {s} name pattern")
    if re.search(r"(^|[-_])(demo|fixture)([-_]|$)", s, re.I): errors.append(f"skill {s} demo or fixture skills must not ship")
    try:
        text = open(p).read()
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"skill {s} unreadable: {exc}"); continue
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
servers = mapping(mcp.get("mcpServers"), "mcp.mcpServers")
secret_re = re.compile(r"\$\{\{\s*secrets\.[^}\s]+\s*\}\}")
credential_re = re.compile(r"authorization|auth|bearer|cookie|password|secret|token|api[-_]?key|credential", re.I)
for sid, raw_srv in servers.items():
    srv = mapping(raw_srv, f"mcp.mcpServers.{sid}")
    if not srv and not isinstance(raw_srv, dict):
        continue
    t = srv.get("type")
    if not isinstance(t, str):
        errors.append(f"{sid} type must be a string")
    if t == "stdio":
        if set(srv) - {"type","command","args","env","cwd","extensions"}: errors.append(f"{sid} fields")
        command = srv.get("command")
        if not isinstance(command, str) or not command or " " in command: errors.append(f"{sid} command")
        optional_string(srv, "cwd", sid)
        for k, v in string_map(srv.get("env", {}), f"{sid}.env").items():
            if credential_re.search(k) and not secret_re.search(v):
                errors.append(f"{sid} env {k} must use com.akho.backend secretEnv")
    elif t in ("streamable-http","sse"):
        if set(srv) - {"type","url","headers","extensions"}: errors.append(f"{sid} fields")
        url = srv.get("url", "")
        if not isinstance(url, str) or not re.match(r"https?://", url): errors.append(f"{sid} url")
        elif url.startswith("http://") and not re.match(r"http://(localhost|127\.0\.0\.1|\[::1\])[:/]", url): errors.append(f"{sid} non-loopback http")
        for h, v in string_map(srv.get("headers", {}), f"{sid}.headers").items():
            if credential_re.search(h) or "${{ secrets." in v:
                errors.append(f"{sid} credential header {h} must use com.akho.backend secretHeaders")
    if t not in ("stdio","streamable-http","sse"): errors.append(f"{sid} type")
    extensions = extensions_map(srv.get("extensions", {}), f"{sid}.extensions")
    ext = mapping(extensions.get("com.akho.backend", {}), f"{sid}.extensions.com.akho.backend")
    allowed_ext = {"secretEnv","secretHeaders","secretUrl","workingDirectory","localCommand","sessionRecovery","timeout","apiKey"}
    for k in ext:
        if k not in allowed_ext: errors.append(f"{sid} extension field {k}")
    for k in ("secretEnv","secretHeaders"):
        for secret_name, v in string_map(ext.get(k, {}), f"{sid}.{k}").items():
            if not secret_re.search(v): errors.append(f"{sid} {k}.{secret_name} must be a secret reference")
    for k in ("secretUrl","workingDirectory","localCommand","apiKey"):
        optional_string(ext, k, f"{sid}.extensions.com.akho.backend")
    if isinstance(ext.get("secretUrl"), str) and not secret_re.search(ext["secretUrl"]):
        errors.append(f"{sid} secretUrl must contain a secret reference")
    if isinstance(ext.get("apiKey"), str) and not secret_re.fullmatch(ext["apiKey"]):
        errors.append(f"{sid} apiKey must be a secret reference")
    if "timeout" in ext and (isinstance(ext["timeout"], bool) or not isinstance(ext["timeout"], (int, float))):
        errors.append(f"{sid} timeout must be a number")
    sr = ext.get("sessionRecovery")
    if sr is not None:
        sr = mapping(sr, f"{sid}.sessionRecovery")
        if not isinstance(sr.get("initTool"), str) or not isinstance(sr.get("sessionBoundTools"), list):
            errors.append(f"{sid} sessionRecovery shape")
        else:
            string_list(sr["sessionBoundTools"], f"{sid}.sessionRecovery.sessionBoundTools")
        if "initArguments" in sr: mapping(sr["initArguments"], f"{sid}.sessionRecovery.initArguments")
    args = string_list(srv.get("args", []), f"{sid}.args")
    for i, arg in enumerate(args):
        m = re.match(r"--?(authorization|auth|bearer|cookie|password|passwd|secret|token|api[-_]?key|credential)(?:=(.*))?$", arg, re.I)
        if m:
            v = m.group(2) if m.group(2) is not None else (args[i+1] if i+1 < len(args) else "")
            if not secret_re.search(v): errors.append(f"{sid} plaintext credential argument {arg}")

hooks_doc = load("hooks.json")
if set(hooks_doc) != {"$schema","hooks"}: errors.append("hooks top-level")
if hooks_doc.get("$schema") != "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json": errors.append("hooks $schema")
hooks = mapping(hooks_doc.get("hooks"), "hooks.hooks")
events = {"SessionStart","UserPromptSubmit","PreToolUse","PostToolUse","Stop"}
for ev, raw_handlers in hooks.items():
    if ev not in events: errors.append(f"hook event {ev}")
    if not isinstance(raw_handlers, list):
        errors.append(f"hook {ev} handlers must be a list"); continue
    if not raw_handlers: errors.append(f"hook {ev} empty")
    for raw_handler in raw_handlers:
        h = mapping(raw_handler, f"hook {ev} handler")
        if set(h) - {"command","args","extensions"}: errors.append(f"hook {ev} fields")
        command = h.get("command")
        if not isinstance(command, str) or not command or " " in command: errors.append(f"hook {ev} command")
        if "args" in h: string_list(h["args"], f"hook {ev}.args")
        if "extensions" in h: extensions_map(h["extensions"], f"hook {ev}.extensions")

registry = load("registry.json")
for field in ("name","version","spec"):
    optional_string(registry, field, "registry")
if registry.get("version") != plugin.get("version"): errors.append("registry/plugin version mismatch")
if registry.get("name") != plugin.get("name"): errors.append("registry/plugin name mismatch")
raw_registry_skills = registry.get("skills")
if not isinstance(raw_registry_skills, list):
    errors.append("registry.skills must be a list"); raw_registry_skills = []
registry_skills = []
for i, entry in enumerate(raw_registry_skills):
    entry = mapping(entry, f"registry.skills[{i}]")
    if entry:
        optional_string(entry, "name", f"registry.skills[{i}]")
        optional_string(entry, "path", f"registry.skills[{i}]")
        registry_skills.append(entry)
if [s.get("name") for s in registry_skills] != skills: errors.append("registry skills mismatch")
for s in registry_skills:
    if s.get("path") != f"skills/{s.get('name')}/SKILL.md": errors.append(f"registry skill {s.get('name')} path")
    if re.search(r"(^|[-_])(demo|fixture)([-_]|$)", str(s.get("name", "")), re.I):
        errors.append(f"registry skill {s.get('name')} demo or fixture skills must not ship")
    for field in ("sha256", "hash"):
        if field in s:
            path = s.get("path")
            digest = ""
            if isinstance(path, str) and os.path.isfile(os.path.join(root, path)):
                digest = hashlib.sha256(open(os.path.join(root, path), "rb").read()).hexdigest()
            if not isinstance(s[field], str) or not re.fullmatch(r"[0-9a-f]{64}", s[field]) or s[field] != digest:
                errors.append(f"registry skill {s.get('name')} {field} mismatch")
raw_registry_mcps = registry.get("mcps")
if not isinstance(raw_registry_mcps, list):
    errors.append("registry.mcps must be a list"); raw_registry_mcps = []
registry_mcps = []
for i, entry in enumerate(raw_registry_mcps):
    entry = mapping(entry, f"registry.mcps[{i}]")
    if entry:
        optional_string(entry, "id", f"registry.mcps[{i}]")
        registry_mcps.append(entry)
if sorted(str(m.get("id")) for m in registry_mcps) != sorted(servers): errors.append("registry mcps mismatch")
registry_hooks = registry.get("hooks")
if not isinstance(registry_hooks, list):
    errors.append("registry.hooks must be a list"); registry_hooks = []
if registry_hooks != [] and not hooks: errors.append("registry hooks mismatch")
for m in registry_mcps:
    if not isinstance(m.get("pinned"), str) or not m["pinned"]: errors.append(f"registry {m.get('id')} unpinned")
    server = servers.get(m.get("id"))
    server = server if isinstance(server, dict) else {}
    extensions = server.get("extensions")
    extensions = extensions if isinstance(extensions, dict) else {}
    backend_ext = extensions.get("com.akho.backend")
    backend_ext = backend_ext if isinstance(backend_ext, dict) else {}
    ext_text = json.dumps(backend_ext)
    secrets = string_list(m.get("secrets", []), f"registry {m.get('id')}.secrets")
    for secret in secrets:
        if f"secrets.{secret}" not in ext_text: errors.append(f"registry {m.get('id')} secret {secret} not referenced in com.akho.backend extension")
    for secret in re.findall(r"secrets\.([A-Za-z0-9_]+)", ext_text):
        if secret not in secrets: errors.append(f"registry {m.get('id')} secret {secret} referenced but not declared")
archify = next((m for m in registry_mcps if m.get("id") == "archify"), None)
if archify is not None:
    if archify.get("pinned") != "faace4a9443c8550326b4b101224db7cfcfc6c0c": errors.append("archify pin")
    if archify.get("startDisabled") is not True: errors.append("archify startDisabled")
    if archify.get("thirdParty") is not True: errors.append("archify thirdParty")
    if archify.get("secrets") != []: errors.append("archify secrets")
    srv = servers.get("archify", {})
    if srv.get("command") != "scripts/run-archify-mcp.sh": errors.append("archify launcher command")
    env = srv.get("env", {}) if isinstance(srv.get("env", {}), dict) else {}
    if env.get("NO_UPDATE_NOTIFIER") != "1" or env.get("ARCHIFY_NO_UPDATE_CHECK") != "1": errors.append("archify update checks must be disabled")
    launcher = os.path.join(root, "scripts", "run-archify-mcp.sh")
    if not os.path.isfile(launcher) or not os.access(launcher, os.X_OK): errors.append("archify launcher missing or not executable")
    else:
        launcher_text = open(launcher).read()
        for needle in ("faace4a9443c8550326b4b101224db7cfcfc6c0c", "--network none", "--read-only", ":/repo:ro", ":/archify:ro", ":/out:rw", "raw-facts.json"):
            if needle not in launcher_text: errors.append(f"archify launcher missing {needle}")
    if not os.path.isfile(os.path.join(root, "THIRD_PARTY_NOTICES.md")): errors.append("THIRD_PARTY_NOTICES.md missing")
    if any(s.get("name") == "architecture-baseline" for s in registry_skills if isinstance(s, dict)):
        manifest = load("architecture/cross-repo-manifest.json")
        artifact = load("architecture/cross-repo-baseline.json")
        components = ["frontend", "backend", "editor", "plugins", "inference"]
        manifest_repos = manifest.get("repos") if isinstance(manifest.get("repos"), list) else []
        if [r.get("component") for r in manifest_repos if isinstance(r, dict)] != components:
            errors.append("cross-repo manifest components")
        if any(not isinstance(r.get("path"), str) or not r["path"] for r in manifest_repos if isinstance(r, dict)):
            errors.append("cross-repo manifest path must be non-empty, never null")
        component_map = artifact.get("componentMap") if isinstance(artifact.get("componentMap"), list) else []
        if artifact.get("schema") != "akho.cross-repo-baseline/1" or artifact.get("version") != 1:
            errors.append("cross-repo artifact schema")
        if artifact.get("status") not in ("complete", "unsupported"):
            errors.append("cross-repo artifact must not be partial not-captured final")
        if [c.get("component") for c in component_map if isinstance(c, dict)] != components:
            errors.append("cross-repo artifact components")
        if any(c.get("status") not in ("ok", "unsupported")
               or not re.fullmatch(r"[0-9a-f]{40,64}", str(c.get("commit") or ""))
               for c in component_map if isinstance(c, dict)):
            errors.append("cross-repo artifact component commits must be captured")
        canon = lambda value: json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        registry_hash = hashlib.sha256(canon(registry).encode()).hexdigest()
        if artifact.get("provenance", {}).get("registryHash") != registry_hash \
                or artifact.get("registry", {}).get("registryHash") != registry_hash:
            errors.append("cross-repo artifact registry snapshot not current")
        artifact_body = {k: v for k, v in artifact.items() if k != "baselineHash"}
        if artifact.get("baselineHash") != hashlib.sha256(canon(artifact_body).encode()).hexdigest():
            errors.append("cross-repo artifact baseline hash mismatch")
if errors:
    print("FAIL"); [print(" -", e) for e in errors]; sys.exit(1)
print(f"PASS skills={len(skills)} mcps={len(servers)} hooks={sum(len(v) for v in hooks.values() if isinstance(v, list))}")
