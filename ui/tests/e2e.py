#!/usr/bin/env python3
"""End-to-end test of the rig: the real PLC program on the simulated robocnc (roboplc/tests/run.sh
builds sim_server), a streaming fake sensor that follows the axis (stream_sensor.py, over TCP),
the UI server against both, driven through its HTTP API:

  the live values (axis, inclinometer, difference), ONE Start from a rig switched off and never
  referenced (it switches on and enables by itself) run to its end with the live table filling
  and compared automatically (PASS), the comparison again against synthetic sensor logs (a
  wrong-scale, an accelerometer-only and a stuck sensor must FAIL), Run all tests (two, the shortest first) in one
  Start, an operator stop and a lost sensor (the test stops, nothing is compared).

    python3 ui/tests/e2e.py SIM_SERVER [WORKDIR]

Scratch ports and a scratch HOME; both processes are stopped by pid at the end.
"""
import csv
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.dirname(HERE)
sys.path.insert(0, UI)
sys.path.insert(0, HERE)
from rigui import analysis  # noqa: E402
import fake_sensor  # noqa: E402

SIM_PORT, UI_PORT, SENSOR_PORT = 15782, 18796, 15783


def http(path, body=None, raw=False):
    url = "http://127.0.0.1:%d%s" % (UI_PORT, path)
    if body is None:
        req = urllib.request.Request(url)
    else:
        data = body if raw else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "text/csv" if raw else "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def wait(cond, secs, what):
    t0 = time.time()
    while time.time() - t0 < secs:
        s = http("/api/status")["rig"]
        if s.get("connected") and cond(s):
            return s
        time.sleep(0.1)
    raise SystemExit("FAIL: timed out waiting for %s: %s" % (what, http("/api/status")["rig"]))


def wait_all(cond, secs, what):
    t0 = time.time()
    while time.time() - t0 < secs:
        j = http("/api/status")
        if cond(j):
            return j
        time.sleep(0.1)
    j = http("/api/status")
    raise SystemExit("FAIL: timed out waiting for %s: flow %s, sensor %s" % (what, j["flow"], j["sensor"]))


