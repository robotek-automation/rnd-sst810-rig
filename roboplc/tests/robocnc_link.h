// Test double for openplc-runtime's robocnc_link.h: the PLC program's C++ blocks (the
// robocnc_link library's) link against the simulated robocnc in sim_robocnc.cpp instead of the
// shared-memory link. Same names and return conventions as the real header, for every call the
// library's blocks make; the ones below the core four go through the same simulated exchange.
#ifndef ROBOCNC_LINK_H
#define ROBOCNC_LINK_H

#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    pthread_mutex_t lock;
} rcnc_state_t;
extern rcnc_state_t rcnc_state;

int rcnc_txn_locked(const uint8_t *pdu, size_t pdu_len, uint8_t *resp, size_t resp_max);
int rcnc_read_input_regs(int addr, int qty, uint16_t *regs);   // 0 ok, -1 fail
int robocnc_write_param_int(int addr, int val);                // 1 ok, -1 fail
int robocnc_write_param_real(int addr, float val);             // 1 ok, -1 fail

// The rest of the library's calls (blocks this program does not use; they must compile).
static inline int robocnc_read_param_int(int addr) {
    uint16_t r = 0;
    return rcnc_read_input_regs(addr, 1, &r) != 0 ? 0 : (int16_t)r;
}
static inline int32_t robocnc_read_param_dint(int addr) {          // HIGH word first
    uint16_t r[2] = {0, 0};
    return rcnc_read_input_regs(addr, 2, r) != 0 ? 0 : (int32_t)(((uint32_t)r[0] << 16) | r[1]);
}
static inline float robocnc_read_param_real(int addr) {            // lo word first
    uint16_t r[2] = {0, 0};
    if (rcnc_read_input_regs(addr, 2, r) != 0) return 0.0f;
    uint32_t bits = ((uint32_t)r[1] << 16) | r[0];
    float f;
    memcpy(&f, &bits, sizeof(f));
    return f;
}
static inline int robocnc_write_param_dint(int addr, int32_t val) { // HIGH word first
    uint32_t b = (uint32_t)val;
    uint8_t pdu[10] = {0x10, (uint8_t)(addr >> 8), (uint8_t)addr, 0, 2, 4,
                       (uint8_t)(b >> 24), (uint8_t)(b >> 16), (uint8_t)(b >> 8), (uint8_t)b};
    uint8_t resp[8];
    return rcnc_txn_locked(pdu, sizeof(pdu), resp, sizeof(resp)) >= 5 ? 1 : -1;
}
static inline int robocnc_mcode_get(int n) {
    uint8_t pdu[5] = {0x01, (uint8_t)(n >> 8), (uint8_t)n, 0, 1};
    uint8_t resp[8];
    return rcnc_txn_locked(pdu, sizeof(pdu), resp, sizeof(resp)) < 3 ? 0 : (resp[2] & 1);
}
static inline int robocnc_mcode_reset(int n) {
    uint8_t pdu[5] = {0x05, (uint8_t)(n >> 8), (uint8_t)n, 0, 0};
    uint8_t resp[8];
    return rcnc_txn_locked(pdu, sizeof(pdu), resp, sizeof(resp)) >= 5 ? 1 : -1;
}
static inline int robocnc_is_connected(void) { return 1; }
static inline int robocnc_connect(void) { return 1; }

#endif
