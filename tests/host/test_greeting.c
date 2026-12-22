/* Host test of greeting.c: exact lines as in SPEC.md section 2. Run with run.sh. */
#include "main.h"
#include "common/greeting.h"
#include <stdio.h>
#include <string.h>

volatile uint32_t uwTick;
uint32_t uwTickFreq = 1;
uint32_t fake_rcc_flags = (1u << RCC_FLAG_PORRST) | (1u << RCC_FLAG_PINRST);
static uint32_t sysclk = 48000000;

uint32_t HAL_GetUIDw0(void) { return 0x00112233; }
uint32_t HAL_GetUIDw1(void) { return 0x44556677; }
uint32_t HAL_GetUIDw2(void) { return 0x8899AABB; }
uint32_t HAL_RCC_GetSysClockFreq(void) { return sysclk; }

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

void greeting_project(void)
{
    log_always(LOG_BOOT, "state OFF");
}

#if TEST_KIND_RELEASE
#define KIND "release"
#elif defined(DEBUG)
#define KIND "debug build"
#else
#define KIND "dev build"
#endif

#if GREETING_USB_SERIAL
#define USB ", usb 88AACCEE4455" /* w0 + w2, w1 >> 16 */
#else
#define USB ""
#endif

#define URL "https://example.org/my-board"

#define P "[0000 000000.0] ALWAYS BOOT  "

int main(void)
{
    greeting();
    expect("greeting", P URL " REV A\r\n"
                       P "build fw-20261128-1410 b829dfb-dirty (" KIND ")\r\n"
                       P "reset POWER+PIN, uid 00112233445566778899AABB" USB "\r\n"
                       P "clock 48 MHz\r\n"
                       P "state OFF\r\n");
    if (fake_rcc_flags != 0) {
        printf("FAIL reset flags not cleared\n");
        fails++;
    }

    sysclk = 16384000;
    greeting();
    expect("repeated: same reset cause, odd clock",
           P URL " REV A\r\n"
           P "build fw-20261128-1410 b829dfb-dirty (" KIND ")\r\n"
           P "reset POWER+PIN, uid 00112233445566778899AABB" USB "\r\n"
           P "clock 16.384 MHz\r\n"
           P "state OFF\r\n");

    if (reset_cause() != (RESET_POWER | RESET_PIN)) {
        printf("FAIL reset_cause() = 0x%x\n", (unsigned)reset_cause());
        fails++;
    }
    if (strcmp(build_info(), "fw-20261128-1410 b829dfb-dirty (" KIND ")") != 0) {
        printf("FAIL build_info() = \"%s\"\n", build_info());
        fails++;
    }

    if (fails)
        printf("%d FAILED\n", fails);
    return fails != 0;
}
