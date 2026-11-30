#!/usr/bin/env python3
"""Structural checks for the chipemu plugin (run in CI and before every commit).

- every skill/agent has frontmatter whose name matches its folder/file
- every skill except setup-chipemu is disable-model-invocation (emu-mode routes them)
- emu-mode's playbook list == files in emu-mode/playbooks/
- emu-mode's principle index == principle-* skill folders
- every **bold-kebab** reference names an existing skill; every **Bold Title** a playbook or principle
- relative markdown links resolve
- role order in chipemu/roles.py == CERole enum == chipemu_role_names in the QEMU runtime
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SK = ROOT / "skills"
errors = []


def err(msg):
    errors.append(msg)


def kebab(title):
    t = re.sub(r"[^a-z0-9 -]", "", title.lower())
    return re.sub(r"[ ]+", "-", t.strip())


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        err(f"{path.relative_to(ROOT)}: no frontmatter")
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text


skills = {p.name for p in SK.iterdir() if (p / "SKILL.md").exists()}
for name in sorted(skills):
    fm, _ = frontmatter(SK / name / "SKILL.md")
    if fm.get("name") != name:
        err(f"skills/{name}: frontmatter name {fm.get('name')!r}")
    if not fm.get("description"):
        err(f"skills/{name}: no description")
    if name != "setup-chipemu" and fm.get("disable-model-invocation") != "true":
        err(f"skills/{name}: must set disable-model-invocation: true")

for a in (ROOT / "agents").glob("*.md"):
    fm, _ = frontmatter(a)
    if fm.get("name") != a.stem:
        err(f"agents/{a.name}: frontmatter name {fm.get('name')!r}")

mode = (SK / "emu-mode" / "SKILL.md").read_text(encoding="utf-8")
pb_line = mode.split("## Playbooks", 1)[1].strip().splitlines()[-1]
listed = {kebab(t) for t in pb_line.rstrip(".").split(",")}
files = {p.stem for p in (SK / "emu-mode" / "playbooks").glob("*.md")}
for x in sorted(listed - files):
    err(f"emu-mode lists playbook {x!r} with no file")
for x in sorted(files - listed):
    err(f"playbooks/{x}.md is not listed in emu-mode")
playbook_titles = set()
for f in (SK / "emu-mode" / "playbooks").glob("*.md"):
    first = f.read_text(encoding="utf-8").splitlines()[0]
    if not first.startswith("### ") or kebab(first[4:]) != f.stem:
        err(f"playbooks/{f.name}: first line must be '### <Title>' matching the file name")
    playbook_titles.add(first[4:])

principles_section = mode.split("## Principles", 1)[1].split("## Autonomy", 1)[0]
indexed = {"principle-" + kebab(t) for t in re.findall(r"^- \*\*(.+?)\.\*\*", principles_section, re.M)}
pdirs = {s for s in skills if s.startswith("principle-")}
for x in sorted(indexed - pdirs):
    err(f"emu-mode indexes {x} but skills/{x} does not exist")
for x in sorted(pdirs - indexed):
    err(f"skills/{x} is not in the emu-mode principle index")
principle_titles = set(re.findall(r"^- \*\*(.+?)\.\*\*", principles_section, re.M))

DOCS = list(SK.rglob("*.md")) + list((ROOT / "agents").glob("*.md")) + \
    list((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md"]
for md in DOCS:
    text = md.read_text(encoding="utf-8")
    rel = md.relative_to(ROOT)
    for ref in re.findall(r"\*\*([^*\n]+?)\*\*", text):
        if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", ref):
            if ref not in skills:
                err(f"{rel}: **{ref}** is not a skill")
    for link in re.findall(r"\]\(([^)#\s]+)", text):
        if "://" in link or link.startswith("mailto:"):
            continue
        if not (md.parent / link).resolve().exists():
            err(f"{rel}: broken link {link}")
    for ref in re.findall(r"\*\*([A-Z][^*\n]+?)\*\* playbook", text):
        if ref not in playbook_titles:
            err(f"{rel}: playbook **{ref}** does not exist")

py_roles = re.search(r"ROLES = \[(.*?)\]", (ROOT / "chipemu" / "roles.py").read_text(), re.S).group(1)
py_roles = re.findall(r'"(\w+)"', py_roles)
h = (ROOT / "runtime" / "qemu" / "chipemu.h").read_text()
enum = re.search(r"typedef enum \{\s*/\* uart \*/(.*?)CE_R__COUNT", h, re.S).group(1)
enum = [e.lower() for e in re.findall(r"CE_R_(\w+)", enum)]
c = (ROOT / "runtime" / "qemu" / "chipemu-machine.c").read_text()
names = re.findall(r'"(\w+)"', re.search(r"chipemu_role_names\[CE_R__COUNT\] = \{(.*?)\};", c, re.S).group(1))
cs = (ROOT / "runtime" / "renode" / "ChipEmuPeriph.cs").read_text()
cs_names = re.findall(r'"(\w+)"', re.search(r"RoleNames = \{(.*?)\};", cs, re.S).group(1))
if not (py_roles == enum == names == cs_names):
    err(f"role order differs: roles.py={len(py_roles)} enum={len(enum)} qemu={len(names)} renode={len(cs_names)}; "
        f"first mismatch at {next((i for i,t in enumerate(zip(py_roles,enum,names,cs_names)) if len(set(t)) > 1), '?')}")

if errors:
    print("\n".join(f"FAIL {e}" for e in errors))
    sys.exit(1)
print(f"OK: {len(skills)} skills ({len(pdirs)} principles), {len(files)} playbooks, "
      f"{len(list((ROOT / 'agents').glob('*.md')))} agents, {len(py_roles)} roles in sync")
