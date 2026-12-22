# STM32-common spec

What every STM32 firmware using STM32-common writes on its log and how it names its builds. This file
always describes the current state; what changed when is in CHANGELOG.md. The modules in this repo implement it; a project that has its own
implementation follows the same format.

## 1. Log line

```
[0000 000012.4] INFO   STATE Switched from OFF to RAMP_UP
[261128 141057.3] WARN   ADC   overrun, 3 samples lost
[0000 000013.0] DEBUG        raw=0x1234
```

`[<time>] <level> <category> <payload>\r\n`, fields separated by one space.

### Time

- **Uptime** `DDDD HHMMSS.S`: days (4 digits, zero-padded), hours, minutes, seconds, tenths.
  Days are not capped: after 9999 days (27 years) the field simply gets wider.
- **RTC** `YYMMDD HHMMSS.S`: only on boards with an RTC, and only while the RTC is set.
- The two formats differ in length, so a parser always knows which one a line uses. A log may
  contain both: a board with an RTC logs uptime until the clock is set, then writes
  `INFO RTC set` and switches to RTC time. If the RTC loses its time, `WARN RTC lost` and back
  to uptime. The project reads the RTC (`log_rtc_read()`, set or not, and the time); the module
  does the rest.
- Tenths are cut off, not rounded.
- Uptime comes from a 64-bit millisecond counter that never wraps: the module replaces the HAL's
  weak `HAL_IncTick()` and counts next to `uwTick`; reads happen with interrupts off (a 64-bit
  read is two loads).

### Level

`DEBUG`, `INFO`, `WARN`, `ERROR`, `ALWAYS`, left-aligned, padded to 6 characters.

Two thresholds:

- **Build level** `LOG_LEVEL_BUILD` (in `stm32common_config.h`, default `DEBUG`): calls below it
  compile to nothing, format strings included, so they cost no flash (small parts like the C011).
- **Run level**: lines below it are dropped at run time. Set with `log_set_level()`, starts at
  the build level, can never go below it. A project may make it settable over its console.
- `ALWAYS` can't be compiled out or filtered. The greeting uses it.

### Category

- The project lists its categories once, in `stm32common_config.h`:
  ```c
  #define LOG_CATEGORIES X(STATE) X(ADC) X(USB)
  ```
  This gives an enum (`LOG_STATE`, `LOG_ADC`, ...): a misspelled category is a compile error.
- Names are upper case.
- The column width is the longest name in the list, computed at compile time. Names are
  left-aligned and padded to that width.
- Built-in: `LOG_BOOT` (`BOOT`, used by the greeting, always counts toward the width, so the
  minimum width is 4), `LOG_RTC` (only on boards with an RTC) and `LOG_NONE` (blank, padded).

### Payload

- The caller writes no line end; the module adds `\r\n`.
- Maximum line length `LOG_LINE_MAX` (default 120, line end included). Longer lines are cut off;
  the line end is kept.

### API

```c
log_debug(LOG_ADC, "raw=0x%04x", raw);
log_info(LOG_STATE, "Switched from %s to %s", a, b);
log_warn(LOG_NONE, "...");
log_error(...);
log_always(...);
log_set_level(LOG_LEVEL_WARN);  /* run level */
log_poll();                     /* in the main loop: sends pending USB CDC output */
log_flush(timeout_ms);          /* before a software reset */
uptime_ms();                    /* 64 bit, never wraps */
```

- From the main loop, not from interrupts (the UART output is a blocking HAL call).
  Exception: fault and error handlers (HardFault, `Error_Handler`), where the main loop no longer
  runs, may log with interrupts disabled. The module never enables interrupts (`uptime_ms()`
  restores PRIMASK). SWO and UART lines go out there; USB CDC lines are only queued, because
  sending needs the USB interrupt.
- `log_poll()` belongs in every main loop, also without CDC (then it does nothing), so adding CDC
  later needs no code change.
- Before a software reset (`update`, factory reset): `log_flush(...)` and then about 200 ms
  delay; otherwise the last line never reaches the PC over USB CDC.
- Settings in the project's `stm32common_config.h`; `stm32common_config.example.h` lists them
  all with their defaults.

### Outputs

The project compiles in one or more (`LOG_OUT_UART`, `LOG_OUT_SWO`, `LOG_OUT_CDC`):

- **UART** (`out_uart.c`): blocking write on `LOG_UART_HANDLE` (e.g. `huart1`). For parts without
  SWO (Cortex-M0/M0+, e.g. STM32C0).
