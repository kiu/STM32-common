"""STM32-common flash.py - change it in STM32-common, not here
SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu

Flash a board over SWD (ST-Link), protect data areas in flash, back up and restore, record the
SWO log.

    py -3 firmware/tools/flash.py               plan: image, probe, target, checks (changes nothing)
    py -3 firmware/tools/flash.py --apply       [backup], program + verify + reset, [check protected]
    py -3 firmware/tools/flash.py --swo 30      alone: SWO log for 30 s from the running board
                                                -> firmware/logs/swo-<time>.log
    --apply --swo 30                            program + verify, [check protected], then reset
                                                with the recording already running: the whole
                                                boot log, greeting included
    --file <path>                               another image (.elf or .hex), e.g. a released .hex
    --backup                                    back up the whole flash first, this time
    --overwrite-protected                       allow writing into protected ranges (on purpose)
    --restore <backup.bin> [--range A-B]        write a backup (or a range of it) back; plan
                                                without --apply

Stops at the first error. Never erases the whole chip. Needs STM32CubeProgrammer.

Settings: firmware/tools.ini, section [flash] (all optional):

    [flash]
    file = Board/Release/Board.elf ; image, relative to firmware/ (default: <project>/Release/<project>.elf,
                                 ; project from [release] project or the only CubeIDE project)
    device_id = 0x468            ; refuse other targets (default: no check, the ID is shown)
    swo_mhz = 170                ; core clock for --swo (needed for --swo)
    backup = required            ; back up the whole flash before every write (default: off)
    protect = 0x0801B000-0x08020000   ; ranges (start-end, end exclusive, comma-separated) an image
                                 ; must not touch; implies backup = required
    page_size = 0x800            ; flash erase unit for the protect check (default 2 KB; F4: sectors)
    programmer = C:\\...\\STM32_Programmer_CLI.exe   ; default: env STM32_PROGRAMMER_CLI, else the
                                                    ; standard STM32CubeProgrammer path

Backups go to firmware/backups/<uid>-<time>.bin and may hold secrets: firmware/backups/ must be
git-ignored, or flash.py refuses to write one.

SWO quirks of the CLI: it only receives when its stdout is a real file,
writes a log file only if the name ends in .log (written at once; stdout is lost on kill), reads
S/E keys from stdin. The firmware sends only while tracing is on; `mode=UR -startswv` resets the
core and releases it only once tracing is set up (tested on an STM32G431, CLI v2.21), which is how
--apply --swo gets the boot lines. --swo alone attaches without a reset.
"""
import argparse
import configparser
import datetime
import glob
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FIRMWARE = Path(__file__).resolve().parent.parent
LOGS = FIRMWARE / "logs"
BACKUPS = FIRMWARE / "backups"
INI = FIRMWARE / "tools.ini"
DEFAULT_CLI = r"C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe"
CLI_CMD = None  # [executable, ...], set by run(); tests replace it
FLASH_BASE = 0x08000000
UID_ADDRESS = {  # device ID -> unique ID address (reference manuals)
    "0x468": 0x1FFF7590, "0x469": 0x1FFF7590, "0x479": 0x1FFF7590,  # STM32G4
    "0x443": 0x1FFF7550, "0x453": 0x1FFF7550,  # STM32C0
    "0x423": 0x1FFF7A10, "0x433": 0x1FFF7A10, "0x413": 0x1FFF7A10, "0x431": 0x1FFF7A10,  # STM32F4
}


class Stop(Exception):
    pass


# --- settings ----------------------------------------------------------------------------------


def parse_ranges(text):
    """'0x0801B000-0x08020000, ...' -> [(start, end)], end exclusive."""
    ranges = []
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        m = re.fullmatch(r"(0x[0-9a-fA-F]+|\d+)\s*-\s*(0x[0-9a-fA-F]+|\d+)", part)
        if not m:
            raise Stop("bad range %r (start-end, e.g. 0x0801B000-0x08020000)" % part)
        a, b = int(m.group(1), 0), int(m.group(2), 0)
        if b <= a:
            raise Stop("bad range %r: end must be above start" % part)
        ranges.append((a, b))
    return ranges


