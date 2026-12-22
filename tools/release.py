"""STM32-common release.py - change it in STM32-common, not here
SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu

Firmware release (STM32-common SPEC.md section 3): clean Release build ->
firmware/releases/<fw-name>/ -> git commit + annotated tag <fw-name>.

    py -3 firmware/tools/release.py -m "First release"             plan and checks only
    py -3 firmware/tools/release.py -m "..." -m "..." --apply      build, write the files
    py -3 firmware/tools/release.py -m "..." --commit              ... and commit + tag

1. The firmware folder must be clean (committed): the release is exactly one commit.
2. Clean headless build of the Release configuration in a fresh workspace, with
   STM32COMMON_RELEASE=1 (git_version.py marks the build "release"). 0 errors, 0 warnings.
3. The name comes from the image: the marker "STM32COMMON-BUILD fw-YYYYMMDD-HHMM <hash> (release)"
   written by greeting.c; the hash must be the current commit.
4. firmware/releases/<fw-name>/ gets
     <name>-<fw-name>.elf         the build with debug info
     <name>-<fw-name>.hex         flash tool (SWD)
   with a UF2 bootloader instead of the .hex
     <name>-<fw-name>-app.hex     flash tool, board that already has the bootloader
     <name>-<fw-name>.uf2         update over USB (copy onto the bootloader's drive)
     <name>-<fw-name>-full.hex    flash tool, blank board: bootloader + application
   and SHA256SUMS.txt; a new entry on top of firmware/releases/CHANGELOG.md (the -m lines).
5. --commit: one commit with only these files, annotated tag <fw-name>. Nothing is pushed.

Needs bin2uf2.py and git_version.py in the same folder, also without a bootloader.

Settings: firmware/tools.ini, section [release] (all optional):

    [release]
    project = Board            ; CubeIDE project folder in firmware/ (default: the only one)
    name = my-board            ; file name prefix (default: the project folder name)
    cubeide = C:\\ST\\STM32CubeIDE_1.13.2\\STM32CubeIDE   ; default: env STM32COMMON_CUBEIDE,
                                                         ; else the newest C:\\ST\\STM32CubeIDE_*
    ; UF2 bootloader (tinyuf2): all three or none
    bootloader = tinyuf2/tinyuf2-board.bin    ; relative to firmware/
    app_address = 0x08010000
    uf2_family = 0x57755A57                   ; STM32F4
"""
import argparse
import configparser
import glob
import hashlib
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.dirname(HERE)
RELEASES = os.path.join(FIRMWARE, "releases")
INI = os.path.join(FIRMWARE, "tools.ini")
FLASH_BASE = 0x08000000
MARKER = re.compile(rb"STM32COMMON-BUILD (fw-\d{8}-\d{4}) ([0-9a-z-]+) \(([a-z ]+)\)\x00")

sys.path.insert(0, HERE)
try:  # always needed, also without a bootloader: image and .hex (bin2uf2), dirty check (git_version)
    import bin2uf2  # noqa: E402
    import git_version  # noqa: E402
except ImportError as e:
    sys.exit("release.py needs bin2uf2.py and git_version.py next to it (%s.py is missing):\n"
             "  py -3 <STM32-common>/stm32common.py add <project> tools/bin2uf2.py tools/git_version.py" % e.name)


class Stop(Exception):
    pass


def git(*args):
    r = subprocess.run(["git", "-C", FIRMWARE, *args], capture_output=True, text=True)
    if r.returncode:
        raise Stop("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout


# --- settings ----------------------------------------------------------------------------------


def settings(ini_path=INI):
    ini = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    ini.read(ini_path, encoding="utf-8")
    rel = dict(ini.items("release")) if ini.has_section("release") else {}
    project = rel.get("project")
    if not project:
        found = [os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(FIRMWARE, "*", ".cproject"))]
        if len(found) != 1:
            raise Stop("set project in %s [release] (CubeIDE projects in firmware/: %s)" % (ini_path, found or "none"))
        project = found[0]
    conf = {
        "project": project,
        "name": rel.get("name") or project,
        "cubeide": rel.get("cubeide") or bin2uf2.CUBEIDE,
        "bootloader": None,
    }
    boot = [rel.get(k) for k in ("bootloader", "app_address", "uf2_family")]
    if any(boot) and not all(boot):
        raise Stop("bootloader, app_address and uf2_family go together (%s [release])" % ini_path)
    if all(boot):
        conf["bootloader"] = os.path.join(FIRMWARE, boot[0])
        conf["app_address"] = int(boot[1], 0)
        conf["uf2_family"] = int(boot[2], 0)
    return conf