- **SWO** (`out_swo.c`): ITM port 0, only while a debugger has enabled tracing. When tracing goes
  from off to on, the greeting is repeated `LOG_SWO_ATTACH_DELAY_MS` (500) later (greeting.c hooks
  `log_swo_connected()`), so attaching to a running board shows it. Tracing is off after power-up
  and after a programmer disconnect, but stays on after a recording ends: a second recording
  without a reset in between gets no repeat.
- **USB CDC** (`out_cdc.c`, ST USB device library):
  - Lines go into a ring buffer (`LOG_CDC_RING`, default 2048 bytes) only while the host has DTR
    set (a program has the port open), otherwise they are discarded. A line that doesn't fit is
    dropped whole and counted (`log_cdc_dropped()`). `log_poll()` sends the buffer in transfers of
    up to `LOG_CDC_PACKET` (512) bytes.
  - When a host opens the port, the greeting is repeated (greeting.c hooks `log_cdc_connected()`),
    so nothing important is lost before the PC connects.
  - Command lines from the host: `log_cdc_get_line(buf, size)` in the main loop.
  - Two hooks in the CubeMX file `usbd_cdc_if.c` (USER CODE sections, kept by regeneration):
    `log_cdc_set_dtr(...)` in `CDC_Control_FS` (`CDC_SET_CONTROL_LINE_STATE`) and
    `log_cdc_rx(Buf, *Len)` in `CDC_Receive_FS`; the exact lines are in `log.h`.
  - A high-speed device: `LOG_CDC_DEVICE hUsbDeviceHS`, `LOG_CDC_TRANSMIT CDC_Transmit_HS`.
  - Not part of the standard: binary streams on the same port (e.g. audio).

## 2. Greeting

Written at start-up, all lines at level `ALWAYS`, category `BOOT`, in this order:

```
[0000 000000.0] ALWAYS BOOT  https://example.org/my-board REV A
[0000 000000.0] ALWAYS BOOT  build fw-20261128-1410 b829dfb-dirty (dev build)
[0000 000000.0] ALWAYS BOOT  reset POWER+PIN, uid 00112233445566778899AABB, usb 88AACCEE4455
[0000 000000.0] ALWAYS BOOT  clock 48 MHz
[0000 000000.0] ALWAYS BOOT  <project lines>
```

1. `<PROJECT_URL> REV <BOARD_REV>`.
   - `PROJECT_URL` is the project's URL, set explicitly in `stm32common_config.h`. It is not
     taken from the CubeIDE project name, which is often shorter than the repo's name.
   - `BOARD_REV` is set at compile time (`"A"`). Detecting the revision on the board (resistor
     straps) only when one firmware must run on several revisions.
2. `build <fw-name> <hash>[-dirty] (<kind>)`, see section 3.
3. `reset <cause>, uid <MCU unique ID, 24 hex digits>[, usb <USB serial number>]`.
   - Causes, in this order: `POWER`, `BOR`, `OBL` (option byte load), `PIN`, `SOFTWARE`, `IWDG`,
     `WWDG`, `LOWPOWER`; several flags joined with `+` (`POWER+PIN`); `UNKNOWN` when none is set.
     These are the raw RCC flags: an internal reset also pulls NRST, so a software reset shows
     `PIN+SOFTWARE`. Not every family has every flag (C0 has `POWER`, no `BOR`).
   - The flags are read and cleared at the first `reset_cause()` call (the first greeting); a
     repeated greeting shows the same cause. The project uses `reset_cause()` too (bits
     `RESET_POWER` ...) instead of reading the RCC itself.
   - `uid`: the three UID words, word 0 first.
   - `usb` only with `GREETING_USB_SERIAL 1`: the serial number Windows shows in
     `USB\VID_xxxx&PID_xxxx\<serial>`, computed as the ST USB device library does (`Get_SerialNum`
     in `usbd_desc.c`). Together with the UID it tells several boards apart.
4. `clock <SYSCLK> MHz`, with three decimals when not a whole number (`clock 16.384 MHz`).
5. Project lines: the project overrides the weak `greeting_project()` and writes them with
   `log_always(LOG_BOOT, ...)`, e.g. state, settings, peripherals found.

API (`greeting/greeting.h`):

```c
greeting();         /* after the CubeMX init; again whenever it should be repeated */
reset_cause();      /* RESET_POWER | RESET_PIN ... */
build_info();       /* "fw-20261128-1410 b829dfb-dirty (dev build)" */
```