def settings(args, ini_path=None):
    ini_path = ini_path or INI
    ini = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    ini.read(ini_path, encoding="utf-8")
    conf = dict(ini.items("flash")) if ini.has_section("flash") else {}
    rel = dict(ini.items("release")) if ini.has_section("release") else {}
    if args.file:
        image = Path(args.file)
    elif conf.get("file"):
        image = FIRMWARE / conf["file"]
    else:
        project = rel.get("project")
        if not project:
            found = [Path(p).parent.name for p in glob.glob(str(FIRMWARE / "*" / ".cproject"))]
            if len(found) != 1:
                raise Stop("set file in %s [flash] (CubeIDE projects in firmware/: %s)" % (ini_path, found or "none"))
            project = found[0]
        image = FIRMWARE / project / "Release" / (project + ".elf")
    device = conf.get("device_id")
    mhz = args.mhz or conf.get("swo_mhz")
    protect = parse_ranges(conf.get("protect"))
    backup = conf.get("backup", "off").strip().lower()
    if backup not in ("off", "required"):
        raise Stop("backup in %s [flash] must be off or required, not %r" % (ini_path, backup))
    return {
        "image": image,
        "device_id": device.lower() if device else None,
        "swo_mhz": int(mhz) if mhz else None,
        "protect": protect,
        "backup_required": backup == "required" or bool(protect),
        "page_size": int(conf.get("page_size", "0x800"), 0),
        "programmer": conf.get("programmer") or os.environ.get("STM32_PROGRAMMER_CLI") or DEFAULT_CLI,
    }


# --- image -------------------------------------------------------------------------------------


