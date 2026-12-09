#!/usr/bin/env python3
"""End-to-end test of the rig: the real PLC program on the simulated robocnc (roboplc/tests/run.sh
builds sim_server), the UI server against it, a short test plan run through the UI's HTTP API,
then the comparison against synthetic sensor logs: a good sensor must PASS, a wrong-scale one,
an accelerometer-only one and a stuck one must FAIL.

    python3 ui/tests/e2e.py SIM_SERVER [WORKDIR]

Scratch ports and a scratch HOME; both processes are stopped by pid at the end.
"""
import json
import os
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

SIM_PORT, UI_PORT = 15782, 18796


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


def main():
    sim = sys.argv[1]
    work = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="rig_e2e_")
    os.makedirs(work, exist_ok=True)
    data = os.path.join(work, "data")
    shutil.rmtree(data, ignore_errors=True)
    cfgp = os.path.join(work, "rig_config.json")
    plan = {"angles": [0, 5, -5, 0], "hold_s": 3, "move_v": 10, "move_a": 50, "limit": 35,
            "swings": [{"on": True, "a": 5, "v": 10, "acc": 50, "n": 2},
                       {"on": True, "a": 10, "v": 30, "acc": 200, "n": 2},
                       {"on": False, "a": 1, "v": 1, "acc": 1, "n": 1},
                       {"on": False, "a": 1, "v": 1, "acc": 1, "n": 1}],
            "final_s": 3, "do_holds": True, "do_swings": True, "do_return": True, "axis_id": 0}
    with open(cfgp, "w") as fh:
        json.dump({"plc_host": "127.0.0.1", "plc_port": SIM_PORT, "data_dir": data, "plan": plan,
                   "check": {"settle_s": 1.0}}, fh)
    env = dict(os.environ, HOME=work)
    procs = []
    try:
        procs.append(subprocess.Popen([sim, str(SIM_PORT)], stdout=open(os.path.join(work, "sim.log"), "w"),
                                      stderr=subprocess.STDOUT))
        time.sleep(0.3)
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
        r = http("/api/cmd", {"cmd": "start"})
        assert not r["ok"] and "not ready" in r["error"], r
        print("ok  start refused while off:", r["error"])
        assert http("/api/cmd", {"cmd": "machine_on"})["ok"]
        wait(lambda s: s["ready"], 10, "ready")
        assert http("/api/cmd", {"cmd": "enable"})["ok"]
        wait(lambda s: s["enabled"], 5, "enabled")
        r = http("/api/cmd", {"cmd": "start"})
        assert not r["ok"] and "referenced" in r["error"], r
        print("ok  start refused before the reference:", r["error"])
        assert http("/api/cmd", {"cmd": "reference"})["ok"]
        wait(lambda s: s["homed"], 10, "referenced")
        assert http("/api/cmd", {"cmd": "goto", "target": 2.5})["ok"]
        wait(lambda s: abs(s["pos"] - 2.5) < 0.01 and not s["moving"], 10, "go to 2.5")
        print("ok  go to 2.5 deg")
        bad = dict(plan, angles=[0, 50])
        req = urllib.request.Request("http://127.0.0.1:%d/api/config" % UI_PORT, json.dumps({"plan": bad}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise SystemExit("FAIL: a hold angle beyond the limit was accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        print("ok  a plan beyond the limit is refused")
        r = http("/api/cmd", {"cmd": "start"})
        assert r["ok"], r
        t0 = time.time()
        s = wait(lambda s: s["seq"] != 1, 120, "the test to end")
        assert s["seq"] == 2, s
        print("ok  test done in %.0f s, %d segments" % (time.time() - t0, s["nruns"]))
        time.sleep(6)   # the auto log closes 5 s after the test
        logs = http("/api/logs")["logs"]
        assert logs and logs[0]["name"].startswith("rig-"), logs
        assert http("/api/status")["rig"]["log"] is None
        rig_name = logs[0]["name"]
        rig = analysis.load_rig(os.path.join(data, rig_name))
        dts = [b["t"] - a["t"] for a, b in zip(rig, rig[1:])]
        print("ok  rig log: %d rows, median %.0f ms apart" % (len(rig), 1000 * sorted(dts)[len(dts) // 2]))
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
        # a stop while running
        assert http("/api/cmd", {"cmd": "start"})["ok"]
        wait(lambda s: s["seq"] == 1 and s["run"] >= 1, 20, "running again")
        assert http("/api/cmd", {"cmd": "stop"})["ok"]
        s = wait(lambda s: s["seq"] != 1, 5, "stopped")
        assert s["seq"] == 3 and s["err"] == 10, s
        print("ok  stop: %s, %s" % (s["seq_text"], s["err_text"]))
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
