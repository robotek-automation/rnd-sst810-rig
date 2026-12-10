"""The PLC link: one thread, one Modbus/TCP connection to the rig's PLC (:502).

20 times a second it reads the PLC's status block (200..293) and, while a log is open, writes
one row per axis sample: the PLC keeps its last 16 samples (one per 10 ms scan, each with its
board time and a running count), so every sample is logged although a poll takes 5 of them,
and a count that jumps by more than 16 is counted as missed samples. Every 0.5 s it changes the heartbeat: the PLC stops
a running test when the UI is gone for 3 s. Commands and the plan go out from the same thread.

TIME OF A SAMPLE. The rig log is compared with the sensor's log (sensor.py), which stamps every
sensor reading with this PC's clock. A sample's PC time is its board time plus the board-to-PC
offset; the offset is the smallest (PC receive time - board time) seen over the last 10 s, i.e.
the poll that came back fastest. So a slow poll does not shift its sample in time.
"""
import collections
import csv
import json
import os
import queue
import threading
import time
from datetime import datetime

from . import contract as C
from .modbus import ModbusError, ModbusTCP, s16

POLL_S = 0.05
HEARTBEAT_S = 0.5
LOG_FIELDS = ["t_unix", "t_board_ms", "seq", "phase", "act", "run", "step", "cycle",
              "target_deg", "pos_deg", "cmd_deg", "vel_dps", "smp"]


def dint(lo, hi):
    v = ((hi & 0xFFFF) << 16) | (lo & 0xFFFF)
    return v - (1 << 32) if v & 0x80000000 else v


def decode(regs):
    """The status block (registers 200..OUT_END) -> a dict."""
    r = {n: s16(regs[a - C.OUT_BASE]) for n, a, _ in C.UI_OUT}
    g = lambda n: regs[C.OUT[n] - C.OUT_BASE]  # noqa: E731
    f = r["S_FLAGS"] & 0xFFFF
    return {
        "scan": r["S_SCAN"] & 0xFFFF,
        "machine": r["S_MACHINE"],
        "machine_text": C.MACHINE.get(r["S_MACHINE"], str(r["S_MACHINE"])),
        "link": bool(f & 1), "enabled": bool(f & 2), "homed": bool(f & 4), "moving": bool(f & 8),
        "drives": bool(f & 16), "ready": bool(f & 32), "on": bool(f & 64),
        "seq": r["S_SEQ"], "seq_text": C.SEQ_STATE.get(r["S_SEQ"], str(r["S_SEQ"])),
        "err": r["S_ERR"], "err_text": C.ERR.get(r["S_ERR"], str(r["S_ERR"])),
        "phase": r["S_PHASE"], "phase_text": C.PHASE.get(r["S_PHASE"], ""),
        "act": r["S_ACT"], "act_text": C.ACT.get(r["S_ACT"], ""),
        "step": r["S_STEP"], "cycle": r["S_CYCLE"], "run": r["S_RUN"], "nruns": r["S_NRUNS"],
        "left_s": float(r["S_LEFT"]),
        "cmd_last": r["S_CMD_LAST"], "refused": r["S_REFUSED"],
        "refused_text": C.ERR.get(r["S_REFUSED"], ""), "cmd_count": r["S_CMD_COUNT"] & 0xFFFF,
        "nc_status": r["S_NC_STATUS"], "addr": r["S_ADDR"],
        "pos": dint(g("S_POS_LO"), g("S_POS_HI")) / 1e6,
        "cmdpos": dint(g("S_CMDPOS_LO"), g("S_CMDPOS_HI")) / 1e6,
        "vel": dint(g("S_VEL_LO"), g("S_VEL_HI")) / 1e3,
        "target": dint(g("S_TGT_LO"), g("S_TGT_HI")) / 1e6,
        "board_ms": dint(g("S_TMS_LO"), g("S_TMS_HI")),
        "smp_n": r["S_SMP_N"] & 0xFFFF,
        # (pos, board time low word, following error deg, segment)
        "ring": [(dint(g("S_R%02d_POS_LO" % i), g("S_R%02d_POS_HI" % i)) / 1e6,
                  g("S_R%02d_TMS_LO" % i) & 0xFFFF, s16(g("S_R%02d_FERR" % i)) / 1e4,
                  s16(g("S_R%02d_SEG" % i))) for i in range(C.N_RING)],
    }


