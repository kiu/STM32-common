/* Stand-in for a CubeMX main.h on the PC: only what log.c and greeting.c use. */
#ifndef MAIN_H
#define MAIN_H

#include <stdint.h>

extern volatile uint32_t uwTick;
extern uint32_t uwTickFreq;

static inline uint32_t __get_PRIMASK(void) { return 0; }
static inline void __disable_irq(void) {}
static inline void __set_PRIMASK(uint32_t p) { (void)p; }

/* CMSIS defines peripheral names as macros; categories with these names must still work */
#define ADC ((void *)0x40012400)
#define RTC ((void *)0x40002800)

/* RCC reset flags, F4 names plus OBL (G4/C0); test sets fake_rcc_flags */
extern uint32_t fake_rcc_flags;
#define RCC_FLAG_PORRST 0
#define RCC_FLAG_BORRST 1
#define RCC_FLAG_OBLRST 2
#define RCC_FLAG_PINRST 3
#define RCC_FLAG_SFTRST 4
#define RCC_FLAG_IWDGRST 5
#define RCC_FLAG_WWDGRST 6
#define RCC_FLAG_LPWRRST 7
#define __HAL_RCC_GET_FLAG(flag) ((fake_rcc_flags >> (flag)) & 1u)
#define __HAL_RCC_CLEAR_RESET_FLAGS() (fake_rcc_flags = 0)

uint32_t HAL_GetUIDw0(void);
uint32_t HAL_GetUIDw1(void);
uint32_t HAL_GetUIDw2(void);
uint32_t HAL_RCC_GetSysClockFreq(void);
uint32_t HAL_GetTick(void);

#ifdef TEST_SWO /* core debug and ITM registers, as the probe sets them; test_swo.c owns them */
typedef struct { volatile uint32_t DEMCR; } fake_core_debug_t;
typedef struct { volatile uint32_t TCR, TER; } fake_itm_t;
extern fake_core_debug_t fake_core_debug;
extern fake_itm_t fake_itm;
#define CoreDebug (&fake_core_debug)
#define ITM (&fake_itm)
#define CoreDebug_DEMCR_TRCENA_Msk (1u << 24)
#define ITM_TCR_ITMENA_Msk 1u
uint32_t ITM_SendChar(uint32_t ch);
#endif

#ifndef NULL
#define NULL ((void *)0)
#endif

#endif
