"""STM32-common serial_log.py - change it in STM32-common, not here
SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu

Log bridge: owns the board's serial port (only one program can open it on Windows), writes every
line with the PC time in front to a log file anyone can follow, and sends command lines to the
board. Reconnects by itself after resets and unplugging. Run it in the background:

    py -3 -u firmware/tools/serial_log.py < NUL                # Git Bash: < /dev/null
    Get-Content -Wait -Tail 30 firmware/logs/serial.log        # live view
    Add-Content firmware/logs/commands.txt "help"              # send a command

Commands also come from lines typed into its window. Log line:

    2026-11-28 17:21:03.123 [0000 000012.4] INFO   STATE Switched from OFF to RAMP_UP

Bridge messages start with "---", sent commands with ">>>".

Settings: firmware/tools.ini, section [serial] (all optional; command-line options win):

    [serial]
    port = COM5             ; fixed port, or find it by:
    vid = 0x0483            ; USB vendor ID   (default: ST virtual COM port 0483:5740)
    pid = 0x5740            ; USB product ID
    serial = 88AACCEE4455   ; USB serial number, when several boards share VID/PID
    baud = 115200
    dtr = on                ; native USB CDC: on (the board only sends while DTR is set)
                            ; USB-serial adapter with auto-reset (CH340 ...): off, or every
                            ; connect resets the board
"""
import argparse
import configparser
import datetime
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.dirname(HERE)
LOG_DIR = os.path.join(FIRMWARE, "logs")
INI = os.path.join(FIRMWARE, "tools.ini")
DEFAULTS = {"port": "", "vid": "0x0483", "pid": "0x5740", "serial": "", "baud": "115200", "dtr": "on"}


def settings(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="COM port or pyserial URL (default: find by VID/PID)")
    ap.add_argument("--vid")
    ap.add_argument("--pid")
    ap.add_argument("--serial", help="USB serial number")
    ap.add_argument("--baud")
    ap.add_argument("--dtr", choices=["on", "off"])
    ap.add_argument("--log", default=os.path.join(LOG_DIR, "serial.log"), help="log file (appended)")
    ap.add_argument("--commands", default=os.path.join(LOG_DIR, "commands.txt"), help="command file")
    ap.add_argument("--ini", default=INI, help="settings file")
    args = ap.parse_args(argv)
    ini = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    ini.read(args.ini, encoding="utf-8")
    conf = dict(DEFAULTS)
    if ini.has_section("serial"):
        conf.update({k: v for k, v in ini.items("serial") if k in DEFAULTS})
    for k in DEFAULTS:
        if getattr(args, k) is not None:
            conf[k] = getattr(args, k)
    conf["vid"], conf["pid"], conf["baud"] = int(conf["vid"], 0), int(conf["pid"], 0), int(conf["baud"])
    conf["dtr"] = conf["dtr"].lower() in ("on", "1", "yes", "true")
    return args, conf


def stamp():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


class Bridge:
    def __init__(self, conf, log_path):
        self.conf = conf
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        self.log = open(log_path, "a", encoding="utf-8", buffering=1)
        self.ser = None
        self.commands = queue.Queue()
        self.buf = b""

    def emit(self, text):
        line = "%s %s" % (stamp(), text)
        print(line, flush=True)
        self.log.write(line + "\n")

    def feed(self, data):
        """Bytes from the board -> complete lines into the log."""
        self.buf += data
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            raw = raw.rstrip(b"\r")
            if raw:
                self.emit(raw.decode("utf-8", "replace"))

    # --- command sources -----------------------------------------------------------------------
    def watch_stdin(self):
        try:
            for line in sys.stdin:
                if line.strip():
                    self.commands.put(line.strip())
        except (OSError, ValueError):
            pass  # no console (background run)

    def watch_file(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        open(path, "a").close()
        pos = os.path.getsize(path)  # only lines added from now on
        while True:
            size = os.path.getsize(path)
            if size < pos:
                pos = 0  # file was truncated
            if size > pos:
                with open(path, encoding="utf-8", errors="replace") as f:
                    f.seek(pos)
                    data = f.read()
                    pos = f.tell()
                for line in data.splitlines():
                    if line.strip():
                        self.commands.put(line.strip())
            time.sleep(0.2)

    def drain_commands(self):
        while not self.commands.empty():
            line = self.commands.get()
            if self.ser is None:
                self.emit("--- not connected, dropped command '%s'" % line)
                continue
            self.ser.write(line.encode() + b"\r\n")
            self.emit(">>> " + line)

    # --- port ----------------------------------------------------------------------------------
    def find_port(self):
        if self.conf["port"]:
            return self.conf["port"]
        from serial.tools import list_ports

        for p in list_ports.comports():
            if p.vid == self.conf["vid"] and p.pid == self.conf["pid"]:
                if not self.conf["serial"] or p.serial_number == self.conf["serial"]:
                    return p.device
        return None

    def open(self, port):
        import serial

        s = serial.serial_for_url(port, do_not_open=True, baudrate=self.conf["baud"], timeout=0.05)
        s.dtr = self.conf["dtr"]  # set before open: an adapter with auto-reset must not see a pulse
        s.rts = False
        s.open()
        return s

    def what(self):
        c = self.conf
        if c["port"]:
            return c["port"]
        return "USB %04X:%04X%s" % (c["vid"], c["pid"], " serial " + c["serial"] if c["serial"] else "")

    def run(self, cmd_file, once=False):
        import serial

        threading.Thread(target=self.watch_stdin, daemon=True).start()
        threading.Thread(target=self.watch_file, args=(cmd_file,), daemon=True).start()
        self.emit("--- serial_log started, board: %s, log: %s, commands: %s"
                  % (self.what(), os.path.abspath(self.log.name), os.path.abspath(cmd_file)))
        note = None
        while True:
            port = self.find_port()
            if port is None:
                if note != "absent":
                    self.emit("--- waiting for the board (%s)" % self.what())
                    note = "absent"
                self.drain_commands()
                time.sleep(0.5)
                continue
            try:
                self.ser = self.open(port)
            except (serial.SerialException, OSError) as e:
                if note != "busy":
                    self.emit("--- cannot open %s (%s), retrying" % (port, e))
                    note = "busy"
                time.sleep(0.5)
                continue
            note = None
            self.buf = b""
            self.emit("--- connected to %s" % port)
            try:
                while True:
                    self.drain_commands()
                    data = self.ser.read(4096)
                    if data:
                        self.feed(data)
                    elif once:
                        return
            except (serial.SerialException, OSError):
                self.emit("--- disconnected from %s" % port)
            finally:
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
            time.sleep(0.5)


def main():
    args, conf = settings()
    try:
        import serial  # noqa: F401
    except ImportError:
        sys.exit("serial_log.py needs pyserial: py -3 -m pip install pyserial")
    Bridge(conf, args.log).run(args.commands)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
