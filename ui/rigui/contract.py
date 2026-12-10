"""The rig's :502 register contract: the ONE place it is written down.

Holding register N = the PLC's %QW N. Every value is an INT word; a wide value is a DINT in two
words, LOW word first. tools/gen_project.py writes these as the located globals of the PLC
program (roboplc/project.json, groups GVL_UI_IN / GVL_UI_OUT); the UI imports this file.

Units: angles in 0.01 deg (parameters) or micro-degrees (DINT, measured values), speeds in
0.1 deg/s (parameters) or milli-deg/s (DINT, measured), accelerations in deg/s^2, times in s.
"""

# ---- the UI writes (the PLC reads; UI_CMD is cleared by the PLC once taken)
IN_BASE = 100
N_ANG = 16      # hold angles
N_SW = 4        # swing sets

UI_IN = [
    # name, address, documentation
    ("UI_HEARTBEAT", 100, "changed by the UI every 0.5 s; unchanged 3 s while a test runs = the test stops"),
    ("UI_CMD", 101, "command (CMD_* in SEQ), cleared by the PLC once taken"),
    ("P_HOLD_S", 102, "hold time at each angle and after each swing set, s"),
    ("P_MOVE_V", 103, "speed of the moves between holds, 0.1 deg/s"),
    ("P_MOVE_A", 104, "acceleration of the moves between holds, deg/s2"),
    ("P_LIMIT", 105, "no target beyond +-this, 0.01 deg"),
    ("P_NANG", 106, "number of hold angles used (0..16)"),
    ("P_NSW", 107, "number of swing sets used (0..4)"),
    ("P_PHASES", 108, "bit 0 holds, bit 1 swings, bit 2 the return hold at 0"),
    ("P_GOTO", 109, "target of the Go to command, 0.01 deg"),
    ("P_FINAL_S", 110, "the return hold at 0 at the end, s"),
    ("P_AXIS_ID", 111, "axis_id of the rig axis in the RoboStudio project (0)"),
]
UI_IN += [("P_ANG_%02d" % i, 112 + i, "hold angle %d, 0.01 deg" % i) for i in range(N_ANG)]
for j in range(N_SW):
    b = 128 + 4 * j
    UI_IN += [
        ("P_SW%d_A" % j, b, "swing set %d: amplitude (+-A around 0), 0.01 deg" % j),
        ("P_SW%d_V" % j, b + 1, "swing set %d: speed, 0.1 deg/s" % j),
        ("P_SW%d_ACC" % j, b + 2, "swing set %d: acceleration, deg/s2" % j),
        ("P_SW%d_N" % j, b + 3, "swing set %d: full cycles" % j),
    ]

