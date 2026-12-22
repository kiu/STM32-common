"""STM32-common bin2uf2.py - change it in STM32-common, not here
SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu

Firmware image -> UF2 for a UF2 bootloader (tinyuf2). Also used by release.py.

    py -3 bin2uf2.py <app.elf|app.bin> [out.uf2] [--address 0x08010000] [--family 0x57755A57]

Address and family default to app_address / uf2_family in firmware/tools.ini [release].
UF2 format (https://github.com/microsoft/uf2): 512-byte blocks, each with 256 bytes of payload
and its flash address; flag 0x2000 = family ID present (STM32F4 = 0x57755A57).
"""
import argparse
import configparser
import glob
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
INI = os.path.join(os.path.dirname(HERE), "tools.ini")
def find_cubeide():
    """STM32CubeIDE folder: env STM32COMMON_CUBEIDE, else the newest C:\\ST\\STM32CubeIDE_<version>."""
    if os.environ.get("STM32COMMON_CUBEIDE"):
        return os.environ["STM32COMMON_CUBEIDE"]

    def version(path):
        v = os.path.basename(os.path.dirname(path)).split("_", 1)[-1]
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))

    found = glob.glob(r"C:\ST\STM32CubeIDE_*\STM32CubeIDE")
    return max(found, key=version) if found else r"C:\ST\STM32CubeIDE\STM32CubeIDE"


CUBEIDE = find_cubeide()
PAYLOAD = 256
MAGIC0, MAGIC1, MAGIC_END = 0x0A324655, 0x9E5D5157, 0x0AB16F30
FLAG_FAMILY = 0x00002000


def to_uf2(data, addr, family):
    n = (len(data) + PAYLOAD - 1) // PAYLOAD
    out = bytearray()
    for i in range(n):
        chunk = data[i * PAYLOAD:(i + 1) * PAYLOAD].ljust(PAYLOAD, b"\x00")
        hdr = struct.pack("<8I", MAGIC0, MAGIC1, FLAG_FAMILY, addr + i * PAYLOAD, PAYLOAD, i, n, family)
        block = hdr + chunk + b"\x00" * (512 - 32 - PAYLOAD - 4) + struct.pack("<I", MAGIC_END)
        assert len(block) == 512
        out += block
    return bytes(out)


def objcopy(cubeide=CUBEIDE):
    """arm-none-eabi-objcopy: from PATH, else from STM32CubeIDE's toolchain."""
    found = shutil.which("arm-none-eabi-objcopy")
    if found:
        return found
    hits = glob.glob(os.path.join(cubeide, "plugins", "*gnu-tools-for-stm32*", "tools", "bin",
                                  "arm-none-eabi-objcopy.exe"))
    if not hits:
        sys.exit("arm-none-eabi-objcopy not found (PATH or %s)" % cubeide)
    return sorted(hits)[-1]


def elf_to_bin(elf, cubeide=CUBEIDE):
    with tempfile.TemporaryDirectory() as tmp:
        binf = os.path.join(tmp, "app.bin")
        subprocess.run([objcopy(cubeide), "-O", "binary", elf, binf], check=True)
        with open(binf, "rb") as f:
            return f.read()


def main():
    ini = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    ini.read(INI, encoding="utf-8")
    rel = ini["release"] if ini.has_section("release") else {}
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--address", default=rel.get("app_address"))
    ap.add_argument("--family", default=rel.get("uf2_family"))
    args = ap.parse_args()
    if not args.address or not args.family:
        sys.exit("bin2uf2.py: --address and --family needed (or app_address / uf2_family in %s)" % INI)
    addr, family = int(args.address, 0), int(args.family, 0)
    dst = args.dst or os.path.splitext(args.src)[0] + ".uf2"
    if args.src.lower().endswith(".elf"):
        data = elf_to_bin(args.src)
    else:
        with open(args.src, "rb") as f:
            data = f.read()
    with open(dst, "wb") as f:
        f.write(to_uf2(data, addr, family))
    print("%s: %d bytes at 0x%08X, %d blocks" % (dst, len(data), addr, (len(data) + PAYLOAD - 1) // PAYLOAD))


if __name__ == "__main__":
    main()
