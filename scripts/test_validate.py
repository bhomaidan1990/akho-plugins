import json, os, shutil, subprocess, sys, tempfile

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run_case(mutate, expect_fail):
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "repo")
        shutil.copytree(root, work, ignore=shutil.ignore_patterns(".git"))
        if mutate:
            mutate(work)
        result = subprocess.run(
            [sys.executable, os.path.join(work, "scripts", "validate.py")],
            capture_output=True, text=True,
        )
        ok = (result.returncode != 0) if expect_fail else (result.returncode == 0)
        ok = ok and "Traceback" not in result.stderr
        if expect_fail:
            ok = ok and result.stdout.startswith("FAIL")
        if not ok:
            print("FAIL", mutate.__name__ if mutate else "clean", result.stdout, result.stderr)
            sys.exit(1)
        print("PASS", mutate.__name__ if mutate else "clean")

def drop_preload(work):
    path = os.path.join(work, "skills", "research", "SKILL.md")
    text = open(path).read().replace('preload: "true"', 'preload: "false"')
    open(path, "w").write(text)

def break_registry_path(work):
    path = os.path.join(work, "registry.json")
    data = json.load(open(path))
    data["skills"][0]["path"] = "skills/wrong/SKILL.md"
    json.dump(data, open(path, "w"), indent=2)

def add_demo_skill(work):
    folder = os.path.join(work, "skills", "demo-skill")
    os.makedirs(folder)
    open(os.path.join(folder, "SKILL.md"), "w").write(
        '---\nname: demo-skill\ndescription: Demo.\nmetadata:\n  preload: "true"\n---\n\nDemo.\n'
    )
    path = os.path.join(work, "registry.json")
    data = json.load(open(path))
    data["skills"].insert(0, {"name": "demo-skill", "path": "skills/demo-skill/SKILL.md"})
    json.dump(data, open(path, "w"), indent=2)


def body_only_fields(work):
    path = os.path.join(work, "skills", "research", "SKILL.md")
    open(path, "w").write(
        "---\nname: research\n---\n\n"
        "description: Body text is not frontmatter.\n"
        'metadata:\n  preload: "true"\n'
    )

def invalid_yaml(work):
    path = os.path.join(work, "skills", "research", "SKILL.md")
    open(path, "w").write(
        '---\nname: research\ndescription: "unclosed\n'
        'metadata:\n  preload: "true"\n---\n\nBody.\n'
    )

def boolean_preload(work):
    path = os.path.join(work, "skills", "research", "SKILL.md")
    text = open(path).read().replace('preload: "true"', "preload: true")
    open(path, "w").write(text)

def bad_registry_hash(work):
    path = os.path.join(work, "registry.json")
    data = json.load(open(path))
    data["skills"][0]["sha256"] = "0" * 64
    json.dump(data, open(path, "w"), indent=2)

def uppercase_demo_skill(work):
    folder = os.path.join(work, "skills", "Demo-skill")
    os.makedirs(folder)
    open(os.path.join(folder, "SKILL.md"), "w").write(
        '---\nname: Demo-skill\ndescription: Demo.\nmetadata:\n  preload: "true"\n---\n\nDemo.\n'
    )
    path = os.path.join(work, "registry.json")
    data = json.load(open(path))
    data["skills"].insert(0, {"name": "Demo-skill", "path": "skills/Demo-skill/SKILL.md"})
    json.dump(data, open(path, "w"), indent=2)

def set_json(file, mutate_data):
    def apply(work):
        path = os.path.join(work, file)
        try:
            data = json.load(open(path))
        except Exception:
            data = None
        data = mutate_data(data)
        if isinstance(data, str):
            open(path, "w").write(data)
        else:
            json.dump(data, open(path, "w"), indent=2)
    apply.__name__ = mutate_data.__name__
    return apply

def plugin_list(data): return []
def plugin_name_int(data): data["name"] = 123; return data
def invalid_json(data): return "{"
def mcp_list(data): return []
def servers_list(data): data["mcpServers"] = []; return data
def server_string(data): data["mcpServers"]["x"] = "bad"; return data
def env_string(data): data["mcpServers"]["chrome-devtools"]["env"] = "bad"; return data
def env_int(data): data["mcpServers"]["chrome-devtools"]["env"] = {"MODE": 123}; return data
def headers_string(data): data["mcpServers"]["github"]["headers"] = "bad"; return data
def headers_int(data): data["mcpServers"]["github"]["headers"] = {"X-Test": 123}; return data
def extensions_string(data): data["mcpServers"]["github"]["extensions"] = "bad"; return data
def secret_header_int(data): data["mcpServers"]["crawl4ai"]["extensions"]["com.akho.backend"]["secretHeaders"] = {"Authorization": 123}; return data
def args_string(data): data["mcpServers"]["blender-lab"]["args"] = "--token"; return data
def args_int(data): data["mcpServers"]["blender-lab"]["args"] = [123]; return data
def hooks_list(data): return []
def registry_list(data): return []
def registry_skills_string(data): data["skills"] = "bad"; return data
def registry_mcp_int(data): data["mcps"] = [123]; return data

def plugin_extension_value_string(data): data["extensions"] = {"x": "bad"}; return data
def plugin_author_name_int(data): data["author"] = {"name": 123}; return data
def server_extension_value_string(data): data["mcpServers"]["blender-lab"]["extensions"] = {"other.ns": "bad"}; return data
def timeout_bool(data): data["mcpServers"]["github"]["extensions"]["com.akho.backend"]["timeout"] = True; return data
def hook_extension_value_string(data): data["hooks"] = {"Stop": [{"command": "x", "extensions": {"x": "bad"}}]}; return data
def registry_pinned_int(data): [m.update(pinned=123) for m in data["mcps"]]; return data


def archify_enabled(data):
    [m.update(startDisabled=False) for m in data["mcps"] if m.get("id") == "archify"]; return data
def archify_unpinned(data):
    [m.update(pinned="main") for m in data["mcps"] if m.get("id") == "archify"]; return data

run_case(None, False)
run_case(drop_preload, True)
run_case(break_registry_path, True)
run_case(add_demo_skill, True)
run_case(body_only_fields, True)
run_case(invalid_yaml, True)
run_case(boolean_preload, True)
run_case(bad_registry_hash, True)
run_case(uppercase_demo_skill, True)
for file, mutate in [
    ("plugin.json", plugin_list),
    ("plugin.json", plugin_name_int),
    ("plugin.json", invalid_json),
    ("mcp.json", mcp_list),
    ("mcp.json", servers_list),
    ("mcp.json", server_string),
    ("mcp.json", env_string),
    ("mcp.json", env_int),
    ("mcp.json", headers_string),
    ("mcp.json", headers_int),
    ("mcp.json", extensions_string),
    ("mcp.json", secret_header_int),
    ("mcp.json", args_string),
    ("mcp.json", args_int),
    ("hooks.json", hooks_list),
    ("registry.json", registry_list),
    ("registry.json", registry_skills_string),
    ("registry.json", registry_mcp_int),
    ("plugin.json", plugin_extension_value_string),
    ("plugin.json", plugin_author_name_int),
    ("mcp.json", server_extension_value_string),
    ("mcp.json", timeout_bool),
    ("hooks.json", hook_extension_value_string),
    ("registry.json", registry_pinned_int),
    ("registry.json", archify_enabled),
    ("registry.json", archify_unpinned),
]:
    run_case(set_json(file, mutate), True)
print("PASS validator gates")
