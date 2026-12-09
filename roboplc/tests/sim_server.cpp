// The rig PLC program and the simulated robocnc as one "rig" on a Modbus/TCP port, in real time:
// the UI (../../ui) can then be run against the real program on a PC.
//   sim_server PORT
// Holding registers = the program's %QW (FC3 / FC6 / FC16). One scan every 10 ms; robocnc ticks
// with it. The rig axis: robocnc address 0, axis_id 0.
#include <cstdio>
#include "generated.hpp"
#include "sim_robocnc.h"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <vector>

using namespace strucpp;

struct Reg { std::function<void(uint16_t)> set; std::function<uint16_t()> get; };
static Reg regs[1024];
template <class G> static void bindReg(int a, G &g) {
    regs[a].set = [&g](uint16_t x) { g.write((decltype(g.read()))x); };
    regs[a].get = [&g]() { return (uint16_t)g.read(); };
}
static void bindAll() {
#define REG(addr, name) bindReg(addr, name);
#include "regmap.inc"
#undef REG
}

static int handle(const uint8_t *req, int len, uint8_t *rsp) {
    const int fc = req[0];
    auto u16 = [&](int i) { return (int)((req[i] << 8) | req[i + 1]); };
    auto ex = [&](int code) { rsp[0] = (uint8_t)(fc | 0x80); rsp[1] = (uint8_t)code; return 2; };
    if (fc == 3) {
        int a = u16(1), n = u16(3);
        if (n < 1 || n > 125 || a + n > 1024) return ex(2);
        rsp[0] = 3; rsp[1] = (uint8_t)(2 * n);
        for (int i = 0; i < n; i++) {
            uint16_t v = regs[a + i].get ? regs[a + i].get() : 0;
            rsp[2 + 2 * i] = v >> 8; rsp[3 + 2 * i] = v & 0xFF;
        }
        return 2 + 2 * n;
    }
    if (fc == 6) {
        int a = u16(1);
        if (a >= 1024 || !regs[a].set) return ex(2);
        regs[a].set((uint16_t)u16(3));
        memcpy(rsp, req, 5);
        return 5;
    }
    if (fc == 16) {
        int a = u16(1), n = u16(3);
        if (a + n > 1024) return ex(2);
        for (int i = 0; i < n; i++) if (regs[a + i].set) regs[a + i].set((uint16_t)u16(6 + 2 * i));
        memcpy(rsp, req, 5);
        return 5;
    }
    return ex(1);
}

int main(int argc, char **argv) {
    const int port = argc > 1 ? atoi(argv[1]) : 15502;
    static Configuration_CONFIG0 c;
    bindAll();
    simReset();
    g_sim.axisTag[0] = 0;
    g_sim.homeMs = 1500;

    int ls = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    sockaddr_in sa{};
    sa.sin_family = AF_INET;
    sa.sin_port = htons((uint16_t)port);
    sa.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(ls, (sockaddr *)&sa, sizeof(sa)) != 0 || listen(ls, 4) != 0) { perror("bind"); return 1; }
    std::printf("SST810 rig sim on 127.0.0.1:%d\n", port);
    std::fflush(stdout);

    std::vector<int> cl;
    std::vector<std::vector<uint8_t>> buf;
    auto t0 = std::chrono::steady_clock::now();
    long scans = 0;
    for (;;) {
        auto now = std::chrono::steady_clock::now();
        long due = (long)(std::chrono::duration_cast<std::chrono::milliseconds>(now - t0).count() / 10);
        while (scans < due) {
            __CURRENT_TIME_NS = (int64_t)scans * 10000000LL;
            simTick(10);
            c.INSTANCE0.run();
            scans++;
        }
        fd_set rf;
        FD_ZERO(&rf);
        FD_SET(ls, &rf);
        int mx = ls;
        for (int s : cl) { FD_SET(s, &rf); if (s > mx) mx = s; }
        timeval tv{0, 2000};
        if (select(mx + 1, &rf, nullptr, nullptr, &tv) <= 0) continue;
        if (FD_ISSET(ls, &rf)) {
            int s = accept(ls, nullptr, nullptr);
            if (s >= 0) {
                setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
                if (cl.size() >= 4) close(s); else { cl.push_back(s); buf.emplace_back(); }
            }
        }
        for (size_t k = 0; k < cl.size(); k++) {
            if (!FD_ISSET(cl[k], &rf)) continue;
            uint8_t tmp[1024];
            ssize_t n = recv(cl[k], tmp, sizeof(tmp), 0);
            if (n <= 0) { close(cl[k]); cl.erase(cl.begin() + k); buf.erase(buf.begin() + k); k--; continue; }
            buf[k].insert(buf[k].end(), tmp, tmp + n);
            while (buf[k].size() >= 7) {
                const int ln = (buf[k][4] << 8) | buf[k][5];
                if ((int)buf[k].size() < 6 + ln) break;
                uint8_t rsp[300];
                const int rl = handle(buf[k].data() + 7, ln - 1, rsp + 7);
                memcpy(rsp, buf[k].data(), 7);
                rsp[4] = (uint8_t)((rl + 1) >> 8); rsp[5] = (uint8_t)(rl + 1);
                send(cl[k], rsp, 7 + rl, MSG_NOSIGNAL);
                buf[k].erase(buf[k].begin(), buf[k].begin() + 6 + ln);
            }
        }
    }
}