def merge(ranges):
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def elf_ranges(data):
    """Load ranges (physical addresses, bytes in the file) of a 32-bit little-endian ELF."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise Stop("not a 32-bit little-endian ELF")
    phoff, = struct.unpack_from("<I", data, 28)
    phentsize, phnum = struct.unpack_from("<HH", data, 42)
    ranges = []
    for i in range(phnum):
        p_type, _, _, p_paddr, p_filesz = struct.unpack_from("<5I", data, phoff + i * phentsize)
        if p_type == 1 and p_filesz and 0x08000000 <= p_paddr < 0x10000000:  # PT_LOAD into flash
            ranges.append((p_paddr, p_paddr + p_filesz))
    return merge(ranges)


def hex_ranges(text):
    base, ranges = 0, []
    for line in text.split():
        if not line.startswith(":"):
            continue
        b = bytes.fromhex(line[1:])
        n, addr, typ = b[0], b[1] << 8 | b[2], b[3]
        if typ == 0:
            ranges.append((base + addr, base + addr + n))
        elif typ == 2:
            base = int.from_bytes(b[4:6], "big") << 4
        elif typ == 4:
            base = int.from_bytes(b[4:6], "big") << 16
    return merge(ranges)


def image_ranges(image):
    data = image.read_bytes()
    if data[:4] == b"\x7fELF":
        return elf_ranges(data)
    if image.suffix.lower() == ".hex":
        return hex_ranges(data.decode("ascii", "replace"))
    raise Stop("%s: only .elf and .hex images can be checked and flashed" % image)


def to_pages(ranges, page):
    """Ranges grown to whole erase pages (relative to the flash base)."""
    return merge((FLASH_BASE + (a - FLASH_BASE) // page * page,
                  FLASH_BASE + -(-(b - FLASH_BASE) // page) * page) for a, b in ranges)


def overlaps(ranges, protect):
    return [(max(a, c), min(b, d)) for a, b in ranges for c, d in protect if a < d and c < b]


def fmt(ranges):
    return ", ".join("0x%08X-0x%08X" % r for r in ranges) or "none"


# --- CLI ---------------------------------------------------------------------------------------


def cli(*args, timeout=120):
    if "-e" in args or "--erase" in args:
        raise Stop("flash.py never erases the chip")  # one place, for every caller
    r = subprocess.run([*CLI_CMD, *args], capture_output=True, text=True, errors="replace", timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def tail(text, n):
    return "\n".join(text.strip().splitlines()[-n:])


def build_line(image):
    """The greeting's build line from the image's STM32COMMON-BUILD marker."""
    m = re.search(rb"STM32COMMON-BUILD ([ -~]+?)\x00", image.read_bytes())
    return m.group(1).decode() if m else None


def connect(conf, mode):
    """Connect, check the device ID; returns {'id', 'flash_size'}."""
    rc, out = cli("-c", "port=SWD", "mode=%s" % mode)
    if "DEV_CONNECT_ERR" in out or "No ST-LINK" in out.replace("ST-Link", "ST-LINK"):
        raise Stop("no usable ST-Link (DEV_CONNECT_ERR): replug it, close other tools using it")
    m = re.search(r"Device ID\s*:\s*(0x[0-9A-Fa-f]+)", out)
    if rc != 0 or not m:
        raise Stop("no target over SWD (board powered? SWD wiring?)\n" + tail(out, 8))
    found = m.group(1).lower()
    if conf["device_id"] and found != conf["device_id"]:
        raise Stop("target device ID %s, expected %s (device_id in tools.ini)" % (found, conf["device_id"]))
    size = re.search(r"Flash size\s*:\s*(\d+)\s*([KM])Bytes", out)
    flash_size = int(size.group(1)) * (1024 if size.group(2) == "K" else 1024 * 1024) if size else None
    volt = re.search(r"Voltage\s*:\s*([0-9.]+V)", out)
    print("Target: device ID %s%s%s" % (found, ", %d KB flash" % (flash_size // 1024) if flash_size else "",
                                        ", " + volt.group(1) if volt else ""))
    return {"id": found, "flash_size": flash_size}


def read_uid(target):
    addr = UID_ADDRESS.get(target["id"])
    if addr is None:
        return "dev" + target["id"][2:]
    rc, out = cli("-c", "port=SWD", "mode=HotPlug", "-r32", "0x%08X" % addr, "12")
    m = re.search(r"0x%08X\s*:\s*([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{8})" % addr, out, re.I)
    return "".join(m.groups()).upper() if rc == 0 and m else "dev" + target["id"][2:]


def read_flash(addr, size, path):
    rc, out = cli("-c", "port=SWD", "mode=HotPlug", "-u", "0x%08X" % addr, str(size), str(path), timeout=300)
    if rc != 0 or not Path(path).exists() or Path(path).stat().st_size != size:
        raise Stop("reading 0x%08X+%d failed (exit %d)\n%s" % (addr, size, rc, tail(out, 8)))
    return Path(path).read_bytes()


def write_file(path, addr=None, reset=True):
    """Program and verify. reset=False leaves the core stopped (release_core() or swo(reset=True))."""
    args = ["-c", "port=SWD", "mode=UR", "-w", str(path)] + (["0x%08X" % addr] if addr is not None else [])
    rc, out = cli(*args, "-v", *(["-rst"] if reset else []), timeout=300)
    if rc != 0 or "Download verified successfully" not in out:
        raise Stop("programming failed (exit %d)\n%s" % (rc, tail(out, 12)))


def release_core():
    """Reset and run the core after write_file(reset=False) when the SWO recording doesn't happen."""
    rc, out = cli("-c", "port=SWD", "mode=HotPlug", "-rst")
    return "board reset, running" if rc == 0 else "the board may be stopped: press RESET (exit %d)" % rc


# --- backup and protection ---------------------------------------------------------------------


def backups_ignored(path):
    """True if git ignores path, None if no git repo, False if it would be committed."""
    r = subprocess.run(["git", "-C", str(FIRMWARE), "check-ignore", "-q", str(path)], capture_output=True)
    return True if r.returncode == 0 else False if r.returncode == 1 else None


