"""Test of tools/flash.py against a fake STM32_Programmer_CLI with simulated flash.
py -3 tests/test_flash.py"""
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import flash  # noqa: E402
import release  # noqa: E402  (ihex)

FAKE = [sys.executable, os.path.join(HERE, "fake_programmer.py")]
BASE, SIZE, PAGE = 0x08000000, 128 * 1024, 2048
PROTECT = (0x0801B000, 0x08020000)
UID = "00112233445566778899AABB"


def make_elf(segments, extra=b""):
    """Minimal 32-bit LE ELF: segments = [(paddr, filesz)] as PT_LOAD, then extra bytes."""
    hdr = bytearray(52)
    hdr[0:6] = b"\x7fELF\x01\x01"
    struct.pack_into("<I", hdr, 28, 52)  # e_phoff
    struct.pack_into("<HH", hdr, 42, 32, len(segments))  # e_phentsize, e_phnum
    ph = b"".join(struct.pack("<8I", 1, 0, paddr, paddr, size, size, 5, 4) for paddr, size in segments)
    return bytes(hdr) + ph + extra


class Flash(unittest.TestCase):
    def setUp(self):
        self.fw = Path(tempfile.mkdtemp())
        (self.fw / "Board" / "Release").mkdir(parents=True)
        (self.fw / "Board" / ".cproject").write_text("")
        self.elf = self.fw / "Board" / "Release" / "Board.elf"
        self.elf.write_bytes(make_elf([(BASE, 0x1000)], b"STM32COMMON-BUILD fw-20261211-2243 f3ed1ad (release)\x00"))
        self.mem = self.fw / "fake_flash.bin"
        records = bytes((i * 7) & 0xFF for i in range(PROTECT[1] - PROTECT[0]))
        self.mem.write_bytes(b"\xff" * (PROTECT[0] - BASE) + records)
        self.records = records
        self.old = (flash.FIRMWARE, flash.LOGS, flash.BACKUPS, flash.INI, flash.CLI_CMD)
        flash.FIRMWARE, flash.LOGS, flash.BACKUPS = self.fw, self.fw / "logs", self.fw / "backups"
        flash.INI, flash.CLI_CMD = self.fw / "tools.ini", FAKE
        os.environ["FAKE_CLI"] = "ok"
        os.environ["FAKE_FLASH"] = str(self.mem)
        os.environ["FAKE_CALLS"] = str(self.fw / "calls.txt")

    def tearDown(self):
        flash.FIRMWARE, flash.LOGS, flash.BACKUPS, flash.INI, flash.CLI_CMD = self.old
        shutil.rmtree(self.fw, ignore_errors=True)

    def ini(self, text):
        (self.fw / "tools.ini").write_text(text)

    def hex_image(self, start, size, name="app.hex"):
        path = self.fw / name
        path.write_text(release.ihex([(start, bytes(range(256)) * (size // 256))]))
        return path

    def run_tool(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            flash.run(list(argv))
        return out.getvalue()

    def calls(self):
        path = self.fw / "calls.txt"
        return path.read_text().splitlines() if path.exists() else []

    def chip(self):
        return self.mem.read_bytes()

    def backups(self):
        return sorted((self.fw / "backups").glob("*.bin")) if (self.fw / "backups").exists() else []

    # --- pieces ---

    def test_elf_ranges(self):
        data = make_elf([(BASE, 0x100), (BASE + 0x100, 0x10), (0x20000000, 0x40)])
        self.assertEqual(flash.elf_ranges(data), [(BASE, BASE + 0x110)])  # RAM-only segment left out

    def test_hex_ranges_and_pages(self):
        ranges = flash.hex_ranges(release.ihex([(BASE, b"\x01" * 300), (0x0801A800, b"\x02" * 16)]))
        self.assertEqual(ranges, [(BASE, BASE + 300), (0x0801A800, 0x0801A810)])
        self.assertEqual(flash.to_pages(ranges, PAGE), [(BASE, BASE + PAGE), (0x0801A800, 0x0801B000)])
        self.assertEqual(flash.overlaps(flash.to_pages([(0x0801AFF0, 0x0801B001)], PAGE), [PROTECT]),
                         [(0x0801B000, 0x0801B800)])

    def test_parse_ranges(self):
        self.assertEqual(flash.parse_ranges("0x0801B000-0x08020000, 0x08000000-0x08000800"),
                         [PROTECT, (BASE, BASE + PAGE)])
        for bad in ("0x10-0x10", "nonsense", "0x20-0x10"):
            with self.assertRaises(flash.Stop):
                flash.parse_ranges(bad)

    def test_never_mass_erase(self):
        with self.assertRaisesRegex(flash.Stop, "never erases"):
            flash.cli("-c", "port=SWD", "-e", "all")

    def test_settings(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\n")
        args = type("A", (), {"file": None, "mhz": None})()
        conf = flash.settings(args)
        self.assertTrue(conf["backup_required"])  # protect implies backup
        self.assertEqual(conf["image"], self.elf)
        self.ini("[flash]\nbackup = sometimes\n")
        with self.assertRaisesRegex(flash.Stop, "off or required"):
            flash.settings(args)

    # --- plan and programming ---

    def test_plan_changes_nothing(self):
        before = self.chip()
        out = self.run_tool()
        self.assertIn("fw-20261211-2243 f3ed1ad (release)", out)
        self.assertIn("Image: 0x08000000-0x08001000", out)
        self.assertIn("Target: device ID 0x468, 128 KB flash, 3.25V", out)
        self.assertIn("Backup first: no", out)
        self.assertEqual(self.chip(), before)
        self.assertEqual(self.backups(), [])

    def test_apply_without_backup_by_default(self):
        out = self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply")
        self.assertIn("Programmed, verified, reset.", out)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.chip()[:256], bytes(range(256)))

    def test_backup_required_and_protected_unchanged(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\n")
        out = self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply")
        self.assertIn("Protect check: ok", out)
        self.assertIn("Protected ranges 0x0801B000-0x08020000: unchanged", out)
        [b] = self.backups()
        self.assertTrue(b.name.startswith(UID + "-"))
        self.assertEqual(b.stat().st_size, SIZE)
        self.assertEqual(b.read_bytes()[PROTECT[0] - BASE:], self.records)
        self.assertEqual(self.chip()[PROTECT[0] - BASE:], self.records)

    def test_backup_once_with_flag(self):
        self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply", "--backup")
        self.assertEqual(len(self.backups()), 1)

    def test_overlapping_image_refused(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\n")
        before = self.chip()
        img = self.hex_image(0x0801A000, 0x1100)  # ends 0x0801B100: inside the protected range
        with self.assertRaisesRegex(flash.Stop, "touches protected flash 0x0801B000-0x0801B800"):
            self.run_tool("--file", str(img), "--apply")
        self.assertEqual(self.chip(), before)
        # one page below is fine: the page rounding stops at 0x0801B000
        self.run_tool("--file", str(self.hex_image(0x0801A000, 0x1000, "ok.hex")), "--apply")
        self.assertEqual(self.chip()[PROTECT[0] - BASE:], self.records)

    def test_overwrite_protected_allowed(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\n")
        out = self.run_tool("--file", str(self.hex_image(0x0801A000, 0x1100)), "--apply", "--overwrite-protected")
        self.assertIn("changed, as allowed", out)

    def test_backup_fails_no_programming(self):
        self.ini("[flash]\nbackup = required\n")
        os.environ["FAKE_CLI"] = "noread"
        before = self.chip()
        with self.assertRaisesRegex(flash.Stop, "reading 0x08000000"):
            self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply")
        self.assertEqual(self.chip(), before)

    def test_damage_detected_then_restored(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\n")
        os.environ["FAKE_CLI"] = "clobber"
        with self.assertRaisesRegex(flash.Stop, "PROTECTED FLASH CHANGED") as e:
            self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply")
        [b] = self.backups()
        self.assertIn(str(b), str(e.exception))
        self.assertNotEqual(self.chip()[PROTECT[0] - BASE:], self.records)
        os.environ["FAKE_CLI"] = "ok"
        rng = "0x0801B000-0x08020000"
        with self.assertRaisesRegex(flash.Stop, "touches protected"):
            self.run_tool("--restore", str(b), "--range", rng, "--apply")
        out = self.run_tool("--restore", str(b), "--range", rng, "--overwrite-protected")
        self.assertIn("Plan only", out)
        self.assertNotEqual(self.chip()[PROTECT[0] - BASE:], self.records)
        out = self.run_tool("--restore", str(b), "--range", rng, "--overwrite-protected", "--apply")
        self.assertIn("read back and compared", out)
        self.assertEqual(self.chip()[PROTECT[0] - BASE:], self.records)

    def test_restore_needs_whole_pages(self):
        b = self.fw / "b.bin"
        b.write_bytes(self.chip())
        with self.assertRaisesRegex(flash.Stop, "whole pages"):
            self.run_tool("--restore", str(b), "--range", "0x0801B100-0x0801B200")

    def test_backups_must_be_git_ignored(self):
        self.ini("[flash]\nbackup = required\n")
        subprocess.run(["git", "init", "-q", str(self.fw)], check=True)
        img = str(self.hex_image(BASE, 0x1000))
        with self.assertRaisesRegex(flash.Stop, "not git-ignored"):
            self.run_tool("--file", img, "--apply")
        (self.fw / ".gitignore").write_text("backups/\n")
        self.assertIn("Programmed", self.run_tool("--file", img, "--apply"))

    def test_wrong_device_refused(self):
        self.ini("[flash]\ndevice_id = 0x413\n")
        with self.assertRaisesRegex(flash.Stop, "expected 0x413"):
            self.run_tool("--file", str(self.hex_image(BASE, 0x1000)), "--apply")

    def test_errors(self):
        img = str(self.hex_image(BASE, 0x1000))
        for mode, msg in (("nolink", "no usable ST-Link"), ("notarget", "no target"),
                          ("verifyfail", "programming failed")):
            os.environ["FAKE_CLI"] = mode
            with self.assertRaisesRegex(flash.Stop, msg):
                self.run_tool("--file", img, "--apply")

    def test_missing_image(self):
        self.elf.unlink()
        with self.assertRaisesRegex(flash.Stop, "no image"):
            self.run_tool()

    # --- SWO ---

    def test_swo_records_lines(self):
        out = self.run_tool("--swo", "2", "--mhz", "170")
        self.assertIn("2 lines ->", out)
        logs = list((self.fw / "logs").glob("swo-*.log"))
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].read_text().splitlines(),
                         ["[0000 000000.0] ALWAYS BOOT   https://example.org/board REV A",
                          "[0000 000001.0] INFO   STATE  Switched from BOOT to RUN"])
        self.assertEqual(sorted(p.name for p in (self.fw / "logs").iterdir()), [logs[0].name])

    def test_swo_needs_mhz(self):
        with self.assertRaisesRegex(flash.Stop, "swo_mhz"):
            self.run_tool("--swo", "1")

    def test_swo_silent_and_dying(self):
        os.environ["FAKE_CLI"] = "swo_silent"
        with self.assertRaisesRegex(flash.Stop, "no SWO lines"):
            self.run_tool("--swo", "1", "--mhz", "170")
        os.environ["FAKE_CLI"] = "swo_dies"
        with self.assertRaisesRegex(flash.Stop, "stopped before"):
            self.run_tool("--swo", "3", "--mhz", "170")

    def test_swo_alone_attaches_without_reset(self):
        self.run_tool("--swo", "1", "--mhz", "170")
        self.assertEqual(self.calls(), ["-c port=SWD mode=HotPlug -startswv freq=170 portnumber=0"])

    def test_apply_swo_records_from_reset(self):
        self.ini("[flash]\nprotect = 0x0801B000-0x08020000\nswo_mhz = 170\n")
        out = self.run_tool("--apply", "--swo", "1")
        self.assertIn("core stopped until the recording starts", out)
        self.assertIn("unchanged", out)
        self.assertIn("SWO for 1 s, from reset", out)
        calls = self.calls()
        write = [c for c in calls if " -w " in c]
        self.assertEqual(len(write), 1)
        self.assertNotIn("-rst", write[0])  # the core must not boot before the recording
        self.assertTrue(calls[-1].startswith("-c port=SWD mode=UR -startswv"))
        check = calls.index(write[0])
        self.assertTrue(any(" -u 0x0801B000" in c for c in calls[check:-1]))  # protect check before the reset

    def test_apply_swo_needs_mhz_before_writing(self):
        before = self.chip()
        with self.assertRaisesRegex(flash.Stop, "swo_mhz"):
            self.run_tool("--apply", "--swo", "1")
        self.assertEqual(self.chip(), before)
        self.assertEqual(self.calls(), [])

    def test_apply_swo_failure_releases_core(self):
        self.ini("[flash]\nswo_mhz = 170\n")
        flash_cli = flash.CLI_CMD
        os.environ["FAKE_CLI"] = "ok"
        orig = flash.swo

        def failing(conf, seconds, reset=False, start_timeout=5.0):
            flash.CLI_CMD = [sys.executable, "-c", "import sys; sys.exit(1)"]  # reception never starts
            try:
                return orig(conf, seconds, reset, start_timeout=1.0)
            finally:
                flash.CLI_CMD = flash_cli
        flash.swo = failing
        try:
            with self.assertRaisesRegex(flash.Stop, "did not start; the board may be stopped"):
                self.run_tool("--apply", "--swo", "1")
        finally:
            flash.swo = orig


if __name__ == "__main__":
    unittest.main(verbosity=1)
