/* Stand-in for the ST USB device library on the PC: only what out_cdc.c uses. */
#ifndef USBD_CDC_IF_H
#define USBD_CDC_IF_H

#include <stdint.h>

#define USBD_STATE_CONFIGURED 3U

typedef struct {
    volatile uint8_t dev_state;
    void *pClassData;
} USBD_HandleTypeDef;

typedef struct {
    volatile uint32_t TxState;
} USBD_CDC_HandleTypeDef;

uint8_t CDC_Transmit_FS(uint8_t *Buf, uint16_t Len);

#endif
