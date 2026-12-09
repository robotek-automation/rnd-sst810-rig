"""The UI's settings file (rig_config.json beside the launcher): the PLC address, the sensor's
port, the test plan, the comparison thresholds and where the logs go. Kept across upgrades by the installer."""
import copy
import json
import os
import threading

DEFAULTS = {
    "plc_host": "192.168.0.10",
    "plc_port": 502,
    "data_dir": "",            # "" = Documents\SST810 Rig (Windows), ~/SST810-Rig elsewhere
    "sensor": {
        "port": "",              # COM port of the SST810 (or tcp:<host>:<port>); the last one used
        "baud": 115200,          # fixed: the sensor is set up for 115200, ASCII, 100 Hz, motion on
    },
    "plan": {
        "angles": [0, 10, 20, 30, 0, -10, -20, -30, 0],
        "hold_s": 30,
        "move_v": 10.0,          # deg/s
        "move_a": 50,            # deg/s2
        "limit": 35.0,           # deg
        "swings": [
            {"on": True, "a": 5.0, "v": 10.0, "acc": 50, "n": 5},
            {"on": True, "a": 15.0, "v": 20.0, "acc": 100, "n": 5},
            {"on": True, "a": 30.0, "v": 30.0, "acc": 100, "n": 5},
            {"on": False, "a": 10.0, "v": 40.0, "acc": 300, "n": 10},
        ],
        "final_s": 60,
        "do_holds": True,
        "do_swings": True,
        "do_return": True,
        "axis_id": 0,
    },
    "check": {
        "settle_s": 5.0,         # the first seconds of every hold are not judged
        "hold_tol": 0.10,        # deg: sensor vs axis at every hold
        "noise_tol": 0.02,       # deg: 1 sigma at rest
        "drift_tol": 0.05,       # deg: change within one hold
        "dyn_tol": 0.50,         # deg: p99 error while swinging (latency compensated)
        "rate_tol": 5.0,         # %: gyro gain against the axis speed
        "gain_tol": 3.0,         # %: angle gain against the axis
    },
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        data = {}
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
        self.data = _merge(DEFAULTS, data)

    def get(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def update(self, part):
        with self.lock:
            self.data = _merge(self.data, part)
            if self.path:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, indent=2)
                os.replace(tmp, self.path)
            return copy.deepcopy(self.data)

    def data_dir(self):
        d = self.get().get("data_dir") or ""
        if not d:
            if os.name == "nt":
                d = os.path.join(os.path.expanduser("~"), "Documents", "SST810 Rig")
            else:
                d = os.path.join(os.path.expanduser("~"), "SST810-Rig")
        os.makedirs(d, exist_ok=True)
        return d


def plan_seconds(plan):
    """A rough duration of the plan, s (moves at trapezoid speed, holds, swings)."""
    def move(d, v, a):
        d = abs(d)
        if v <= 0 or a <= 0:
            return 0.0
        if d >= v * v / a:
            return d / v + v / a
        return 2 * (d / a) ** 0.5

    t, pos = 0.0, 0.0
    mv, ma = float(plan["move_v"]), float(plan["move_a"])
    if plan.get("do_holds"):
        for x in plan["angles"]:
            t += move(x - pos, mv, ma) + plan["hold_s"]
            pos = x
    if plan.get("do_swings"):
        for s in plan["swings"]:
            if not s.get("on"):
                continue
            a, v, acc = float(s["a"]), float(s["v"]), float(s["acc"])
            t += move(pos, mv, ma) + move(a, v, acc)
            t += int(s["n"]) * 2 * move(2 * a, v, acc) - move(2 * a, v, acc) + move(a, v, acc)
            t += plan["hold_s"]
            pos = 0.0
    if plan.get("do_return"):
        t += move(pos, mv, ma) + plan["final_s"]
    return t