## 3. Build name, git hash, release

### What a build carries

- **fw-name** `fw-YYYYMMDD-HHMM`: the build time (PC local time). It is also the release name.
- **hash**: short git hash (7 digits) of the commit the build was made from, `-dirty` when
  `firmware/` has uncommitted changes, `nogit` without git.
- **kind**: `release` (made by `release.py`), `dev build` (any other Release build),
  `debug build` (Debug configuration, `DEBUG` define).

### How it gets into the image

- `firmware/tools/git_version.py` runs as a CubeIDE pre-build step (Debug and Release, set in
  the project properties, C/C++ Build → Settings → Build Steps):
  `py -3 ../../tools/git_version.py ../Core/Inc/build_info.h`.
  It writes `build_info.h` (git-ignored) with `BUILD_FW_NAME`, `BUILD_GIT_REV` and
  `BUILD_RELEASE`, and only rewrites it when the content changes. Every build is
  current. Only `greeting.c` includes it, so only that file recompiles.
- The dirty check covers the folder above `tools/` (`firmware/`) only, untracked files included (a
  KiCad change does not make the firmware dirty), and ignores `.settings/language.settings.xml`,
  which the headless build rewrites on its own.
- The release flag is the environment variable `STM32COMMON_RELEASE=1`, set by `release.py` for
  the headless build. A release from a dirty tree, or without git, stops the build.
  The pre-build step sees it; `.cproject` stays unchanged.
- The kind: `release` from `BUILD_RELEASE`, otherwise `debug build` with the `DEBUG` define,
  otherwise `dev build`.
