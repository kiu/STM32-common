/* Host test of out_swo.c with greeting.c: lines only while tracing is on, greeting repeated once
 * LOG_SWO_ATTACH_DELAY_MS after tracing goes on, not when it was on from the start. */
#include "main.h"
#include "common/greeting.h"
#include <stdio.h>
#include <string.h>

volatile uint32_t uwTick;
uint32_t uwTickFreq = 1;
uint32_t fake_rcc_flags = 1u << RCC_FLAG_PINRST;
uint32_t HAL_GetUIDw0(void) { return 1; }
uint32_t HAL_GetUIDw1(void) { return 2; }
uint32_t HAL_GetUIDw2(void) { return 3; }
uint32_t HAL_RCC_GetSysClockFreq(void) { return 170000000; }
static uint32_t now;
uint32_t HAL_GetTick(void) { return now; }

fake_core_debug_t fake_core_debug;
fake_itm_t fake_itm;
static char got[4096];
static size_t got_len;
static int fails;

uint32_t ITM_SendChar(uint32_t ch)
{
    if (got_len < sizeof got - 1)
        got[got_len++] = (char)ch, got[got_len] = 0;
    return ch;
}

static void trace(int on) /* what the probe writes: DEMCR.TRCENA, ITM.TCR.ITMENA, ITM.TER bit 0 */
{
    fake_core_debug.DEMCR = on ? CoreDebug_DEMCR_TRCENA_Msk : 0;
    fake_itm.TCR = on ? ITM_TCR_ITMENA_Msk : 0;
    fake_itm.TER = on ? 1 : 0;
}

static int greetings(void) /* how many greetings since the last call */
{
    int n = 0;
    for (const char *p = got; (p = strstr(p, "REV A")) != NULL; p++)
        n++;
    got_len = 0;
    got[0] = 0;
    return n;
}

static void loop_ms(uint32_t ms) /* main loop for ms milliseconds */
{
    for (uint32_t i = 0; i < ms; i++, now++)
        log_poll();
}

static void check(const char *what, int want)
{
    int n = greetings();
    if (n != want)
        printf("FAIL %s: %d greetings, want %d\n", what, n, want), fails++;
}

int main(void)
{
#ifdef TEST_SWO_AT_BOOT
    /* flash.py --apply --swo: tracing is on before the core runs; the boot greeting is the only one */
    trace(1);
    greeting();
    loop_ms(5000);
    check("on from boot", 1);
    return fails ? 1 : 0;
#endif
    /* power-up, nobody listening: the boot greeting goes nowhere */
    trace(0);
    greeting();
    loop_ms(100);
    check("boot, tracing off", 0);

    /* probe attaches: nothing before the delay, then exactly one greeting */
    trace(1);
    loop_ms(LOG_SWO_ATTACH_DELAY_MS - 1);
    check("before the delay", 0);
    loop_ms(2000);
    check("after attach", 1);

    /* stays on: no repeat; off and on again: one more */
    loop_ms(2000);
    check("still on", 0);
    trace(0);
    loop_ms(10);
    trace(1);
    loop_ms(LOG_SWO_ATTACH_DELAY_MS + 10);
    check("attach again", 1);

    /* off again before the delay is over: no greeting into the void */
    trace(0);
    loop_ms(10);
    trace(1);
    loop_ms(100);
    trace(0);
    loop_ms(2000);
    check("short blip", 0);

    if (fails)
        return 1;
    return 0;
}
