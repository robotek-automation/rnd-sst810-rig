"""The SST810 link: open the sensor's port and log what it streams. Nothing is sent to it.

The sensor is set up once (ASCII, continuous output, 100 Hz, motion values on: the SST810
Monitor's "Set up sensor") and keeps that; this only listens. Port: a COM port at the fixed
baud rate (115200), or "tcp:<host>:<port>" for a serial device server (and the tests).

The frame parser is the SST810 Monitor's (sst810/protocol_ascii.py, the parts used here):

    E:+000.267,-000.403;CIMU:+0.01234,-0.00100,+0.99981;+0000.123,-0000.050,+0000.010;

The first E: field is angle_x (SST811 capture 2026-12-02). The CIMU values are acc_x/y/z (g)
and gyro_x/y/z (deg/s); a three-line, nine-value group is read too.

TIME OF A SAMPLE. The port is drained every 20 ms; a drain holds the frames sent since the last
one, so their PC times are spread back over that gap (as the Monitor does). The log has the
Monitor's CSV columns, so the comparison reads both the same way.
"""
import collections
import csv
import json
import os
import re
import socket
import threading
import time
from datetime import datetime

DRAIN_S = 0.02
RETRY_S = 2.0
LOG_FIELDS = ["iso_time", "unix_time", "angle_x_deg", "angle_y_deg", "temp_c", "delta_x_deg",
              "delta_y_deg", "acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z",
              "imu_7", "imu_8", "imu_9"]
IMU_KEYS = ("acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z", "imu_7", "imu_8", "imu_9")
# A long test (holds of hours) is logged as 1 s averages: the same columns (the means), plus the
# number of frames in that second and the spread (1 sigma) of each angle within it.
AVG_FIELDS = LOG_FIELDS + ["n", "angle_x_std", "angle_y_std"]

# What the sensor must do before a test may start (and keep doing while it runs).
GATE_MIN_HZ = 90.0
GATE_MAX_GAP_S = 0.10
GATE_MAX_AGE_S = 0.5
GATE_LOST_S = 2.0     # a running test is stopped after this long without a good stream


# ---------------------------------------------------------------- the parser (from the Monitor)
_VALUE_RE = re.compile(rb"[+-]?\d{1,5}\.\d+")
SENTENCE_RE = re.compile(
    rb"(?:(?<![A-Za-z])([A-Za-z]{1,4}):)?"
    rb"\s*([+-]?\d{1,5}\.\d+(?:\s*,\s*[+-]?\d{1,5}\.\d+)*)\s*;")
IMU_WAIT_S = 0.25
MAX_BUFFER = 4096


class Sample:
    __slots__ = ("t", "angle_x", "angle_y", "extras")

    def __init__(self, t, angle_x, angle_y):
        self.t, self.angle_x, self.angle_y, self.extras = t, angle_x, angle_y, {}


class AsciiParser:
    """Incremental frame extractor; a frame with a CIMU group is held until its values are in."""

    def __init__(self):
        self.buf = bytearray()
        self.discarded = 0
        self.garbled = 0          # stretches of bytes between frames that are no frame (a corrupt
        self.junk_bytes = 0       # frame), and their bytes; the stream's start is not counted
        self.synced = False
        self.imu_seen = False
        self.imu = None
        self.held = None

    def feed(self, data, t):
        out = []
        if self.held is not None and t - self.held.t > IMU_WAIT_S:
            out.append(self._release())
        if not data:
            return out
        self.buf += data
        consumed = 0
        for m in SENTENCE_RE.finditer(self.buf):
            tag = m.group(1).decode() if m.group(1) else None
            vals = [float(v) for v in _VALUE_RE.findall(m.group(2))]
            junk = bytes(self.buf[consumed:m.start()]).strip()
            consumed = m.end()
            if self.synced and (junk or (tag == "E" and len(vals) != 2)):
                self.garbled += 1
                self.junk_bytes += len(junk)
            self.synced = True
            if tag == "E":
                if self.held is not None:
                    out.append(self._release())
                self.imu = None
                s = Sample(t, vals[0], vals[1] if len(vals) > 1 else None)
                if self.imu_seen:
                    self.held = s
                else:
                    out.append(s)
            elif tag == "CIMU":
                self.imu_seen = True
                self.imu = vals
                self._finish(out)
            elif tag is None:
                if self.imu is not None:
                    self.imu += vals
                    self._finish(out)
        if consumed:
            del self.buf[:consumed]
        if len(self.buf) > MAX_BUFFER:
            self.discarded += len(self.buf)
            self.buf.clear()
        return out

    def _finish(self, out):
        if self.imu is None or len(self.imu) < len(IMU_KEYS):
            return
        if self.held is not None:
            self.held.extras.update(zip(IMU_KEYS, self.imu))
            out.append(self._release())
        self.imu = None

    def _release(self):
        s, self.held = self.held, None
        # the SST811's six-value group ("CIMU:ax,ay,az;gx,gy,gz;") is closed by the next frame
        if self.imu is not None and len(self.imu) >= 6:
            s.extras.update(zip(IMU_KEYS, self.imu))
            self.imu = None
        return s