def plan_registers(plan):
    """The plan (config 'plan') -> [(address, [words])] for the PLC's GVL_UI_IN."""
    w = lambda v: int(round(v)) & 0xFFFF  # noqa: E731
    angles = [float(a) for a in plan["angles"]][:C.N_ANG]
    swings = [s for s in plan["swings"] if s.get("on")][:C.N_SW]
    phases = (1 if plan.get("do_holds") else 0) | (2 if plan.get("do_swings") else 0) | \
             (4 if plan.get("do_return") else 0)
    head = [w(plan["hold_s"]), w(float(plan["move_v"]) * 10), w(plan["move_a"]),
            w(float(plan["limit"]) * 100), len(angles), len(swings), phases, 0,
            w(plan["final_s"]), w(plan.get("axis_id", 0))]
    angs = [w(a * 100) for a in angles] + [0] * (C.N_ANG - len(angles))
    sw = []
    for s in swings:
        sw += [w(float(s["a"]) * 100), w(float(s["v"]) * 10), w(s["acc"]), w(s["n"])]
    sw += [0] * (4 * C.N_SW - len(sw))
    return [(C.IN["P_HOLD_S"], head), (C.IN["P_ANG_00"], angs), (C.IN["P_SW0_A"], sw)]


class RigLink(threading.Thread):
    def __init__(self, config):
        super().__init__(daemon=True)
        self.config = config
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.status = {"connected": False, "error": "not connected yet"}
        self.offsets = collections.deque()
        self.offset = None
        self.log = None          # {"path", "fh", "writer", "rows", "end_at", "flushed"}
        self.last_board_ms = None
        self.last_n = None       # the count of the last axis sample taken from the ring
        self.missed = 0          # axis samples lost since the program started (the ring overran)
        self.taken = 0
        self.no_smp_since = None # board ms when the PLC was seen scanning without 10 ms samples
        self.speed = collections.deque()   # (board ms, pos) of the last 0.2 s: the shown speed
        self.ring = collections.deque(maxlen=15000)  # (PC time, pos, commanded pos) of every sample (10 ms): 2.5 min, the live figure
        self.hb = 0
        self.stop_flag = False

    # ---- called from the HTTP threads
    def snapshot(self):
        with self.lock:
            s = dict(self.status)
            lg = self.log
            s["log"] = None if lg is None else {"file": os.path.basename(lg["path"]), "rows": lg["rows"]}
            return s

    def window(self, t0):
        """Every axis sample since t0, on this PC's clock."""
        with self.lock:
            out = [x for x in self.ring if x[0] >= t0]
        return out

    def request(self, kind, **kw):
        """Queue an action for the link thread and wait for its answer (at most 3 s)."""
        done = queue.Queue()
        self.q.put((kind, kw, done))
        try:
            return done.get(timeout=3.0)
        except queue.Empty:
            return {"ok": False, "error": "the PLC link did not answer"}

    # ---- the thread
    def run(self):
        m = None
        host = None
        next_hb = 0.0
        while not self.stop_flag:
            cfg = self.config.get()
            if m is None or host != (cfg["plc_host"], int(cfg["plc_port"])):
                if m:
                    m.close()
                host = (cfg["plc_host"], int(cfg["plc_port"]))
                m = ModbusTCP(host[0], host[1], timeout=1.0)
                self.offsets.clear()
                self.offset = None
                self.no_smp_since = None
            t_loop = time.time()
            try:
                if not m.connected:
                    m.connect()
                # actions first, so a Stop goes out at once
                while True:
                    try:
                        kind, kw, done = self.q.get_nowait()
                    except queue.Empty:
                        break
                    done.put(self._action(m, kind, kw))
                if t_loop >= next_hb:
                    self.hb = (self.hb + 1) & 0x7FFF
                    m.write_reg(C.IN["UI_HEARTBEAT"], self.hb)
                    next_hb = t_loop + HEARTBEAT_S
                t0 = time.time()
                regs = m.read_holding(C.OUT_BASE, C.OUT_END - C.OUT_BASE + 1)
                t1 = time.time()
                st = decode(regs)
                self._sample(st, t1)
                self._log_end(st, t1)
                del st["ring"]
                st.update(connected=True, error="", host="%s:%d" % host,
                          rtt_ms=round((t1 - t0) * 1000, 1))
                with self.lock:
                    self.status = st
            except (OSError, ConnectionError, ModbusError) as e:
                m.close()
                self._fail_actions(str(e))
                with self.lock:
                    self.status = {"connected": False, "error": "%s:%d: %s" % (host[0], host[1], e),
                                   "host": "%s:%d" % host}
                time.sleep(1.0)
                continue
            time.sleep(max(0.0, POLL_S - (time.time() - t_loop)))

    def _fail_actions(self, why):
        while True:
            try:
                _, _, done = self.q.get_nowait()
            except queue.Empty:
                return
            done.put({"ok": False, "error": "no connection to the PLC: " + why})

    def _action(self, m, kind, kw):
        if kind == "cmd":
            code = C.CMD[kw["cmd"]]
            if kw["cmd"] in ("start", "goto"):
                # the test's plan (start), or the selected test's (go to: its limit and move speed)
                plan = kw.get("plan") or self.config.test()["plan"]
                for addr, words in plan_registers(plan):
                    m.write_regs(addr, words)
            if kw["cmd"] == "goto":      # after the plan: its block covers P_GOTO with 0
                m.write_reg(C.IN["P_GOTO"], int(round(float(kw["target"]) * 100)) & 0xFFFF)
            before = decode(m.read_holding(C.OUT_BASE, C.OUT_END - C.OUT_BASE + 1))["cmd_count"]
            m.write_reg(C.IN["UI_CMD"], code)
            # the PLC takes it within a scan or two: report whether it was refused
            for _ in range(20):
                time.sleep(0.02)
                st = decode(m.read_holding(C.OUT_BASE, C.OUT_END - C.OUT_BASE + 1))
                if st["cmd_count"] != before:
                    if st["cmd_last"] < 0:
                        return {"ok": False, "error": "refused: " + st["refused_text"]}
                    if kw["cmd"] == "start":
                        self._open_log(kw["stamp"], kw["test"], {k: kw.get(k) for k in ("sensor_log", "sensor_port")})
                    return {"ok": True}
            return {"ok": False, "error": "the PLC did not take the command (is the program running?)"}
        return {"ok": False, "error": "unknown action"}

    # ---- the log
    def _open_log(self, stamp, test, extra):
        """The test's log; it closes 5 s after the test ends (or by close_log). A test logged as
        "1s" gets one row a second (and one at every change of segment), not one per sample."""
        self.close_log()
        d = self.config.data_dir()
        path = os.path.join(d, "rig-%s.csv" % stamp)
        fh = open(path, "w", newline="", encoding="utf-8")
        wr = csv.writer(fh)
        wr.writerow(LOG_FIELDS)
        cfg = self.config.get()
        with open(os.path.join(d, "rig-%s.json" % stamp), "w", encoding="utf-8") as js:
            json.dump({"started": datetime.now().isoformat(timespec="seconds"), "plc": cfg["plc_host"],
                       "test_id": test["id"], "test_name": test["name"], "log": test["log"],
                       "plan": test["plan"], "check": test["check"], **extra}, js, indent=2)
        with self.lock:
            self.log = {"path": path, "fh": fh, "writer": wr, "rows": 0, "end_at": None, "flushed": time.time(),
                        "every_s": 1.0 if test["log"] == "1s" else 0.0, "last_t": 0.0, "last_seg": None}

    def close_log(self):
        with self.lock:
            lg, self.log = self.log, None
        if lg:
            lg["fh"].close()

    def _new_samples(self, st):
        """The ring's samples not taken yet, oldest first: [(count, pos, board ms, run, act, cmd)].
        A slot has the low word of its board time: the rest is the newest sample's (S_TMS), at
        most N_RING scans later."""
        n = st["smp_n"]
        if self.last_n is None:
            d = 1
        else:
            d = (n - self.last_n) & 0xFFFF
            if d > 1000:                   # the PLC program restarted: start again
                d = 1
            elif d > C.N_RING:
                self.missed += d - C.N_RING
                d = C.N_RING
        self.last_n = n
        out = []
        for c in range(n - d + 1, n + 1):
            pos, lo, fe, seg = st["ring"][c & (C.N_RING - 1)]
            b = st["board_ms"] - ((st["board_ms"] - lo) & 0xFFFF)
            if self.last_board_ms is None or b > self.last_board_ms or b < self.last_board_ms - 1000:
                out.append((c & 0xFFFF, pos, b, seg >> 2, seg & 3, pos + fe))
                self.last_board_ms = b
        self.taken += len(out)
        return out

    def _sample(self, st, t_recv):
        prev = self.last_board_ms
        has = bool(st["smp_n"] or any(x[1] for x in st["ring"]))
        smp = self._new_samples(st) if has else []
        st["smp_missed"], st["smp_taken"] = self.missed, self.taken
        # a PLC program older than this screen scans (its clock runs) but fills no sample ring:
        # nothing could be logged or drawn, so say so instead of running blind
        b = st["board_ms"]
        if has or self.no_smp_since is None or b < self.no_smp_since:
            self.no_smp_since = None if has else b
        st["plc_old"] = self.no_smp_since is not None and b - self.no_smp_since > 2000
        if not smp:
            st["offset_ms"] = None if self.offset is None else \
                round((t_recv - st["board_ms"] / 1000.0 - self.offset) * 1000, 1)
            (b0, p0), (b1, p1) = (self.speed[0], self.speed[-1]) if self.speed else ((0, 0), (0, 0))
            st["vel_pos"] = (p1 - p0) / ((b1 - b0) / 1000.0) if b1 > b0 else 0.0
            return
        b = smp[-1][2]
        # the board-to-PC offset: the fastest answer of the last 10 s (from the newest sample)
        if prev is not None and b < prev - 1000:
            self.offsets.clear()           # the board restarted (or its clock wrapped)
            self.speed.clear()
        self.offsets.append((t_recv, t_recv - b / 1000.0))
        while self.offsets and self.offsets[0][0] < t_recv - 10.0:
            self.offsets.popleft()
        self.offset = min(o for _, o in self.offsets)
        st["offset_ms"] = round((t_recv - b / 1000.0 - self.offset) * 1000, 1)
        # the screen's speed from the position (the drive's own speed is too noisy to read)
        for _, pos, bb, _, _, _ in smp:
            self.speed.append((bb, pos))
        while len(self.speed) > 2 and self.speed[-1][0] - self.speed[0][0] > 200:
            self.speed.popleft()
        (b0, p0), (b1, p1) = self.speed[0], self.speed[-1]
        st["vel_pos"] = (p1 - p0) / ((b1 - b0) / 1000.0) if b1 > b0 else 0.0
        with self.lock:
            for _, pos, bb, _, _, cmd in smp:
                self.ring.append((bb / 1000.0 + self.offset, pos, cmd))
            lg = self.log
            if lg is None:
                return
            for c, pos, bb, run, act, cmd in smp:
                seg = (st["seq"], run, act)       # each sample's own segment (the PLC's, at that scan)
                tb = bb / 1000.0 + self.offset
                if lg["every_s"]:
                    if seg == lg["last_seg"] and tb - lg["last_t"] < lg["every_s"]:
                        continue
                    lg["last_t"], lg["last_seg"] = tb, seg
                lg["writer"].writerow([
                    "%.4f" % tb, bb, st["seq"], st["phase"], act, run,
                    st["step"], st["cycle"], "%.6f" % st["target"], "%.6f" % pos,
                    "%.6f" % cmd, "%.4f" % st["vel"], c])
                lg["rows"] += 1
            if t_recv - lg["flushed"] > 2.0:
                lg["fh"].flush()
                lg["flushed"] = t_recv

    def _log_end(self, st, t_recv):
        """The log closes 5 s after the test ends (done, stopped or refused), at every poll: not
        only when new samples come, or a Stop would wait for samples that never come."""
        with self.lock:
            lg = self.log
            if lg is None:
                return
            if st["seq"] == 1:
                lg["end_at"] = None
            elif lg["end_at"] is None:
                lg["end_at"] = t_recv + 5.0
            close = lg["end_at"] is not None and t_recv >= lg["end_at"]
        if close:
            self.close_log()
