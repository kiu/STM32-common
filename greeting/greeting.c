/* STM32-common greeting.c - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
#include "main.h"
#include "common/greeting.h"
#include "build_info.h"
#include <stdio.h>

#if BUILD_RELEASE
#define BUILD_KIND "release"
#elif defined(DEBUG)
#define BUILD_KIND "debug build"
#else
#define BUILD_KIND "dev build"
#endif

/* Marker in flash, read from the image by release.py. Referenced through a volatile pointer in
 * build_info(), so neither -O2 nor --gc-sections drops it. */
#define MARKER_PREFIX "STM32COMMON-BUILD "
static const char build_marker[] = MARKER_PREFIX BUILD_FW_NAME " " BUILD_GIT_REV " (" BUILD_KIND ")";

const char *build_info(void)
{
    const char *volatile marker = build_marker;
    return marker + sizeof MARKER_PREFIX - 1;
}

uint32_t reset_cause(void)
{
    static int read;
    static uint32_t cause;
    if (read)
        return cause;
    read = 1;
#ifdef RCC_FLAG_PORRST
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_PORRST))
        cause |= RESET_POWER;
#endif
#ifdef RCC_FLAG_PWRRST
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_PWRRST))
        cause |= RESET_POWER;
#endif
#ifdef RCC_FLAG_BORRST
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_BORRST))
        cause |= RESET_BOR;
#endif
#ifdef RCC_FLAG_OBLRST
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_OBLRST))
        cause |= RESET_OBL;
#endif
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_PINRST))
        cause |= RESET_PIN;
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_SFTRST))
        cause |= RESET_SOFTWARE;
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_IWDGRST))
        cause |= RESET_IWDG;
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_WWDGRST))
        cause |= RESET_WWDG;
    if (__HAL_RCC_GET_FLAG(RCC_FLAG_LPWRRST))
        cause |= RESET_LOWPOWER;
    __HAL_RCC_CLEAR_RESET_FLAGS();
    return cause;
}

static const char *const cause_names[] = {"POWER", "BOR", "OBL", "PIN", "SOFTWARE", "IWDG", "WWDG", "LOWPOWER"};

__attribute__((weak)) void greeting_project(void)
{
}

void greeting(void)
{
    log_always(LOG_BOOT, "%s REV %s", PROJECT_URL, BOARD_REV);
    log_always(LOG_BOOT, "build %s", build_info());

    char causes[64] = "";
    uint32_t cause = reset_cause();
    int n = 0;
    for (unsigned i = 0; i < sizeof cause_names / sizeof cause_names[0]; i++)
        if (cause & (1u << i))
            n += snprintf(causes + n, sizeof causes - (size_t)n, "%s%s", n ? "+" : "", cause_names[i]);
    if (!n)
        snprintf(causes, sizeof causes, "UNKNOWN");
#if GREETING_USB_SERIAL
    /* USB serial number as the ST USB device library makes it (Get_SerialNum in usbd_desc.c) */
    log_always(LOG_BOOT, "reset %s, uid %08lX%08lX%08lX, usb %08lX%04lX", causes, (unsigned long)HAL_GetUIDw0(),
               (unsigned long)HAL_GetUIDw1(), (unsigned long)HAL_GetUIDw2(),
               (unsigned long)(HAL_GetUIDw0() + HAL_GetUIDw2()), (unsigned long)(HAL_GetUIDw1() >> 16));
#else
    log_always(LOG_BOOT, "reset %s, uid %08lX%08lX%08lX", causes, (unsigned long)HAL_GetUIDw0(),
               (unsigned long)HAL_GetUIDw1(), (unsigned long)HAL_GetUIDw2());
#endif

    uint32_t hz = HAL_RCC_GetSysClockFreq();
    if (hz % 1000000u == 0)
        log_always(LOG_BOOT, "clock %lu MHz", (unsigned long)(hz / 1000000u));
    else
        log_always(LOG_BOOT, "clock %lu.%03lu MHz", (unsigned long)(hz / 1000000u),
                   (unsigned long)(hz / 1000u % 1000u));

    greeting_project();
}

#if LOG_OUT_SWO
/* a debugger switched tracing on: repeat the greeting for the new reader */
void log_swo_connected(void)
{
    greeting();
}
#endif

#if LOG_OUT_CDC
/* a host opened the USB port: repeat the greeting for the new reader */
void log_cdc_connected(void)
{
    greeting();
}
#endif