def backup(target):
    if not target["flash_size"]:
        raise Stop("flash size unknown (no 'Flash size' line from the programmer): no backup, no programming")
    name = BACKUPS / ("%s-%s.bin" % (read_uid(target), datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    ignored = backups_ignored(name)
    if ignored is False:
        raise Stop("%s is not git-ignored; backups may hold secrets: add backups/ to firmware/.gitignore" % BACKUPS)
    BACKUPS.mkdir(exist_ok=True)
    read_flash(FLASH_BASE, target["flash_size"], name)
    print("Backup: %s (%d KB)%s" % (name, target["flash_size"] // 1024,
                                     "" if ignored else "  (no git repo: keep it private)"))
    return name


def check_protected(conf, backup_file, allowed):
    """Compare the protected ranges on the chip with the backup."""
    saved = Path(backup_file).read_bytes()
    changed = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (a, b) in enumerate(conf["protect"]):
            now = read_flash(a, b - a, Path(tmp) / ("p%d.bin" % i))
            if now != saved[a - FLASH_BASE:b - FLASH_BASE]:
                changed.append((a, b))
    if changed and not allowed:
        raise Stop("PROTECTED FLASH CHANGED: %s\n  backup: %s\n  restore: flash.py --restore %s --range %s "
                   "--overwrite-protected --apply" % (fmt(changed), backup_file, backup_file,
                                                      "%#x-%#x" % changed[0]))
    if conf["protect"]:
        print("Protected ranges %s: %s" % (fmt(conf["protect"]),
                                           "changed, as allowed" if changed else "unchanged"))


def plan_writes(conf, ranges, allowed, what):
    pages = to_pages(ranges, conf["page_size"])
    print("%s: %s (erases %s)" % (what, fmt(ranges), fmt(pages)))
    hit = overlaps(pages, conf["protect"])
    if conf["protect"]:
        if hit and not allowed:
            raise Stop("%s touches protected flash %s; --overwrite-protected if that is intended" % (what, fmt(hit)))
        print("Protect check: %s" % ("overlaps %s, allowed" % fmt(hit) if hit else "ok, protected ranges untouched"))


# --- SWO ---------------------------------------------------------------------------------------


def swo(conf, seconds, reset=False, start_timeout=5.0):
    """Record the SWO log. reset=True: connect under reset and let the core run only once the
    recording is set up, so the boot lines are there (the core may be stopped before)."""
    LOGS.mkdir(exist_ok=True)
    path = LOGS / ("swo-%s.log" % datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    raw, console = path.with_name(path.stem + "-raw.log"), path.with_suffix(".out")
    with open(console, "wb") as out:  # a real file: with the null device the CLI stalls
        p = subprocess.Popen([*CLI_CMD, "-c", "port=SWD", "mode=UR" if reset else "mode=HotPlug", "-startswv",
                              "freq=%d" % conf["swo_mhz"], "portnumber=0", str(raw)],
                             stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)
    lines = []

    def cleanup():
        if p.poll() is None:
            p.kill()
        p.wait()
        if p.stdin:
            p.stdin.close()

    deadline = time.monotonic() + start_timeout
    while time.monotonic() < deadline and p.poll() is None:
        if raw.exists() and "Reception Started" in raw.read_text(errors="replace"):
            break
        time.sleep(0.2)
    else:
        cleanup()
        text = console.read_text(errors="replace") if console.exists() else ""
        console.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
        raise Stop("SWO reception did not start%s\n%s" % ("; " + release_core() if reset else "", tail(text, 8)))

    def new_lines():
        text = raw.read_text(encoding="utf-8", errors="replace") if raw.exists() else ""
        found = [l.strip("\r") for l in text.split("\n") if l.startswith("[")]  # skip the CLI's header
        fresh = found[len(lines):]
        lines.extend(fresh)
        for l in fresh:
            print(l, flush=True)

    print("SWO for %d s%s" % (seconds, ", from reset" if reset else
                              " ... the greeting repeats on attach; RESET on the board shows all boot lines"))
    end = time.monotonic() + seconds
    while time.monotonic() < end and p.poll() is None:
        time.sleep(0.5)
        new_lines()
    ended_early = p.poll() is not None
    cleanup()
    new_lines()
    if ended_early:
        raise Stop("the CLI stopped before the %d s were over (probe busy or unplugged?)" % seconds)
    raw.unlink(missing_ok=True)
    console.unlink(missing_ok=True)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print("%d lines -> %s" % (len(lines), path))
    if not lines:
        raise Stop("no SWO lines (board running? SWO wired? swo_mhz right?%s)" % ("" if reset else " RESET pressed?"))
    return path


# --- commands ----------------------------------------------------------------------------------


def do_flash(conf, args):
    image = conf["image"]
    if not image.exists():
        raise Stop("no image: %s (build first)" % image)
    age = datetime.datetime.now() - datetime.datetime.fromtimestamp(image.stat().st_mtime)
    print("Image: %s\n       %s, built %d min ago" % (image, build_line(image) or "(no STM32COMMON-BUILD marker)",
                                                      age.total_seconds() // 60))
    plan_writes(conf, image_ranges(image), args.overwrite_protected, "Image")
    want_backup = conf["backup_required"] or args.backup
    target = connect(conf, "UR" if args.apply else "HotPlug")
    if not args.apply:
        print("Backup first: %s" % ("yes, %s" % ("required by tools.ini" if conf["backup_required"] else "--backup")
                                     if want_backup else "no (backup = required in tools.ini or --backup)"))
        print("Plan only. --apply programs the board, --swo SECONDS records its log.")
        return
    saved = backup(target) if want_backup else None
    record = args.swo is not None  # then the core stays stopped until swo() resets it
    write_file(image, reset=not record)
    print("Programmed, verified%s." % (", core stopped until the recording starts" if record else ", reset"))
    if saved:
        try:
            check_protected(conf, saved, args.overwrite_protected)
        except Stop as e:
            raise Stop("%s\n  %s" % (e, release_core())) if record else e


def do_restore(conf, args):
    src = Path(args.restore)
    if not src.exists():
        raise Stop("no backup file: %s" % src)
    data = src.read_bytes()
    a, b = parse_ranges(args.range)[0] if args.range else (FLASH_BASE, FLASH_BASE + len(data))
    if a < FLASH_BASE or b > FLASH_BASE + len(data):
        raise Stop("range %s is outside the backup (0x%08X-0x%08X)" % (fmt([(a, b)]), FLASH_BASE, FLASH_BASE + len(data)))
    if (a - FLASH_BASE) % conf["page_size"] or (b - FLASH_BASE) % conf["page_size"]:
        raise Stop("range %s is not on whole pages (page_size 0x%X): writing would erase more" % (
            fmt([(a, b)]), conf["page_size"]))
    print("Restore: %s, range %s" % (src, fmt([(a, b)])))
    plan_writes(conf, [(a, b)], args.overwrite_protected, "Restore")
    target = connect(conf, "UR" if args.apply else "HotPlug")
    if target["flash_size"] and b > FLASH_BASE + target["flash_size"]:
        raise Stop("range ends beyond the target's flash")
    if not args.apply:
        print("Plan only. --apply writes it back%s." % (" (after a fresh backup)" if conf["backup_required"] or args.backup else ""))
        return
    if conf["backup_required"] or args.backup:
        backup(target)
    part = data[a - FLASH_BASE:b - FLASH_BASE]
    with tempfile.TemporaryDirectory() as tmp:
        chunk = Path(tmp) / "restore.bin"
        chunk.write_bytes(part)
        write_file(chunk, a)
        if read_flash(a, b - a, Path(tmp) / "check.bin") != part:
            raise Stop("restored range reads back different")
    print("Restored %s from %s, read back and compared." % (fmt([(a, b)]), src))


def run(argv=None):
    global CLI_CMD
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", help="image to flash, .elf or .hex (default: tools.ini [flash] file or the Release .elf)")
    ap.add_argument("--apply", action="store_true", help="really write (program, or --restore)")
    ap.add_argument("--swo", type=int, metavar="SECONDS", help="record the SWO log")
    ap.add_argument("--mhz", type=int, help="core clock for --swo (default: tools.ini [flash] swo_mhz)")
    ap.add_argument("--backup", action="store_true", help="back up the whole flash before writing, this time")
    ap.add_argument("--overwrite-protected", action="store_true", help="allow writing into protected ranges")
    ap.add_argument("--restore", metavar="BACKUP", help="write a backup file back")
    ap.add_argument("--range", help="with --restore: only this range, START-END (end exclusive)")
    args = ap.parse_args(argv)
    if args.range and not args.restore:
        raise Stop("--range only goes with --restore")
    conf = settings(args)
    if args.swo is not None and not conf["swo_mhz"]:
        raise Stop("--swo needs the core clock: swo_mhz in tools.ini [flash] or --mhz")
    if CLI_CMD is None:
        if not Path(conf["programmer"]).exists():
            raise Stop("STM32_Programmer_CLI not found: %s" % conf["programmer"])
        CLI_CMD = [conf["programmer"]]
    if args.restore:
        do_restore(conf, args)
        return
    if args.apply or args.swo is None:
        do_flash(conf, args)
    if args.swo is not None:
        swo(conf, args.swo, reset=args.apply)


def main():
    try:
        run()
    except Stop as e:
        sys.exit("flash.py: %s" % e)


if __name__ == "__main__":
    main()
