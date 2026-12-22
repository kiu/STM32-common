/* STM32-common out_cdc.c - change it in STM32-common, not here */
/* SPDX-License-Identifier: MIT - Copyright (c) 2026 kiu */
/* Log output on USB CDC (ST USB device library), plus command lines from the host.
 * Lines go into a ring buffer only while the host has DTR set (a program has the port open),
 * otherwise they are discarded; log_poll() sends them. When a host opens the port,
 * log_cdc_connected() runs (greeting.c repeats the greeting there). Hooks in usbd_cdc_if.c: see
 * log.h. */
#include "main.h"
#include "common/log.h"

#if LOG_OUT_CDC

#include "usbd_cdc_if.h"

#ifndef LOG_CDC_DEVICE
#define LOG_CDC_DEVICE hUsbDeviceFS /* the CubeMX USB device handle */
#endif
#ifndef LOG_CDC_TRANSMIT
#define LOG_CDC_TRANSMIT CDC_Transmit_FS
#endif
#ifndef LOG_CDC_RING
#define LOG_CDC_RING 2048 /* bytes of pending output, power of two */
#endif
#ifndef LOG_CDC_PACKET
#define LOG_CDC_PACKET 512 /* bytes per USB transfer */
#endif
#ifndef LOG_CDC_RX_RING
#define LOG_CDC_RX_RING 256 /* bytes of received commands, power of two */
#endif

#if (LOG_CDC_RING & (LOG_CDC_RING - 1)) || (LOG_CDC_RX_RING & (LOG_CDC_RX_RING - 1))
#error "LOG_CDC_RING and LOG_CDC_RX_RING must be powers of two"
#endif
#if LOG_CDC_RING < LOG_LINE_MAX
#error "LOG_CDC_RING must hold at least one line (LOG_LINE_MAX)"
#endif

extern USBD_HandleTypeDef LOG_CDC_DEVICE;

static uint8_t ring[LOG_CDC_RING];
static uint32_t head, tail; /* main loop only */
static uint8_t packet[LOG_CDC_PACKET];
static uint8_t rx[LOG_CDC_RX_RING];
static volatile uint32_t rx_head; /* written in the USB interrupt */
static uint32_t rx_tail;
static volatile int dtr, dtr_rose;
static uint32_t dropped;

static int usb_idle(void)
{
    return LOG_CDC_DEVICE.dev_state == USBD_STATE_CONFIGURED && LOG_CDC_DEVICE.pClassData != NULL &&
           ((USBD_CDC_HandleTypeDef *)LOG_CDC_DEVICE.pClassData)->TxState == 0;
}

void log_out_cdc(const char *s, uint32_t n)
{
    if (!dtr)
        return; /* nobody listening */
    if (LOG_CDC_RING - (head - tail) < n) {
        dropped++; /* whole lines only */
        return;
    }
    for (uint32_t i = 0; i < n; i++)
        ring[head++ & (LOG_CDC_RING - 1)] = (uint8_t)s[i];
}

__attribute__((weak)) void log_cdc_connected(void)
{
}

void log_cdc_poll(void)
{
    if (dtr_rose) {
        dtr_rose = 0;
        log_cdc_connected();
    }
    if (!dtr) {
        tail = head; /* host gone: drop what is pending */
        return;
    }
    if (tail == head || !usb_idle())
        return;
    uint32_t n = 0;
    while (tail != head && n < LOG_CDC_PACKET)
        packet[n++] = ring[tail++ & (LOG_CDC_RING - 1)];
    LOG_CDC_TRANSMIT(packet, (uint16_t)n);
}

void log_cdc_flush(uint32_t timeout_ms)
{
    uint32_t t0 = HAL_GetTick();
    do {
        log_cdc_poll();
        if (!dtr || (tail == head && usb_idle()))
            return;
    } while (HAL_GetTick() - t0 < timeout_ms);
}

void log_cdc_set_dtr(int on)
{
    if (on && !dtr)
        dtr_rose = 1;
    dtr = on;
}

void log_cdc_rx(const uint8_t *data, uint32_t len)
{
    for (uint32_t i = 0; i < len; i++) {
        if (rx_head - rx_tail >= LOG_CDC_RX_RING)
            return; /* full: the rest is lost */
        rx[rx_head & (LOG_CDC_RX_RING - 1)] = data[i];
        rx_head++;
    }
}

int log_cdc_get_line(char *buf, uint32_t size)
{
    uint32_t end = rx_tail, h = rx_head;
    while (end != h && rx[end & (LOG_CDC_RX_RING - 1)] != '\n' && rx[end & (LOG_CDC_RX_RING - 1)] != '\r')
        end++;
    if (end == h) {
        if (h - rx_tail >= LOG_CDC_RX_RING)
            rx_tail = h; /* full without a line end: discard */
        return 0;
    }
    uint32_t n = 0;
    while (rx_tail != end) {
        char c = (char)rx[rx_tail++ & (LOG_CDC_RX_RING - 1)];
        if (n + 1 < size)
            buf[n++] = c;
    }
    if (size)
        buf[n] = 0;
    while (rx_tail != h && (rx[rx_tail & (LOG_CDC_RX_RING - 1)] == '\r' || rx[rx_tail & (LOG_CDC_RX_RING - 1)] == '\n'))
        rx_tail++; /* CR, LF or CRLF */
    return n > 0;
}

uint32_t log_cdc_dropped(void)
{
    return dropped;
}

#endif