# ---- the PLC writes (the UI reads 200..OUT_END in one request)
UI_OUT = [
    ("S_SCAN", 200, "scan counter (the PLC is alive)"),
    ("S_MACHINE", 201, "0 off, 1 robocnc initialising, 2 drives connecting, 3 ready; 11 INIT failed, 12 INIT timed out, 13 drives timed out, 14 robocnc or the drives dropped, 15 no axis with the rig's axis_id"),
    ("S_FLAGS", 202, "bit 0 robocnc link, 1 enabled, 2 referenced, 3 moving, 4 drives on, 5 machine ready, 6 machine switched on"),
    ("S_SEQ", 203, "test: 0 idle, 1 running, 2 done, 3 stopped, 4 error"),
    ("S_ERR", 204, "why the test stopped or a command was refused (ERR_* in SEQ)"),
    ("S_PHASE", 205, "0 none, 1 holds, 2 swings, 3 return hold"),
    ("S_ACT", 206, "0 none, 1 moving to the next point, 2 holding, 3 swinging"),
    ("S_STEP", 207, "hold angle index or swing set index"),
    ("S_CYCLE", 208, "swing cycle being run (1..N)"),
    ("S_RUN", 209, "segment number, +1 at every hold or swing set (0 = none yet)"),
    ("S_LEFT", 210, "time left in this hold, s (holds up to 32767 s = 9.1 h)"),
    ("S_CMD_LAST", 211, "the last command taken (negative: refused, S_REFUSED says why)"),
    ("S_NC_STATUS", 212, "robocnc MACHINE_STATUS"),
    ("S_ADDR", 213, "robocnc address of the rig axis (-1 none)"),
    ("S_POS_LO", 214, "axis position (drive feedback), micro-deg, DINT low word"),
    ("S_POS_HI", 215, "axis position, DINT high word"),
    ("S_CMDPOS_LO", 216, "commanded position, micro-deg, DINT low word"),
    ("S_CMDPOS_HI", 217, "commanded position, DINT high word"),
    ("S_VEL_LO", 218, "axis speed (drive feedback), milli-deg/s, DINT low word"),
    ("S_VEL_HI", 219, "axis speed, DINT high word"),
    ("S_TGT_LO", 220, "target of the running move, micro-deg, DINT low word"),
    ("S_TGT_HI", 221, "target, DINT high word"),
    ("S_TMS_LO", 222, "board time of the position sample, ms (monotonic), DINT low word"),
    ("S_TMS_HI", 223, "board time, DINT high word"),
    ("S_NRUNS", 224, "segments in the test plan (progress)"),
    ("S_REFUSED", 225, "why the last refused command was refused (ERR_*)"),
    ("S_CMD_COUNT", 226, "+1 at every command taken or refused (the UI sees its command was handled)"),
    ("S_SMP_N", 227, "+1 at every new axis sample (every PLC scan), wraps at 65536; sample n sits in ring slot n MOD N_RING"),
]
# The last N_RING axis samples (one per PLC scan, 10 ms): the UI reads them all at every poll
# (50 ms) and logs each new one, so no sample is lost while a poll is up to N_RING scans late.
# A slot keeps the low word of its board time (the UI takes the rest from S_TMS, at most N_RING
# scans newer) and the following error, so the commanded position is known at every sample too.
N_RING = 16
RING_BASE = 230
RING_W = 5      # words per slot
for i in range(N_RING):
    b = RING_BASE + RING_W * i
    UI_OUT += [
        ("S_R%02d_POS_LO" % i, b, "ring slot %d: axis position, micro-deg, DINT low word" % i),
        ("S_R%02d_POS_HI" % i, b + 1, "ring slot %d: axis position, DINT high word" % i),
        ("S_R%02d_TMS_LO" % i, b + 2, "ring slot %d: board time of the sample, ms, low 16 bits" % i),
        ("S_R%02d_FERR" % i, b + 3, "ring slot %d: following error = commanded - axis position, 0.0001 deg (held at +-3.2767 deg)" % i),
        ("S_R%02d_SEG" % i, b + 4, "ring slot %d: the test's segment at that sample: S_RUN * 4 + S_ACT" % i),
    ]
OUT_BASE = 200
OUT_END = max(a for _, a, _ in UI_OUT)

IN = {n: a for n, a, _ in UI_IN}
OUT = {n: a for n, a, _ in UI_OUT}

# ---- commands (UI_CMD) and their codes, the same in SEQ.st
CMD = {
    "machine_on": 1, "machine_off": 2, "enable": 3, "disable": 4, "reference": 5,
    "start": 6, "stop": 7, "goto": 8, "clear_fault": 9, "reset": 10,
}

SEQ_STATE = {0: "idle", 1: "running", 2: "done", 3: "stopped", 4: "error"}
PHASE = {0: "", 1: "holds", 2: "swings", 3: "return"}
ACT = {0: "idle", 1: "move", 2: "hold", 3: "swing"}
MACHINE = {0: "off", 1: "robocnc initialising", 2: "drives connecting", 3: "ready",
           11: "robocnc INIT failed", 12: "robocnc INIT timed out", 13: "drives did not connect",
           14: "robocnc or the drives dropped", 15: "no axis with the rig's axis_id"}
ERR = {
    0: "",
    1: "the machine is not ready (switch it on)",
    2: "the axis is not enabled",
    3: "(not used)",
    4: "a target is beyond the limit",
    5: "a parameter is out of range",
    6: "the UI was gone for 3 s: test stopped",
    7: "a move did not arrive in time",
    8: "the axis lost its enable or the machine dropped",
    9: "busy: a test is running",
    10: "stopped by the operator",
}
