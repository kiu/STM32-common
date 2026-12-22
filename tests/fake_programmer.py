"""Stand-in for STM32_Programmer_CLI in tests/test_flash.py, with a simulated 128 KB flash in
the file named by env FAKE_FLASH (2 KB pages, erased = 0xFF). Behaviour from env FAKE_CLI:
ok (default), nolink, notarget, verifyfail, clobber (programming also wipes the last page),
noread (-u fails), swo_silent, swo_dies. With env FAKE_CALLS, each call's arguments are appended
to that file, one line per call."""
import os
import sys
import time

BASE, SIZE, PAGE = 0x08000000, 128 * 1024, 2048
mode = os.environ.get("FAKE_CLI", "ok")
mem_path = os.environ.get("FAKE_FLASH")
args = sys.argv[1:]
if os.environ.get("FAKE_CALLS"):
    with open(os.environ["FAKE_CALLS"], "a") as f:
        f.write(" ".join(a for a in args if not os.path.isabs(a)) + "\n")


def load():
    if mem_path and os.path.exists(mem_path):
        return bytearray(open(mem_path, "rb").read())
    return bytearray(b"\xff" * SIZE)


def save(mem):
    if mem_path:
        open(mem_path, "wb").write(bytes(mem))


def write(mem, addr, data):
    first, last = (addr - BASE) // PAGE, (addr - BASE + len(data) - 1) // PAGE
    for p in range(first, last + 1):  # erase whole pages, like the real chip
        mem[p * PAGE:(p + 1) * PAGE] = b"\xff" * PAGE
    mem[addr - BASE:addr - BASE + len(data)] = data


def hex_records(text):
    base = 0
    for line in text.split():
        b = bytes.fromhex(line[1:])
        n, a, typ = b[0], b[1] << 8 | b[2], b[3]
        if typ == 4:
            base = int.from_bytes(b[4:6], "big") << 16
        elif typ == 0:
            yield base + a, b[4:4 + n]


print("      STM32CubeProgrammer v2.21.0 (fake)")
if "-e" in args:
    print("MASS ERASE")  # flash.py must never get here
    sys.exit(9)
if mode == "nolink":
    print("Error: No ST-LINK detected!  DEV_CONNECT_ERR")
    sys.exit(1)
if mode == "notarget":
    print("Error: No STM32 target found!")
    sys.exit(1)
print("ST-LINK SN  : 123\nVoltage     : 3.25V\nDevice ID   : 0x468\nDevice name : STM32G431/G441\n"
      "Flash size  : 128 KBytes")
mem = load()
if "-u" in args:
    i = args.index("-u")
    addr, size, path = int(args[i + 1], 16), int(args[i + 2]), args[i + 3]
    if mode == "noread":
        print("Error: failed to read memory")
        sys.exit(1)
    open(path, "wb").write(bytes(mem[addr - BASE:addr - BASE + size]))
    print("Upload operation achieved successfully")
elif "-r32" in args:
    i = args.index("-r32")
    print("%s : 00112233 44556677 8899AABB" % args[i + 1].upper().replace("0X", "0x"))
elif "-w" in args:
    i = args.index("-w")
    path = args[i + 1]
    if mode == "verifyfail":
        print("Error: Download verification failed")
        sys.exit(1)
    if path.lower().endswith(".hex"):
        recs = list(hex_records(open(path).read()))
        pages = sorted({(a - BASE) // PAGE for a, d in recs})
        for p in pages:
            mem[p * PAGE:(p + 1) * PAGE] = b"\xff" * PAGE
        for a, d in recs:
            mem[a - BASE:a - BASE + len(d)] = d
    elif path.lower().endswith(".bin"):
        write(mem, int(args[i + 2], 16), open(path, "rb").read())
    if mode == "clobber":
        mem[SIZE - PAGE:] = b"\x00" * PAGE
    save(mem)
    print("Download verified successfully")
elif "-startswv" in args:
    log = args[-1]
    if not log.endswith(".log"):
        sys.exit(2)  # the real CLI writes no log file then
    sys.stdout.flush()
    if mode == "swo_dies":
        with open(log, "w") as f:
            f.write("SWV Reception Started\n")
        time.sleep(0.5)
        sys.exit(1)
    with open(log, "w", buffering=1) as f:
        f.write("SWV header line\nSWV Reception Started\n")
        if mode != "swo_silent":
            f.write("[0000 000000.0] ALWAYS BOOT   https://example.org/board REV A\n")
            time.sleep(0.6)
            f.write("[0000 000001.0] INFO   STATE  Switched from BOOT to RUN\n")
    time.sleep(60)  # runs until killed, like the real one