# --- pieces ------------------------------------------------------------------------------------


def ihex(segments):
    """Intel HEX from [(address, bytes)], 16 bytes per record, extended linear address records."""
    lines, upper = [], None

    def rec(addr16, typ, payload):
        b = bytes([len(payload), addr16 >> 8, addr16 & 0xFF, typ]) + payload
        return ":" + (b + bytes([(-sum(b)) & 0xFF])).hex().upper()

    for base, data in segments:
        for off in range(0, len(data), 16):
            a = base + off
            if a >> 16 != upper:
                upper = a >> 16
                lines.append(rec(0, 4, upper.to_bytes(2, "big")))
            lines.append(rec(a & 0xFFFF, 0, data[off:off + 16]))
    lines.append(":00000001FF")
    return "\n".join(lines) + "\n"


def marker(image):
    """(fw-name, hash, kind) from the build marker in the image."""
    found = MARKER.findall(image)
    if len(found) != 1:
        raise Stop("%s build marker in the image (greeting.c in the build?)" % ("no" if not found else "more than one"))
    return tuple(x.decode("ascii") for x in found[0])


def changelog_with(text, title, fw_name, notes):
    head = "# %s firmware releases\n\nNewest first.\n" % title
    body = text[len(head):] if text.startswith(head) else ("\n" + text if text else "")
    return head + "\n## %s\n\n" % fw_name + "".join("- %s\n" % n for n in notes) + body


def cubeide_exe(conf):
    exe = os.path.join(conf["cubeide"], "stm32cubeidec.exe")
    if not os.path.isfile(exe):
        raise Stop("STM32CubeIDE not found: %s (cubeide in tools.ini or env STM32COMMON_CUBEIDE)" % exe)
    return exe


def build(conf):
    project_dir = os.path.abspath(os.path.join(FIRMWARE, conf["project"]))  # backslashes for -import
    env = dict(os.environ, STM32COMMON_RELEASE="1")
    with tempfile.TemporaryDirectory(prefix="stm32common_release_ws_") as ws:
        cmd = [cubeide_exe(conf), "--launcher.suppressErrors", "-nosplash", "-application",
               "org.eclipse.cdt.managedbuilder.core.headlessbuild", "-data", ws, "-import", project_dir,
               "-cleanBuild", conf["project"] + "/Release"]
        print("building (clean, Release, STM32COMMON_RELEASE=1) ...", flush=True)
        out = subprocess.run(cmd, capture_output=True, text=True, errors="replace", env=env).stdout
    m = re.search(r"Build Finished\. (\d+) errors, (\d+) warnings", out)
    if not m or m.group(1) != "0" or m.group(2) != "0":
        print(out[-3000:])
        raise Stop("build failed" if not m or m.group(1) != "0" else "build has %s warnings" % m.group(2))
    elf = os.path.join(project_dir, "Release", conf["project"] + ".elf")
    if not os.path.isfile(elf):
        raise Stop("build finished but %s is missing" % elf)
    return elf


def restore_build_noise(conf):
    """The headless build rewrites an env hash in language.settings.xml: restore it."""
    path = os.path.join(conf["project"], ".settings", "language.settings.xml")
    if git("status", "--porcelain", "--", path).strip():
        git("checkout", "--", path)
    left = git_version.changes()
    if left:
        raise Stop("the build changed tracked files: %s" % ", ".join(left))


def write_verified(path, data):
    with open(path, "wb") as f:
        f.write(data)
    with open(path, "rb") as f:
        if f.read() != data:
            raise Stop("writing %s failed" % path)
    return "%s  %s" % (hashlib.sha256(data).hexdigest(), os.path.basename(path))


# --- release -----------------------------------------------------------------------------------


def preflight(conf, args):
    problems = []
    try:
        left = git_version.changes()
        source = git("rev-parse", "--short=7", "HEAD").strip()
    except (OSError, subprocess.CalledProcessError, Stop) as e:
        raise Stop("no git: %s" % e)
    if left:
        problems.append("firmware folder not clean (commit first): %s" % ", ".join(left))
    if not os.path.isfile(os.path.join(FIRMWARE, conf["project"], ".cproject")):
        problems.append("no CubeIDE project %s in firmware/" % conf["project"])
    try:
        cubeide_exe(conf)
    except Stop as e:
        problems.append(str(e))
    if conf["bootloader"]:
        if not os.path.isfile(conf["bootloader"]):
            problems.append("bootloader not found: %s" % conf["bootloader"])
        elif os.path.getsize(conf["bootloader"]) > conf["app_address"] - FLASH_BASE:
            problems.append("bootloader larger than the space below app_address")
    if not args.note:
        problems.append("no changelog lines (-m)")
    return source, problems


