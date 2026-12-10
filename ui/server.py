#!/usr/bin/env python3
"""SST810 Rig UI: the rig's screen, the sensor's link, both logs and the comparison, on
http://localhost:8096/.

    python server.py [--port 8096] [--config rig_config.json]

Threads: the PLC link (rigui/worker.py: status, commands, the rig log), the sensor link
(rigui/sensor.py: the port, the sensor log), the runner (rigui/runner.py: the gates, one test
from start to result). The HTTP server answers the page. Standard library only, plus pyserial
(vendor/) for COM ports. Listens on 127.0.0.1 only.
"""
import argparse
import io
import json
import mimetypes
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "vendor"))
from rigui import analysis, config as cfgmod, runner, sensor, worker  # noqa: E402

WEB = os.path.join(HERE, "web")
VERSION = "dev"
for p in (os.path.join(HERE, "VERSION"), os.path.join(HERE, "..", "VERSION")):
    if os.path.exists(p):
        VERSION = open(p).read().strip()
        break

CFG = None
LINK = None
SENSOR = None
RUNNER = None
ANALYSE_LOCK = threading.Lock()


def list_logs():
    d = CFG.data_dir()
    out = []
    for n in sorted(os.listdir(d), reverse=True):
        if n.startswith("rig-") and n.endswith(".csv"):
            p = os.path.join(d, n)
            stamp = n[4:-4]
            rep = os.path.join(d, "report-%s.txt" % stamp)
            sen = "sensor-%s.csv" % stamp
            out.append({"name": n, "kb": round(os.path.getsize(p) / 1024, 1),
                        "sensor": sen if os.path.exists(os.path.join(d, sen)) else None,
                        "report": os.path.basename(rep) if os.path.exists(rep) else None})
    return {"dir": d, "logs": out}


def do_analyse(rig_name, sensor_name, body):
    """Compare a rig log with a sensor log: body = an uploaded CSV, or None = the data folder's
    sensor_name (the test's own sensor-<stamp>.csv)."""
    d = CFG.data_dir()
    rig_name = os.path.basename(rig_name)
    rp = os.path.join(d, rig_name)
    if not (rig_name.startswith("rig-") and rig_name.endswith(".csv") and os.path.exists(rp)):
        raise ValueError("no rig log %s" % rig_name)
    rig = analysis.load_rig(rp)
    if len(rig) < 2:
        raise ValueError("the rig log is empty")
    if body is None:
        sensor_name = os.path.basename(sensor_name)
        sp = os.path.join(d, sensor_name)
        if not (sensor_name.startswith("sensor-") and os.path.exists(sp)):
            raise ValueError("no sensor log %s" % sensor_name)
        with open(sp, encoding="utf-8-sig", errors="replace", newline="") as fh:
            sen = analysis.load_sensor(fh, rig[0]["t"] - 5, rig[-1]["t"] + 5)
        try:        # the sensor reader's own count of the frames it got and the corrupt ones
            with open(sp[:-4] + ".json", encoding="utf-8") as fh:
                sen["stream"] = json.load(fh)
        except (OSError, ValueError):
            pass
    else:
        text = body.decode("utf-8-sig", errors="replace")
        sen = analysis.load_sensor(io.StringIO(text), rig[0]["t"] - 5, rig[-1]["t"] + 5)
    test = None
    try:
        with open(os.path.join(d, rig_name[:-4] + ".json"), encoding="utf-8") as fh:
            head = json.load(fh)
    except (OSError, ValueError):
        head = {}
    try:
        test = CFG.test(head.get("test_id"))
        check = test["check"]
    except ValueError:                # that test was deleted since: its limits as logged
        check = dict(cfgmod.CHECK, **head.get("check", {}))
    rep = analysis.analyse(rig, sen, check)
    rep["info"]["test"] = head.get("test_name") or (test["name"] if test else "-")
    stamp = rig_name[4:-4]
    with open(os.path.join(d, "report-%s.txt" % stamp), "w", encoding="utf-8", newline="") as fh:
        fh.write(analysis.report_text(rep, rig_name, sensor_name))
    js = dict(rep)
    js.pop("plot", None)
    js["rig_log"], js["sensor_log"] = rig_name, sensor_name
    with open(os.path.join(d, "report-%s.json" % stamp), "w", encoding="utf-8") as fh:
        json.dump(js, fh, indent=1)
    rep["saved"] = os.path.join(d, "report-%s.txt" % stamp)
    return rep


