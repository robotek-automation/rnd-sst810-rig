// Simulated robocnc at register level, for running the rig PLC program on a PC (sim_server.cpp).
// A trimmed robocnc register simulator, with what the rig adds:
// trapezoid moves at MT_ACC, the commanded position (POSOUT 100 + 2r) and the feedback speed
// (VELIN 200 + 2r). What the rig program relies on (robocnc docs/reference/plc_contract.md):
//   - RESET (0) until STATE_REQ 2048 = 1 (INIT), then READY (2) with INIT_STATUS 2
//   - DRIVE_CONNECT_REQ 2057: a 0 -> 1 edge (READY) connects the drives after 200 ms
//   - TOOL_ACTIVE 2250, OVERRIDE_REQ 2050 percent
//   - command word 3300 + r acts when it CHANGES to a non-zero code: 10 enable, 20 reference
//     (homing for homeMs, then homed where it stands = 0), 80 stop (ramps down), 91 clear fault,
//     99 disable, 101 absolute move to MT_TARGET 3000 + 2r at MT_VEL 3100 + 2r, MT_ACC 3200 + 2r
//   - FC4: POSIN 0 + 2r, POSOUT 100 + 2r, VELIN 200 + 2r (REAL lo-word-first), status 900 + r
//     (b0 enabled, b1 homed, b2 motion done), AXIS_ID_TAG 1350 + r, 1000 MACHINE_STATUS,
//     1015 DRIVE_CONNECTED, 1151 INIT_STATUS, 1172 ACTIVE_TOOL_NO
// The feedback follows the command 2 ms late. Time advances only in simTick(ms).
#ifndef SIM_ROBOCNC_H
#define SIM_ROBOCNC_H

enum { SIM_AXES = 50 };

struct SimAxis {
    bool en = false, homed = false, homing = false, moving = false;
    double cmd = 0.0, vel = 0.0;          // the commanded profile: position, speed
    double target = 0.0, vmax = 0.0, acc = 0.0;
    double pos = 0.0, velFb = 0.0;        // the feedback
    long homeUntil = 0;
};

struct SimRobocnc {
    int machineStatus = 0, initStatus = 0;
    int driveConnectReq = 0;
    bool driveConnected = false;
    long drivesAt = -1;
    int toolNo = 0, overrideReq = 100;
    bool linkUp = true;
    long now = 0, homeMs = 1000;
    SimAxis ax[SIM_AXES];
    float mtTarget[SIM_AXES] = {}, mtVel[SIM_AXES] = {}, mtAcc[SIM_AXES] = {};
    int cmdWord[SIM_AXES] = {};
    int axisTag[SIM_AXES];
    SimRobocnc() { for (int &x : axisTag) x = 0xFFFF; }
};

extern SimRobocnc g_sim;
void simReset();
void simTick(long ms);

#endif
