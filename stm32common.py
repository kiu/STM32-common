"""Copies STM32-common files into projects and checks the copies (README "How projects use it").

    py -3 stm32common.py check [<project>]            all projects under --root, or one
    py -3 stm32common.py add <project> <file>...      copy new files, e.g. log/out_uart.c
    py -3 stm32common.py update <project>             bring the project's copies up to date

<project> is the CubeIDE project folder (firmware/<Proj>, the one with Core/). add and update
only show their plan; --apply does it, then checks the result. They copy the committed state of
the current release (the git tag on HEAD, named YYYYMMDD-HHMM); --untagged allows a HEAD without
tag (marked "untagged"). Stops at the first error. A copy that differs from the commit it names
is never overwritten: report such a change to STM32-common first (README "Changing the standard").
"""
import argparse
import glob
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
MODULE_DIRS = ("log/", "greeting/", "tools/")
URL = "https://github.com/kiu/STM32-common"
# first line of a file: in this repo "STM32-common log.c - change it in STM32-common, not here";
# in a project "STM32-common <ver> (<rev>) log.c - <URL> - change it there, not here" (older copies:
# without the URL), optionally followed by " - modified locally"
HEAD_RE = re.compile(
    r"STM32-common (?:(?P<ver>\S+) \((?P<rev>[0-9a-f]{7,40})\) )?(?P<name>\S+) - "
    r"(?:(?P<url>https://\S+) - change it there|change it in STM32-common), not here(?P<mod> - modified locally)?"
)


class Stop(Exception):
    pass