# ---------------------------------------------------------------- ports
class LinkError(IOError):
    pass


class SerialPort:
    def __init__(self, name, baud):
        try:
            import serial  # pyserial, shipped beside the UI (vendor/)
        except ImportError as e:
            raise LinkError("serial ports are not available here (pyserial missing)") from e
        try:
            self.s = serial.Serial(port=name, baudrate=baud, bytesize=8, parity="N", stopbits=1, timeout=0)
        except Exception as e:  # noqa: BLE001  (serial.SerialException and friends)
            raise LinkError("cannot open %s: %s" % (name, e)) from e

    def read(self):
        try:
            n = self.s.in_waiting
            return self.s.read(n) if n else b""
        except Exception as e:  # noqa: BLE001
            raise LinkError("read failed: %s" % e) from e

    def close(self):
        try:
            self.s.close()
        except Exception:  # noqa: BLE001
            pass


class TcpPort:
    def __init__(self, host, port):
        try:
            self.s = socket.create_connection((host, port), timeout=2.0)
        except OSError as e:
            raise LinkError("cannot connect to %s:%s: %s" % (host, port, e)) from e
        self.s.setblocking(False)

    def read(self):
        out = []
        try:
            while True:
                c = self.s.recv(65536)
                if not c:
                    raise LinkError("the device server closed the connection")
                out.append(c)
        except BlockingIOError:
            pass
        except OSError as e:
            raise LinkError("receive failed: %s" % e) from e
        return b"".join(out)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def open_port(name, baud):
    if name.lower().startswith("tcp:"):
        _, host, port = name.split(":", 2)
        return TcpPort(host, int(port))
    return SerialPort(name, baud)