def main():
    sim = sys.argv[1]
    work = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="rig_e2e_")
    os.makedirs(work, exist_ok=True)
    data = os.path.join(work, "data")
    shutil.rmtree(data, ignore_errors=True)
    cfgp = os.path.join(work, "rig_config.json")
    plan = {"angles": [0, 5, -5, 5, 0], "hold_s": 3, "move_v": 10, "move_a": 50, "limit": 35,
            "swings": [{"on": True, "a": 5, "v": 10, "acc": 50, "n": 2},
                       {"on": True, "a": 10, "v": 30, "acc": 200, "n": 2},
                       {"on": False, "a": 1, "v": 1, "acc": 1, "n": 1},
                       {"on": False, "a": 1, "v": 1, "acc": 1, "n": 1}],
            "final_s": 3, "do_holds": True, "do_swings": True, "do_return": True, "axis_id": 0}
    with open(cfgp, "w") as fh:
        avg_plan = dict(plan, angles=[0, 5, 5, -5, 0], hold_s=10, do_swings=False, do_return=False,
                        swings=[dict(x, on=False) for x in plan["swings"]])
        tests = [{"id": "e2e-avg", "name": "E2E 1 s averages", "log": "1s", "about": "", "plan": avg_plan,
                  "check": {"settle_s": 1.0}},
                 {"id": "e2e", "name": "E2E short", "log": "full", "about": "", "plan": plan,
                  "check": {"settle_s": 1.0}},
                 {"id": "e2e-out", "name": "E2E not in Run all", "log": "full", "about": "", "plan": plan,
                  "check": {"settle_s": 1.0}, "in_all": False}]
        json.dump({"plc_host": "127.0.0.1", "plc_port": SIM_PORT, "data_dir": data, "tests": tests, "test": "e2e",
                   "sensor": {"port": "", "baud": 115200, "auto": False}}, fh)   # no probing of this box's ttyS*
    env = dict(os.environ, HOME=work)
    procs = []
    try:
        procs.append(subprocess.Popen([sim, str(SIM_PORT)], stdout=open(os.path.join(work, "sim.log"), "w"),
                                      stderr=subprocess.STDOUT))
        time.sleep(0.3)
        fake = subprocess.Popen([sys.executable, os.path.join(HERE, "stream_sensor.py"), str(SENSOR_PORT),
                                 str(SIM_PORT)], stdout=open(os.path.join(work, "sensor.log"), "w"),
                                stderr=subprocess.STDOUT)
        procs.append(fake)
        procs.append(subprocess.Popen([sys.executable, os.path.join(UI, "server.py"), "--port", str(UI_PORT),
                                       "--config", cfgp], env=env, stdout=open(os.path.join(work, "ui.log"), "w"),
                                      stderr=subprocess.STDOUT))
        for _ in range(50):
            try:
                http("/api/status")
                break
            except OSError:
                time.sleep(0.1)
        wait(lambda s: True, 5, "the PLC link")
        s0 = http("/api/status")["rig"]
        assert not s0["on"] and not s0["enabled"] and not s0["homed"], s0
        assert http("/api/sensor/connect", {"port": "tcp:127.0.0.1:%d" % SENSOR_PORT})["ok"]
        j = wait_all(lambda j: j["sensor"]["gate"], 10, "the sensor gate")
        print("ok  sensor: %s" % j["sensor"]["gate_text"])
        j = wait_all(lambda j: j["flow"]["live"] is not None, 5, "the live values")
        lv = j["flow"]["live"]
        print("ok  live: axis %.3f, inclinometer (%s) %.3f, difference %+.4f deg" % (
            j["rig"]["pos"], lv["which"], lv["sensor"], lv["diff"]))
        bad = [dict(tests[0], plan=dict(plan, angles=[0, 50]))] + tests[1:]
        req = urllib.request.Request("http://127.0.0.1:%d/api/config" % UI_PORT, json.dumps({"tests": bad}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise SystemExit("FAIL: a hold angle beyond the limit was accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        print("ok  a plan beyond the limit is refused")
        r = http("/api/test/start", {"id": "e2e"})     # ONE Start: off, not referenced
        assert r["ok"], r
        try:                                   # a start goes only through the runner
            http("/api/cmd", {"cmd": "start"})
            raise SystemExit("FAIL: /api/cmd start was taken")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        t0 = time.time()
        seen = {"steps": [], "rows": 0, "trace": 0}

        def watch(j):
            f = j["flow"]
            st = (f["step"] or "").split(":")[0]
            if st and (not seen["steps"] or seen["steps"][-1] != st) and not st.startswith("running"):
                seen["steps"].append(st)
            lt = f.get("live_test")
            if lt and f["state"] == "running":
                seen["rows"] = max(seen["rows"], sum(1 for r in lt["rows"] if r["kind"] == "hold" and r["ok"] is not None))
                if lt["trace"]:
                    seen["trace"] = max(seen["trace"], len(lt["trace"]["t"]))
                    seen["vel"] = max(seen.get("vel", 0), sum(1 for v in lt["trace"]["gyro"] if v is not None))
                    seen["cvel"] = max(seen.get("cvel", 0), sum(1 for v in lt["trace"]["cvel"] if v))
                    seen["ferr"] = max(seen.get("ferr", 0.0), max(abs(v) for v in lt["trace"]["ferr"] if v is not None))
            return f["state"] == "done"
        j = wait_all(watch, 180, "the result")
        f = j["flow"]
        assert not f["error"] and len(f["results"]) == 1 and f["results"][0]["ok"] is not None, f
        print("ok  one Start: %s -> run, logged and compared in %.0f s: %s" % (
            " -> ".join(seen["steps"]), time.time() - t0, f["run"]["verdict"]))
        assert any("switching the rig on" in x for x in seen["steps"]), seen
        assert any("enabling" in x for x in seen["steps"]), seen
        assert not j["rig"]["homed"] and j["rig"]["enabled"], j["rig"]
        assert seen["rows"] >= 4 and seen["trace"] > 50 and seen.get("vel", 0) > 50, seen
        # the simulator's axis runs 2 ms behind its command: up to 0.06 deg at 30 deg/s
        assert seen["cvel"] > 20 and 0.005 < seen["ferr"] < 0.1, seen
        print("ok  never referenced; live table %d holds judged live, plot %d points" % (seen["rows"], seen["trace"]))
        rep = http("/api/flow/report")
        names = [c["name"] for c in rep["checks"]]
        for need in ("Holds: same angle again", "Swings: angle", "Swings: amplitude", "Gyro rate", "Gyro adds up",
                     "Angle vs its own gyro", "Filter lag", "Accelerometer follows the motion",
                     "Sensor frames", "Axis samples"):
            assert need in names, (need, names)
        byname = {c["name"]: c for c in rep["checks"]}
        for need in ("Sensor frames", "Axis samples"):
            assert byname[need]["result"], byname[need]
            print("    %-32s PASS  %s" % (need, byname[need]["value"]))
        assert rep["info"].get("sensor_garbled") == 0, rep["info"]
        assert all(h.get("creep") is not None for h in rep["holds"]), rep["holds"]
        meas = [m["name"] for m in rep["measured"]]
        for need in ("Latency", "Fast swings: angle", "Other angle while swinging", "Gyro delay vs the encoder",
                     "Accelerometer delay vs the encoder", "Following error", "Overshoot at the ends",
                     "Settling at the ends"):
            assert need in meas, (need, meas)
        fol = {(g["kind"], g["run"]): g for g in rep["follow"]}
        sets = [g for g in rep["follow"] if g["kind"] == "swing set"]
        assert len(sets) == 2 and all(g["ends"] >= 4 for g in sets), rep["follow"]
        assert all(0.005 < abs(g["ferr"]) < 0.1 for g in sets), sets
        assert abs(fol[("holds", None)]["ferr"]) < 0.001, fol
        for m in rep["measured"]:
            if m["name"] in ("Following error", "Overshoot at the ends", "Settling at the ends"):
                print("    %-32s %s" % (m["name"], m["value"]))
        assert [x["judged"] for x in rep["swings"]] == [True, False], rep["swings"]   # 10 deg/s ok, 200 deg/s2 not
        assert rep["info"]["test"] == "E2E short", rep["info"]
        fails = [c["name"] for c in rep["checks"] if not c["result"]]
        print("    latency %s ms, lever arm %s m, sensor %s Hz, fails: %s" % (
            rep["info"].get("latency_ms"), rep["info"].get("lever_arm_m"), rep["info"].get("sensor_rate_hz"),
            ", ".join(fails) or "-"))
        for c in rep["checks"]:
            if c["name"] in ("Gyro adds up", "Angle vs its own gyro", "Filter lag", "Accelerometer follows the motion"):
                print("    %-32s %s  %s" % (c["name"], "PASS" if c["result"] else "FAIL", c["value"]))
        pl = rep["plot"]
        assert all(len(pl[k]) == len(pl["t"]) for k in ("vel", "gyro", "dvel", "acc", "sacc", "dacc",
                                                         "cmd", "cvel", "cacc", "ferr")), pl.keys()
        assert sum(1 for v in pl["sacc"] if v is not None) > len(pl["t"]) // 2, pl["sacc_from"]
        if not f["run"]["ok"]:
            print(json.dumps({k: rep[k] for k in ("checks", "notes", "info")}, indent=1))
            raise SystemExit("FAIL: the streamed good sensor did not pass")
        assert j["rig"]["log"] is None and j["sensor"]["log"] is None
        logs = http("/api/logs")["logs"]
        assert logs and logs[0]["name"] == f["run"]["rig_log"] and logs[0]["sensor"] == f["run"]["sensor_log"], logs
        assert os.path.exists(os.path.join(data, "report-%s.txt" % f["run"]["stamp"]))
        rig_name = logs[0]["name"]
        rig = analysis.load_rig(os.path.join(data, rig_name))
        dts = [b["t"] - a["t"] for a, b in zip(rig, rig[1:])]
        med = sorted(dts)[len(dts) // 2]
        smp = [r["smp"] for r in rig]
        assert 0.008 <= med <= 0.012 and all(((b - a) & 0xFFFF) == 1 for a, b in zip(smp, smp[1:])), (med, smp[:20])
        # the command with every sample: the simulator's following error is its speed x 2 ms
        fe = [(r["cmd"] - r["pos"], r["cvel"] * 0.002) for r in rig if abs(r["cvel"]) > 2]
        assert len(fe) > 100 and sorted(abs(a - b) for a, b in fe)[len(fe) // 2] < 0.002, fe[:10]
        print("ok  rig log: %d rows, median %.0f ms apart, every PLC sample (count without a gap), "
              "the command with each" % (len(rig), 1000 * med))
        rep2 = http("/api/analyse?rig=%s&sensor=%s" % (rig_name, logs[0]["sensor"]), b"", raw=True)
        assert rep2.get("ok") is True, rep2
        print("ok  compared again from the saved logs: %s" % rep2["verdict"])
        # the real AKD's speed (VELIN) jumps by +-100 deg/s at standstill: it must not matter
        noisy = "rig-%s-1.csv" % f["run"]["stamp"]
        with open(os.path.join(data, rig_name), newline="") as src, \
                open(os.path.join(data, noisy), "w", newline="") as dst:
            rd, rnd = csv.DictReader(src), random.Random(3)
            wr = csv.DictWriter(dst, fieldnames=rd.fieldnames)
            wr.writeheader()
            for row in rd:
                row["vel_dps"] = "%.4f" % (float(row["vel_dps"]) + rnd.uniform(-130, 130))
                wr.writerow(row)
        shutil.copy(os.path.join(data, logs[0]["sensor"]), os.path.join(data, "sensor-%s-1.csv" % f["run"]["stamp"]))
        rep3 = http("/api/analyse?rig=%s&sensor=sensor-%s-1.csv" % (noisy, f["run"]["stamp"]), b"", raw=True)
        assert rep3.get("ok") is True, {k: rep3.get(k) for k in ("checks", "error")}
        print("ok  with the drive's speed +-130 deg/s noisy: %s, gyro %s" % (
            rep3["verdict"][:4], [c["value"] for c in rep3["checks"] if c["name"] == "Gyro rate"]))
        expect = {"good": True, "scale": False, "accel": False, "stuck": False}
        for kind, ok in expect.items():
            p = os.path.join(work, "sensor-%s.csv" % kind)
            fake_sensor.write(rig, p, kind=kind)
            rep = http("/api/analyse?rig=%s&sensor=%s" % (rig_name, os.path.basename(p)), open(p, "rb").read(), raw=True)
            assert "error" not in rep, rep
            fails = [c["name"] for c in rep["checks"] if not c["result"]]
            print("%s  %-5s -> %s  latency %s ms, lever arm %s m, fails: %s" % (
                "ok " if rep["ok"] == ok else "BAD", kind, "PASS" if rep["ok"] else "FAIL",
                rep["info"].get("latency_ms"), rep["info"].get("lever_arm_m"), ", ".join(fails) or "-"))
            if rep["ok"] != ok:
                print(json.dumps({k: rep[k] for k in ("checks", "notes", "info")}, indent=1))
                raise SystemExit("FAIL: %s sensor" % kind)
        print("report:", rep["saved"])
        # a SET in one Start: a test logged as 1 s averages (the drift test's way), then the short one
        wait(lambda s: not s["moving"], 10, "standstill")
        c = http("/api/config")
        assert c["all"]["tests"] == ["e2e", "e2e-avg"], c["all"]      # the shortest first; not e2e-out
        r = http("/api/test/start", {"id": "all"})
        assert r["ok"], r
        j = wait_all(lambda j: j["flow"]["state"] == "done", 300, "Run all tests' results")
        f = j["flow"]
        assert not f["error"] and [x["ok"] for x in f["results"]] == [True, True], f
        assert f["set"]["total"] == 2, f["set"]
        st1 = f["results"][1]["stamp"]
        rep = json.load(open(os.path.join(data, "report-%s.json" % st1)))
        assert rep["info"].get("sensor_log") == "1 s averages", rep["info"]
        with open(os.path.join(data, "sensor-%s.csv" % st1)) as fh:
            head = fh.readline()
            nrows = sum(1 for _ in fh)
        rig1 = analysis.load_rig(os.path.join(data, "rig-%s.csv" % st1))
        secs = rig1[-1]["t"] - rig1[0]["t"]
        assert "angle_x_std" in head and abs(nrows - secs) < 15, (head, nrows, secs)
        assert len(rig1) < 2 * secs, (len(rig1), secs)
        print("ok  Run all tests (2, the shortest first, one left out): %s; 1 s averages: sensor %d rows, rig %d rows over %.0f s" % (
            ", ".join(x["verdict"][:4] for x in f["results"]), nrows, len(rig1), secs))
        # a stop while running
        assert http("/api/test/start", {"id": "e2e"})["ok"]
        wait(lambda s: s["seq"] == 1 and s["run"] >= 1, 30, "running again")
        assert http("/api/test/stop", {})["ok"]
        s = wait(lambda s: s["seq"] != 1, 5, "stopped")
        assert s["seq"] == 3 and s["err"] == 10, s
        j = wait_all(lambda j: j["flow"]["state"] == "done", 15, "the stopped test")
        assert "stopped by the operator" in j["flow"]["error"], j["flow"]
        print("ok  stop: %s" % j["flow"]["error"])
        # the sensor lost while running: the test stops by itself
        wait(lambda s: not s["moving"], 10, "standstill")
        assert http("/api/test/start", {"id": "e2e"})["ok"]
        wait(lambda s: s["seq"] == 1 and s["run"] >= 1, 30, "running a third time")
        fake.terminate()
        fake.wait(timeout=5)
        j = wait_all(lambda j: j["flow"]["state"] == "done", 20, "the test stopped by the lost sensor")
        assert "sensor stream was lost" in j["flow"]["error"] and j["rig"]["seq"] == 3, j["flow"]
        print("ok  sensor lost: %s" % j["flow"]["error"])
        print("E2E PASS")
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
