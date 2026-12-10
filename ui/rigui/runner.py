"""The rig, automatic: one Start, the rest by itself.

    prepare   the sensor streaming, the PLC answering, the rig switched on (robocnc INIT, the
              drives), the axis enabled and at rest -- each step waits for its answer and says
              in plain words why when it does not come
    test      the sensor log and the rig log open under one stamp, the PLC runs the plan; watched
              all along: the axis moving and following its command, the sensor streaming and
              following the axis, the PLC link
    compare   when the rig log closes (5 s after the end): PASS/FAIL, report-<stamp>.* beside the logs
    next      the next test of the set; the rig stays on

Stop ends the test and the set. No reference is needed: the comparison takes its zero from the
first hold. The sensor is found by itself: the port of last time, else every serial port in turn
until one streams.

Files, all in the data folder: rig-<stamp>.csv/.json, sensor-<stamp>.csv, report-<stamp>.*.
"""
import collections
import math
import os
import threading
import time
import traceback
from datetime import datetime

from . import sensor as sensormod
from .config import plan_seconds

TICK_S = 0.2
PLC_LOST_S = 10.0

# preparing: how long each step may take
T_SENSOR, T_PLC, T_ON, T_ENABLE, T_REST = 30.0, 15.0, 120.0, 8.0, 30.0
# watching a test
STILL_S = 3.0          # a move with the axis not moving for this long: "the axis does not move"
STILL_DEG = 0.02
LAG_DEG, LAG_S = 1.5, 0.5     # behind its command by more, for longer: "does not follow"
SENSOR_OFF_DEG, SENSOR_OFF_S = 3.0, 2.0   # the sensor this far from the axis (vs the first hold)
FIND_S = 4.0           # how long one port is given to stream while looking for the sensor
TRACE_S = 120.0        # the live plot: the last 2 minutes
TRACE_MAX = 400        # points sent to the page

MACHINE_ADVICE = {
    11: "robocnc could not initialise: check that the RoboStudio project was applied to the board",
    12: "robocnc did not initialise in time: restart the board",
    13: "the drives did not connect: are the AKDs powered and on the EtherCAT cable?",
    14: "robocnc or the drives dropped: check the AKD display for a fault, then press Start again",
    15: "robocnc has no axis with the rig's axis_id 0: check the RoboStudio project",
}


CANDS = ("X", "-X", "Y", "-Y")     # which sensor angle follows the axis, and its sign
GCANDS = ("gx", "-gx", "gy", "-gy", "gz", "-gz")   # which gyro turns with it


def gyro_value(name, last):
    v = last.get("gyro_" + name[-1]) if last else None
    return None if v is None else (-v if name.startswith("-") else v)


def cand_value(name, x, y):
    v = x if name.endswith("X") else y
    return None if v is None else (-v if name.startswith("-") else v)


PLC_OLD = ("the PLC program on the board is older than this screen (it gives no 10 ms axis samples, so "
          "nothing could be logged or drawn): upload roboplc/ again with the RoboPLC Suite")


def live_diff(rig, sen, which=None):
    """The sensor angle that follows the axis (which: learnt from motion, see Runner._learn), and
    sensor - axis. Before it is learnt: the one closest to the axis. None while either side has no
    value."""
    last = sen.get("last") if sen.get("connected") else None
    if not rig.get("connected") or not last:
        return None
    pos, x, y = rig["pos"], last.get("angle_x"), last.get("angle_y")
    names = [which] if which in CANDS else CANDS
    best = None
    for n in names:
        v = cand_value(n, x, y)
        if v is not None and (best is None or abs(v - pos) < abs(best[1] - pos)):
            best = (n, v)
    if best is None:
        return None
    return {"which": best[0], "sensor": round(best[1], 4), "diff": round(best[1] - pos, 4),
            "learnt": which in CANDS}


GIDX = {"gx": 3, "gy": 4, "gz": 5}


