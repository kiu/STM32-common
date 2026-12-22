/* Host test of out_cdc.c with greeting.c: DTR, ring, packets, commands, greeting on connect. */
#include "main.h"
#include "common/greeting.h"
#include "usbd_cdc_if.h"
#include <stdio.h>
#include <string.h>

volatile uint32_t uwTick;
uint32_t uwTickFreq = 1;
uint32_t fake_rcc_flags = 1u << RCC_FLAG_PINRST;
uint32_t HAL_GetUIDw0(void) { return 1; }
uint32_t HAL_GetUIDw1(void) { return 2; }
uint32_t HAL_GetUIDw2(void) { return 3; }
uint32_t HAL_RCC_GetSysClockFreq(void) { return 48000000; }
static uint32_t now;
uint32_t HAL_GetTick(void) { return now++; }

static USBD_CDC_HandleTypeDef cdc;
USBD_HandleTypeDef hUsbDeviceFS = {USBD_STATE_CONFIGURED, &cdc};

static char got[4096];
static size_t got_len;
static int transfers, fails;

uint8_t CDC_Transmit_FS(uint8_t *Buf, uint16_t Len)
{
    if (cdc.TxState)
        printf("FAIL transmit while busy\n"), fails++;
    if (Len > 64)
        printf("FAIL transfer of %u bytes > packet\n", Len), fails++;
    memcpy(got + got_len, Buf, Len);
    got_len += Len;
    got[got_len] = 0;
    transfers++;
    cdc.TxState = 1; /* busy until the test says the transfer is done */
    return 0;
}

static void drain(void) /* run the main loop until everything is out */
{
    for (int i = 0; i < 1000; i++) {
        cdc.TxState = 0;
        log_poll();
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
    transfers = 0;
}

#define P "[0000 000000.0] "

int main(void)
{
    log_info(LOG_STATE, "nobody listening");
    drain();
    expect("no DTR: discarded", "");

    log_cdc_set_dtr(1);
    drain();
    expect("host opens the port: greeting", P "ALWAYS BOOT  https://example.org/my-board REV A\r\n"
                                            P "ALWAYS BOOT  build fw-20261128-1410 b829dfb-dirty (dev build)\r\n"
                                            P "ALWAYS BOOT  reset PIN, uid 000000010000000200000003\r\n"
                                            P "ALWAYS BOOT  clock 48 MHz\r\n");

    log_info(LOG_STATE, "a");
    cdc.TxState = 1;
    log_poll();
    if (transfers)
        printf("FAIL sent while the previous transfer runs\n"), fails++;
    drain();
    expect("line after the transfer is done", P "INFO   STATE a\r\n");

    /* 512-byte ring, 48-byte lines: 10 fit, the rest is dropped whole; 64-byte packets */
    cdc.TxState = 1;
    for (int i = 10; i < 25; i++)
        log_info(LOG_STATE, "line %d 012345678", i);
    if (log_cdc_dropped() != 5)
        printf("FAIL dropped %u, want 5\n", (unsigned)log_cdc_dropped()), fails++;
    drain();
    if (got_len != 10 * 48 || transfers != 8 || strstr(got, "line 20") || !strstr(got, "line 19 012345678\r\n"))
        printf("FAIL ring: %zu bytes in %d transfers: \"%s\"\n", got_len, transfers, got), fails++;
    expect("(ring, cleared)", got);

    log_cdc_set_dtr(0);
    log_info(LOG_STATE, "gone");
    log_cdc_set_dtr(1);
    log_cdc_set_dtr(0);
    drain();
    expect("DTR dropped: nothing pending", "");

    log_cdc_set_dtr(1);
    drain();
    expect("(greeting again)", got);
    cdc.TxState = 1;
    log_info(LOG_STATE, "before reset");
    cdc.TxState = 0;
    log_flush(100);
    expect("flush sends", P "INFO   STATE before reset\r\n");

    char line[16];
    const char *in = "help\r\nver";
    log_cdc_rx((const uint8_t *)in, (uint32_t)strlen(in));
    if (!log_cdc_get_line(line, sizeof line) || strcmp(line, "help") != 0)
        printf("FAIL get_line help: \"%s\"\n", line), fails++;
    if (log_cdc_get_line(line, sizeof line))
        printf("FAIL half line returned\n"), fails++;
    log_cdc_rx((const uint8_t *)"sion\n", 5);
    if (!log_cdc_get_line(line, sizeof line) || strcmp(line, "version") != 0)
        printf("FAIL get_line version: \"%s\"\n", line), fails++;
    log_cdc_rx((const uint8_t *)"0123456789012345678901234567890123456789", 40); /* > 32-byte ring */
    if (log_cdc_get_line(line, sizeof line))
        printf("FAIL overlong line returned\n"), fails++;
    log_cdc_rx((const uint8_t *)"ok\n", 3);
    if (!log_cdc_get_line(line, sizeof line) || strcmp(line, "ok") != 0)
        printf("FAIL after overflow: \"%s\"\n", line), fails++;

    if (fails)
        printf("%d FAILED\n", fails);
    return fails != 0;
}