def list_ports():
    """[{"port", "text"}] of this PC's serial ports ([] without pyserial)."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    out = []
    for p in lp.comports():
        text = p.description or p.device
        if p.manufacturer and p.manufacturer not in text:
            text += " [%s]" % p.manufacturer
        out.append({"port": p.device, "text": text})
    return sorted(out, key=lambda p: p["port"])


# ---------------------------------------------------------------- the link
class SensorLink(threading.Thread):
    def __init__(self, config):
        super().__init__(daemon=True)
        self.config = config
        self.lock = threading.Lock()
        self.want = None              # the port the user connected, None = disconnected
        self.port = None
        self.error = ""
        self.parser = AsciiParser()
        self.frames = 0
        self.recent = collections.deque()   # (t, frame count) over 2 s, for the rate
        self.gaps = collections.deque()     # (t, gap s) of the last 5 s
        self.last = None
        self.last_at = 0.0
        self.prev_drain = 0.0
        self.log = None
        self.opened_at = 0.0
        self.ring = collections.deque(maxlen=15000)   # (t, angle_x, angle_y, gyro_x, gyro_y, gyro_z): 2.5 min

    # ---- from the HTTP threads
    def connect(self, name):
        with self.lock:
            self.want = name
            self.error = ""

    def disconnect(self):
        with self.lock:
            self.want = None

    def snapshot(self):
        now = time.time()
        with self.lock:
            hz = 0.0
            if len(self.recent) > 1 and self.recent[-1][0] > self.recent[0][0]:
                hz = (self.recent[-1][1] - self.recent[0][1]) / (self.recent[-1][0] - self.recent[0][0])
            gap = max((g for t, g in self.gaps if t > now - 5.0), default=0.0)
            s = {"want": self.want, "connected": self.port is not None, "error": self.error,
                 "hz": round(hz, 1), "frames": self.frames, "max_gap_ms": round(gap * 1000),
                 "age_s": round(now - self.last_at, 2) if self.last_at else None,
                 "open_s": round(now - self.opened_at, 1) if self.port is not None else 0,
                 "discarded": self.parser.discarded, "garbled": self.parser.garbled,
                 "last": None, "motion": False}
            if self.last is not None:
                x = self.last
                s["last"] = dict(angle_x=x.angle_x, angle_y=x.angle_y, **{k: x.extras.get(k) for k in IMU_KEYS[:6]})
                s["motion"] = all(x.extras.get(k) is not None for k in IMU_KEYS[:6])
            lg = self.log
            s["log"] = None if lg is None else {"file": os.path.basename(lg["path"]), "rows": lg["rows"]}
        s["gate"], s["gate_text"] = gate(s)
        return s

    def window(self, t0):
        """Every sample since t0 (the live figure: continuous, not 5 snapshots a second)."""
        with self.lock:
            out = []
            for x in reversed(self.ring):
                if x[0] < t0:
                    break
                out.append(x)
        out.reverse()
        return out

    def open_log(self, path, average_s=False):
        """Log every frame, or (average_s) one row of averages per second."""
        fh = open(path, "w", newline="", encoding="utf-8")
        wr = csv.writer(fh)
        wr.writerow(AVG_FIELDS if average_s else LOG_FIELDS)
        with self.lock:
            old, self.log = self.log, {"path": path, "fh": fh, "writer": wr, "rows": 0, "flushed": time.time(),
                                       "avg": average_s, "bin": None, "acc": None, "frames": 0,
                                       "garbled0": self.parser.garbled, "junk0": self.parser.junk_bytes,
                                       "first_t": None, "last_t": None}
        if old:
            old["fh"].close()

    def close_log(self):
        """Close the log; beside it, sensor-<stamp>.json: the frames it got and the corrupt ones."""
        with self.lock:
            lg, self.log = self.log, None
            if lg and lg["avg"]:
                self._write_avg(lg)
            if lg:
                lg["garbled"] = self.parser.garbled - lg["garbled0"]
                lg["junk"] = self.parser.junk_bytes - lg["junk0"]
        if lg:
            lg["fh"].close()
            try:
                with open(lg["path"][:-4] + ".json", "w", encoding="utf-8") as fh:
                    json.dump({"frames": lg["frames"], "garbled": lg["garbled"], "junk_bytes": lg["junk"],
                               "first_t": lg["first_t"], "last_t": lg["last_t"]}, fh, indent=1)
            except OSError:
                pass
        return lg

    @staticmethod
    def _add_avg(lg, s):
        """Add a frame to the second it falls in; a new second writes the previous one."""
        b = int(s.t)
        if lg["bin"] is not None and b != lg["bin"]:
            SensorLink._write_avg(lg)
        if lg["acc"] is None:
            lg["bin"] = b
            lg["acc"] = {"n": 0, "t": 0.0, "sum": {}, "cnt": {}, "sq": {}}
        a = lg["acc"]
        a["n"] += 1
        a["t"] += s.t
        vals = dict(s.extras)
        vals["angle_x"], vals["angle_y"] = s.angle_x, s.angle_y
        for k, v in vals.items():
            if v is None:
                continue
            a["sum"][k] = a["sum"].get(k, 0.0) + v
            a["cnt"][k] = a["cnt"].get(k, 0) + 1
            if k in ("angle_x", "angle_y"):
                a["sq"][k] = a["sq"].get(k, 0.0) + v * v

    @staticmethod
    def _write_avg(lg):
        a = lg["acc"]
        if not a:
            return
        lg["acc"] = None
        t = a["t"] / a["n"]
        m = {k: a["sum"][k] / a["cnt"][k] for k in a["sum"]}

        def sd(k):
            c = a["cnt"].get(k, 0)
            if c < 2:
                return ""
            var = max(0.0, (a["sq"][k] - c * m[k] * m[k]) / (c - 1))
            return "%.5f" % var ** 0.5

        f = lambda k, nd: "" if k not in m else ("%." + str(nd) + "f") % m[k]  # noqa: E731
        lg["writer"].writerow([
            datetime.fromtimestamp(t).isoformat(timespec="milliseconds"), "%.3f" % t,
            f("angle_x", 5), f("angle_y", 5), "", "", "", *(f(k, 6) for k in IMU_KEYS),
            a["n"], sd("angle_x"), sd("angle_y")])
        lg["rows"] += 1

    # ---- the thread
    def run(self):
        dev = None
        name = None
        next_try = 0.0
        while True:
            with self.lock:
                want = self.want
            if dev is not None and want != name:
                dev.close()
                dev = None
                with self.lock:
                    self.port = None
            if dev is None:
                if want is None or time.time() < next_try:
                    time.sleep(0.1)
                    continue
                try:
                    dev = open_port(want, int(self.config.get()["sensor"]["baud"]))
                    name = want
                    with self.lock:
                        self.port = want
                        self.error = ""
                        self.parser = AsciiParser()
                        self.recent.clear()
                        self.gaps.clear()
                        self.last, self.last_at, self.prev_drain = None, 0.0, 0.0
                        self.opened_at = time.time()
                except (LinkError, ValueError) as e:
                    with self.lock:
                        self.error = str(e)
                    next_try = time.time() + RETRY_S
                    continue
            t0 = time.time()
            try:
                data = dev.read()
            except LinkError as e:
                dev.close()
                dev = None
                with self.lock:
                    self.port = None
                    self.error = str(e)
                next_try = time.time() + RETRY_S
                continue
            self._take(data)
            time.sleep(max(0.0, DRAIN_S - (time.time() - t0)))

    def _take(self, data):
        now = time.time()
        with self.lock:
            got = self.parser.feed(data, now)
            if not got:
                return
            # the frames of one drain were sent over the time since the previous drain
            spacing = min((now - self.prev_drain) / len(got), 1.0) if self.prev_drain else 0.0
            self.prev_drain = now
            lg = self.log
            for i, s in enumerate(got):
                s.t = now - (len(got) - 1 - i) * spacing
                if self.last is not None:
                    self.gaps.append((s.t, s.t - self.last.t))
                self.last = s
                self.frames += 1
                e = s.extras
                self.ring.append((s.t, s.angle_x, s.angle_y, e.get("gyro_x"), e.get("gyro_y"), e.get("gyro_z")))
                if lg is not None:
                    lg["frames"] += 1
                    lg["last_t"] = s.t
                    if lg["first_t"] is None:
                        lg["first_t"] = s.t
                if lg is not None and lg["avg"]:
                    self._add_avg(lg, s)
                elif lg is not None:
                    e = s.extras
                    lg["writer"].writerow([
                        datetime.fromtimestamp(s.t).isoformat(timespec="milliseconds"), "%.3f" % s.t,
                        "%.4f" % s.angle_x, "" if s.angle_y is None else "%.4f" % s.angle_y, "", "", "",
                        *("" if e.get(k) is None else "%.5f" % e[k] for k in IMU_KEYS)])
                    lg["rows"] += 1
            self.last_at = now
            self.recent.append((now, self.frames))
            while len(self.recent) > 1 and now - self.recent[0][0] > 2.0:
                self.recent.popleft()
            while self.gaps and self.gaps[0][0] < now - 5.0:
                self.gaps.popleft()
            if lg is not None and now - lg["flushed"] > 2.0:
                lg["fh"].flush()
                lg["flushed"] = now


def gate(s):
    """(ok, why not) of a snapshot: is the sensor streaming well enough for a test?"""
    if not s["want"]:
        return False, "not connected"
    if not s["connected"]:
        return False, "cannot open %s: %s" % (s["want"], s["error"]) if s["error"] else "opening " + s["want"]
    if s["age_s"] is None:
        return False, "no frames from the sensor (115200 baud, 100 Hz streaming?)"
    if s["age_s"] > GATE_MAX_AGE_S:
        return False, "no frames for %.1f s" % s["age_s"]
    if s["open_s"] < 2.5:
        return False, "measuring the rate"
    if s["hz"] < GATE_MIN_HZ:
        return False, "%.1f Hz: needs %.0f Hz or more" % (s["hz"], GATE_MIN_HZ)
    if s["max_gap_ms"] > GATE_MAX_GAP_S * 1000:
        return False, "a %d ms gap in the last 5 s" % s["max_gap_ms"]
    if not s["motion"]:
        return False, "no accelerometer/gyro values in the frames (motion output off)"
    return True, "%.1f Hz, motion values on" % s["hz"]
