#!/bin/bash
# Host tests with the PC's gcc (WSL): log line format, RTC switch, build/run level; greeting;
# CDC and SWO outputs with the greeting repeat.
#   wsl -e bash -lc "cd /mnt/c/.../STM32-common && bash tests/host/run.sh"
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/common"
cp "$repo"/log/*.h "$repo"/greeting/*.h "$work/common/"

build_info() { # release flag
    printf '#define BUILD_FW_NAME "fw-20261128-1410"\n#define BUILD_GIT_REV "b829dfb-dirty"\n#define BUILD_RELEASE %s\n' "$1" >"$work/build_info.h"
}

for opt in -O0 -O2; do
    base="-std=c11 -Wall -Wextra -Werror $opt -I$here -I$work"

    for variant in BASE TEST_RTC TEST_BUILD_INFO; do
        flags="$base -D$variant"
        gcc $flags -c "$here/test_log.c" -o "$work/test.o"
        gcc $flags -c "$repo/log/log.c" -o "$work/log.o"
        gcc "$work/test.o" "$work/log.o" -o "$work/test"
        "$work/test"
        if [ "$variant" = TEST_BUILD_INFO ] && strings "$work/test.o" | grep -q only-in-debug; then
            echo "FAIL $opt: debug format string still in the object"
            exit 1
        fi
        echo "ok log $opt $variant"
    done

    for variant in "BASE 0" "TEST_USB 0" "DEBUG 0" "TEST_KIND_RELEASE 1"; do
        set -- $variant
        build_info "$2"
        flags="$base -D$1"
        gcc $flags -c "$here/test_greeting.c" -o "$work/test.o"
        gcc $flags -c "$repo/log/log.c" -o "$work/log.o"
        gcc $flags -c "$repo/greeting/greeting.c" -o "$work/greeting.o"
        gcc "$work/test.o" "$work/log.o" "$work/greeting.o" -o "$work/test"
        "$work/test"
        echo "ok greeting $opt $1"
    done

    build_info 0
    flags="$base -DTEST_CDC"
    gcc $flags -c "$here/test_cdc.c" -o "$work/test.o"
    for f in log/log log/out_cdc greeting/greeting; do
        gcc $flags -c "$repo/$f.c" -o "$work/$(basename $f).o"
    done
    gcc "$work/test.o" "$work/log.o" "$work/out_cdc.o" "$work/greeting.o" -o "$work/test"
    "$work/test"
    echo "ok cdc $opt"

    for variant in TEST_SWO TEST_SWO_AT_BOOT; do
        flags="$base -DTEST_SWO -D$variant"
        gcc $flags -c "$here/test_swo.c" -o "$work/test.o"
        for f in log/log log/out_swo greeting/greeting; do
            gcc $flags -c "$repo/$f.c" -o "$work/$(basename $f).o"
        done
        gcc "$work/test.o" "$work/log.o" "$work/out_swo.o" "$work/greeting.o" -o "$work/test"
        "$work/test"
        echo "ok swo $opt $variant"
    done
done
