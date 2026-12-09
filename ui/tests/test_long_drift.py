#!/usr/bin/env python3
"""The long-hold drift judgement on synthetic 1 s-averaged logs (the 24 h drift test's way of
logging), without waiting hours: 40 min at 0, 2 x 1 h at +15 (one long hold), 40 min at 0.
A sensor that stays put must PASS "Long-term drift"; one whose reading creeps 0.1 deg over the
two hours at +15 (a scale drift: nothing at 0) must FAIL it.

    python3 ui/tests/test_long_drift.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rigui import analysis, config  # noqa: E402


def make(creep):
    rnd = random.Random(5)
    rig, sen = [], {k: [] for k in ("t",) + analysis.SENSOR_COLS + analysis.AVG_COLS}
    t, run = 1.0e9, 0
    plan = [(0.0, 2400), (15.0, 3600), (15.0, 3600), (0.0, 2400)]
    pos = 0.0
    t15 = None
    for tgt, secs in plan:
        for _ in range(6):                       # the move (or a 0-distance move): act 1
            pos += (tgt - pos) / 2
            rig.append({"t": t, "act": 1, "run": run, "seq": 1, "target": tgt, "pos": pos, "vel_drive": 0.0})
            t += 1
        pos = tgt
        run += 1
        if tgt == 15.0 and t15 is None:
            t15 = t
        for _ in range(secs):
            rig.append({"t": t, "act": 2, "run": run, "seq": 1, "target": tgt, "pos": pos, "vel_drive": 0.0})
            t += 1
    analysis.axis_speed(rig)
    for r in rig:
        ts = r["t"] + 0.3
        th = r["pos"]
        drift = creep * min(1.0, max(0.0, (ts - t15) / 7200.0)) if t15 and th > 1 else 0.0
        a = math.radians(th)
        row = {"t": ts, "angle_x_deg": -(th + 0.4 + drift + rnd.gauss(0, 0.0005)), "angle_y_deg": 0.05,
               "acc_x": 0.002, "acc_y": -math.sin(a), "acc_z": math.cos(a),
               "gyro_x": rnd.gauss(0, 0.01), "gyro_y": 0.0, "gyro_z": 0.0,
               "n": 100, "angle_x_std": 0.004, "angle_y_std": 0.004}
        for k in sen:
            sen[k].append(row[k])
    sen["avg"] = True
    return rig, sen


def main():
    check = dict(config.CHECK, settle_s=60.0)
    for creep, want in ((0.0, True), (0.1, False)):
        rig, sen = make(creep)
        rep = analysis.analyse(rig, sen, check)
        c = {x["name"]: x for x in rep["checks"]}
        ld = c.get("Long-term drift")
        assert ld is not None, [x["name"] for x in rep["checks"]]
        print("%s  creep %.2f deg -> Long-term drift %s: %s; long holds %s" % (
            "ok " if ld["result"] == want else "BAD", creep, "PASS" if ld["result"] else "FAIL", ld["value"],
            [(x["target"], x["hours"], x["range"]) for x in rep["long_holds"]]))
        assert ld["result"] == want
        assert len(rep["long_holds"]) == 3, rep["long_holds"]          # 0, 15 (2 h as one), 0
        assert c["Holds: noise"]["result"], c["Holds: noise"]
        assert c["Sensor stream"]["result"], c["Sensor stream"]
    print("LONG DRIFT PASS")


if __name__ == "__main__":
    main()
