"""Write an SST810 Monitor-style CSV for a rig log: what a sensor on the arm would report.

    kind  good   the true angle (late by `lat`), its rate, gravity + the lever arm's accelerations
          scale  the angle and the rate 0.9x (a wrong sensor or a tilted mount)
          accel  the "angle" is the raw accelerometer tilt (no gyro fusion: it sees r * alpha)
          stuck  the angle updates only every 0.5 s
"""
import bisect
import csv
import math
import random
from datetime import datetime

G = 9.80665


def write(rig_rows, path, kind="good", lat=0.03, r_arm=0.15, offset=0.4, noise=0.004, rate=100.0, seed=1):
    rnd = random.Random(seed)
    ts = [r["t"] for r in rig_rows]

    def interp(key, t):
        i = bisect.bisect_left(ts, t)
        if i <= 0:
            return rig_rows[0][key]
        if i >= len(ts):
            return rig_rows[-1][key]
        a, b = rig_rows[i - 1], rig_rows[i]
        k = (t - a["t"]) / (b["t"] - a["t"]) if b["t"] > a["t"] else 0
        return a[key] + (b[key] - a[key]) * k

    def alpha(t):
        return (interp("vel", t + 0.05) - interp("vel", t - 0.05)) / 0.1

    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["iso_time", "unix_time", "angle_x_deg", "angle_y_deg", "temp_c", "delta_x_deg", "delta_y_deg",
                    "acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z", "imu_7", "imu_8", "imu_9"])
        t = ts[0] - 2.0
        held = None
        held_t = -1e9
        while t < ts[-1] + 2.0:
            tt = t - lat
            th = interp("pos", tt)
            om = interp("vel", tt)
            al = alpha(tt)
            thr = math.radians(th)
            # the accelerometer: gravity in the turned frame + tangential r*alpha + radial r*omega^2
            at = r_arm * math.radians(al) / G
            ar = r_arm * math.radians(om) ** 2 / G
            ay = math.sin(thr) + at
            az = math.cos(thr) + ar
            ax = 0.002
            tilt = math.degrees(math.atan2(ay, az))
            if kind == "good":
                ang = th
                rate_v = om
            elif kind == "scale":
                ang = 0.9 * th
                rate_v = 0.9 * om
            elif kind == "accel":
                ang = tilt
                rate_v = om
            elif kind == "stuck":
                if t - held_t >= 0.5:
                    held, held_t = th, t
                ang = held
                rate_v = om
            ang = ang + offset + rnd.gauss(0, noise)
            gx = rate_v + rnd.gauss(0, 0.05)
            w.writerow([datetime.fromtimestamp(t).isoformat(timespec="milliseconds"), "%.3f" % t,
                        "%.4f" % (-ang if kind != "stuck" else ang), "%.4f" % (0.05 + rnd.gauss(0, noise)), "25.00", "", "",
                        "%.5f" % (ax + rnd.gauss(0, 0.001)), "%.5f" % (-ay + rnd.gauss(0, 0.001)),
                        "%.5f" % (az + rnd.gauss(0, 0.001)),
                        "%.5f" % (-gx), "%.5f" % rnd.gauss(0, 0.05), "%.5f" % rnd.gauss(0, 0.05), "", "", ""])
            t += 1.0 / rate