class Handler(BaseHTTPRequestHandler):
    server_version = "SST810Rig/" + VERSION

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self, limit=200 * 1024 * 1024):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("too large")
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path == "/api/status":
                rig, sen = LINK.snapshot(), SENSOR.snapshot()
                return self._send(200, {"version": VERSION, "rig": rig, "sensor": sen,
                                        "flow": RUNNER.status(rig, sen)})
            if u.path == "/api/sensor/ports":
                return self._send(200, {"ports": sensor.list_ports(), "last": CFG.get()["sensor"]["port"]})
            if u.path == "/api/flow/report":
                return self._send(200, RUNNER.get_report() or {})
            if u.path == "/api/config":
                c = CFG.get()
                for t in c["tests"]:
                    t["minutes"] = round(cfgmod.plan_seconds(t["plan"]) / 60.0, 1)
                    t["in_all"] = cfgmod.in_all(t)
                mins = {t["id"]: t["minutes"] for t in c["tests"]}
                ids = cfgmod.all_ids(c["tests"])
                c["all"] = {"tests": ids, "minutes": round(sum(mins[i] for i in ids), 1)}
                c.pop("sets", None)
                c["check_defaults"] = cfgmod.CHECK
                return self._send(200, c)
            if u.path == "/api/logs":
                return self._send(200, list_logs())
            if u.path == "/api/report":
                q = parse_qs(u.query)
                n = os.path.basename(q.get("name", [""])[0])
                p = os.path.join(CFG.data_dir(), n)
                if n.startswith("report-") and n.endswith(".txt") and os.path.exists(p):
                    return self._send(200, open(p, "rb").read(), "text/plain; charset=utf-8")
                return self._send(404, {"error": "no such report"})
            path = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            full = os.path.normpath(os.path.join(WEB, path))
            if not full.startswith(os.path.normpath(WEB) + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, open(full, "rb").read(), ctype)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/app/exit" and self.headers.get("X-App-Window") == "exit":
            # the app window was closed (AppWindow.ps1): close the logs, then exit
            LINK.close_log()
            SENSOR.close_log()
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return self._send(200, {"ok": True})
        try:
            if u.path == "/api/analyse":
                q = parse_qs(u.query)
                body = self._body() or None
                with ANALYSE_LOCK:
                    try:
                        rep = do_analyse(q.get("rig", [""])[0], q.get("sensor", [""])[0], body)
                    except ValueError as e:
                        return self._send(200, {"error": str(e)})
                RUNNER.set_report(rep)
                return self._send(200, rep)
            data = json.loads(self._body(1024 * 1024) or b"{}")
            if u.path == "/api/config":
                part = {k: data[k] for k in ("plc_host", "plc_port", "test", "tests", "data_dir") if k in data}
                if "tests" in part:
                    _check_tests(part["tests"])
                if "test" in part and part["test"] not in [t["id"] for t in part.get("tests", CFG.get()["tests"])]:
                    raise ValueError("no test %s" % part["test"])
                if RUNNER.status(LINK.snapshot(), SENSOR.snapshot())["state"] in ("preparing", "running", "comparing") \
                        and ("tests" in part or "test" in part):
                    raise ValueError("a test is running: change the tests after it")
                return self._send(200, CFG.update(part))
            if u.path == "/api/cmd":
                cmd = data.get("cmd")
                if cmd not in worker.C.CMD or cmd == "start":
                    return self._send(400, {"ok": False, "error": "unknown command"})
                return self._send(200, LINK.request("cmd", cmd=cmd, target=data.get("target", 0)))
            if u.path == "/api/test/start":
                # {"id": a test, or "all": Run all tests, the shortest first}; the rest runs by
                # itself (rigui/runner.py)
                c = CFG.get()
                tid = str(data.get("id") or c["test"])
                if tid == "all":
                    ids = cfgmod.all_ids(c["tests"])
                    if not ids:
                        return self._send(200, {"ok": False, "error": "no test is part of Run all tests"})
                    r = RUNNER.start_run(ids, "All tests")
                else:
                    if tid not in [t["id"] for t in c["tests"]]:
                        return self._send(200, {"ok": False, "error": "no test %s" % tid})
                    r = RUNNER.start_run([tid], "")
                    if r.get("ok"):
                        CFG.update({"test": tid})
                return self._send(200, r)
            if u.path == "/api/test/stop":
                return self._send(200, RUNNER.stop())
            if u.path == "/api/sensor/connect":
                port = str(data.get("port") or "").strip()
                if not port:
                    return self._send(400, {"ok": False, "error": "choose the sensor's port"})
                CFG.update({"sensor": {"port": port}})
                SENSOR.connect(port)
                return self._send(200, {"ok": True})
            if u.path == "/api/sensor/disconnect":
                if RUNNER.status(LINK.snapshot(), SENSOR.snapshot())["state"] in ("preparing", "running", "comparing"):
                    return self._send(200, {"ok": False, "error": "a test is running: stop it first"})
                SENSOR.disconnect()
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"ok": False, "error": str(e)})


