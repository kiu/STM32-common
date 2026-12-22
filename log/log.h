/* STM32-common log.h - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
/* Log lines as in STM32-common SPEC.md section 1:
 *   [0000 000012.4] INFO   STATE Switched from OFF to RAMP_UP
 * Settings come from the project's stm32common_config.h. Call from the main loop, not from
 * interrupts (the UART output is a blocking HAL call). */
#ifndef COMMON_LOG_H
#define COMMON_LOG_H

#include <stdint.h>
#include "stm32common_config.h"

#define LOG_LEVEL_DEBUG 0
#define LOG_LEVEL_INFO 1
#define LOG_LEVEL_WARN 2
#define LOG_LEVEL_ERROR 3
#define LOG_LEVEL_ALWAYS 4

/* --- defaults for settings the project leaves out --- */
#ifndef LOG_LEVEL_BUILD
#define LOG_LEVEL_BUILD LOG_LEVEL_DEBUG
#endif
#ifndef LOG_CATEGORIES
#define LOG_CATEGORIES
#endif
#ifndef LOG_LINE_MAX
#define LOG_LINE_MAX 120
#endif
#ifndef LOG_RTC_ENABLED
#define LOG_RTC_ENABLED 0
#endif
#ifndef LOG_OUT_UART
#define LOG_OUT_UART 0
#endif
#ifndef LOG_OUT_SWO
#define LOG_OUT_SWO 0
#endif
#ifndef LOG_SWO_ATTACH_DELAY_MS
#define LOG_SWO_ATTACH_DELAY_MS 500
#endif
#ifndef LOG_OUT_CDC
#define LOG_OUT_CDC 0
#endif

#if LOG_LEVEL_BUILD < LOG_LEVEL_DEBUG || LOG_LEVEL_BUILD > LOG_LEVEL_ALWAYS
#error "LOG_LEVEL_BUILD must be one of LOG_LEVEL_DEBUG ... LOG_LEVEL_ALWAYS"
#endif
#if LOG_LINE_MAX < 64
#error "LOG_LINE_MAX must be at least 64"
#endif
#if !LOG_OUT_UART && !LOG_OUT_SWO && !LOG_OUT_CDC
#error "no log output: set LOG_OUT_UART, LOG_OUT_SWO or LOG_OUT_CDC in stm32common_config.h"
#endif

/* --- categories: LOG_NONE (blank), the built-in ones, then the project's list --- */
#if LOG_RTC_ENABLED
#define LOG_BUILTIN_CATEGORIES X(BOOT) X(RTC)
#else
#define LOG_BUILTIN_CATEGORIES X(BOOT)
#endif

#define X(name) LOG_##name,
typedef enum { LOG_NONE, LOG_BUILTIN_CATEGORIES LOG_CATEGORIES LOG_CATEGORY_COUNT } log_category_t;
#undef X

/* --- writing lines --- */
void log_write(int level, log_category_t category, const char *fmt, ...) __attribute__((format(printf, 3, 4)));

/* Calls below LOG_LEVEL_BUILD are dead code (constant condition): the compiler drops them with
 * their format strings, but still checks the arguments. */
#define LOG_CALL_(level, category, ...)                                                                  \
    do {                                                                                                 \
        if ((level) >= LOG_LEVEL_BUILD)                                                                  \
            log_write((level), (category), __VA_ARGS__);                                                 \
    } while (0)

#define log_debug(category, ...) LOG_CALL_(LOG_LEVEL_DEBUG, category, __VA_ARGS__)
#define log_info(category, ...) LOG_CALL_(LOG_LEVEL_INFO, category, __VA_ARGS__)
#define log_warn(category, ...) LOG_CALL_(LOG_LEVEL_WARN, category, __VA_ARGS__)
#define log_error(category, ...) LOG_CALL_(LOG_LEVEL_ERROR, category, __VA_ARGS__)
#define log_always(category, ...) log_write(LOG_LEVEL_ALWAYS, (category), __VA_ARGS__)

/* Run level: lines below it are dropped. Starts at LOG_LEVEL_BUILD, never goes below it. */
void log_set_level(int level);
int log_get_level(void);

/* From the main loop, as often as possible: sends pending USB CDC output (nothing to do for
 * UART and SWO, which write blocking). */
void log_poll(void);

/* Waits until written lines are out, at most timeout_ms. Call before a software reset. */
void log_flush(uint32_t timeout_ms);

/* Milliseconds since reset, 64 bit, never wraps. log.c replaces the HAL's weak HAL_IncTick(). */
uint64_t uptime_ms(void);

/* --- RTC time (LOG_RTC_ENABLED 1): the project provides this --- */
#if LOG_RTC_ENABLED
typedef struct {
    uint8_t year; /* 0..99 */
    uint8_t month, day, hour, minute, second;
    uint8_t tenth; /* 0..9 */
} log_rtc_time_t;

/* 1 and the current time while the RTC is set, 0 otherwise. Called for every line. */
int log_rtc_read(log_rtc_time_t *t);
#endif

/* --- outputs (out_*.c), called by log.c with one complete line including \r\n --- */
void log_out_uart(const char *s, uint32_t n);
void log_out_swo(const char *s, uint32_t n);
void log_out_cdc(const char *s, uint32_t n);
void log_cdc_poll(void);
void log_swo_poll(void);
void log_cdc_flush(uint32_t timeout_ms);

/* --- SWO (out_swo.c) --- */
/* Called from log_poll() LOG_SWO_ATTACH_DELAY_MS after a debugger switched tracing on. Weak and
 * empty; greeting.c replaces it and repeats the greeting, so the new reader sees it. */
void log_swo_connected(void);

/* --- USB CDC (out_cdc.c, ST USB device library) --- */
/* Call from usbd_cdc_if.c, USER CODE sections:
 *   CDC_Control_FS, case CDC_SET_CONTROL_LINE_STATE:
 *       log_cdc_set_dtr((((USBD_SetupReqTypedef *)pbuf)->wValue & 1U) != 0U);
 *   CDC_Receive_FS:  log_cdc_rx(Buf, *Len);                                                  */
void log_cdc_set_dtr(int on);                       /* DTR set = a host program has the port open */
void log_cdc_rx(const uint8_t *data, uint32_t len); /* from the USB interrupt */

/* One received command line without its line end; 1 if there was one. */
int log_cdc_get_line(char *buf, uint32_t size);

/* Lines dropped because the ring buffer was full. */
uint32_t log_cdc_dropped(void);

/* Called from log_poll() when a host has opened the port. Weak and empty; greeting.c replaces it
 * and repeats the greeting, so the new reader sees it. */
void log_cdc_connected(void);

#endif