- A marker string in flash, `STM32COMMON-BUILD <fw-name> <hash> (<kind>)` (the rest is exactly
  the greeting's build line), read through a `volatile` pointer so `-O2` and `--gc-sections` keep
  it. `release.py` reads the name from the image.

### Release

`firmware/tools/release.py -m "<changelog line>" [--apply | --commit]` (plan only without a flag):

1. The firmware folder is clean (`release.py` refuses otherwise).
2. One clean headless Release build with `STM32COMMON_RELEASE=1`, 0 errors and 0 warnings. The
   image must say `(release)` and carry the hash of the current commit C.
3. `firmware/releases/<fw-name>/` gets `<name>-<fw-name>.elf` and `.hex`; with a UF2 bootloader
   `-app.hex`, `-full.hex` (bootloader + app) and `.uf2` instead of the `.hex`; plus
   `SHA256SUMS.txt`. A short entry goes on top of `firmware/releases/CHANGELOG.md`.
4. With `--commit`: one commit R with these files, annotated tag `<fw-name>` on R. Never pushed.

The image cannot contain the hash of R (R contains the image). It contains the hash of C, the
source it was built from, which is R's parent.

## 4. PC tools: log bridge, flashing, SWO

### Log bridge (serial_log.py)

`firmware/tools/serial_log.py` owns the board's serial port and appends every line to
`firmware/logs/serial.log` (git-ignored) with the PC time in front:

```
2026-11-28 17:21:03.123 [0000 000012.4] INFO   STATE Switched from OFF to RAMP_UP
2026-11-28 17:21:05.000 >>> help
2026-11-28 17:21:09.402 --- disconnected from COM7
```

- `>>>` is a command the bridge sent, `---` a message of the bridge itself.
- Commands: a line appended to `firmware/logs/commands.txt`, or typed into its window.
- Finds the board by USB VID/PID (default ST virtual COM port `0483:5740`), optionally its USB
  serial number, or uses a fixed port; reconnects after resets and unplugging.
- `dtr = off` for USB-serial adapters with an auto-reset circuit (CH340 ...): DTR and RTS are
  set before the port opens, so connecting doesn't reset the board. Native USB CDC needs `on`.
- Settings in `firmware/tools.ini` `[serial]`, see the tool's help.

### Flashing and SWO log (flash.py)

`firmware/tools/flash.py` programs the board over SWD (ST-Link, STM32CubeProgrammer CLI) and
records the SWO log:

```
py -3 firmware/tools/flash.py               plan: image, probe, target, checks (changes nothing)
py -3 firmware/tools/flash.py --apply       [backup], program + verify + reset, [check protected]
py -3 firmware/tools/flash.py --swo 30      alone: SWO log for 30 s from the running board -> firmware/logs/swo-<time>.log
py -3 firmware/tools/flash.py --apply --swo 30    program, [check protected], then reset with the recording running
```

- Image: the Release `.elf` by default, or `file` in `[flash]`, or `--file` (e.g. a released
  `.hex`: after a release, flash exactly the released file). Shows the image's build line from
  the build marker.
- `device_id` in `[flash]` refuses other targets; `swo_mhz` (core clock) is needed for `--swo`.
- The SWO log file holds the firmware's lines only (no PC time: SWO has no reconnects to mark).
  The firmware sends only while tracing is on. `--apply --swo N` programs without a reset, checks
  the protected ranges, then starts the recording under reset (`mode=UR -startswv`), so the core
  runs only once tracing is set up: the whole boot log is there, greeting included. `--swo N`
  alone attaches without a reset; the greeting repeat (section 1, SWO) shows the greeting, RESET
  on the board shows all boot lines.

#### Data in flash: protection, backup, restore

For projects that keep data in flash that must survive a new firmware (records,
keys, calibration). Off by default; a project turns it on in `tools.ini`, not by a command-line option, so
it can't be forgotten.

- **`protect = START-END[, ...]`** (end exclusive): before programming, flash.py reads the
  image's address ranges (ELF load segments or HEX records), grows them to whole erase pages
  (`page_size`, default 2 KB; on the F4 the "pages" are sectors of up to 128 KB) and refuses if
  they touch a protected range. `--overwrite-protected` allows it on purpose. The plan shows the
  image ranges, the pages they erase and the result.
- **`backup = required`**, or automatically with `protect`: every write (`--apply`, also
  `--restore --apply`) first reads the whole flash into `firmware/backups/<uid>-<time>.bin`.
  If the backup fails, nothing is written. `--backup` takes one backup on demand.
- **Check afterwards:** the protected ranges are read again and compared with the backup. A
  change without `--overwrite-protected` fails loudly with the backup file and the restore
  command.
- **Restore:** `--restore <backup.bin> [--range START-END]` writes a backup, or one range of it
  (whole pages only), back and compares the result; plan without `--apply`. Writing into a
  protected range needs `--overwrite-protected` here too.
- **Backups may hold secrets:** flash.py refuses to write one unless git ignores
  `firmware/backups/`.
- **Never a mass erase:** flash.py has no erase command at all; its CLI wrapper refuses one.

## 5. Files in a project

| What | Where in the project |
|---|---|
| C modules | `firmware/<Proj>/Core/Src/common/`, headers in `Core/Inc/common/` (`#include "common/log.h"`); CubeIDE compiles `Core/Src` subfolders without `.cproject` changes |
| Project settings | `firmware/<Proj>/Core/Inc/stm32common_config.h` (project URL, board revision, categories, outputs) |
| PC tools | `firmware/tools/` (`git_version.py`, `release.py`, `bin2uf2.py`, `serial_log.py`, `flash.py`) |
| Tool settings | `firmware/tools.ini` (`[serial]`, `[release]`, `[flash]`; the project's own, never copied) |
| Generated | `firmware/<Proj>/Core/Inc/build_info.h`, `firmware/logs/`: git-ignored |

Which files go together:

| File | Needs |
|---|---|
| `log/log.c` | `log/log.h`, at least one output (`out_uart.c`, `out_swo.c`, `out_cdc.c`) from the same release (`log_poll()` calls into them) |
| `greeting/greeting.c` | `greeting/greeting.h`, the log module, `tools/git_version.py` as pre-build step (`build_info.h`) |
| `tools/release.py` | `tools/bin2uf2.py`, `tools/git_version.py` (also without a bootloader), the greeting in the firmware (build marker) |
| `tools/serial_log.py`, `tools/git_version.py`, `tools/bin2uf2.py`, `tools/flash.py` | nothing else (serial_log.py: pyserial; flash.py: STM32CubeProgrammer) |

In this repo a file's first line names only the file. Copying it into a project adds the version
(git tag `YYYYMMDD-HHMM`), the commit it came from and the repo URL, so a reader of the project
finds the source:

```c
/* STM32-common log.c - change it in STM32-common, not here */      in this repo
/* STM32-common 20261222-1200 (1a2b3c4) log.c - https://github.com/kiu/STM32-common - change it there, not here */
                                                                     in a project
```

The second line names the license (`SPDX-License-Identifier: MIT`) and is copied along.

Copies stamped before the URL existed (`... - change it in STM32-common, not here`) are still
recognized; `update` gives them the new line.

`stm32common.py add` / `update` write that line. A project copy changed on the spot gets
` - modified locally` right after `not here` (`... not here - modified locally */`).
