"""The UI's settings file (rig_config.json beside the launcher): the PLC address, the sensor's
port, the tests (each a plan, its limits and how it is logged) and where the logs go. Kept across upgrades by the installer."""
import copy
import json
import math
import os
import threading

def _sw(on, a, v, acc, n):
    return {"on": on, "a": a, "v": v, "acc": acc, "n": n}


OFF = _sw(False, 10.0, 10.0, 50, 5)

# What every test is judged by unless it says otherwise.
CHECK = {
    "settle_s": 5.0,         # the first seconds of every hold are not judged
    "hold_tol": 0.10,        # deg: sensor vs axis at every hold (zero = the first hold); includes the
                             # motor feedback's own error, so not tighter until that is known
    "noise_tol": 0.02,       # deg: 1 sigma at rest
    "drift_tol": 0.05,       # deg: change within one hold; range of the 10-min means in a long hold
    "dyn_tol": 0.50,         # deg: p99 error while swinging (latency taken out); slow swings only
    "amp_tol": 2.0,          # %: the swing's amplitude, sensor vs axis; slow swings only
    "rate_tol": 5.0,         # %: gyro gain against the axis speed
    "gain_tol": 3.0,         # %: angle gain against the axis
    "accel_reject": False,   # judge the rejection of sideways acceleration (the stress test)
    "int_tol": 1.0,          # %: integrated gyro vs the encoder (and vs its own angle), per motion
    "int_abs": 0.05,         # deg: plus this, per motion
    "lag_tol_ms": 20.0,      # ms: the angle behind its own gyro (the filter's delay; exact)
    "lever_m": 0.0,          # m: shaft to sensor, measured; 0 = not known (r is then only fitted)
    "lever_tol": 15.0,       # %: the fitted r against the measured one
}


def _plan(angles, hold_s, swings=(), final_s=30, move_v=10.0, move_a=50, do_return=True):
    sw = list(swings) + [OFF] * (4 - len(swings))
    return {"angles": angles, "hold_s": hold_s, "move_v": move_v, "move_a": move_a, "limit": 35.0,
            "swings": sw, "final_s": final_s, "do_holds": bool(angles), "do_swings": any(x["on"] for x in sw),
            "do_return": do_return, "axis_id": 0}


def _ship(a, period, n):
    """A swing set shaped like a ship's roll of amplitude a (deg) and period (s): the sine's peak
    speed 2 pi a / T and peak acceleration a (2 pi / T)^2."""
    w = 2 * math.pi / period
    return _sw(True, a, round(a * w, 1), max(1, round(a * w * w)), n)


# The standard tests, quick ones first, the overnight ones last. Kept in rig_config.json once
# saved: edit, copy or delete them on the screen.
TESTS = [
    {"id": "quick", "name": "Quick check", "log": "full", "in_all": False,
     "about": "Before every session and for every new unit: alive, right and plausible. Holds at 0 and "
              "+-10 deg, two short swing sets. Not in Run all tests: Static accuracy and Ship roll cover it.",
     "plan": _plan([0, 10, -10, 0], 20, [_sw(True, 5.0, 10.0, 50, 3), _sw(True, 15.0, 20.0, 100, 3)], 20),
     "check": {}},
    {"id": "static", "name": "Static accuracy", "log": "full",
     "about": "A staircase 0 .. +30 .. 0 .. -30 .. 0 in 10 deg steps, 60 s each: the angle at every step "
              "(within 0.1 deg: that includes the motor feedback's own error), the same angle reached from "
              "above and from below, noise and steadiness.",
     "plan": _plan([0, 10, 20, 30, 20, 10, 0, -10, -20, -30, -20, -10, 0], 60, do_return=False),
     "check": {"settle_s": 10.0, "drift_tol": 0.03}},
    {"id": "ship", "name": "Ship roll", "log": "full",
     "about": "Swings shaped like a ship's roll: 10 and 20 deg at 10 s, 30 deg at 8 s, 20 deg at 12 s, "
              "10 cycles each. The angle must follow (p99 0.5 deg, amplitude 1 +- 2 %), the gyro must read "
              "the speed. The latency is measured.",
     "plan": _plan([0], 30, [_ship(10.0, 10, 10), _ship(20.0, 10, 10), _ship(30.0, 8, 10), _ship(20.0, 12, 10)], 60),
     "check": {}},
    {"id": "stress", "name": "Acceleration stress", "log": "full",
     "about": "Fast swings (up to 40 deg/s, 200 deg/s2): the sideways acceleration at the sensor (lever arm "
              "x angular acceleration) throws the raw accelerometer's tilt off by degrees; the sensor's angle "
              "must be off by 3 x less. Too fast to judge the angle itself on this rig. The axis allows "
              "60 deg/s and 400 deg/s2: raise them here once the drive is tuned for it.",
     "plan": _plan([0], 20, [_sw(True, 5.0, 30.0, 200, 10), _sw(True, 10.0, 40.0, 200, 10),
                             _sw(True, 20.0, 40.0, 200, 6), _sw(True, 30.0, 40.0, 200, 4)], 30),
     "check": {"accel_reject": True}},
    {"id": "axis2", "name": "Second axis (sensor turned 90 deg)", "log": "full", "in_all": False,
     "about": "Turn the sensor 90 deg on the arm first, so its other angle turns with the shaft. Holds "
              "0 .. +-20 deg and two ship-roll swing sets. Not in Run all tests (the sensor is turned by hand).",
     "plan": _plan([0, 10, 20, -10, -20, 0], 30, [_ship(10.0, 10, 5), _ship(20.0, 10, 5)], 30),
     "check": {}},
    {"id": "endurance", "name": "Endurance roll (1 h)", "log": "full",
     "about": "One hour of 15 deg ship roll at 10 s: the error must not grow (first vs last minutes "
              "within 0.25 deg), the stream must not stop. Leave it running.",
     "plan": _plan([0], 60, [_ship(15.0, 10, 360)], 120),
     "check": {}},
    {"id": "drift", "name": "Drift at +-15 deg (24 h, overnight)", "log": "1s",
     "about": "3 h at 0 (warm-up), 9 h at +15, 9 h at -15, 3 h at 0. Logged as 1 s averages. The "
              "sensor-minus-axis must stay within 0.05 deg (range of its 10-min means) at each angle; "
              "drift that only shows at an angle is a scale drift. Note the room temperature at start and end.",
     "plan": _plan([0, 15, 15, 15, -15, -15, -15, 0], 10800, move_v=5.0, move_a=20, do_return=False),
     "check": {"settle_s": 60.0}},
]



