/* STM32-common out_uart.c - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
/* Log output on a UART, blocking. For parts without SWO (Cortex-M0/M0+). */
#include "main.h"
#include "common/log.h"

#if LOG_OUT_UART

#ifndef HAL_UART_MODULE_ENABLED
#error "LOG_OUT_UART needs a UART set up in CubeMX (HAL_UART_MODULE_ENABLED)"
#endif
#ifndef LOG_UART_HANDLE
#error "LOG_OUT_UART needs LOG_UART_HANDLE (e.g. huart1) in stm32common_config.h"
#endif
#ifndef LOG_UART_TIMEOUT_MS
#define LOG_UART_TIMEOUT_MS 100 /* a full line at 9600 baud */
#endif

extern UART_HandleTypeDef LOG_UART_HANDLE;

void log_out_uart(const char *s, uint32_t n)
{
    HAL_UART_Transmit(&LOG_UART_HANDLE, (uint8_t *)s, (uint16_t)n, LOG_UART_TIMEOUT_MS);
}

#endif
