"""Test of tools/serial_log.py over pyserial's loop:// port.  py -3 tests/test_serial_log.py"""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import serial_log  # noqa: E402

STAMP = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} "


class SerialLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "logs", "serial.log")

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def bridge(self, *argv):
        args, conf = serial_log.settings(["--log", self.log, "--ini", os.path.join(self.tmp, "tools.ini"),
                                          "--commands", os.path.join(self.tmp, "logs", "commands.txt"), *argv])
        return serial_log.Bridge(conf, args.log), args

    def lines(self):
        with open(self.log, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_feed_splits_lines(self):
        b, _ = self.bridge()
        b.feed(b"[0000 000001.0] INFO   STATE a\r\n[0000 0000")
        b.feed(b"02.0] INFO   STATE b\r\n\r\n")
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], "^" + STAMP + r"\[0000 000001\.0\] INFO   STATE a$")
        self.assertRegex(lines[1], r"STATE b$")

    def test_settings_from_ini_and_args(self):
        with open(os.path.join(self.tmp, "tools.ini"), "w") as f:
            f.write("[serial]\nvid = 0x1A86 ; CH340\npid = 0x7523\ndtr = off\nbaud = 9600\n")
        _, conf = serial_log.settings(["--ini", os.path.join(self.tmp, "tools.ini"), "--baud", "115200"])
        self.assertEqual((conf["vid"], conf["pid"], conf["dtr"], conf["baud"]), (0x1A86, 0x7523, False, 115200))

    def test_defaults(self):
        _, conf = serial_log.settings(["--ini", os.path.join(self.tmp, "tools.ini")])
        self.assertEqual((conf["vid"], conf["pid"], conf["dtr"]), (0x0483, 0x5740, True))

    def test_command_round_trip(self):
        # loop:// echoes what the bridge sends, as if the board answered with the same line
        b, args = self.bridge("--port", "loop://")
        b.commands.put("help")
        b.run(args.commands, once=True)
        lines = self.lines()
        self.assertTrue(any(re.search(r"--- connected to loop://", l) for l in lines))
        self.assertTrue(any(re.search(STAMP + r">>> help$", l) for l in lines))
        self.assertTrue(any(re.fullmatch(STAMP + "help", l) for l in lines))

    def test_dtr_set_before_open(self):
        b, _ = self.bridge("--port", "loop://", "--dtr", "off")
        s = b.open("loop://")
        self.assertFalse(s.dtr)
        self.assertFalse(s.rts)
        s.close()


if __name__ == "__main__":
    unittest.main(verbosity=1)
