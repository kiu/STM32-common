/* STM32-common log.c - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
#include "main.h"
#include "common/log.h"
#include <stdarg.h>
#include <stdio.h>

/* --- categories --- */

/* Column width = longest name, at compile time: a union is as large as its largest member.
 * LOG_W_##name keeps names like ADC or RTC (CMSIS peripheral macros) from being expanded. */
#define X(name) char LOG_W_##name[sizeof #name];
union log_category_width {
    char none[1];
    LOG_BUILTIN_CATEGORIES LOG_CATEGORIES
};
#undef X
#define CATEGORY_WIDTH ((int)sizeof(union log_category_width) - 1)

#define X(name) #name,
static const char *const category_names[LOG_CATEGORY_COUNT] = {"", LOG_BUILTIN_CATEGORIES LOG_CATEGORIES};
#undef X

static const char *const level_names[] = {"DEBUG", "INFO", "WARN", "ERROR", "ALWAYS"};

static int run_level = LOG_LEVEL_BUILD;

/* --- uptime --- */

static volatile uint64_t uptime; /* ms, counted next to the HAL's 32-bit uwTick */

/* replaces the HAL's weak version (called from SysTick_Handler) */
void HAL_IncTick(void)
{
    uwTick += (uint32_t)uwTickFreq;
    uptime += (uint32_t)uwTickFreq;
}

uint64_t uptime_ms(void)
{
    /* a 64-bit read is two loads: keep the tick out. Restore PRIMASK, never just enable: fault
     * handlers log with interrupts disabled (SPEC.md section 1, API) */
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    uint64_t t = uptime;
    __set_PRIMASK(primask);
    return t;
}

/* --- line --- */

static void out(const char *s, uint32_t n)
{
#if LOG_OUT_UART
    log_out_uart(s, n);
#endif
#if LOG_OUT_SWO
    log_out_swo(s, n);
#endif
#if LOG_OUT_CDC
    log_out_cdc(s, n);
#endif
}

static void line_v(int level, log_category_t category, const char *stamp, const char *fmt, va_list ap)
{
    char buf[LOG_LINE_MAX + 1]; /* + the NUL that vsnprintf writes */
    int n = snprintf(buf, sizeof buf, "%s %-6s %-*s ", stamp, level_names[level], CATEGORY_WIDTH,
                     category_names[category]);
    if (n < 0)
        return;
    if (n > LOG_LINE_MAX - 2)
        n = LOG_LINE_MAX - 2;
    int room = LOG_LINE_MAX - 2 - n; /* payload characters that fit before the line end */
    int p = vsnprintf(buf + n, (size_t)room + 1u, fmt, ap);
    if (p > 0)
        n += p < room ? p : room; /* longer payloads are cut off */
    buf[n++] = '\r';
    buf[n++] = '\n';
    out(buf, (uint32_t)n);
}

#if LOG_RTC_ENABLED
static void line(int level, log_category_t category, const char *stamp, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    line_v(level, category, stamp, fmt, ap);
    va_end(ap);
}
#endif

static int passes(int level)
{
    return level >= LOG_LEVEL_BUILD && level >= run_level;
}

/* "[DDDD HHMMSS.S]" or, while the RTC is set, "[YYMMDD HHMMSS.S]" */
static void make_stamp(char *stamp, size_t size)
{
#if LOG_RTC_ENABLED
    static int rtc_was_set;
    log_rtc_time_t r;
    int rtc_set = log_rtc_read(&r) != 0;
    if (rtc_set)
        snprintf(stamp, size, "[%02u%02u%02u %02u%02u%02u.%u]", r.year, r.month, r.day, r.hour, r.minute,
                 r.second, r.tenth);
#endif
#if LOG_RTC_ENABLED
    if (!rtc_set)
#endif
    {
        uint64_t t = uptime_ms() / 100u; /* tenths */
        uint32_t tenth = (uint32_t)(t % 10u);
        uint32_t s = (uint32_t)(t / 10u); /* fits 32 bits for 136 years */
        snprintf(stamp, size, "[%04lu %02lu%02lu%02lu.%lu]", (unsigned long)(s / 86400u),
                 (unsigned long)(s / 3600u % 24u), (unsigned long)(s / 60u % 60u), (unsigned long)(s % 60u),
                 (unsigned long)tenth);
    }
#if LOG_RTC_ENABLED
    if (rtc_set != rtc_was_set) {
        rtc_was_set = rtc_set;
        if (rtc_set && passes(LOG_LEVEL_INFO))
            line(LOG_LEVEL_INFO, LOG_RTC, stamp, "set");
        else if (!rtc_set && passes(LOG_LEVEL_WARN))
            line(LOG_LEVEL_WARN, LOG_RTC, stamp, "lost");
    }
#endif
}

void log_write(int level, log_category_t category, const char *fmt, ...)
{
    if (level < LOG_LEVEL_DEBUG || level > LOG_LEVEL_ALWAYS || !passes(level))
        return;
    if ((unsigned)category >= (unsigned)LOG_CATEGORY_COUNT)
        category = LOG_NONE;
    char stamp[32]; /* sized for the compiler's worst case (out-of-range RTC fields) */
    make_stamp(stamp, sizeof stamp);
    va_list ap;
    va_start(ap, fmt);
    line_v(level, category, stamp, fmt, ap);
    va_end(ap);
}

void log_set_level(int level)
{
    if (level < LOG_LEVEL_BUILD)
        level = LOG_LEVEL_BUILD;
    if (level > LOG_LEVEL_ALWAYS)
        level = LOG_LEVEL_ALWAYS;
    run_level = level;
}

int log_get_level(void)
{
    return run_level;
}

void log_poll(void)
{
#if LOG_OUT_SWO
    log_swo_poll();
#endif
#if LOG_OUT_CDC
    log_cdc_poll();
#endif
}

void log_flush(uint32_t timeout_ms)
{
#if LOG_OUT_CDC
    log_cdc_flush(timeout_ms);
#else
    (void)timeout_ms; /* UART and SWO write blocking: nothing is pending */
#endif
}