def _check_tests(tests):
    if not tests:
        raise ValueError("keep at least one test")
    ids = set()
    for t in tests:
        if not t.get("id") or t["id"] in ids:
            raise ValueError("every test needs its own id")
        ids.add(t["id"])
        if not str(t.get("name", "")).strip():
            raise ValueError("every test needs a name")
        if t.get("log") not in ("full", "1s"):
            raise ValueError("%s: log is full or 1s" % t["name"])
        try:
            _check_plan(t["plan"])
        except (KeyError, TypeError) as e:
            raise ValueError("%s: incomplete plan (%s)" % (t["name"], e))
        except ValueError as e:
            raise ValueError("%s: %s" % (t["name"], e))
        if t["log"] == "1s" and t["plan"].get("do_swings"):
            raise ValueError("%s: 1 s averages are for holds only: switch the swings off, or log every sample"
                             % t["name"])
        for k, v in (t.get("check") or {}).items():
            if k not in cfgmod.CHECK:
                raise ValueError("%s: unknown limit %s" % (t["name"], k))
            if k != "accel_reject" and not (isinstance(v, (int, float)) and v >= 0):
                raise ValueError("%s: limit %s must be a number >= 0" % (t["name"], k))


def _check_plan(p):
    """What the PLC would refuse, said before it is sent (the PLC checks again)."""
    lim = float(p["limit"])
    if not 1 <= lim <= 90:
        raise ValueError("the limit must be 1 .. 90 deg")
    if len(p["angles"]) > worker.C.N_ANG:
        raise ValueError("at most %d hold angles" % worker.C.N_ANG)
    for a in p["angles"]:
        if abs(float(a)) > lim:
            raise ValueError("hold angle %g is beyond the limit %g" % (float(a), lim))
    if not (1 <= int(p["hold_s"]) <= 32767 and 1 <= int(p["final_s"]) <= 32767):
        raise ValueError("hold times must be 1 .. 32767 s (9.1 h; repeat an angle for longer)")
    if not (p.get("do_holds") or p.get("do_swings") or p.get("do_return")):
        raise ValueError("switch on at least one part: holds, swings or the return")
    if p.get("do_holds") and not p["angles"]:
        raise ValueError("holds need at least one angle")
    if p.get("do_swings") and not any(s.get("on") for s in p["swings"]):
        raise ValueError("swings need at least one set in use")
    if not (0 < float(p["move_v"]) <= 60 and 0 < float(p["move_a"]) <= 400):
        raise ValueError("move speed 0 .. 60 deg/s, acceleration 0 .. 400 deg/s2")
    if len(p["swings"]) > worker.C.N_SW:
        raise ValueError("at most %d swing sets" % worker.C.N_SW)
    for s in p["swings"]:
        if not s.get("on"):
            continue
        if not (0 < float(s["a"]) <= lim):
            raise ValueError("swing amplitude %g must be 0 .. the limit" % float(s["a"]))
        if not (0 < float(s["v"]) <= 60 and 0 < float(s["acc"]) <= 400 and 1 <= int(s["n"]) <= 1000):
            raise ValueError("swing: speed 0 .. 60 deg/s, acceleration 0 .. 400 deg/s2, 1 .. 1000 cycles")


def main():
    global CFG, LINK, SENSOR, RUNNER
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8096)
    ap.add_argument("--config", default=os.path.join(HERE, "..", "rig_config.json"))
    a = ap.parse_args()
    CFG = cfgmod.Config(os.path.abspath(a.config))
    LINK = worker.RigLink(CFG)
    LINK.start()
    SENSOR = sensor.SensorLink(CFG)
    SENSOR.start()
    if CFG.get()["sensor"]["port"]:
        SENSOR.connect(CFG.get()["sensor"]["port"])   # the port of last time
    def analyse_locked(*a):
        with ANALYSE_LOCK:
            return do_analyse(*a)
    RUNNER = runner.Runner(CFG, LINK, SENSOR, analyse_locked)
    RUNNER.start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True
    print("SST810 Rig UI %s on http://localhost:%d/ (PLC %s:%s, sensor %s, logs in %s)" % (
        VERSION, a.port, CFG.get()["plc_host"], CFG.get()["plc_port"], CFG.get()["sensor"]["port"] or "-",
        CFG.data_dir()), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