def plan(conf, args, source, problems):
    base = "%s-<fw-name>" % conf["name"]
    files = [base + ".elf"]
    files += [base + "-app.hex", base + "-full.hex", base + ".uf2"] if conf["bootloader"] else [base + ".hex"]
    print("release plan for %s (source %s):" % (conf["project"], source))
    print("  clean Release build, headless, STM32COMMON_RELEASE=1")
    print("  firmware/releases/<fw-name>/: %s, SHA256SUMS.txt" % ", ".join(files))
    print("  firmware/releases/CHANGELOG.md: %s" % "; ".join(args.note or ["(no lines)"]))
    print("  commit + tag <fw-name>: %s" % ("yes" if args.commit else "no (--commit)"))
    for p in problems:
        print("  PROBLEM: " + p)


def release(conf, args, source):
    elf = build(conf)
    restore_build_noise(conf)
    with open(elf, "rb") as f:
        elf_data = f.read()
    app = bin2uf2.elf_to_bin(elf, conf["cubeide"])
    fw_name, rev, kind = marker(app)
    if kind != "release":
        raise Stop("image says '%s', not 'release': did the pre-build step see STM32COMMON_RELEASE?" % kind)
    if rev != source:
        raise Stop("image was built from %s, HEAD is %s" % (rev, source))
    out = os.path.join(RELEASES, fw_name)
    if os.path.exists(out):
        raise Stop("%s exists already" % out)
    if git("tag", "-l", fw_name).strip():
        raise Stop("tag %s exists already" % fw_name)

    os.makedirs(out)
    base = os.path.join(out, "%s-%s" % (conf["name"], fw_name))
    files = {base + ".elf": elf_data}
    if conf["bootloader"]:
        with open(conf["bootloader"], "rb") as f:
            boot = f.read()
        files[base + ".uf2"] = bin2uf2.to_uf2(app, conf["app_address"], conf["uf2_family"])
        files[base + "-app.hex"] = ihex([(conf["app_address"], app)]).encode()
        files[base + "-full.hex"] = ihex([(FLASH_BASE, boot), (conf["app_address"], app)]).encode()
    else:
        with tempfile.TemporaryDirectory() as tmp:
            hexf = os.path.join(tmp, "app.hex")
            subprocess.run([bin2uf2.objcopy(conf["cubeide"]), "-O", "ihex", elf, hexf], check=True)
            with open(hexf, "rb") as f:
                files[base + ".hex"] = f.read()
    sums = [write_verified(p, d) for p, d in files.items()]
    write_verified(os.path.join(out, "SHA256SUMS.txt"), ("\n".join(sums) + "\n").encode())

    log = os.path.join(RELEASES, "CHANGELOG.md")
    old = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
    write_verified(log, changelog_with(old, conf["name"], fw_name, args.note).encode())

    print("\n%s: built from %s, application %d bytes" % (fw_name, source, len(app)))
    for line in sums:
        print("  " + line)
    if not args.commit:
        print("files written; commit and tag with --commit (or by hand)")
        return
    notes = "\n".join("- %s" % n for n in args.note)
    git("add", "--force", out, log)
    msg = "Firmware release %s\n\n%s\n\nBuilt from %s (the parent commit).\n" % (fw_name, notes, source)
    if args.trailer:
        msg += "\n" + "\n".join(args.trailer) + "\n"
    git("commit", "-q", "-m", msg)
    git("tag", "-a", fw_name, "-m", "Firmware release %s\n\n%s" % (fw_name, notes))
    if git("status", "--porcelain", "--", out).strip():
        raise Stop("release files not fully committed")
    print("committed and tagged %s (not pushed)" % fw_name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-m", "--note", action="append", help="changelog line (repeatable)")
    ap.add_argument("--apply", action="store_true", help="build and write the release files")
    ap.add_argument("--commit", action="store_true", help="... and commit + tag them (implies --apply)")
    ap.add_argument("--trailer", action="append", default=[], help="extra commit message trailer line")
    args = ap.parse_args()
    try:
        conf = settings()
        source, problems = preflight(conf, args)
        plan(conf, args, source, problems)
        if problems:
            raise Stop("not releasing (%d problem%s)" % (len(problems), "s" if len(problems) > 1 else ""))
        if not (args.apply or args.commit):
            print("(plan only; --apply builds and writes the files, --commit also commits and tags)")
            return
        release(conf, args, source)
    except Stop as e:
        sys.exit("release.py: %s" % e)


if __name__ == "__main__":
    main()
