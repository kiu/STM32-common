/* STM32-common out_swo.c - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
/* Log output on SWO (ITM port 0). Costs nothing while no debugger has enabled tracing.
 * When a debugger switches tracing on (off -> on), log_poll() calls log_swo_connected() once
 * LOG_SWO_ATTACH_DELAY_MS later (the probe needs that long to receive); greeting.c repeats the
 * greeting there. Tracing stays on after a recording ends, until a power cycle or a programmer
 * disconnect resets it, so a second recording without that sees no edge. */
#include "main.h"
#include "common/log.h"

#if LOG_OUT_SWO

#ifndef ITM
#error "LOG_OUT_SWO needs a Cortex-M3/M4/M7 (no ITM on M0/M0+): use LOG_OUT_UART"
#endif

static int itm_on(void)
{
    return (CoreDebug->DEMCR & CoreDebug_DEMCR_TRCENA_Msk) && (ITM->TCR & ITM_TCR_ITMENA_Msk) && (ITM->TER & 1u);
}

void log_out_swo(const char *s, uint32_t n)
{
    if (!itm_on())
        return;
    while (n--)
        ITM_SendChar((uint8_t)*s++);
}

__attribute__((weak)) void log_swo_connected(void)
{
}

void log_swo_poll(void)
{
    enum { UNKNOWN, OFF, PENDING, ON };
    static uint8_t state = UNKNOWN;
    static uint32_t since;
    if (!itm_on()) {
        state = OFF;
        return;
    }
    if (state == UNKNOWN) /* on at the first poll: the boot greeting went out already */
        state = ON;
    else if (state == OFF) {
        state = PENDING;
        since = HAL_GetTick();
    } else if (state == PENDING && HAL_GetTick() - since >= LOG_SWO_ATTACH_DELAY_MS) {
        state = ON;
        log_swo_connected();
    }
}

#endif
