/* Host test of log.c: exact lines as in SPEC.md section 1. Run with run.sh. */
#include "main.h"
#include "common/log.h"
#include <stdio.h>
#include <string.h>

volatile uint32_t uwTick;
uint32_t uwTickFreq = 1;

void HAL_IncTick(void);

static char got[2048];
static size_t got_len;
static int fails;

void log_out_uart(const char *s, uint32_t n)
{
    if (got_len + n < sizeof got) {
        memcpy(got + got_len, s, n);
        got_len += n;
        got[got_len] = 0;
    }
}

static void expect(const char *what, const char *want)
{
    if (strcmp(got, want) != 0) {
        printf("FAIL %s\n  want: \"%s\"\n  got:  \"%s\"\n", what, want, got);
        fails++;
    }
    got_len = 0;
    got[0] = 0;
}

__attribute__((unused)) static void advance_to(uint64_t ms)
{
    while (uptime_ms() < ms) {
        uint64_t d = ms - uptime_ms();
        uwTickFreq = d > 1000000000u ? 1000000000u : (uint32_t)d;
        HAL_IncTick();
    }
}

#define DAY 86400000ull

#if LOG_RTC_ENABLED
static int rtc_valid;
int log_rtc_read(log_rtc_time_t *t)
{
    *t = (log_rtc_time_t){.year = 26, .month = 11, .day = 28, .hour = 14, .minute = 10, .second = 57, .tenth = 3};
    return rtc_valid;
}
#endif

int main(void)
{
#if !LOG_RTC_ENABLED && LOG_LEVEL_BUILD == LOG_LEVEL_DEBUG
    log_info(LOG_STATE, "Switched from %s to %s", "OFF", "RAMP_UP");
    expect("info at 0", "[0000 000000.0] INFO   STATE Switched from OFF to RAMP_UP\r\n");

    advance_to(DAY + 2 * 3600000 + 3 * 60000 + 4560);
    log_debug(LOG_NONE, "raw=0x%04x", 0x1234);
    expect("debug, no category, tenths cut off", "[0001 020304.5] DEBUG        raw=0x1234\r\n");

    log_warn(LOG_ADC, "overrun");
    expect("category named like a CMSIS macro", "[0001 020304.5] WARN   ADC   overrun\r\n");

    log_always(LOG_BOOT, "hello");
    expect("always, boot", "[0001 020304.5] ALWAYS BOOT  hello\r\n");

    advance_to(50 * DAY + 1);
    log_error(LOG_STATE, "x");
    expect("past the 32-bit tick wrap", "[0050 000000.0] ERROR  STATE x\r\n");

    advance_to(10000 * DAY);
    log_info(LOG_STATE, "x");
    expect("days not capped", "[10000 000000.0] INFO   STATE x\r\n");

    log_set_level(LOG_LEVEL_WARN);
    log_info(LOG_STATE, "dropped");
    expect("below run level", "");
    log_warn(LOG_STATE, "w");
    log_always(LOG_NONE, "a");
    expect("run level WARN", "[10000 000000.0] WARN   STATE w\r\n[10000 000000.0] ALWAYS       a\r\n");
    log_set_level(-5);
    if (log_get_level() != LOG_LEVEL_DEBUG) {
        printf("FAIL run level below build level not clamped\n");
        fails++;
    }
    log_set_level(99);
    if (log_get_level() != LOG_LEVEL_ALWAYS) {
        printf("FAIL run level above ALWAYS not clamped\n");
        fails++;
    }
    log_set_level(LOG_LEVEL_DEBUG);

    char longtext[300];
    memset(longtext, 'x', sizeof longtext - 1);
    longtext[sizeof longtext - 1] = 0;
    log_info(LOG_STATE, "%s", longtext);
    if (got_len != LOG_LINE_MAX || strcmp(got + got_len - 2, "\r\n") != 0 ||
        strncmp(got, "[10000 000000.0] INFO   STATE xxx", 33) != 0) {
        printf("FAIL long line: length %zu \"%s\"\n", got_len, got);
        fails++;
    }
    expect("(long line, cleared)", got);

    log_info((log_category_t)99, "bad category");
    expect("unknown category is blank", "[10000 000000.0] INFO         bad category\r\n");
#endif

#if LOG_RTC_ENABLED
    log_info(LOG_STATE, "a");
    expect("RTC not set: uptime", "[0000 000000.0] INFO   STATE a\r\n");
    rtc_valid = 1;
    log_info(LOG_STATE, "b");
    expect("RTC set", "[261128 141057.3] INFO   RTC   set\r\n[261128 141057.3] INFO   STATE b\r\n");
    log_info(LOG_STATE, "c");
    expect("RTC still set", "[261128 141057.3] INFO   STATE c\r\n");
    rtc_valid = 0;
    log_error(LOG_STATE, "d");
    expect("RTC lost", "[0000 000000.0] WARN   RTC   lost\r\n[0000 000000.0] ERROR  STATE d\r\n");
#endif

#if LOG_LEVEL_BUILD == LOG_LEVEL_INFO
    log_debug(LOG_STATE, "only-in-debug %d", 1);
    expect("debug compiled out", "");
    log_set_level(LOG_LEVEL_DEBUG);
    if (log_get_level() != LOG_LEVEL_INFO) {
        printf("FAIL run level below build level\n");
        fails++;
    }
    log_info(LOG_STATE, "i");
    expect("info kept", "[0000 000000.0] INFO   STATE i\r\n");
#endif

    if (fails)
        printf("%d FAILED\n", fails);
    return fails != 0;
}
