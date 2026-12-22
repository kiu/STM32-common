# STM32-common

Shared conventions and code for STM32 firmware: log format, greeting (boot banner), build names,
release procedure, PC tools for flashing and logging. One place to define them, so several projects
stay alike.

- [SPEC.md](SPEC.md) – the standard itself.
- [CHANGELOG.md](CHANGELOG.md) – what changed in each version.

## Layout

```
SPEC.md          the standard, one section per module
log/             log.c/.h, out_uart.c, out_swo.c, out_cdc.c
greeting/        greeting.c/.h (build info, reset cause, UID)
tools/           git_version.py, release.py, bin2uf2.py, serial_log.py, flash.py (copied into projects)
stm32common.py   check / add / update, stays in this repo
stm32common_config.example.h   all firmware settings with their defaults
tools.example.ini              all tool settings (firmware/tools.ini in a project)
tests/host/      PC tests of log, CDC and greeting output (run.sh, gcc)
tests/test_*.py  the Python tools, git ones in throw-away repos
```

- Code is split into modules because projects copy per module (a board without USB needs no
  `out_cdc.c`).
- The spec stays one file; a section moves to `<module>/README.md` only once it gets too large
  to read along with the rest.
- One version for the whole repo, named by date like the firmware (`YYYYMMDD-HHMM`, the time of
  the release commit), kept in two places only: the git tag and its CHANGELOG entry. SPEC.md
  and the files here carry no version; a file gets it (with the commit) when it is copied into a
  project.

## Requirements

- STM32 project made with STM32CubeMX / STM32CubeIDE and the ST HAL (USB CDC output: the ST USB
  device library).
- Python 3 for the tools (`serial_log.py` also needs pyserial: `py -3 -m pip install pyserial`;
  `flash.py` needs STM32CubeProgrammer and an ST-Link).
- `release.py`: Windows with STM32CubeIDE (headless build with `stm32cubeidec.exe`; the newest
  `C:\ST\STM32CubeIDE_*` is found by itself, otherwise set `cubeide` in `tools.ini` or the
  environment variable `STM32COMMON_CUBEIDE`).
- Tests: gcc on Linux or WSL for `tests/host/run.sh`.

## Project layout

The tools expect this layout in a project (STM32CubeMX with "Generate under root"):

```
firmware/
  <Proj>/                 CubeIDE project (.cproject, Core/, Drivers/)
    Core/Inc/stm32common_config.h      the project's settings
    Core/Inc/common/, Core/Src/common/ copied C modules
  tools/                  copied PC tools
  tools.ini               the project's tool settings
  releases/, logs/        written by release.py and serial_log.py
```

The CubeIDE pre-build step (Debug and Release) is
`py -3 ../../tools/git_version.py ../Core/Inc/build_info.h`. Details: SPEC.md section 5.

## Status

Tested on the PC and on real boards: an STM32C011 (log over UART through a CH340 adapter) and an
STM32G431 (log over SWO).

| Part | PC tests | On hardware |
|---|---|---|
| Log module, UART output | yes | STM32C011 |
| SWO output, greeting repeat on attach | yes | STM32G431 |
| USB CDC output | yes; compiled for STM32F401 with the ST USB stack | not yet |
| Greeting, `git_version.py` | yes | STM32C011, STM32G431 |
| `serial_log.py` | yes, over a loopback port | STM32C011 with CH340, reconnects across resets |
| `flash.py` | yes, against a fake programmer CLI with simulated flash | STM32G431: programming, SWO log from reset, backup, protect check, restore |
| `release.py`, `bin2uf2.py` | pieces (HEX, UF2, changelog) | full release of a real project without bootloader; with a UF2 bootloader not yet |
| `stm32common.py` | yes, in throw-away repos | (used on real projects) |

Run the tests from the repo folder:

```
bash tests/host/run.sh            (Linux, or on Windows: wsl -e bash -lc "bash tests/host/run.sh")
py -3 tests/test_git_version.py   (and the other tests/test_*.py)
```

## How projects use it

- Projects **copy** the files they need; they don't link to this repo. CubeIDE's headless build
  wants the sources inside the project, every release stays reproducible from its own commit,
  and finished projects don't change behind their back.
- Every copied file names its STM32-common version, commit and this repo's URL in its first line
  (see SPEC.md section 5).
- `stm32common.py` does the copying (`<project>` = the CubeIDE project folder, `firmware/<Proj>`):

  ```
  py -3 stm32common.py check                       all projects under --root (any folder layout)
  py -3 stm32common.py check <project>             one project
  py -3 stm32common.py add <project> log/log.c ... copy new files
  py -3 stm32common.py update <project>            bring the copies up to the current release
  ```

  `check` shows each copy's version and state: `ok`, `outdated`, `modified locally`,
  `changed without note`, `unknown commit`. `add` and `update` show their plan; `--apply` does
  it and checks the result. They copy the committed state of the tagged release (`--untagged`
  allows an untagged HEAD) and never overwrite a copy with local changes.
- Project-specific settings live in the project's `stm32common_config.h` and `tools.ini`, never
  in the copied files.

## Changing the standard

- **Copied files are not changed in a project.** A warning, compile error or bug in one of them,
  or something the standard is missing, is fixed here: open an issue with the compiler output,
  the toolchain version, the MCU and the project's `stm32common_config.h`. Then the project
  updates.
- If a project is blocked meanwhile, a local fix is fine, but the file's first line gets
  `modified locally`, so `check` and readers see it, and the fix comes back here.
- Changes are made general, not one board's special case; every change gets a CHANGELOG entry
  and goes out with the next tagged release.

## License

MIT, see [LICENSE](LICENSE). Every copied file names the license in its second line.
