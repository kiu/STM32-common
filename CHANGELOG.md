# Changelog

Versions are named by date (`YYYYMMDD-HHMM`, git tag on the release commit).

## 20261222-0124

First public version.

- `SPEC.md`: log line, greeting, build name and release, PC tools, files in a project.
- Log module `log/`: line format, category list with the column width computed at compile time,
  build and run level, 64-bit uptime or RTC time; outputs UART, SWO and USB CDC. The greeting is
  repeated when a host opens the USB port or a debugger switches SWO on.
- Greeting `greeting/`: project URL and revision, build name and git hash, reset cause, UID,
  optional USB serial, clock, project lines.
- `tools/git_version.py`: pre-build step writing `build_info.h`.
- `tools/release.py`, `tools/bin2uf2.py`: release from a clean tree, optional UF2 bootloader.
- `tools/serial_log.py`: serial port log bridge with commands and reconnects.
- `tools/flash.py`: programming over SWD, SWO log from the first boot line, protected flash
  ranges, backup and restore.
- `stm32common.py`: `check`, `add` and `update` copies in projects.
- License: MIT.
