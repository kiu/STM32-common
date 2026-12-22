"""Tests of tools/release.py and tools/bin2uf2.py pieces (no build).  py -3 tests/test_release.py
The full release (headless CubeIDE build) is tried on a scratch copy of a project."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import bin2uf2  # noqa: E402
import release  # noqa: E402


def parse_ihex(text):
    mem, upper = {}, 0
    for line in text.split():
        b = bytes.fromhex(line[1:])
        assert sum(b) & 0xFF == 0, "checksum " + line
        n, addr, typ, data = b[0], b[1] << 8 | b[2], b[3], b[4:-1]
        assert len(data) == n
        if typ == 4:
            upper = int.from_bytes(data, "big") << 16
        elif typ == 0:
            for i, x in enumerate(data):
                mem[upper + addr + i] = x
        elif typ == 1:
            break
    return mem


class Release(unittest.TestCase):
    def test_ihex(self):
        boot, app = bytes(range(256)) * 3, b"\xAA" * 70000  # app crosses a 64 KB boundary
        mem = parse_ihex(release.ihex([(0x08000000, boot), (0x08010000, app)]))
        self.assertEqual(bytes(mem[0x08000000 + i] for i in range(len(boot))), boot)
        self.assertEqual(bytes(mem[0x08010000 + i] for i in range(len(app))), app)
        self.assertEqual(len(mem), len(boot) + len(app))

    def test_marker(self):
        img = b"\x00junk STM32COMMON-BUILD fw-20261128-1410 b829dfb (release)\x00more"
        self.assertEqual(release.marker(img), ("fw-20261128-1410", "b829dfb", "release"))
        self.assertEqual(release.marker(b"STM32COMMON-BUILD fw-20261128-1410 b829dfb-dirty (dev build)\x00")[1:],
                         ("b829dfb-dirty", "dev build"))
        with self.assertRaises(release.Stop):
            release.marker(b"nothing here")
        with self.assertRaises(release.Stop):
            release.marker(img + img)

    def test_changelog(self):
        first = release.changelog_with("", "my-board", "fw-20261128-1410", ["First release"])
        self.assertEqual(first, "# my-board firmware releases\n\nNewest first.\n\n## fw-20261128-1410\n\n- First release\n")
        second = release.changelog_with(first, "my-board", "fw-20261201-0900", ["Fix a", "Add b"])
        self.assertTrue(second.startswith("# my-board firmware releases\n\nNewest first.\n\n## fw-20261201-0900\n\n"
                                          "- Fix a\n- Add b\n\n## fw-20261128-1410\n"))

    def test_settings_bootloader_all_or_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "tools.ini")
            with open(ini, "w") as f:
                f.write("[release]\nproject = p\nbootloader = boot.bin\n")
            with self.assertRaises(release.Stop):
                release.settings(ini)
            with open(ini, "w") as f:
                f.write("[release]\nproject = p\nname = n\nbootloader = b.bin\napp_address = 0x08010000\n"
                        "uf2_family = 0x57755A57 ; F4\n")
            conf = release.settings(ini)
            self.assertEqual((conf["name"], conf["app_address"], conf["uf2_family"]), ("n", 0x08010000, 0x57755A57))

    def test_uf2(self):
        data = bytes(range(256)) * 2 + b"\x01"
        uf2 = bin2uf2.to_uf2(data, 0x08010000, 0x57755A57)
        self.assertEqual(len(uf2), 3 * 512)
        for i in range(3):
            block = uf2[i * 512:(i + 1) * 512]
            m0, m1, flags, addr, size, no, total, fam = struct.unpack("<8I", block[:32])
            self.assertEqual((m0, m1, flags, addr, size, no, total, fam),
                             (0x0A324655, 0x9E5D5157, 0x2000, 0x08010000 + 256 * i, 256, i, 3, 0x57755A57))
            self.assertEqual(block[32:32 + 256], data[i * 256:(i + 1) * 256].ljust(256, b"\x00"))
            self.assertEqual(struct.unpack("<I", block[-4:])[0], 0x0AB16F30)


if __name__ == "__main__":
    unittest.main(verbosity=1)
