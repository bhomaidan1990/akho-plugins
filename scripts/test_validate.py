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

run_case(None, False)
run_case(drop_preload, True)
run_case(break_registry_path, True)
run_case(add_demo_skill, True)
run_case(body_only_fields, True)
run_case(invalid_yaml, True)
run_case(boolean_preload, True)
run_case(bad_registry_hash, True)
run_case(uppercase_demo_skill, True)
print("PASS validator gates")