def in_all(t):
    """Is the test part of Run all tests? (A test saved before the flag: all but these two.)"""
    return bool(t.get("in_all", t.get("id") not in ("quick", "axis2")))


def all_ids(tests):
    """Run all tests: every test in it, the shortest first."""
    return [t["id"] for t in sorted((t for t in tests if in_all(t)), key=lambda t: plan_seconds(t["plan"]))]


DEFAULTS = {
    "plc_host": "192.168.0.10",
    "plc_port": 502,
    "data_dir": "",            # "" = Documents\SST810 Rig (Windows), ~/SST810-Rig elsewhere
    "sensor": {
        "port": "",              # COM port of the SST810 (or tcp:<host>:<port>); the last one used
        "baud": 115200,          # fixed: the sensor is set up for 115200, ASCII, 100 Hz, motion on
        "auto": True,            # look for the sensor on every serial port until one streams
    },
    "test": "quick",           # the selected test
    "tests": TESTS,
}


BUILTIN = {t["id"]: t for t in TESTS}
PAGE_KEYS = ("minutes", "edited")      # added for the page, not part of a test


def _same(a, b):
    na = {k: v for k, v in a.items() if k not in PAGE_KEYS}
    nb = {k: v for k, v in b.items() if k not in PAGE_KEYS}
    na["in_all"], nb["in_all"] = in_all(a), in_all(b)
    return na == nb


def _in_force(saved):
    """The saved tests -> the tests in force. A built-in test not edited in the test editor is
    always this version's (so new defaults reach every PC); an edited one ("edited") and the
    user's own tests stay as saved; a deleted built-in stays deleted."""
    return [copy.deepcopy(BUILTIN[t["id"]]) if t.get("id") in BUILTIN and not t.get("edited") else t
            for t in saved]


def _mark(tests):
    """A built-in test that differs from this version's is "edited" (kept as saved from now on)."""
    for t in tests:
        b = BUILTIN.get(t.get("id"))
        if b is not None and not _same(t, b):
            t["edited"] = True
        else:
            t.pop("edited", None)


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
        if isinstance(data.get("tests"), list):
            self.data["tests"] = _in_force(data["tests"])

    def get(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def update(self, part):
        if "tests" in part:
            _mark(part["tests"])
        with self.lock:
            self.data = _merge(self.data, part)
            if self.path:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, indent=2)
                os.replace(tmp, self.path)
            return copy.deepcopy(self.data)

    def test(self, tid=None):
        """A test (the selected one by default), its check completed from CHECK."""
        c = self.get()
        tid = tid or c["test"]
        for t in c["tests"]:
            if t["id"] == tid:
                t["check"] = dict(CHECK, **t.get("check", {}))
                return t
        raise ValueError("no test %r" % tid)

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