def git(*args):
    r = subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise Stop("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


def git_ok(*args):
    try:
        return git(*args)
    except Stop:
        return None


def normalize(text):
    return text.replace("\r\n", "\n")


def body(text):
    """Everything after the first line, line ends normalized."""
    text = normalize(text)
    return text.split("\n", 1)[1] if "\n" in text else ""


# --- where files go in a project ---------------------------------------------------------------


def destination(project, repo_path):
    name = os.path.basename(repo_path)
    if repo_path.startswith("tools/"):
        return os.path.join(os.path.dirname(project), "tools", name)
    if repo_path.startswith(("log/", "greeting/")):
        sub = "Inc" if name.endswith(".h") else "Src"
        return os.path.join(project, "Core", sub, "common", name)
    raise Stop("%s is not a file projects copy (only %s)" % (repo_path, ", ".join(MODULE_DIRS)))


def copied_files(project):
    """Files in the project whose first line is an STM32-common header: [(path, match)]."""
    dirs = [os.path.join(project, "Core", "Inc", "common"), os.path.join(project, "Core", "Src", "common"),
            os.path.join(os.path.dirname(project), "tools")]
    found = []
    for d in dirs:
        for path in sorted(glob.glob(os.path.join(d, "*"))):
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                m = HEAD_RE.search(f.readline())
            if m:
                found.append((path, m))
    return found


def check_project_dir(project):
    if not os.path.isdir(os.path.join(project, "Core")):
        raise Stop("%s is no CubeIDE project folder (no Core/)" % project)


# --- the repo side -----------------------------------------------------------------------------


def repo_path_of(name, rev):
    files = git_ok("ls-tree", "-r", "--name-only", rev)
    if files is None:
        return None
    hits = [p for p in files.splitlines() if p.startswith(MODULE_DIRS) and os.path.basename(p) == name]
    if len(hits) > 1:
        raise Stop("%s is ambiguous in STM32-common: %s" % (name, ", ".join(hits)))
    return hits[0] if hits else None


def repo_text(rev, path):
    return git("show", "%s:%s" % (rev, path))


def current_release(untagged):
    rev = git("rev-parse", "--short=7", "HEAD").strip()
    tag = git_ok("describe", "--tags", "--exact-match", "HEAD")
    if tag:
        return tag.strip(), rev
    if untagged:
        return "untagged", rev
    raise Stop("STM32-common HEAD (%s) has no release tag; tag it, or use --untagged" % rev)


def stamp(text, ver, rev):
    """The repo file with version, commit and URL in its first line."""
    first, _, rest = normalize(text).partition("\n")
    m = HEAD_RE.search(first)
    if not m or m.group("ver") or m.group("url"):
        raise Stop("STM32-common file has no plain header line: %r" % first)
    head = "STM32-common %s (%s) %s - %s - change it there, not here" % (ver, rev, m.group("name"), URL)
    return first[: m.start()] + head + first[m.end():] + "\n" + rest


# --- state of one copied file ------------------------------------------------------------------


def state(path, m, head_rev):
    """(status, repo_path): ok, outdated, modified locally, changed (no note), unknown, no version."""
    name, rev = m.group("name"), m.group("rev")
    if not rev:
        return "no version", repo_path_of(name, "HEAD")
    repo_path = repo_path_of(name, rev)
    if repo_path is None:
        return "unknown commit", repo_path_of(name, "HEAD")
    with open(path, encoding="utf-8", newline="") as f:
        mine = body(f.read())
    if mine != body(repo_text(rev, repo_path)):
        return ("modified locally" if m.group("mod") else "changed without note"), repo_path
    current = repo_path_of(name, head_rev)
    if current and mine != body(repo_text(head_rev, current)):
        return "outdated", repo_path
    return "ok", repo_path


def report(project):
    check_project_dir(project)
    head_rev = git("rev-parse", "--short=7", "HEAD").strip()
    files = copied_files(project)
    print(project)
    if not files:
        print("  no STM32-common files")
    for path, m in files:
        status, _ = state(path, m, head_rev)
        ver = "%s (%s)" % (m.group("ver"), m.group("rev")) if m.group("rev") else "-"
        print("  %-40s %-26s %s" % (os.path.relpath(path, os.path.dirname(project)), ver, status))
    return files


# --- commands ----------------------------------------------------------------------------------


SKIP_DIRS = {".git", "Drivers", "Middlewares", "Debug", "Release", "node_modules", "__pycache__", ".settings"}


def find_projects(root, depth=8):
    """CubeIDE project folders under root that have Core/Inc/stm32common_config.h, any layout."""
    found = []
    root = os.path.abspath(root)
    for path, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        if path[len(root):].count(os.sep) >= depth:
            dirs[:] = []
        if "stm32common_config.h" in files and os.path.basename(path) == "Inc" and \
                os.path.basename(os.path.dirname(path)) == "Core":
            found.append(os.path.dirname(os.path.dirname(path)))
    return found


def cmd_check(args):
    if args.project:
        report(os.path.abspath(args.project))
        return
    projects = find_projects(args.root)
    if not projects:
        print("no projects with Core/Inc/stm32common_config.h under", os.path.abspath(args.root))
    for project in projects:
        report(project)


def write_checked(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    with open(path, encoding="utf-8", newline="") as f:
        if f.read() != text:
            raise Stop("writing %s failed (content differs afterwards)" % path)


def run_plan(plan, apply):
    if not plan:
        print("nothing to do")
        return
    for what, path, _ in plan:
        print("%s %s" % ("doing:" if apply else "would", what))
        if apply:
            write_checked(path, plan_text(path, plan))
    if not apply:
        print("(plan only; --apply does it)")


def plan_text(path, plan):
    return next(text for _, p, text in plan if p == path)


def cmd_add(args):
    project = os.path.abspath(args.project)
    check_project_dir(project)
    ver, rev = current_release(args.untagged)
    plan = []
    for repo_path in args.files:
        repo_path = repo_path.replace("\\", "/")
        dest = destination(project, repo_path)
        if os.path.exists(dest):
            raise Stop("%s exists already (use update)" % dest)
        if git_ok("cat-file", "-e", "%s:%s" % (rev, repo_path)) is None:
            raise Stop("%s is not in STM32-common %s (%s)" % (repo_path, ver, rev))
        text = stamp(repo_text(rev, repo_path), ver, rev)
        plan.append(("copy %s -> %s (%s)" % (repo_path, os.path.relpath(dest, os.path.dirname(project)), ver),
                     dest, text))
    run_plan(plan, args.apply)


def cmd_update(args):
    project = os.path.abspath(args.project)
    check_project_dir(project)
    ver, rev = current_release(args.untagged)
    plan = []
    for path, m in copied_files(project):
        status, repo_path = state(path, m, rev)
        rel = os.path.relpath(path, os.path.dirname(project))
        if status in ("modified locally", "changed without note"):
            raise Stop("%s is %s: report the change to STM32-common first, then update" % (rel, status))
        if repo_path is None:
            raise Stop("%s: %s is no longer in STM32-common" % (rel, m.group("name")))
        if status in ("unknown commit", "no version"):
            # can't tell local changes apart: only re-stamp a copy identical to the current file
            with open(path, encoding="utf-8", newline="") as f:
                if body(f.read()) != body(repo_text(rev, repo_path)):
                    raise Stop("%s: %s and it differs from %s; compare by hand" % (rel, status, ver))
        if status == "ok" and m.group("ver") == ver and m.group("url") == URL:
            continue
        old = "%s (%s)" % (m.group("ver"), m.group("rev")) if m.group("rev") else status
        plan.append(("update %s: %s -> %s (%s)" % (rel, old, ver, rev), path,
                     stamp(repo_text(rev, repo_path), ver, rev)))
    run_plan(plan, args.apply)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=os.path.dirname(os.path.dirname(REPO)),
                   help="where check looks for projects, in any folder layout (default: two folders "
                        "above this repo)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("project", nargs="?")
    for name in ("add", "update"):
        s = sub.add_parser(name)
        s.add_argument("project")
        if name == "add":
            s.add_argument("files", nargs="+")
        s.add_argument("--apply", action="store_true")
        s.add_argument("--untagged", action="store_true")
    args = p.parse_args()
    try:
        {"check": cmd_check, "add": cmd_add, "update": cmd_update}[args.cmd](args)
    except Stop as e:
        sys.exit("stm32common.py: " + str(e))


if __name__ == "__main__":
    main()