def _figure(sr, rr, which, gw, t0, t1, t_start, nbins=600):
    """The live figure from every sample (sensor ~100 Hz, axis and its command every 10 ms), in
    time bins: position and speed as the bin's mean, acceleration as the change of the binned
    speed. So the curves are continuous (a little wobbly where the data is), never 5 snapshots a
    second. The command's curves and the following error (command - axis) show whether the drive
    follows: stops where the command stops, without overshoot or ringing."""
    if len(sr) < 10 or len(rr) < 5 or t1 <= t0:
        return None
    B = max(0.1, (t1 - t0) / nbins)
    n = int((t1 - t0) / B) + 1
    acc = {k: [0.0] * n for k in ("pos", "vel", "ang", "gyr", "cmd", "cvel", "fe")}
    cnt = {k: [0] * n for k in acc}

    def add(k, t, v):
        if v is None:
            return
        i = int((t - t0) / B)
        if 0 <= i < n:
            acc[k][i] += v
            cnt[k][i] += 1
    for i, (t, p, c) in enumerate(rr):
        add("pos", t, p)
        add("cmd", t, c)
        add("fe", t, c - p)
        if 0 < i < len(rr) - 1:
            (ta, pa, ca), (tb, pb, cb) = rr[i - 1], rr[i + 1]
            if 0 < tb - ta < 0.5:
                add("vel", t, (pb - pa) / (tb - ta))
                add("cvel", t, (cb - ca) / (tb - ta))
    gi = GIDX.get(gw[-2:]) if gw else None
    gs = -1.0 if gw and gw.startswith("-") else 1.0
    for x in sr:
        add("ang", x[0], cand_value(which, x[1], x[2]))
        if gi is not None and x[gi] is not None:
            add("gyr", x[0], gs * x[gi])
    m = {k: [acc[k][i] / cnt[k][i] if cnt[k][i] else None for i in range(n)] for k in acc}

    def deriv(v):
        out = [None] * n
        for i in range(1, n - 1):
            if v[i - 1] is not None and v[i + 1] is not None:
                out[i] = (v[i + 1] - v[i - 1]) / (2 * B)
        return out
    aa, sa, ca = deriv(m["vel"]), deriv(m["gyr"]), deriv(m["cvel"])
    r = lambda v, k: None if v is None else round(v, k)  # noqa: E731
    dif = lambda a, b, k: None if a is None or b is None else round(b - a, k)  # noqa: E731
    return {"t": [round(t0 + (i + 0.5) * B - t_start, 2) for i in range(n)],
            "axis": [r(v, 4) for v in m["pos"]], "sensor": [r(v, 4) for v in m["ang"]],
            "diff": [dif(a, b, 4) for a, b in zip(m["pos"], m["ang"])],
            "vel": [r(v, 3) for v in m["vel"]], "gyro": [r(v, 3) for v in m["gyr"]],
            "dvel": [dif(a, b, 3) for a, b in zip(m["vel"], m["gyr"])],
            "acc": [r(v, 1) for v in aa], "sacc": [r(v, 1) for v in sa],
            "dacc": [dif(a, b, 1) for a, b in zip(aa, sa)],
            "cmd": [r(v, 4) for v in m["cmd"]], "cvel": [r(v, 3) for v in m["cvel"]],
            "cacc": [r(v, 1) for v in ca], "ferr": [r(v, 4) for v in m["fe"]],
            "sacc_from": "the gyro's change (live); the result uses the accelerometer"}


