#include "sim_robocnc.h"
#include "robocnc_link.h"

#include <algorithm>
#include <cmath>

SimRobocnc g_sim;
rcnc_state_t rcnc_state = {PTHREAD_MUTEX_INITIALIZER};

void simReset() { g_sim = SimRobocnc(); }

static void act(int r, int code) {
    SimAxis &a = g_sim.ax[r];
    switch (code) {
    case 10:
        if (g_sim.driveConnected) a.en = true;
        break;
    case 20:
        if (a.en) { a.homed = false; a.homing = true; a.moving = false; a.vel = 0; a.homeUntil = g_sim.now + g_sim.homeMs; }
        break;
    case 80:   // brake at the move's acceleration: a new target at the braking distance
        if (a.moving && a.acc > 0) {
            const double d = a.vel * a.vel / (2 * a.acc);
            a.target = a.cmd + (a.vel > 0 ? d : -d);
        }
        break;
    case 99:
        a.moving = false; a.homing = false; a.en = false; a.vel = 0;
        break;
    case 101:
        if (!a.en || a.homing) break;
        a.target = g_sim.mtTarget[r];
        a.vmax = g_sim.mtVel[r] > 0 ? g_sim.mtVel[r] : 10.0;
        a.acc = g_sim.mtAcc[r] > 0 ? g_sim.mtAcc[r] : 100.0;
        a.moving = std::fabs(a.target - a.cmd) > 1e-6 || std::fabs(a.vel) > 1e-6;
        break;
    }
}

static void writeReg(int addr, uint16_t v) {
    if (addr == 2048) {
        if (v == 1 && (g_sim.machineStatus == 0 || g_sim.machineStatus == 13)) { g_sim.machineStatus = 2; g_sim.initStatus = 2; }
    } else if (addr == 2050) {
        g_sim.overrideReq = (int16_t)v;
    } else if (addr == 2057) {
        if (g_sim.driveConnectReq == 0 && v == 1 && g_sim.machineStatus == 2) g_sim.drivesAt = g_sim.now + 200;
        g_sim.driveConnectReq = v;
    } else if (addr == 2250) {
        g_sim.toolNo = (int16_t)v;
    } else if (addr >= 3300 && addr < 3300 + SIM_AXES) {
        const int r = addr - 3300;
        if ((int)v != g_sim.cmdWord[r]) {
            g_sim.cmdWord[r] = v;
            if (v != 0) act(r, v);
        }
    }
}

static uint16_t hold[8192];

static void writeHolding(int addr, uint16_t v) {
    hold[addr] = v;
    if (addr >= 3000 && addr < 3300 && (addr % 2) == 1) {   // a REAL lands with its high word
        const int base = addr - 1;
        uint32_t bits = ((uint32_t)hold[base + 1] << 16) | hold[base];
        float f;
        memcpy(&f, &bits, 4);
        const int r = (base % 100) / 2;
        if (base < 3100) g_sim.mtTarget[r] = f;
        else if (base < 3200) g_sim.mtVel[r] = f;
        else g_sim.mtAcc[r] = f;
    }
    writeReg(addr, v);
}

static uint16_t realWord(double v, int a) {
    float f = (float)v;
    uint32_t b;
    memcpy(&b, &f, 4);
    return (a % 2) ? (uint16_t)(b >> 16) : (uint16_t)(b & 0xFFFF);
}

static uint16_t inputReg(int a) {
    if (a < 2 * SIM_AXES) return realWord(g_sim.ax[a / 2].pos, a);
    if (a >= 100 && a < 100 + 2 * SIM_AXES) return realWord(g_sim.ax[(a - 100) / 2].cmd, a);
    if (a >= 200 && a < 200 + 2 * SIM_AXES) return realWord(g_sim.ax[(a - 200) / 2].velFb, a);
    if (a >= 900 && a < 900 + SIM_AXES) {
        const SimAxis &x = g_sim.ax[a - 900];
        return (uint16_t)((x.en ? 1 : 0) | (x.homed && !x.homing ? 2 : 0) | (!x.moving && !x.homing ? 4 : 0));
    }
    if (a >= 1350 && a < 1350 + SIM_AXES) return (uint16_t)g_sim.axisTag[a - 1350];
    switch (a) {
    case 1000: return (uint16_t)g_sim.machineStatus;
    case 1015: return g_sim.driveConnected ? 1 : 0;
    case 1151: return (uint16_t)g_sim.initStatus;
    case 1172: return (uint16_t)g_sim.toolNo;
    }
    return 0;
}

