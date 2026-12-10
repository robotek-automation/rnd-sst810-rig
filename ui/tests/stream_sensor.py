#!/usr/bin/env python3
"""A streaming SST811 on a TCP port, for the tests: it follows the simulated rig's axis.

    python3 stream_sensor.py LISTEN_PORT SIM_PORT

It reads the axis' position and speed from the simulated PLC (:SIM_PORT, the UI's status block)
at about 200 Hz and streams 100 frames a second, as the sensor does at 115200 baud:

    E:<angle_x>,<angle_y>;CIMU:<acc_x>,<acc_y>,<acc_z>;<gyro_x>,<gyro_y>,<gyro_z>;\\r\\n

angle_x = -(axis + 0.4 deg + noise); the accelerometer sees gravity in the turned frame plus the
lever arm's r*alpha and r*omega^2 (r = 0.15 m); gyro_x = -axis speed. Like fake_sensor.py "good".
"""
import math
import os
import random
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rigui import contract as C  # noqa: E402
from rigui.modbus import ModbusTCP  # noqa: E402
from rigui.worker import dint  # noqa: E402

G = 9.80665
R_ARM = 0.15
OFFSET = 0.4
NOISE = 0.004


class Axis(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.m = ModbusTCP("127.0.0.1", port, timeout=1.0)
        self.lock = threading.Lock()
        self.pos = self.vel = self.alpha = 0.0
        self.hist = []

    def run(self):
        while True:
            try:
                if not self.m.connected:
                    self.m.connect()
                r = self.m.read_holding(C.OUT["S_POS_LO"], 6)
                t = time.time()
                pos, vel = dint(r[0], r[1]) / 1e6, dint(r[4], r[5]) / 1e3
                with self.lock:
                    self.hist.append((t, vel))
                    self.hist = [h for h in self.hist if h[0] > t - 0.1]
                    a = 0.0
                    if self.hist[-1][0] - self.hist[0][0] > 0.04:
                        a = (self.hist[-1][1] - self.hist[0][1]) / (self.hist[-1][0] - self.hist[0][0])
                    self.pos, self.vel, self.alpha = pos, vel, a
            except OSError:
                self.m.close()
                time.sleep(0.5)
            time.sleep(0.005)

    def get(self):
        with self.lock:
            return self.pos, self.vel, self.alpha


def frame(axis, rnd, st):
    th_axis, om_axis, al_axis = axis.get()
    # A real sensor's angle and gyro are smooth and agree with each other (the gyro integrates
    # to the angle's change). The polled axis position moves in steps, so the fused angle follows
    # it with a critically damped 8 Hz filter: the angle is the filter's position, the gyro its
    # rate. The accelerometer feels the true motion of the arm (gravity at the axis angle,
    # r * alpha and r * omega^2 from the drive's speed).
    if "a" not in st:
        st.update(a=th_axis, v=0.0)
    dt, w = 0.01, 2 * math.pi * 8.0
    al = w * w * (th_axis - st["a"]) - 2 * w * st["v"]
    st["v"] += al * dt
    st["a"] += st["v"] * dt
    th, om = st["a"], st["v"]
    thr = math.radians(th_axis)
    ay = math.sin(thr) + R_ARM * math.radians(al_axis) / G
    az = math.cos(thr) + R_ARM * math.radians(om_axis) ** 2 / G
    ang = th + OFFSET + rnd.gauss(0, NOISE)
    return ("E:%+08.3f,%+08.3f;CIMU:%+09.5f,%+09.5f,%+09.5f;%+09.3f,%+09.3f,%+09.3f;\r\n" % (
        -ang, 0.05 + rnd.gauss(0, NOISE), 0.002 + rnd.gauss(0, 0.001), -ay + rnd.gauss(0, 0.001),
        az + rnd.gauss(0, 0.001), -(om + rnd.gauss(0, 0.05)), rnd.gauss(0, 0.05), rnd.gauss(0, 0.05))).encode()


def serve(conn, axis):
    rnd = random.Random(7)
    nxt = time.time()
    st = {}
    try:
        while True:
            conn.sendall(frame(axis, rnd, st))
            nxt += 0.01
            time.sleep(max(0.0, nxt - time.time()))
    except OSError:
        conn.close()


def main():
    port, sim = int(sys.argv[1]), int(sys.argv[2])
    axis = Axis(sim)
    axis.start()
    ls = socket.socket()
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(("127.0.0.1", port))
    ls.listen(2)
    print("streaming sensor on 127.0.0.1:%d (axis from :%d)" % (port, sim), flush=True)
    while True:
        c, _ = ls.accept()
        threading.Thread(target=serve, args=(c, axis), daemon=True).start()


if __name__ == "__main__":
    main()