class Runner(threading.Thread):
    def __init__(self, config, rig, sensor, analyse):
        super().__init__(daemon=True)
        self.config, self.rig, self.sensor, self.analyse = config, rig, sensor, analyse
        self.lock = threading.Lock()
        self.state = "idle"      # idle | preparing | running | comparing | done
        self.queue = []          # test ids still to run, this one first
        self.set_name = ""
        self.total = 0
        self.results = []        # [{"test", "stamp", "ok", "verdict", "why"}] of this Start
        self.step = ""           # what it does now, in words
        self.error = ""          # why it stopped, in words ("" = it did not)
        self.run_info = None
        self.report = None
        self.report_id = 0
        self.prep = None
        self.w = {}              # the watch's own state for the running test
        self.find_t = None
        self.find_i = 0
        self.find_note = ""
        self.events = collections.deque(maxlen=60)   # what happened, newest last, for the page
        self.which = config.get()["sensor"].get("angle") or None   # the sensor angle that follows the axis
        self.hist = collections.deque(maxlen=300)   # (pos, x, y, speed, last) of the last minute, to learn them
        self.gwhich = config.get()["sensor"].get("gyro") or None     # the gyro that turns with the axis

    # ---- from the HTTP threads
    def status(self, rig, sen):
        busy, why = self._busy_why(rig, sen)
        with self.lock:
            return {"state": self.state, "step": self.step, "error": self.error,
                    "set": {"name": self.set_name, "index": self.total - len(self.queue) + (1 if self.queue else 0),
                            "total": self.total} if self.total else None,
                    "results": list(self.results), "run": dict(self.run_info) if self.run_info else None,
                    "report_id": self.report_id, "can_start": not busy, "why_not": why,
                    "sensor_note": self.find_note, "live": live_diff(rig, sen, self.which),
                    "live_test": self._live_test(), "events": list(self.events)[::-1]}

    def _busy_why(self, rig, sen):
        with self.lock:
            st = self.state
        if st in ("preparing", "running", "comparing"):
            return True, "a test is running"
        if not rig.get("connected"):
            return True, "no answer from the PLC at %s: is the board on and RoboPLC running?" % rig.get("host", "")
        if rig.get("plc_old"):
            return True, PLC_OLD
        return False, ""

    def start_run(self, ids=None, name=""):
        """Start one test or a set (ids, in order). The rest happens in the thread."""
        if not ids:
            return {"ok": False, "error": "no test chosen"}
        for tid in ids:
            self.config.test(tid)                 # ValueError for an unknown one
        busy, why = self._busy_why(self.rig.snapshot(), self.sensor.snapshot())
        if busy:
            return {"ok": False, "error": why}
        with self.lock:
            self.queue = list(ids)
            self.total = len(ids)
            self.set_name = name
            self.results = []
            self.error = ""
            self.run_info = None
            self.state = "preparing"
            self._prep("sensor")
        self._event("info", "Start: " + (name or self.config.test(ids[0])["name"]))
        return {"ok": True}

    def stop(self):
        """Stop: the test stops (a controlled stop), the set ends."""
        with self.lock:
            st = self.state
            self.queue = self.queue[:1]      # the test now running ends the Start
        r = self.rig.request("cmd", cmd="stop")
        if st == "preparing":
            self._end("stopped by the operator")
        elif st == "running":
            self.w["why"] = self.w.get("why") or "stopped by the operator"
        return r if not r.get("ok") else {"ok": True}

    def get_report(self):
        with self.lock:
            return self.report

    def set_report(self, rep):
        with self.lock:
            self.report = rep
            self.report_id += 1

    # ---- the thread
    def run(self):
        while True:
            time.sleep(TICK_S)
            try:
                self._tick()
            except Exception:  # noqa: BLE001
                traceback.print_exc()

    def _tick(self):
        now = time.time()
        rig = self.rig.snapshot()
        sen = self.sensor.snapshot()
        with self.lock:
            st = self.state
        self._learn(rig, sen)
        if st not in ("running", "comparing"):
            self._find_sensor(now, sen)
        if st == "preparing":
            self._prepare(now, rig, sen)
        elif st == "running":
            self._watch(now, rig, sen)

    def _say(self, text):
        with self.lock:
            self.step = text

    def _event(self, kind, text):
        """kind: info | ok | err. Shown on the page, newest first."""
        with self.lock:
            self.events.append({"t": datetime.now().strftime("%H:%M:%S"), "kind": kind, "text": text})

    def _end(self, why=""):
        """The Start is over (all tests done, or one could not go on)."""
        with self.lock:
            st, res = self.state, list(self.results)
        if why:
            self._event("err", ("Could not start: " if st == "preparing" else "Stopped: ") + why)
        elif len(res) > 1:
            n = sum(1 for r in res if r["ok"])
            self._event("ok" if n == len(res) else "err", "Set finished: %d of %d passed" % (n, len(res)))
        with self.lock:
            self.queue = []
            self.state = "done"
            self.error = why
            self.step = ""
            self.prep = None

    # ---- which sensor angle follows the axis
    def _learn(self, rig, sen):
        """The candidate whose difference to the axis stays steadiest while the axis moves over
        more than 2 deg. Kept (and saved) until motion shows another one clearly better."""
        last = sen.get("last") if sen.get("connected") else None
        if not rig.get("connected") or not last or last.get("angle_x") is None:
            return
        self.hist.append((rig["pos"], last["angle_x"], last.get("angle_y"), rig.get("vel_pos"), dict(last)))
        ps = [h[0] for h in self.hist]
        if len(ps) < 20 or max(ps) - min(ps) < 2.0:
            return
        self._learn_gyro()
        sd = {}
        for n in CANDS:
            d = [cand_value(n, x, y) - p for p, x, y, _, _ in self.hist if cand_value(n, x, y) is not None]
            if len(d) > 10:
                m = sum(d) / len(d)
                sd[n] = math.sqrt(sum((v - m) ** 2 for v in d) / len(d))
        if not sd:
            return
        best = min(sd, key=sd.get)
        rest = sorted(v for k, v in sd.items() if k != best)
        if best != self.which and (not rest or sd[best] < 0.3 * rest[0]):
            with self.lock:
                self.which = best
            self.config.update({"sensor": {"angle": best}})
            self._event("info", "the inclinometer's %s angle follows the axis" % best)

    def _learn_gyro(self):
        mv = [(v, lst) for _, _, _, v, lst in self.hist if v is not None and abs(v) > 1.0]
        if len(mv) < 15:
            return
        sd = {}
        for n in GCANDS:
            d = [gyro_value(n, lst) - v for v, lst in mv if gyro_value(n, lst) is not None]
            if len(d) > 10:
                m = sum(d) / len(d)
                sd[n] = math.sqrt(sum((x - m) ** 2 for x in d) / len(d))
        if not sd:
            return
        best = min(sd, key=sd.get)
        rest = sorted(v for k, v in sd.items() if k != best)
        if best != self.gwhich and (not rest or sd[best] < 0.3 * rest[0]):
            with self.lock:
                self.gwhich = best
            self.config.update({"sensor": {"gyro": best}})
            self._event("info", "the sensor's %s gyro turns with the axis" % best)

    # ---- finding the sensor
    def _find_sensor(self, now, sen):
        c = self.config.get()["sensor"]
        if not c.get("auto", True):
            self.find_note = ""
            return
        if sen["connected"] and sen["age_s"] is not None and sen["age_s"] < 1.0:
            self.find_t = None
            self.find_note = ""
            if c["port"] != sen["want"]:
                self.config.update({"sensor": {"port": sen["want"]}})
            return
        if sen["want"] and (self.find_t is None or now - self.find_t < FIND_S):
            if self.find_t is None:
                self.find_t = now          # opened at start-up: give it its time
            return
        cands = [c["port"]] if c["port"] else []
        cands += [p["port"] for p in sensormod.list_ports() if p["port"] not in cands]
        if not cands:
            self.find_note = "no serial port on this PC: plug in the sensor's USB adapter"
            return
        port = cands[self.find_i % len(cands)]
        self.find_i += 1
        self.find_note = "looking for the sensor on %s" % port
        self.sensor.connect(port)
        self.find_t = now

    # ---- preparing
    def _prep(self, step):
        self.prep = {"step": step, "t": time.time(), "sent": False, "retry": 0}

    def _cmd(self, cmd):
        r = self.rig.request("cmd", cmd=cmd)
        return r.get("ok"), r.get("error", "")

    def _prepare(self, now, rig, sen):
        p = self.prep
        if p is None:
            return
        age = now - p["t"]
        step = p["step"]
        if step == "sensor":
            self._say("waiting for the sensor" + (": " + self.find_note if self.find_note else ""))
            if sen["gate"]:
                if p["sent"]:
                    self._event("ok", "sensor found: " + sen["want"])
                self._prep("plc")
            elif not p["sent"]:
                p["sent"] = True          # (waited: say when it comes)
            elif age > T_SENSOR:
                self._end("the sensor is not ready: " + (self.find_note or sen["gate_text"]))
        elif step == "plc":
            self._say("connecting to the PLC")
            if rig.get("connected"):
                self._prep("on")
            elif age > T_PLC:
                self._end("no answer from the PLC at %s: is the board on and RoboPLC running? (%s)"
                          % (rig.get("host", ""), rig.get("error", "")))
        elif step == "on":
            m = rig["machine"]
            if rig["on"] and rig["ready"]:
                if p["sent"]:
                    self._event("ok", "rig switched on")
                self._prep("enable")
                return
            if m == 15:
                self._end(MACHINE_ADVICE[15])
                return
            if m >= 11 and p["sent"]:
                if p["retry"] == 0:            # one more try: off, then on
                    self._cmd("machine_off")
                    p.update(sent=False, retry=1, t=now)
                    return
                self._end("the rig could not be switched on: %s. %s"
                          % (rig["machine_text"], MACHINE_ADVICE.get(m, "")))
                return
            if not p["sent"]:
                ok, err = self._cmd("machine_on")
                if not ok:
                    self._end("the rig could not be switched on: " + err)
                    return
                p["sent"] = True
            self._say("switching the rig on: " + rig["machine_text"])
            if age > T_ON:
                self._end("the rig did not get ready in %d s: %s. %s"
                          % (T_ON, rig["machine_text"], MACHINE_ADVICE.get(m, "")))
        elif step == "enable":
            self._say("enabling the axis")
            if rig["enabled"]:
                if p["sent"]:
                    self._event("ok", "axis enabled at %.3f deg" % rig["pos"])
                self._prep("rest")
                return
            if not p["sent"] or (age > T_ENABLE and p["retry"] == 0):
                if p["sent"]:
                    p.update(retry=1, t=now)
                self._cmd("clear_fault")
                ok, err = self._cmd("enable")
                if not ok:
                    self._end("the axis could not be enabled: " + err)
                    return
                p["sent"] = True
            elif age > T_ENABLE:
                self._end("the axis does not enable: a drive fault? Look at the AKD's display (an F code), "
                          "fix it, then press Start again")
        elif step == "rest":
            self._say("waiting for the axis to stand still")
            if not rig["moving"] and rig["seq"] != 1:
                self._prep("start")
            elif age > T_REST:
                self._end("the axis does not come to rest")
        elif step == "start":
            with self.lock:
                tid = self.queue[0] if self.queue else None
            if tid is None:
                self._end()
                return
            r = self._start_test(tid, rig, sen)
            if not r.get("ok"):
                self._end("the test could not start: " + r.get("error", ""))

    def _start_test(self, tid, rig, sen):
        test = self.config.test(tid)
        test["minutes"] = round(plan_seconds(test["plan"]) / 60.0, 1)
        d = self.config.data_dir()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        spath = os.path.join(d, "sensor-%s.csv" % stamp)
        self.sensor.open_log(spath, average_s=test["log"] == "1s")
        r = self.rig.request("cmd", cmd="start", stamp=stamp, plan=test["plan"], test=test,
                             sensor_log=os.path.basename(spath), sensor_port=sen["want"])
        if not r.get("ok"):
            self.sensor.close_log()
            try:
                os.remove(spath)
            except OSError:
                pass
            return r
        with self.lock:
            self.state = "running"
            self.prep = None
            self.run_info = {"stamp": stamp, "test": test["name"], "test_id": tid,
                             "minutes": test.get("minutes"),
                             "rig_log": "rig-%s.csv" % stamp, "sensor_log": os.path.basename(spath),
                             "started": datetime.now().strftime("%H:%M:%S"), "why": "", "verdict": "", "ok": None}
            self.step = "running " + test["name"]
        self._event("info", "%s started (%s), about %.0f min" % (test["name"], stamp, test.get("minutes") or 0))
        self.w = {"lost": None, "plc_lost": None, "seq": 1, "why": "", "pos": rig["pos"], "pos_t": time.time(),
                  "lag": None, "act": None, "act_t": time.time(), "d0": None, "off": None,
                  "t0": time.time(), "check": test["check"], "segs": collections.OrderedDict()}
        return {"ok": True}

    # ---- watching the test
    def _stop_test(self, why):
        if not self.w["why"]:
            self.w["why"] = why
            self.rig.request("cmd", cmd="stop")

    def _watch(self, now, rig, sen):
        w = self.w
        with self.lock:
            info = self.run_info
        if rig.get("connected"):
            w["plc_lost"] = None
            w["seq"] = rig["seq"]
            if rig["seq"] == 1 and rig.get("plc_old"):
                self._stop_test(PLC_OLD)
                return
            if rig["seq"] == 1:
                self._watch_motion(now, rig, sen)
                if not sen["gate"]:
                    if w["lost"] is None:
                        w["lost"] = now
                    elif now - w["lost"] >= sensormod.GATE_LOST_S:
                        self._stop_test("the sensor stream was lost: " + sen["gate_text"])
                else:
                    w["lost"] = None
                self._say(self._now_text(rig, info))
            if rig["seq"] >= 3 and not w["why"]:
                w["why"] = rig["err_text"]
            if rig["seq"] != 1:          # ended or stopped: the logs close 5 s later
                self._say(("stopping: " + w["why"]) if w["why"] else "finishing: closing the logs")
            rig_log_open = rig.get("log") is not None and rig["log"]["file"] == info["rig_log"]
        else:
            if w["plc_lost"] is None:
                w["plc_lost"] = now
            if now - w["plc_lost"] < PLC_LOST_S:
                return
            w["why"] = w["why"] or "the PLC link was lost: " + (rig.get("error") or "")
            self.rig.close_log()
            rig_log_open = False
        if rig_log_open:
            return
        # the rig log closed: the test is over
        self.sensor.close_log()
        if w["seq"] != 2 or w["why"]:
            why = w["why"] or "the test did not run to its end"
            with self.lock:
                info["why"] = why
                self.results.append({"test": info["test"], "stamp": info["stamp"], "ok": None,
                                     "verdict": "stopped: " + why})
            self._end(why)
            return
        with self.lock:
            self.state = "comparing"
            self.step = "comparing the logs"
        try:
            rep = self.analyse(info["rig_log"], info["sensor_log"], None)
            self.set_report(rep)
            with self.lock:
                info["verdict"], info["ok"] = rep["verdict"], rep["ok"]
                info["report"] = os.path.basename(rep.get("saved", ""))
                self.results.append({"test": info["test"], "stamp": info["stamp"], "ok": rep["ok"],
                                     "verdict": rep["verdict"]})
            self._event("ok" if rep["ok"] else "err", "%s: %s" % (info["test"], rep["verdict"]))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            with self.lock:
                self.results.append({"test": info["test"], "stamp": info["stamp"], "ok": None,
                                     "verdict": "the comparison failed: %s" % e})
            self._end("the comparison failed: %s" % e)
            return
        with self.lock:
            self.queue = self.queue[1:]
            more = bool(self.queue)
            if more:
                self.state = "preparing"
                self._prep("sensor")
        if not more:
            self._end()

    def _watch_motion(self, now, rig, sen):
        """What a person watching the rig would see go wrong, said at once."""
        w = self.w
        pos = rig["pos"]
        if abs(pos - w["pos"]) > STILL_DEG or rig["target"] != w.get("tgt") or rig["act"] != w["act"]:
            w["pos"], w["pos_t"], w["tgt"] = pos, now, rig["target"]
        if rig["act"] in (1, 3) and abs(rig["target"] - pos) > 0.3 and now - w["pos_t"] > STILL_S:
            self._stop_test("the axis does not move: it stays at %.2f deg on its way to %.2f deg "
                            "(drive disabled, a brake, or the arm blocked?)" % (pos, rig["target"]))
            return
        lag = abs(rig["cmdpos"] - pos)
        if lag > LAG_DEG:
            if w["lag"] is None:
                w["lag"] = now
            elif now - w["lag"] > LAG_S:
                self._stop_test("the axis does not follow its command: %.2f deg behind (drive tuning, "
                                "or the arm is blocked)" % lag)
                return
        else:
            w["lag"] = None
        if rig["act"] != w["act"]:
            w["act"], w["act_t"] = rig["act"], now
        self._record(now, rig, sen)
        d = live_diff(rig, sen, self.which)
        d0 = self._first_hold(d["which"]) if d is not None else None
        if rig["act"] == 2 and d is not None and d0 is not None and now - w["act_t"] > 3.0:
            if abs(d["diff"] - d0) > SENSOR_OFF_DEG:
                if w["off"] is None:
                    w["off"] = now
                elif now - w["off"] > SENSOR_OFF_S:
                    self._stop_test("the sensor does not follow the axis: %.1f deg apart at rest "
                                    "(is it loose on the arm?)" % abs(d["diff"] - d0))
            else:
                w["off"] = None

    # ---- the live view of the test (5 Hz; the result comes from the full logs at the end)
    def _record(self, now, rig, sen):
        """Running sums per hold / swing set, for every candidate angle (the one that follows the
        axis may be learnt only once it moves), and the plot's points."""
        w = self.w
        last = sen.get("last") if sen.get("connected") else None
        if not last or last.get("angle_x") is None:
            return
        x, y, pos = last["angle_x"], last.get("angle_y"), rig["pos"]
        with self.lock:          # the page reads these (status -> _live_test) under the same lock
            act, run = rig["act"], rig["run"]
            if act == 2 and now - w["act_t"] >= float(w["check"].get("settle_s", 5)):
                kind, tgt = "hold", rig["target"]
            elif act == 3:
                kind, tgt = "swing", None
            else:
                return
            seg = w["segs"].setdefault(run, {"run": run, "kind": kind, "target": tgt, "c": {}})
            for n in CANDS:
                v = cand_value(n, x, y)
                if v is None:
                    continue
                dv = v - pos
                c = seg["c"].setdefault(n, {"n": 0, "s": 0.0, "ss": 0.0, "lo": dv, "hi": dv})
                c["n"] += 1          # running sums: a hold of hours stays a few numbers
                c["s"] += dv
                c["ss"] += dv * dv
                c["lo"], c["hi"] = min(c["lo"], dv), max(c["hi"], dv)

    def _first_hold(self, which):
        """The mean sensor - axis over the first hold, for this candidate (the live zero)."""
        for sg in self.w.get("segs", {}).values():
            if sg["kind"] == "hold" and which in sg["c"]:
                c = sg["c"][which]
                return c["s"] / c["n"]
        return None

    def _live_test(self):
        """The running (or last) test seen live: one row per hold / swing set, and the plot.
        Called under self.lock."""
        w = self.w
        if not w or "segs" not in w:
            return None
        ck = w["check"]
        t_now = time.time()
        t0 = max(w["t0"], t_now - TRACE_S)
        sr = self.sensor.window(t0)
        rr = self.rig.window(t0)
        which = self.which
        if which not in CANDS:          # not learnt yet: the one closest to the axis now
            if not sr or not rr:
                return None
            p, x, y = rr[-1][1], sr[-1][1], sr[-1][2]
            which = min((n for n in CANDS if cand_value(n, x, y) is not None),
                        key=lambda n: abs(cand_value(n, x, y) - p))
        d0 = self._first_hold(which)
        rows = []
        for sg in w["segs"].values():
            c = sg["c"].get(which)
            if not c:
                continue
            n = c["n"]
            m = c["s"] / n
            sd = math.sqrt(max(0.0, c["ss"] / n - m * m))
            r = {"run": sg["run"], "kind": sg["kind"], "n": n, "sd": round(sd, 4)}
            if sg["kind"] == "hold":
                eps = None if d0 is None else m - d0
                r.update(target=round(sg["target"], 2), eps=None if eps is None else round(eps, 4),
                         limit=ck.get("hold_tol"), ok=None if eps is None else abs(eps) <= ck.get("hold_tol", 0.1))
            else:
                base = d0 if d0 is not None else m
                r.update(eps=round(max(abs(c["hi"] - base), abs(c["lo"] - base)), 4),
                         limit=ck.get("dyn_tol"), ok=None)
            rows.append(r)
        return {"rows": rows, "zero": None if d0 is None else round(d0, 4), "which": which, "gyro": self.gwhich,
                "trace": _figure(sr, rr, which, self.gwhich, t0, t_now, w["t0"])}

    @staticmethod
    def _now_text(rig, info):
        t = info["test"] + ": " + rig["phase_text"] + ", " + rig["act_text"]
        if rig["phase"] == 1:
            t += " at angle %d" % (rig["step"] + 1)
        if rig["phase"] == 2:
            t += ", set %d" % (rig["step"] + 1) + (", cycle %d" % rig["cycle"] if rig["cycle"] else "")
        if rig["act"] == 2 and rig["left_s"] > 0:
            t += ", %.0f s left" % rig["left_s"]
        return t
