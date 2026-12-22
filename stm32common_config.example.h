/* Project settings for STM32-common. Copy to Core/Inc/stm32common_config.h and adapt;
 * this file is the project's own, stm32common.py never overwrites it. */
#ifndef STM32COMMON_CONFIG_H
#define STM32COMMON_CONFIG_H

/* --- greeting (SPEC.md section 2) --- */

/* The project's URL, shown first in the greeting, and the hardware revision. */
#define PROJECT_URL "https://example.org/my-board"
#define BOARD_REV "A"

/* 1: the board has USB (ST USB device library): the greeting shows its USB serial number. */
#define GREETING_USB_SERIAL 0

/* --- log (SPEC.md section 1) --- */

/* The project's categories, upper case, as LOG_<NAME> in the code. LOG_NONE, LOG_BOOT and (with
 * the RTC) LOG_RTC are built in. */
#define LOG_CATEGORIES X(STATE) X(ADC)

/* Lowest level compiled in; calls below it cost no flash. */
#define LOG_LEVEL_BUILD LOG_LEVEL_DEBUG

/* Longest line in characters, line end included. */
#define LOG_LINE_MAX 120

/* 1: the board has an RTC and the project provides log_rtc_read() (see log.h). */
#define LOG_RTC_ENABLED 0

/* Outputs, one or more. */
#define LOG_OUT_UART 1
#define LOG_UART_HANDLE huart1
#define LOG_OUT_SWO 0
#define LOG_OUT_CDC 0

/* SWO (LOG_OUT_SWO 1), default: */
/* #define LOG_SWO_ATTACH_DELAY_MS 500   greeting repeat this long after a debugger enables tracing */

/* USB CDC (LOG_OUT_CDC 1), defaults: */
/* #define LOG_CDC_DEVICE hUsbDeviceFS */
/* #define LOG_CDC_TRANSMIT CDC_Transmit_FS */
/* #define LOG_CDC_RING 2048       pending output in bytes, power of two */
/* #define LOG_CDC_PACKET 512      bytes per USB transfer */
/* #define LOG_CDC_RX_RING 256     received command bytes, power of two */

#endif
