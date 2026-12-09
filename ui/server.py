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
    else:
        text = body.decode("utf-8-sig", errors="replace")
        sen = analysis.load_sensor(io.StringIO(text), rig[0]["t"] - 5, rig[-1]["t"] + 5)
    check = CFG.get()["check"]
    rep = analysis.analyse(rig, sen, check)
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
                c = CFG.get()
                rig, sen = LINK.snapshot(), SENSOR.snapshot()
                return self._send(200, {"version": VERSION, "rig": rig, "sensor": sen,
                                        "flow": RUNNER.status(rig, sen),
                                        "plan_s": round(cfgmod.plan_seconds(c["plan"]))})
            if u.path == "/api/sensor/ports":
                return self._send(200, {"ports": sensor.list_ports(), "last": CFG.get()["sensor"]["port"]})
            if u.path == "/api/flow/report":
                return self._send(200, RUNNER.get_report() or {})
            if u.path == "/api/config":
                return self._send(200, CFG.get())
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
                part = {k: data[k] for k in ("plc_host", "plc_port", "plan", "check", "data_dir") if k in data}
                if "plan" in part:
                    _check_plan(part["plan"])
                return self._send(200, CFG.update(part))
            if u.path == "/api/cmd":
                cmd = data.get("cmd")
                if cmd not in worker.C.CMD or cmd == "start":
                    return self._send(400, {"ok": False, "error": "unknown command"})
                return self._send(200, LINK.request("cmd", cmd=cmd, target=data.get("target", 0)))
            if u.path == "/api/test/start":
                return self._send(200, RUNNER.start_test())
            if u.path == "/api/sensor/connect":
                port = str(data.get("port") or "").strip()
                if not port:
                    return self._send(400, {"ok": False, "error": "choose the sensor's port"})
                CFG.update({"sensor": {"port": port}})
                SENSOR.connect(port)
                return self._send(200, {"ok": True})
            if u.path == "/api/sensor/disconnect":
                if RUNNER.status(LINK.snapshot(), SENSOR.snapshot())["state"] == "running":
                    return self._send(200, {"ok": False, "error": "a test is running: stop it first"})
                SENSOR.disconnect()
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._send(500, {"ok": False, "error": str(e)})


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
    if not (1 <= int(p["hold_s"]) <= 3600 and 1 <= int(p["final_s"]) <= 3600):
        raise ValueError("hold times must be 1 .. 3600 s")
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
