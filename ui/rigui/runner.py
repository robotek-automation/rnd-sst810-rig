"""One test, start to result: the gates, both logs, the comparison.

    1 sensor   streaming at full rate with its motion values (sensor.gate)
    2 rig      PLC link, switched on, enabled, referenced, no test running
    3 test     Start: the sensor log and the rig log open under one stamp, then the PLC runs the plan
    4 data     both logs fill; the test is stopped if the sensor stream is lost for 2 s
    5 compare  when the rig log closes (5 s after the end), the sensor log closes too and, if the
               test ran to its end, the two are compared
    6 result   PASS/FAIL and the report (report-<stamp>.txt/.json beside the logs)

Files, all in the data folder: rig-<stamp>.csv/.json, sensor-<stamp>.csv, report-<stamp>.*.
"""
import os
import threading
import time
import traceback
from datetime import datetime

from . import sensor as sensormod

TICK_S = 0.2
PLC_LOST_S = 10.0


def rig_gate(s):
    if not s.get("connected"):
        return False, "no PLC: " + (s.get("error") or "")
    if s["seq"] == 1:
        return False, "a test is running"
    for k, why in (("on", "switch the rig on"), ("ready", "the machine is not ready: " + s["machine_text"]),
                   ("enabled", "enable the axis"), ("homed", "reference the axis")):
        if not s[k]:
            return False, why
    if s["moving"]:
        return False, "the axis is moving"
    return True, "ready at %.3f deg" % s["pos"]


class Runner(threading.Thread):
    def __init__(self, config, rig, sensor, analyse):
        super().__init__(daemon=True)
        self.config, self.rig, self.sensor, self.analyse = config, rig, sensor, analyse
        self.lock = threading.Lock()
        self.state = "idle"     # idle | running | comparing | result | aborted
        self.run_info = None    # {"stamp", "rig_log", "sensor_log", "why", "verdict", "ok", "report"}
        self.report = None      # the last comparison (with the plot data), for the page
        self.report_id = 0
        self.lost_since = None
        self.plc_lost_since = None
        self.last_seq = 0
        self.abort_why = ""

    # ---- from the HTTP threads
    def status(self, rig, sen):
        with self.lock:
            info = dict(self.run_info) if self.run_info else None
            st = self.state
        ok_s, why_s = sen["gate"], sen["gate_text"]
        ok_r, why_r = rig_gate(rig)
        return {"state": st, "sensor_ok": ok_s, "sensor_why": why_s, "rig_ok": ok_r, "rig_why": why_r,
                "can_start": ok_s and ok_r and st not in ("running", "comparing"),
                "run": info, "report_id": self.report_id}

    def start_test(self):
        with self.lock:
            if self.state in ("running", "comparing"):
                return {"ok": False, "error": "a test is already running"}
        sen = self.sensor.snapshot()
        if not sen["gate"]:
            return {"ok": False, "error": "sensor: " + sen["gate_text"]}
        ok, why = rig_gate(self.rig.snapshot())
        if not ok:
            return {"ok": False, "error": "rig: " + why}
        test = self.config.test()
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
            self.run_info = {"stamp": stamp, "test": test["name"],
                             "rig_log": "rig-%s.csv" % stamp, "sensor_log": os.path.basename(spath),
                             "started": datetime.now().strftime("%H:%M:%S"), "why": "", "verdict": "", "ok": None}
            self.lost_since = self.plc_lost_since = None
            self.last_seq = 1
            self.abort_why = ""
        return {"ok": True, "stamp": stamp}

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
        with self.lock:
            if self.state != "running":
                return
            info = self.run_info
        now = time.time()
        rig = self.rig.snapshot()
        sen = self.sensor.snapshot()
        if rig.get("connected"):
            self.plc_lost_since = None
            self.last_seq = rig["seq"]
            if rig["seq"] == 1 and not sen["gate"]:
                if self.lost_since is None:
                    self.lost_since = now
                elif now - self.lost_since >= sensormod.GATE_LOST_S and not self.abort_why:
                    self.abort_why = "sensor lost: " + sen["gate_text"]
                    self.rig.request("cmd", cmd="stop")
            else:
                self.lost_since = None
            if rig["seq"] >= 3 and not self.abort_why:
                self.abort_why = "%s: %s" % (rig["seq_text"], rig["err_text"])
            rig_log_open = rig.get("log") is not None and rig["log"]["file"] == info["rig_log"]
        else:
            if self.plc_lost_since is None:
                self.plc_lost_since = now
            if now - self.plc_lost_since < PLC_LOST_S:
                return
            self.abort_why = self.abort_why or "the PLC link was lost: " + (rig.get("error") or "")
            self.rig.close_log()
            rig_log_open = False
        if rig_log_open:
            return
        # the rig log closed: the test is over
        self.sensor.close_log()
        if self.last_seq != 2 or self.abort_why:
            with self.lock:
                self.state = "aborted"
                info["why"] = self.abort_why or "the test did not run to its end"
            return
        with self.lock:
            self.state = "comparing"
        try:
            rep = self.analyse(info["rig_log"], info["sensor_log"], None)
            self.set_report(rep)
            with self.lock:
                self.state = "result"
                info["verdict"], info["ok"] = rep["verdict"], rep["ok"]
                info["report"] = os.path.basename(rep.get("saved", ""))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            with self.lock:
                self.state = "aborted"
                info["why"] = "the comparison failed: %s" % e
