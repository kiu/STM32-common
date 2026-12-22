/* STM32-common greeting.h - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
/* Greeting (boot banner) as in STM32-common SPEC.md section 2, all lines ALWAYS / BOOT:
 *   https://example.org/my-board REV A
 *   build fw-20261128-1410 b829dfb-dirty (dev build)
 *   reset POWER+PIN, uid 00112233445566778899AABB[, usb 88AACCEE4455]
 *   clock 48 MHz
 *   <greeting_project() lines>
 * Needs the log module and build_info.h from tools/git_version.py (pre-build step). */
#ifndef COMMON_GREETING_H
#define COMMON_GREETING_H

#include <stdint.h>
#include "common/log.h"

#ifndef PROJECT_URL
#error "set PROJECT_URL (e.g. \"https://github.com/<user>/<repo>\") in stm32common_config.h"
#endif
#ifndef BOARD_REV
#error "set BOARD_REV (e.g. \"A\") in stm32common_config.h"
#endif
#ifndef GREETING_USB_SERIAL
#define GREETING_USB_SERIAL 0
#endif

/* Writes the greeting. Call once after the CubeMX init; again whenever it should be repeated. */
void greeting(void);

/* Project lines at the end of the greeting: override this (weak, empty by default) and write
 * them with log_always(LOG_BOOT, ...). */
void greeting_project(void);

/* Reset cause, read and cleared from the RCC at the first call (greeting() calls it), the same
 * value afterwards. */
#define RESET_POWER (1u << 0)
#define RESET_BOR (1u << 1)
#define RESET_OBL (1u << 2)
#define RESET_PIN (1u << 3)
#define RESET_SOFTWARE (1u << 4)
#define RESET_IWDG (1u << 5)
#define RESET_WWDG (1u << 6)
#define RESET_LOWPOWER (1u << 7)
uint32_t reset_cause(void);

/* "fw-20261128-1410 b829dfb-dirty (dev build)", as in the greeting and the marker in flash */
const char *build_info(void);

#endif
