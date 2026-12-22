/* Test settings; run.sh builds with -DTEST_RTC / -DTEST_BUILD_INFO for the variants. */
#ifndef STM32COMMON_CONFIG_H
#define STM32COMMON_CONFIG_H

#define LOG_CATEGORIES X(STATE) X(ADC)
#ifdef TEST_CDC
#define LOG_OUT_CDC 1
#define LOG_CDC_RING 512
#define LOG_CDC_PACKET 64
#define LOG_CDC_RX_RING 32
#elif defined(TEST_SWO)
#define LOG_OUT_SWO 1
#else
#define LOG_OUT_UART 1
#endif

#define PROJECT_URL "https://example.org/my-board"
#define BOARD_REV "A"
#ifdef TEST_USB
#define GREETING_USB_SERIAL 1
#endif

#ifdef TEST_RTC
#define LOG_RTC_ENABLED 1
#endif
#ifdef TEST_BUILD_INFO
#define LOG_LEVEL_BUILD LOG_LEVEL_INFO
#endif

#endif