int rcnc_txn_locked(const uint8_t *pdu, size_t pdu_len, uint8_t *resp, size_t resp_max) {
    if (!g_sim.linkUp || pdu_len < 5) return -1;
    const int fc = pdu[0], addr = (pdu[1] << 8) | pdu[2], word = (pdu[3] << 8) | pdu[4];
    if (fc == 0x04) {
        if ((size_t)(2 + 2 * word) > resp_max) return -1;
        resp[0] = 4;
        resp[1] = (uint8_t)(2 * word);
        for (int i = 0; i < word; i++) {
            uint16_t v = inputReg(addr + i);
            resp[2 + 2 * i] = (uint8_t)(v >> 8);
            resp[3 + 2 * i] = (uint8_t)v;
        }
        return 2 + 2 * word;
    }
    if (fc == 0x06) {
        writeHolding(addr, (uint16_t)word);
    } else if (fc == 0x10) {
        if (word > 32) return -1;   // the shared-memory link carries at most 32 registers per write
        for (int i = 0; i < word; i++) writeHolding(addr + i, (uint16_t)((pdu[6 + 2 * i] << 8) | pdu[7 + 2 * i]));
    } else {
        return -1;
    }
    memcpy(resp, pdu, 5);
    return 5;
}

int rcnc_read_input_regs(int addr, int qty, uint16_t *regs) {
    uint8_t pdu[5] = {0x04, (uint8_t)(addr >> 8), (uint8_t)addr, (uint8_t)(qty >> 8), (uint8_t)qty};
    uint8_t resp[256];
    if (rcnc_txn_locked(pdu, 5, resp, sizeof(resp)) < 2 + 2 * qty) return -1;
    for (int i = 0; i < qty; i++) regs[i] = (uint16_t)((resp[2 + 2 * i] << 8) | resp[3 + 2 * i]);
    return 0;
}

int robocnc_write_param_int(int addr, int val) {
    uint8_t pdu[5] = {0x06, (uint8_t)(addr >> 8), (uint8_t)addr, (uint8_t)((uint16_t)val >> 8), (uint8_t)val};
    uint8_t resp[8];
    return rcnc_txn_locked(pdu, 5, resp, sizeof(resp)) >= 5 ? 1 : -1;
}

int robocnc_write_param_real(int addr, float val) {
    uint32_t b;
    memcpy(&b, &val, 4);
    uint8_t pdu[10] = {0x10, (uint8_t)(addr >> 8), (uint8_t)addr, 0, 2, 4,
                       (uint8_t)(b >> 8), (uint8_t)b, (uint8_t)(b >> 24), (uint8_t)(b >> 16)};
    uint8_t resp[8];
    return rcnc_txn_locked(pdu, 10, resp, sizeof(resp)) >= 5 ? 1 : -1;
}

// one millisecond of a trapezoid move toward the target
static void step1ms(SimAxis &a) {
    const double dt = 0.001;
    if (a.moving) {
        const double d = a.target - a.cmd;
        const double dir = d > 0 ? 1.0 : -1.0;
        const double brake = a.vel * a.vel / (2 * a.acc);
        double want;
        if (std::fabs(d) <= brake + 1e-9 && a.vel * dir > 0) want = 0.0;    // braking into the target
        else want = dir * a.vmax;
        if (a.vel < want) a.vel = std::min(want, a.vel + a.acc * dt);
        else a.vel = std::max(want, a.vel - a.acc * dt);
        a.cmd += a.vel * dt;
        if ((std::fabs(a.target - a.cmd) < 1e-4 && std::fabs(a.vel) < a.acc * dt * 2) ||
            ((a.target - a.cmd) * dir < 0 && std::fabs(a.vel) < a.acc * dt * 2)) {
            a.cmd = a.target;
            a.vel = 0;
            a.moving = false;
        }
    }
    // the feedback: the command 2 ms late
    a.pos = a.cmd - a.vel * 0.002;
    a.velFb = a.vel;
}

void simTick(long ms) {
    for (long k = 0; k < ms; k++) {
        g_sim.now += 1;
        if (g_sim.drivesAt >= 0 && g_sim.now >= g_sim.drivesAt) { g_sim.driveConnected = true; g_sim.drivesAt = -1; }
        for (int r = 0; r < SIM_AXES; r++) {
            SimAxis &a = g_sim.ax[r];
            if (a.homing && g_sim.now >= a.homeUntil) { a.homing = false; a.homed = true; a.cmd = 0.0; a.vel = 0; }
            step1ms(a);
        }
    }
}
