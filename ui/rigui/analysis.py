"""Compare the sensor's log with the rig's log: does the sensor hold its angle, follow the
axis, and do its rate and acceleration readings make sense? Plain Python (no numpy).

The sensor log (sensor.py, or the SST810 Monitor's "Start CSV log": the same columns): unix_time (s, this PC's clock), angle_x_deg,
angle_y_deg, acc_x/y/z (g), gyro_x/y/z (deg/s). The rig log (worker.py): t_unix (the same PC
clock), act (1 move, 2 hold, 3 swing), run, target_deg, pos_deg (the drive's feedback: the
reference), vel_dps (the drive's speed: logged, NOT used: the AKD's raw speed jumps by +-100 deg/s
at standstill, one encoder step per sample; the axis' speed is taken from pos_deg instead, see
axis_speed()).

Where the sensor sits on the arm does not matter for the angle and the rate: every point of a
rigid body turns by the same angle at the same rate. Only the accelerations see the lever arm
(r * alpha sideways, r * omega^2 toward the shaft), which this uses as a plausibility check: the
accelerometer's own tilt is disturbed by r * alpha, the sensor's (fused) angle must not be.
"""
import bisect
import csv
import math

G = 9.80665

# Swings slow enough to judge the sensor against the axis: up to this speed and acceleration the
# rig's own errors stay well under the limits (the PC's time stamps jitter by a few ms, i.e. at
# 30 deg/s about 0.15 deg; the arm hardly bends). Faster swings are measured, not judged: there
# the "error" would be partly the rig's. Their raw accelerometer is what the stress test needs.
JUDGE_VMAX = 31.0      # deg/s
JUDGE_AMAX = 110.0     # deg/s2


# ---------------------------------------------------------------- small statistics
def mean(x):
    return sum(x) / len(x) if x else float("nan")


def std(x):
    if len(x) < 2:
        return 0.0
    m = mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def pct(x, p):
    if not x:
        return float("nan")
    s = sorted(x)
    k = (len(s) - 1) * p / 100.0
    i = int(k)
    return s[i] if i + 1 >= len(s) else s[i] + (s[i + 1] - s[i]) * (k - i)


def linreg(x, y):
    """slope, intercept, r of y = slope * x + intercept."""
    n = len(x)
    if n < 3:
        return float("nan"), float("nan"), 0.0
    mx, my = mean(x), mean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    if sxx <= 0 or syy <= 0:
        return float("nan"), float("nan"), 0.0
    k = sxy / sxx
    return k, my - k * mx, sxy / math.sqrt(sxx * syy)


def fnum(v, nd=3):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return None
    return round(v, nd)


# ---------------------------------------------------------------- loading
def _f(s):
    try:
        return float(s) if s not in ("", None) else None
    except ValueError:
        return None


def load_rig(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            t = _f(r.get("t_unix"))
            if t is None:
                continue
            smp = r.get("smp")
            rows.append({"t": t, "act": int(r["act"]), "run": int(r["run"]), "seq": int(r["seq"]),
                         "target": float(r["target_deg"]), "pos": float(r["pos_deg"]), "cmd": float(r["cmd_deg"]),
                         "vel_drive": float(r["vel_dps"]), "smp": int(smp) if smp not in (None, "") else None})
    rows.sort(key=lambda r: r["t"])
    axis_speed(rows)
    _central(rows, "cmd", "cvel")
    return rows


def _central(rows, key, out, half=0.045, span=0.2):
    """rows[i][out] = d(key)/dt: the central difference to the rows about `half` s before and after
    (with a row every 10 ms, the ones 5 rows away; with one every 50 ms, the next ones). Across a
    gap (> span) the one-sided difference; with no neighbour at all, 0."""
    n = len(rows)
    lo = hi = 0
    for i, r in enumerate(rows):
        t = r["t"]
        while lo + 1 < i and rows[lo + 1]["t"] <= t - half:
            lo += 1
        if hi < i:
            hi = i
        while hi + 1 < n and rows[hi]["t"] < t + half:
            hi += 1
        a = rows[lo] if lo < i and t - rows[lo]["t"] <= span else \
            (rows[i - 1] if i > 0 and t - rows[i - 1]["t"] <= span else None)
        b = rows[hi] if hi > i and rows[hi]["t"] - t <= span else \
            (rows[i + 1] if i + 1 < n and rows[i + 1]["t"] - t <= span else None)
        p, q = a or r, b or r
        r[out] = (q[key] - p[key]) / (q["t"] - p["t"]) if q["t"] > p["t"] else 0.0


def axis_speed(rows):
    """Each row's "vel" (deg/s) from the drive's position over about +-50 ms (the PLC's own sample
    times, so the poll's delay does not enter). Exact for a constant acceleration; the position's
    0.004 deg noise gives ~0.05 deg/s."""
    _central(rows, "pos", "vel")


SENSOR_HZ = 100.0      # the sensor is set up to stream at 100 Hz

SENSOR_COLS = ("angle_x_deg", "angle_y_deg", "acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z")


AVG_COLS = ("n", "angle_x_std", "angle_y_std")


def load_sensor(lines, t0=None, t1=None):
    """lines: an iterable of text lines of a sensor log. Keeps [t0, t1] only. A log of 1 s
    averages (sensor.py, long tests) also has n, angle_x_std, angle_y_std: out["avg"] is True."""
    out = {"t": []}
    rd = csv.DictReader(lines)
    if not rd.fieldnames or "unix_time" not in rd.fieldnames:
        raise ValueError("this is not a sensor log (no unix_time column)")
    avg = "n" in rd.fieldnames
    cols = SENSOR_COLS + (AVG_COLS if avg else ())
    for c in cols:
        out[c] = []
    for r in rd:
        t = _f(r.get("unix_time"))
        if t is None or (t0 is not None and t < t0) or (t1 is not None and t > t1):
            continue
        out["t"].append(t)
        for c in cols:
            out[c].append(_f(r.get(c)))
    out["avg"] = avg
    order = sorted(range(len(out["t"])), key=lambda i: out["t"][i])
    if order != list(range(len(order))):
        for k in out:
            if k != "avg":
                out[k] = [out[k][i] for i in order]
    return out


class Series:
    """One sensor column, interpolated at any time (None outside the data or across a gap)."""

    def __init__(self, t, v, gap=0.1):
        pairs = [(a, b) for a, b in zip(t, v) if b is not None]
        self.t = [a for a, _ in pairs]
        self.v = [b for _, b in pairs]
        self.gap = gap

    def __bool__(self):
        return len(self.t) > 10

    def at(self, x):
        t = self.t
        i = bisect.bisect_left(t, x)
        if i <= 0 or i >= len(t):
            return None
        t0, t1 = t[i - 1], t[i]
        if t1 - t0 > self.gap:
            return None
        k = (x - t0) / (t1 - t0) if t1 > t0 else 0.0
        return self.v[i - 1] + (self.v[i] - self.v[i - 1]) * k


# ---------------------------------------------------------------- the comparison
def segments(rig):
    """The holds and swings of the rig log: [{"run", "act", "rows"}] in time order."""
    segs = []
    for r in rig:
        if r["act"] not in (2, 3) or r["run"] <= 0:
            continue
        if segs and segs[-1]["run"] == r["run"] and segs[-1]["act"] == r["act"]:
            segs[-1]["rows"].append(r)
        else:
            segs.append({"run": r["run"], "act": r["act"], "rows": [r]})
    return [s for s in segs if len(s["rows"]) >= 5]


def analyse(rig, sensor, check):
    """rig: load_rig(); sensor: load_sensor(); check: config 'check'. Returns the report dict."""
    rep = {"ok": True, "verdict": "", "checks": [], "measured": [], "holds": [], "swings": [], "long_holds": [],
           "follow": [], "notes": [], "info": {}, "plot": None}

    def chk(name, passed, value, limit, why=""):
        rep["checks"].append({"name": name, "result": passed, "value": value, "limit": limit, "why": why})

    if len(rig) < 20:
        raise ValueError("the rig log has almost no samples")
    st = sensor["t"]
    if len(st) < (20 if sensor.get("avg") else 50):
        raise ValueError("the sensor log has no samples in the time of the rig log (%s .. %s): "
                         "were both logs taken at the same time, on this PC?"
                         % (_clock(rig[0]["t"]), _clock(rig[-1]["t"])))
    rt0, rt1 = rig[0]["t"], rig[-1]["t"]
    cover = (min(st[-1], rt1) - max(st[0], rt0)) / max(1e-9, rt1 - rt0)
    rep["info"]["rig_from"], rep["info"]["rig_to"] = _clock(rt0), _clock(rt1)
    rep["info"]["sensor_from"], rep["info"]["sensor_to"] = _clock(st[0]), _clock(st[-1])
    rep["info"]["coverage_pct"] = fnum(100 * cover, 1)

    # ---- the sensor's stream: rate and gaps
    avg = sensor.get("avg", False)
    dts = [b - a for a, b in zip(st, st[1:])]
    if avg:     # 1 s averages: the frames per second, and the seconds missing or short of frames
        ns = [n or 0 for n in sensor["n"]]
        rate = sum(ns) / (st[-1] - st[0] + 1.0) if st[-1] > st[0] else 0.0
        gaps = sum(1 for d in dts if d > 1.5) + sum(1 for n in ns[1:-1] if n < 80)
        rep["info"]["sensor_log"] = "1 s averages"
        chk("Sensor stream", rate >= 90 and gaps <= max(3, len(st) // 2000),
            "%.1f Hz, %d seconds short or missing" % (rate, gaps), ">= 90 Hz, no gaps",
            "the sensor must stream the whole test at its full rate")
    else:
        rate = (len(st) - 1) / (st[-1] - st[0]) if st[-1] > st[0] else 0.0
        gaps = sum(1 for d in dts if d > 0.05)
        rep["info"]["sensor_gaps_50ms"] = gaps
        chk("Sensor stream", rate >= 90 and gaps <= max(3, len(st) // 20000),
            "%.1f Hz, %d gaps > 50 ms" % (rate, gaps), ">= 90 Hz, no gaps",
            "the sensor must stream the whole test at its full rate")
    rep["info"]["sensor_rate_hz"] = fnum(rate, 1)

    # ---- every frame and every axis sample: counted, not assumed
    stream = sensor.get("stream") or {}
    got = sum(n or 0 for n in sensor["n"]) if avg else len(st)
    span_s = (stream["last_t"] - stream["first_t"]) if stream.get("last_t") and stream.get("first_t") \
        else (st[-1] - st[0])
    if stream.get("frames"):
        got = stream["frames"]
    expect = int(round(span_s * SENSOR_HZ)) + 1
    missing = expect - got
    garbled = stream.get("garbled")
    rep["info"]["sensor_frames"] = got
    rep["info"]["sensor_frames_expected"] = expect
    if garbled is not None:
        rep["info"]["sensor_garbled"] = garbled
    tol = max(2, int(expect * 0.0002))
    chk("Sensor frames", missing <= tol and not garbled,
        "%d of %d frames%s%s" % (got, expect, ", %d missing" % missing if missing > 0 else "",
                                 ", %d corrupt" % garbled if garbled else (", none corrupt" if garbled == 0 else "")),
        "none missing (+-%d for the clocks), none corrupt" % tol,
        "at %g Hz over the test's time; the sensor's ASCII has no frame counter, so a lost frame shows "
        "only in this count" % SENSOR_HZ)
    smps = [r["smp"] for r in rig if r.get("smp") is not None]
    if len(smps) > 1 and not avg:
        lost = sum(((b - a) & 0xFFFF) - 1 for a, b in zip(smps, smps[1:]) if 1 < ((b - a) & 0xFFFF) < 1000)
        rep["info"]["axis_samples"] = len(smps)
        rep["info"]["axis_samples_missed"] = lost
        dtb = sorted(b["t"] - a["t"] for a, b in zip(rig, rig[1:]))
        chk("Axis samples", lost == 0, "%d samples, %d missed, %.0f ms apart" % (
            len(smps), lost, 1000 * dtb[len(dtb) // 2]), "none missed",
            "every PLC scan's position (10 ms) is logged; the PLC keeps its last 16 for the UI's poll")

    gap = 2.5 if avg else 0.1
    ser = {c: Series(st, sensor[c], gap) for c in SENSOR_COLS + (("angle_x_std", "angle_y_std") if avg else ())}
    segs = segments(rig)
    holds = [s for s in segs if s["act"] == 2]
    swings = [s for s in segs if s["act"] == 3]
    if not holds:
        raise ValueError("the rig log has no holds: run the test from the UI (Start)")

    # ---- which sensor angle turns with the axis, and which way: fitted on the holds (standing
    # still, no latency, no lever arm), or on everything when the holds are all at one angle
    settle = float(check["settle_s"])
    still = []
    for s in holds:
        t_a = s["rows"][0]["t"]
        still += [r for r in s["rows"] if r["t"] >= t_a + settle]
    if len({round(r["target"], 3) for r in still}) < 2:
        still = rig[::2]
    best = None
    for c in ("angle_x_deg", "angle_y_deg"):
        xs, ys = [], []
        for r in still:
            v = ser[c].at(r["t"])
            if v is not None:
                xs.append(r["pos"])
                ys.append(v)
        k, b, rr = linreg(xs, ys)
        if not math.isnan(k) and (best is None or abs(rr) > abs(best[3])):
            best = (c, k, b, rr)
    if best is None:
        raise ValueError("the axis did not move during the sensor log (nothing to compare)")
    ang_col, gain, _, rcorr = best
    sign = 1.0 if gain > 0 else -1.0
    other_col = "angle_y_deg" if ang_col == "angle_x_deg" else "angle_x_deg"
    rep["info"]["angle"] = "%s%s" % ("" if sign > 0 else "-", ang_col.replace("_deg", ""))
    rep["info"]["angle_gain"] = fnum(abs(gain), 4)
    rep["info"]["angle_corr"] = fnum(abs(rcorr), 5)
    gtol = float(check["gain_tol"]) / 100.0
    chk("Angle scale", abs(abs(gain) - 1) <= gtol, "%.4f" % abs(gain), "1 +- %.3f" % gtol,
        "a sensor that turns 1 deg must read 1 deg; off = a scale error, or the sensor's axis is not "
        "parallel to the motor shaft (cos of the misalignment)")

    def measured(name, value, why):
        rep["measured"].append({"name": name, "value": value, "why": why})

    if avg and swings:
        rep["notes"].append("Swings are not judged in a log of 1 s averages.")
        swings = []
    # which swing sets are slow enough to judge (see JUDGE_VMAX)
    alpha = _alpha(rig) if swings else {}
    for s in swings:
        s["vmax"] = max(abs(r["vel"]) for r in s["rows"])
        al = [abs(alpha[r["t"]]) for r in s["rows"] if r["t"] in alpha]
        s["amax"] = pct(al, 95) if al else 0.0
        s["judged"] = s["vmax"] <= JUDGE_VMAX and s["amax"] <= JUDGE_AMAX
    judged = [s for s in swings if s["judged"]]
    sw_rows = [r for s in (judged or swings) for r in s["rows"]]

    # ---- latency: the time shift that best lines the sensor angle up with the axis. Measured, not
    # judged: it includes the serial link to this PC and the PLC's sampling, not the sensor alone.
    tau = 0.0
    if sw_rows:
        tau = _latency(ser[ang_col], sign, sw_rows)
        taus = [_latency(ser[ang_col], sign, s["rows"]) for s in swings]
        taus = [x for x in taus if not math.isinf(x)]
        rep["info"]["latency_per_swing_ms"] = ", ".join("%.0f" % (x * 1000) for x in taus)
        measured("Latency", "%.0f ms (swing sets %s ms)" % (tau * 1000, rep["info"]["latency_per_swing_ms"]),
                 "how late the angle arrives on this PC: the sensor's filter plus the serial link and the "
                 "PLC's sampling; taken out before the angle is judged")
    rep["info"]["latency_ms"] = fnum(tau * 1000, 0)

    # ---- the accelerometer's own tilt: which pair of axes, which way (fitted on the holds)
    acc_tilt = _acc_tilt(ser, holds, ang_col, sign, check)
    rep["info"]["acc_tilt"] = acc_tilt["name"] if acc_tilt else None

    # ---- holds
    offset = None
    for s in holds:
        rows = s["rows"]
        t_a, t_b = rows[0]["t"], rows[-1]["t"]
        win0 = t_a + settle if t_b - t_a > 2 * settle else t_a + (t_b - t_a) / 2
        # 1 s averages: the first second and the last 2 s of a hold may share a second with a move
        w = [r for r in rows if r["t"] >= win0 + (1.0 if avg else 0.0) and (not avg or r["t"] <= t_b - 2.0)] or \
            [r for r in rows if r["t"] >= win0]
        sv = [v for v in (ser[ang_col].at(r["t"]) for r in w) if v is not None]
        sv = [sign * v for v in sv]
        if len(sv) < (3 if avg else 10):
            continue
        pos = mean([r["pos"] for r in w])
        m = mean(sv)
        third = max(1, len(sv) // 3)
        drift = mean(sv[-third:]) - mean(sv[:third])
        if offset is None:
            offset = m - pos
        creep = None
        if avg:     # within-second spread of the angle; slower changes are the drift
            sd = [v for v in (ser[ang_col.replace("_deg", "_std")].at(r["t"]) for r in w) if v is not None]
            noise = math.sqrt(mean([x * x for x in sd])) if sd else 0.0
        else:
            # a steady creep is not noise: the noise is the spread around the straight line
            tt = [r["t"] for r in w if ser[ang_col].at(r["t"]) is not None][:len(sv)]
            if len(tt) == len(sv) and tt[-1] > tt[0]:
                t_m = tt[0]
                creep, c0, _ = linreg([t - t_m for t in tt], sv)
                if creep == creep:
                    noise = std([v - (c0 + creep * (t - t_m)) for t, v in zip(tt, sv)])
                else:
                    creep, noise = None, std(sv)
            else:
                noise = std(sv)
        h = {"run": s["run"], "target": fnum(rows[0]["target"], 3), "axis": fnum(pos, 4),
             "sensor": fnum(m - offset, 4), "err": fnum(m - offset - pos, 4), "noise": fnum(noise, 4),
             "drift": fnum(drift, 4), "secs": fnum(w[-1]["t"] - w[0]["t"], 1), "t0": w[0]["t"], "t1": w[-1]["t"],
             "creep": fnum(creep, 4) if creep is not None else None,
             "axis_moved": fnum(mean([r["pos"] for r in w[-max(1, len(w) // 3):]]) -
                                mean([r["pos"] for r in w[:max(1, len(w) // 3)]]), 4)}
        # the other angle (cross-axis) and the gyro at rest
        ov = [v for v in (ser[other_col].at(r["t"]) for r in w) if v is not None]
        h["other"] = fnum(mean(ov), 3) if ov else None
        gy = []
        for c in ("gyro_x", "gyro_y", "gyro_z"):
            vals = [v for v in (ser[c].at(r["t"]) for r in w) if v is not None]
            if vals:
                gy.append(abs(mean(vals)))
        h["gyro_rest"] = fnum(max(gy), 3) if gy else None
        gn = _gnorm(ser, w)
        h["g"] = fnum(gn, 4) if gn is not None else None
        if acc_tilt:
            av = [v for v in (acc_tilt["at"](r["t"]) for r in w) if v is not None]
            h["acc_tilt_err"] = fnum(mean(av) - acc_tilt["offset"] - pos, 3) if av else None
            if len(av) >= 3:
                k = max(1, len(av) // 3)
                h["acc_moved"] = fnum(mean(av[-k:]) - mean(av[:k]), 4)
        h["frozen"] = (h["noise"] == 0) if avg else _frozen(sv)
        h["pass"] = (abs(h["err"]) <= check["hold_tol"] and h["noise"] <= check["noise_tol"] and
                     abs(h["drift"]) <= check["drift_tol"])
        rep["holds"].append(h)
    if not rep["holds"]:
        raise ValueError("no hold has sensor data")
    rep["info"]["offset"] = fnum(offset, 4)
    bad = [h for h in rep["holds"] if not h["pass"]]
    worst = max(rep["holds"], key=lambda h: abs(h["err"]))
    chk("Holds: angle", all(abs(h["err"]) <= check["hold_tol"] for h in rep["holds"]),
        "worst %+.3f deg at %g deg" % (worst["err"], worst["target"]), "+- %g deg" % check["hold_tol"],
        "standing still at each angle, the sensor must read the axis' angle (its zero = the first hold)")
    wn = max(h["noise"] for h in rep["holds"])
    chk("Holds: noise", wn <= check["noise_tol"], "%.4f deg (1 sigma)" % wn, "<= %g deg" % check["noise_tol"])
    wd = max(rep["holds"], key=lambda h: abs(h["drift"]))
    why = _creep_cause(wd, check)
    chk("Holds: steady", abs(wd["drift"]) <= check["drift_tol"], "%+.4f deg in one hold%s" % (
        wd["drift"], " (%s)" % why if why and abs(wd["drift"]) > check["drift_tol"] else ""),
        "+- %g deg" % check["drift_tol"], "the reading must not creep while the axis stands still")
    _creep_note(rep, check)
    zeros = [h for h in rep["holds"] if abs(h["target"]) < 1e-6]
    if len(zeros) >= 2:
        dz = zeros[-1]["err"] - zeros[0]["err"]
        rep["info"]["zero_change"] = fnum(dz, 4)
        chk("Zero after the motion", abs(dz) <= check["hold_tol"], "%+.4f deg" % dz,
            "+- %g deg" % check["hold_tol"], "the last hold at 0 against the first")
    # the same angle reached again (from the other side, or after other angles): repeatability and
    # hysteresis. Consecutive holds at one angle are one long hold, not a repeat.
    visits = {}
    prev = None
    for h in rep["holds"]:
        if h["target"] != prev:
            visits.setdefault(h["target"], []).append([])
        visits[h["target"]][-1].append(h)
        prev = h["target"]
    rp = []
    for tg, vs in visits.items():
        if len(vs) >= 2 and abs(tg) > 1e-6:
            es = [mean([h["err"] for h in v]) for v in vs]
            rp.append((max(es) - min(es), tg))
    if rp:
        w = max(rp)
        rep["info"]["repeat_worst"] = "%.4f deg at %g deg" % (w[0], w[1])
        chk("Holds: same angle again", w[0] <= check["hold_tol"], "worst %.4f deg at %g deg" % w,
            "<= %g deg" % check["hold_tol"], "an angle reached again (from above and from below) must read "
            "the same: hysteresis and repeatability")
    # long holds (30 min or more at one angle): the range of the 10-minute means of sensor - axis
    longs = []
    for tg, vs in visits.items():
        for v in vs:
            t0, t1 = v[0]["t0"], v[-1]["t1"]
            if t1 - t0 < 1800:
                continue
            rows = [r for r in rig if t0 <= r["t"] <= t1 and r["act"] == 2]
            bins = {}
            for r in rows[::max(1, len(rows) // 20000)]:
                x = ser[ang_col].at(r["t"])
                if x is not None:
                    bins.setdefault(int((r["t"] - t0) // 600), []).append(sign * x - offset - r["pos"])
            means = [mean(bins[k]) for k in sorted(bins) if len(bins[k]) >= 5]
            if len(means) >= 3:
                longs.append({"target": tg, "hours": fnum((t1 - t0) / 3600.0, 2), "first": fnum(means[0], 4),
                              "last": fnum(means[-1], 4), "range": fnum(max(means) - min(means), 4),
                              "means": [fnum(m, 4) for m in means]})
    rep["long_holds"] = longs
    if longs:
        w = max(longs, key=lambda x: x["range"])
        chk("Long-term drift", w["range"] <= check["drift_tol"],
            "worst %.4f deg over %.1f h at %g deg" % (w["range"], w["hours"], w["target"]),
            "<= %g deg" % check["drift_tol"], "standing for hours, the 10-minute means of sensor - axis "
            "must stay within the limit; drift only at an angle is a scale drift")
    if any(h["frozen"] for h in rep["holds"]) and all(h["noise"] == 0 for h in rep["holds"]):
        rep["notes"].append("The angle does not change at all while standing (no noise): the output may "
                            "be held or heavily filtered.")
    gs = [h["g"] for h in rep["holds"] if h["g"] is not None]
    if gs:
        chk("Accelerometer at rest", all(abs(g - 1) <= 0.03 for g in gs),
            "|a| %.3f .. %.3f g" % (min(gs), max(gs)), "1 +- 0.03 g", "standing still it can only feel gravity")
    if acc_tilt:
        ae = [h["acc_tilt_err"] for h in rep["holds"] if h.get("acc_tilt_err") is not None]
        if ae:
            chk("Accelerometer tilt at rest", max(abs(a) for a in ae) <= max(0.3, 3 * check["hold_tol"]),
                "worst %+.3f deg" % max(ae, key=abs), "+- %g deg" % max(0.3, 3 * check["hold_tol"]),
                "at rest the raw accelerometer's tilt must agree with the angle (they are the same physics)")
    gr = [h["gyro_rest"] for h in rep["holds"] if h["gyro_rest"] is not None]
    if gr:
        chk("Gyro at rest", max(gr) <= 0.5, "%.3f deg/s" % max(gr), "<= 0.5 deg/s",
            "standing still it must read about 0")

    # ---- swings
    gyro = None
    if sw_rows:
        gyro = _gyro_map(ser, sw_rows, tau)
        if gyro:
            # the gyro's own latency (its filter is not the angle's)
            def gcost(lag):
                d = [gyro["sign"] * g - r["vel"] for r in sw_rows[::max(2, len(sw_rows) // 4000)]
                     for g in (gyro["at"](r["t"] + lag),) if g is not None]
                return std(d) if len(d) > 20 else float("inf")
            tg = min([i * 0.005 for i in range(-60, 101)], key=gcost)
            tg = min([tg + i * 0.001 for i in range(-5, 6)], key=gcost)
            gyro = _gyro_map(ser, sw_rows, tg)
            gyro["lag"] = tg
        rep["info"]["gyro"] = gyro["name"] if gyro else None
        rep["info"]["gyro_gain"] = fnum(gyro["gain"], 4) if gyro else None
        rep["info"]["gyro_latency_ms"] = fnum(gyro["lag"] * 1000, 0) if gyro else None
        lever = []
        # the other angle: how it moves with the axis at rest (the mount's alignment), so that
        # what remains while swinging is the sensor's own cross-coupling
        xo, yo = [], []
        for h_s in holds:
            for r in h_s["rows"][::5]:
                o = ser[other_col].at(r["t"])
                if o is not None:
                    xo.append(r["pos"])
                    yo.append(o)
        ko, bo, _ = linreg(xo, yo)
        if math.isnan(ko):
            ko, bo = 0.0, mean(yo) if yo else 0.0
        rep["info"]["other_angle_per_deg"] = fnum(ko, 4)
        for s in swings:
            rows = s["rows"]
            e, eg, ea = [], [], []
            frozen_vals, xs, ys, cross = [], [], [], []
            for r in rows:
                v = ser[ang_col].at(r["t"] + tau)
                if v is None:
                    continue
                frozen_vals.append(v)
                e.append(sign * v - offset - r["pos"])
                xs.append(r["pos"])
                ys.append(sign * v - offset)
                o = ser[other_col].at(r["t"] + tau)
                if o is not None:
                    cross.append(abs(o - (ko * r["pos"] + bo)))
                if gyro:
                    g = gyro["at"](r["t"] + gyro["lag"])
                    if g is not None:
                        eg.append(gyro["sign"] * g - r["vel"])
                if acc_tilt:
                    a = acc_tilt["at"](r["t"] + tau)
                    if a is not None:
                        ea.append(a - acc_tilt["offset"] - r["pos"])
                        al = alpha.get(r["t"])
                        if al is not None:
                            lever.append((math.radians(al), math.radians(a - acc_tilt["offset"] - r["pos"]) * G))
            if len(e) < 10:
                continue
            ae = [abs(x) for x in e]
            k_amp = linreg(xs, ys)[0]
            dur = rows[-1]["t"] - rows[0]["t"]
            tenth = max(1, len(e) // 10)
            sw = {"run": s["run"], "amp": fnum(max(abs(r["target"]) for r in rows), 2), "vmax": fnum(s["vmax"], 1),
                  "amax": fnum(s["amax"], 0), "judged": s["judged"], "gain": fnum(k_amp, 4), "secs": fnum(dur, 0),
                  "drift": fnum(mean(e[-tenth:]) - mean(e[:tenth]), 4) if dur >= 300 else None,
                  "cross_p99": fnum(pct(cross, 99), 3) if cross else None,
                  "p99": fnum(pct(ae, 99), 3), "max": fnum(max(ae), 3), "rms": fnum(math.sqrt(mean([x * x for x in e])), 3),
                  "rate_p99": fnum(pct([abs(x) for x in eg], 99), 2) if eg else None,
                  "acc_tilt_p99": fnum(pct([abs(x) for x in ea], 99), 3) if ea else None,
                  "frozen": _frozen(frozen_vals)}
            at = float(check["amp_tol"]) / 100.0
            sw["pass"] = None if not s["judged"] else (
                sw["p99"] <= check["dyn_tol"] and not sw["frozen"] and not math.isnan(k_amp) and
                abs(k_amp - 1) <= at and (sw["drift"] is None or abs(sw["drift"]) <= check["dyn_tol"] / 2))
            rep["swings"].append(sw)
        js = [x for x in rep["swings"] if x["judged"]]
        if rep["swings"] and not js:
            rep["notes"].append("Every swing set was faster than %g deg/s or %g deg/s2: the angle, its amplitude "
                                "and the gyro were measured, not judged (the rig's own timing and bending would "
                                "be part of the error)." % (JUDGE_VMAX, JUDGE_AMAX))
        elif len(js) < len(rep["swings"]):
            rep["notes"].append("Swing sets faster than %g deg/s or %g deg/s2 are measured, not judged."
                                % (JUDGE_VMAX, JUDGE_AMAX))
        if js:
            worst = max(js, key=lambda s: s["p99"])
            chk("Swings: angle", all(s["p99"] <= check["dyn_tol"] for s in js),
                "worst p99 %.3f deg (A %g deg, %g deg/s)" % (worst["p99"], worst["amp"], worst["vmax"]),
                "<= %g deg" % check["dyn_tol"], "while moving (slow enough to judge) the sensor's angle must "
                "follow the axis (its latency taken out)")
            at = float(check["amp_tol"])
            wa = max(js, key=lambda s: abs((s["gain"] or 0) - 1))
            chk("Swings: amplitude", all(s["gain"] is not None and abs(s["gain"] - 1) <= at / 100 for s in js),
                "worst %.4f (A %g deg)" % (wa["gain"] or 0, wa["amp"]), "1 +- %.3f" % (at / 100),
                "the sensor's swing must be as large as the axis' (a filter that rounds the motion makes it "
                "smaller, most at slow periods)")
        fast = [x for x in rep["swings"] if not x["judged"]]
        if fast:
            wf = max(fast, key=lambda s: s["p99"])
            measured("Fast swings: angle", "worst p99 %.3f deg (A %g deg, %g deg/s, %g deg/s2)" % (
                wf["p99"], wf["amp"], wf["vmax"], wf["amax"]), "includes the rig's own timing and bending")
            ds = [s for s in rep["swings"] if s["drift"] is not None]
            if ds:
                wd = max(ds, key=lambda s: abs(s["drift"]))
                chk("Swings: steady over time", all(abs(s["drift"]) <= check["dyn_tol"] / 2 for s in ds),
                    "%+.4f deg over %g s" % (wd["drift"], wd["secs"]), "+- %g deg" % (check["dyn_tol"] / 2),
                    "in a long swing set, the mean error of the last tenth against the first: no slow drift")
            cs = [s["cross_p99"] for s in rep["swings"] if s["cross_p99"] is not None]
            if cs:
                measured("Other angle while swinging", "worst p99 %.3f deg (alignment %.4f deg per deg taken out)"
                         % (max(cs), ko), "the arm may wobble sideways: the rig cannot separate that from the "
                         "sensor's cross-coupling")
            if any(s["frozen"] for s in rep["swings"]):
                chk("Swings: output alive", False, "the angle repeats the same value", "changes every sample",
                    "a reading that does not change while the axis moves is held or stale")
        if gyro and not js:
            measured("Gyro rate", "gain %.3f, correlation %.4f" % (gyro["gain"], gyro["corr"]),
                     "only fast swings: not judged")
        elif gyro:
            rt = float(check["rate_tol"]) / 100.0
            gp = [s["rate_p99"] for s in js if s["rate_p99"] is not None]
            chk("Gyro rate", abs(gyro["gain"] - 1) <= rt and gyro["corr"] >= 0.98,
                "gain %.3f, correlation %.4f, worst p99 %.2f deg/s" % (gyro["gain"], gyro["corr"], max(gp) if gp else 0),
                "1 +- %.2f, >= 0.98" % rt, "the gyro must read the axis' speed (deg/s), wherever it sits on the arm")
        else:
            chk("Gyro rate", False, "no gyro values in the sensor log", "",
                "switch on the motion values in the Monitor (Set up sensor)")
        # the accelerometer feels the lever arm: its own tilt is off by about r * alpha / g
        accs = [s["acc_tilt_p99"] for s in rep["swings"] if s["acc_tilt_p99"] is not None]
        if accs:
            pa, ps = max(accs), max(s["p99"] for s in rep["swings"])
            rep["info"]["acc_tilt_p99_swing"] = fnum(pa, 3)
            if len(lever) > 30:
                k, _, rr = linreg([a for a, _ in lever], [b for _, b in lever])
                if not math.isnan(k):
                    rep["info"]["lever_arm_m"] = fnum(abs(k), 3)
                    rep["info"]["lever_arm_corr"] = fnum(abs(rr), 3)
            if check.get("accel_reject"):
                chk("Acceleration rejection", pa >= 3 * ps and pa > 1.0,
                    "raw accelerometer %.2f deg, sensor %.2f deg (p99)" % (pa, ps),
                    "accelerometer >= 1 deg and >= 3 x the sensor's",
                    "the swings must disturb the raw accelerometer's tilt (lever arm x angular acceleration) "
                    "while the sensor's angle stays right; a smaller disturbance proves nothing")
            if pa >= 3 * ps and pa > 0.2:
                rep["notes"].append("While swinging, the raw accelerometer's tilt was off by up to %.2f deg "
                                    "(the lever arm), the sensor's angle by %.2f deg: its fusion filter "
                                    "rejects the sideways acceleration." % (pa, ps))
            elif pa <= 0.2:
                rep["notes"].append("The swings hardly disturbed the raw accelerometer (%.2f deg): too little "
                                    "sideways acceleration to show that the fusion filter works. Faster "
                                    "accelerations or a longer arm stress it more." % pa)
            else:
                rep["notes"].append("While swinging, the sensor's angle error (%.2f deg) was not much smaller "
                                    "than the raw accelerometer's (%.2f deg): the angle may be mostly "
                                    "accelerometer tilt, not a dynamic (gyro-fused) angle." % (ps, pa))
    else:
        rep["notes"].append("No swings in the rig log: only the static checks ran.")

    # ---- do the rate and the acceleration add up? (every rest-to-rest motion, moves and swings)
    acc_fit = None
    if not avg:
        acc_fit = _motion_checks(rig, ser, ang_col, sign, holds, swings, alpha if swings else _alpha(rig),
                                 acc_tilt, check, chk, measured, rep)

    # ---- does the drive follow its command? (the axis alone: no sensor in it)
    if not avg:
        _follow_report(rig, rep, measured)

    rep["info"]["holds"] = len(rep["holds"])
    rep["info"]["swings"] = len(rep["swings"])
    rep["ok"] = all(c["result"] for c in rep["checks"])
    rep["verdict"] = ("PASS: the sensor holds its angle and its readings agree with the axis"
                      if rep["ok"] else "FAIL: see the checks marked FAIL")
    if not rep["ok"]:
        rep["notes"].append("The rig's own errors (the motor feedback, the arm, the time stamps) only add to "
                            "what is measured: a PASS holds, a FAIL may be the rig. Look at the plot before "
                            "blaming the sensor (a loose mount or a knock shows there too), and run it again.")
    rep["plot"] = _plot(rig, ser, ang_col, sign, offset, tau, gyro, acc_fit)
    return rep


def _best_lag(cost, lo=-0.3, hi=0.5):
    """The shift (s) with the lowest cost: 5 ms steps over lo .. hi, then 1 ms around the best."""
    grid = [lo + i * 0.005 for i in range(int(round((hi - lo) / 0.005)) + 1)]
    best = min(grid, key=cost)
    if math.isinf(cost(best)):
        return None
    return min([best + i * 0.001 for i in range(-5, 6)], key=cost)


def _strokes(rig, rest_s=0.1):
    """Every rest-to-rest motion of the axis: each move between holds and each stroke of a swing
    (the PLC stops the axis for a moment at every end). [(row at rest before, row at rest after)].
    Both ends stand still, so neither the time stamps nor any latency enter what is compared: a
    motion counts only when the axis rests at least rest_s at each end (twice the sensor's
    latency, so the sensor has stopped too), and each end is taken in the middle of that rest."""
    moving = [abs(r["vel"]) > 0.5 and r["act"] in (1, 3) for r in rig]
    out, i, n = [], 0, len(rig)
    while i < n:
        if not moving[i]:
            i += 1
            continue
        j = i
        while j < n and moving[j]:
            j += 1
        if i > 0 and j < n:
            # the ends: the middle of the standstill before and after (at most 0.3 s out), as far
            # as it gets from both motions: the sensor's gyro and angle arrive a little later
            # than the encoder, so they must have stopped too, and not started the next one
            k, m = i - 1, j
            while k > 0 and not moving[k - 1] and rig[i - 1]["t"] - rig[k - 1]["t"] <= 0.6:
                k -= 1
            while m + 1 < n and not moving[m + 1] and rig[m + 1]["t"] - rig[j]["t"] <= 0.6:
                m += 1
            a, b = rig[(k + i - 1) // 2], rig[(j + m) // 2]
            long_enough = rig[i - 1]["t"] - rig[k]["t"] >= rest_s and rig[m]["t"] - rig[j]["t"] >= rest_s
            if long_enough and b["t"] - a["t"] < 120 and abs(b["pos"] - a["pos"]) >= 1.0:
                out.append((a, b))
        i = j
    return out


def _integral(series, t0, t1):
    """The integral of a sensor column over [t0, t1] (trapezoids over its own samples), None when
    the data has a gap there."""
    t, v = series.t, series.v
    i0, i1 = bisect.bisect_right(t, t0), bisect.bisect_left(t, t1)
    a0, a1 = series.at(t0), series.at(t1)
    if a0 is None or a1 is None:
        return None
    pts = [(t0, a0)] + list(zip(t[i0:i1], v[i0:i1])) + [(t1, a1)]
    total = 0.0
    for (ta, va), (tb, vb) in zip(pts, pts[1:]):
        if tb - ta > series.gap:
            return None
        total += (va + vb) * (tb - ta) / 2.0
    return total


def _motion_checks(rig, ser, ang_col, sign, holds, swings, alpha, acc_tilt, check, chk, measured, rep):
    """Do the sensor's rate and acceleration add up?

      Gyro adds up        over every rest-to-rest motion, the integral of the gyro equals the
                          encoder's angle change (scale and bias show here, timing does not)
      Angle vs its gyro   the sensor's own angle changes by its own integrated gyro (its fusion
                          is consistent)
      Filter lag          how far its angle runs behind its own gyro: both come in the same frame,
                          so this PC's time stamps cancel and the lag is exact
      Accelerometer       its sideways reading follows r * alpha of the arm (r: fitted, or the
                          measured lever arm if one is set)
    The delays of the gyro and the accelerometer against the encoder are measured, not judged:
    they include the serial link to this PC and the PLC's sampling."""
    lat = (rep["info"].get("latency_ms") or 0) / 1000.0
    strokes = _strokes(rig, max(0.1, 2 * lat))
    if len(strokes) < 2:
        return None
    tol_rel, tol_abs = float(check["int_tol"]) / 100.0, float(check["int_abs"])
    rest = [r for s in holds for r in s["rows"] if r["t"] >= s["rows"][0]["t"] + float(check["settle_s"])]

    # which gyro turns with the axis, which way, its bias at rest (fitted on the integrals: timing-free)
    best = None
    for c in ("gyro_x", "gyro_y", "gyro_z"):
        if not ser[c]:
            continue
        bv = [v for v in (ser[c].at(r["t"]) for r in rest[::5]) if v is not None]
        bias = mean(bv) if bv else 0.0
        xs, ys = [], []
        for a, b in strokes:
            i = _integral(ser[c], a["t"], b["t"])
            if i is not None:
                xs.append(b["pos"] - a["pos"])
                ys.append(i - bias * (b["t"] - a["t"]))
        k, _, rr = linreg(xs, ys)
        if not math.isnan(k) and (best is None or abs(rr) > abs(best[2])):
            best = (c, k, rr, bias)
    if best is None:
        chk("Gyro adds up", False, "no gyro values in the sensor log", "",
            "switch on the motion values in the Monitor (Set up sensor)")
        return None
    gc, k, _, bias = best
    gs = 1.0 if k > 0 else -1.0
    gser = ser[gc]
    moving = [r for r in rig if abs(r["vel"]) > 0.5 and r["act"] in (1, 3)]
    sub = moving[::max(1, len(moving) // 3000)]

    def g_at(t):
        v = gser.at(t)
        return None if v is None else gs * (v - bias)

    # the gyro's delay against the encoder (measured: includes the link)
    def gcost(lag):
        d = [g - r["vel"] for r in sub for g in (g_at(r["t"] + lag),) if g is not None]
        return std(d) if len(d) > 20 else float("inf")
    glag = _best_lag(gcost) or 0.0
    rep["info"]["gyro_axis"] = ("" if gs > 0 else "-") + gc
    rep["info"]["gyro_bias_dps"] = fnum(bias, 4)
    measured("Gyro delay vs the encoder", "%.0f ms" % (glag * 1000),
             "includes the serial link to this PC and the PLC's sampling, not the sensor alone")

    # 1. the gyro's integral against the encoder, every rest-to-rest motion
    errs = []
    for a, b in strokes:
        i = _integral(gser, a["t"] + glag, b["t"] + glag)
        if i is None:
            continue
        d = b["pos"] - a["pos"]
        e = gs * (i - bias * (b["t"] - a["t"])) - d
        errs.append({"d": d, "e": e, "over": abs(e) - (tol_rel * abs(d) + tol_abs)})
    if errs:
        w = max(errs, key=lambda x: x["over"])
        scale = sum(abs(x["d"] + x["e"]) for x in errs) / sum(abs(x["d"]) for x in errs)
        rep["info"]["gyro_integral_scale"] = fnum(scale, 4)
        chk("Gyro adds up", all(x["over"] <= 0 for x in errs),
            "worst %+.3f deg on a %+.1f deg motion; scale %.4f over %d motions" % (w["e"], w["d"], scale, len(errs)),
            "+-(%g %% + %g deg)" % (tol_rel * 100, tol_abs),
            "from standstill to standstill the integrated gyro must give the encoder's angle change: a scale "
            "or bias error adds up here, timing does not")

    # 2. the filter lag: the angle against its own gyro (same frames: exact)
    aser = ser[ang_col]

    def rate_at(t):        # the angle's own rate, over +-20 ms of its own samples
        a0, a1 = aser.at(t - 0.02), aser.at(t + 0.02)
        return None if a0 is None or a1 is None else sign * (a1 - a0) / 0.04

    def fcost(lag):
        d = [ra - g for r in sub for g in (g_at(r["t"] + glag),) if g is not None
             for ra in (rate_at(r["t"] + glag + lag),) if ra is not None]
        return std(d) if len(d) > 20 else float("inf")
    flag = _best_lag(fcost, -0.1, 0.4)
    if flag is not None:
        rep["info"]["filter_lag_ms"] = fnum(flag * 1000, 1)
        lt = float(check["lag_tol_ms"])
        chk("Filter lag", abs(flag) * 1000 <= lt, "angle %.0f ms behind its own gyro" % (flag * 1000),
            "<= %g ms" % lt, "the angle and the gyro come in the same frame, so this is the sensor's own delay "
            "(its filter), exact: a stabilizer acting on the angle acts this much late")
        # 3. the angle's change against its own integrated gyro
        errs2 = []
        for a, b in strokes:
            i = _integral(gser, a["t"] + glag, b["t"] + glag)
            a0, a1 = aser.at(a["t"] + glag + flag), aser.at(b["t"] + glag + flag)
            if i is None or a0 is None or a1 is None:
                continue
            d = sign * (a1 - a0)
            e = gs * (i - bias * (b["t"] - a["t"])) - d
            errs2.append({"d": d, "e": e, "over": abs(e) - (tol_rel * abs(d) + tol_abs)})
        if errs2:
            w = max(errs2, key=lambda x: x["over"])
            chk("Angle vs its own gyro", all(x["over"] <= 0 for x in errs2),
                "worst %+.3f deg on a %+.1f deg motion (%d motions)" % (w["e"], w["d"], len(errs2)),
                "+-(%g %% + %g deg)" % (tol_rel * 100, tol_abs),
                "the sensor's angle must change by what its own gyro integrates to: its fusion filter is "
                "consistent (it does not trade the gyro away for the accelerometer while moving)")

    # 4. the accelerometer: its sideways reading follows r * alpha (needs swings that accelerate)
    if not (acc_tilt and swings and alpha):
        return None
    srows = [r for s in swings for r in s["rows"] if r["t"] in alpha]
    srows = srows[::max(1, len(srows) // 4000)]

    def acc_pairs(lag):
        out = []
        for r in srows:
            a = acc_tilt["at"](r["t"] + lag)
            if a is not None:
                out.append((math.radians(alpha[r["t"]]), math.radians(a - acc_tilt["offset"] - r["pos"]) * G))
        return out

    def acost(lag):
        pr = acc_pairs(lag)
        if len(pr) < 30:
            return float("inf")
        return -abs(linreg([x for x, _ in pr], [y for _, y in pr])[2])
    alag = _best_lag(acost, -0.1, 0.4)
    if alag is None:
        return None
    pr = acc_pairs(alag)
    r_fit, _, rr = linreg([x for x, _ in pr], [y for _, y in pr])
    amax = max(abs(x) for x, _ in pr)
    seen = max(abs(y) for _, y in pr)
    rep["info"]["acc_delay_ms"] = fnum(alag * 1000, 0)
    rep["info"]["lever_arm_m"] = fnum(abs(r_fit), 3)
    rep["info"]["lever_arm_corr"] = fnum(abs(rr), 3)
    measured("Accelerometer delay vs the encoder", "%.0f ms" % (alag * 1000),
             "includes the serial link to this PC and the PLC's sampling, not the sensor alone")
    if seen < 0.1:      # m/s2: under ~0.01 g the swings did not push it enough to say
        rep["notes"].append("The swings pushed the accelerometer sideways by at most %.3f m/s2: too little to "
                            "judge whether it follows the motion (faster accelerations show it)." % seen)
        return None
    lm = float(check.get("lever_m") or 0)
    ok = abs(rr) >= 0.9
    lim = "correlation >= 0.9"
    val = "r = %.3f m fitted, correlation %.3f" % (abs(r_fit), abs(rr))
    if lm > 0:
        ltol = float(check["lever_tol"]) / 100.0
        ok = ok and abs(abs(r_fit) - lm) <= ltol * lm
        lim += ", r = %g m +- %g %%" % (lm, ltol * 100)
    chk("Accelerometer follows the motion", ok, val, lim,
        "on the arm the accelerometer is pushed sideways by r x the angular acceleration: its reading must "
        "follow that, swiftly and in step (r is the distance from the shaft to the sensor)")
    wmax = max(abs(r["vel"]) for s in swings for r in s["rows"])
    cen = abs(r_fit) * math.radians(wmax) ** 2
    if cen < 0.1:
        rep["notes"].append("The pull toward the shaft (r x omega^2) was at most %.3f m/s2 here: too small to "
                            "check on this rig." % cen)
    return {"r": abs(r_fit) if r_fit == r_fit else 0.0, "lag": alag, "at": acc_tilt["at"],
            "offset": acc_tilt["offset"], "alpha": alpha}


def _latency(series, sign, rows):
    """The time shift (s) that best lines the sensor's angle up with the axis over these rows:
    5 ms steps over -300 .. +500 ms, then 1 ms around the best. At most ~4000 rows are used."""
    step = max(2, len(rows) // 4000)
    sub = rows[::step]

    def cost(lag):
        d = []
        for r in sub:
            v = series.at(r["t"] + lag)
            if v is not None:
                d.append(sign * v - r["pos"])
        return std(d) if len(d) > 20 else float("inf")
    best = min([i * 0.005 for i in range(-60, 101)], key=cost)
    if math.isinf(cost(best)):
        return float("inf")
    return min([best + i * 0.001 for i in range(-5, 6)], key=cost)


def _clock(t):
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _frozen(vals):
    """A reading that repeats the same value for most samples (held, stale)."""
    if len(vals) < 20:
        return False
    same = sum(1 for a, b in zip(vals, vals[1:]) if a == b)
    return same > 0.8 * (len(vals) - 1)


def _gnorm(ser, rows):
    vals = []
    for r in rows:
        a = [ser[c].at(r["t"]) for c in ("acc_x", "acc_y", "acc_z")]
        if None not in a:
            vals.append(math.sqrt(sum(x * x for x in a)))
    return mean(vals) if vals else None


def _acc_tilt(ser, holds, ang_col, sign, check):
    """The accelerometer's own tilt about the axis that turns: atan2(across, gravity), where
    'gravity' is the acceleration axis that carries most of 1 g at rest and 'across' is the
    other one that follows the angle best (and which way)."""
    if not (ser["acc_x"] and ser["acc_y"] and ser["acc_z"]):
        return None
    pts = []
    settle = float(check["settle_s"])
    for s in holds:
        rows = [r for r in s["rows"] if r["t"] >= s["rows"][0]["t"] + settle] or s["rows"]
        pts += rows[::5]
    first = [r for r in holds[0]["rows"]]
    rest = {}
    for c in ("acc_x", "acc_y", "acc_z"):
        v = [x for x in (ser[c].at(r["t"]) for r in first) if x is not None]
        rest[c] = mean(v) if v else 0.0
    q = max(rest, key=lambda c: abs(rest[c]))
    if abs(rest[q]) < 0.7:
        return None
    sq = 1.0 if rest[q] > 0 else -1.0
    best = None
    for p in ("acc_x", "acc_y", "acc_z"):
        if p == q:
            continue
        xs, ys = [], []
        for r in pts:
            a, b = ser[p].at(r["t"]), ser[q].at(r["t"])
            if a is None or b is None:
                continue
            xs.append(r["pos"])
            ys.append(math.degrees(math.atan2(a, sq * b)))
        k, _, rr = linreg(xs, ys)
        if not math.isnan(k) and (best is None or abs(rr) > abs(best[2])):
            best = (p, k, rr)
    if best is None or abs(best[2]) < 0.9:
        return None
    p, k, _ = best
    sg = 1.0 if k > 0 else -1.0

    def at(t):
        a, b = ser[p].at(t), ser[q].at(t)
        return None if a is None or b is None else sg * math.degrees(math.atan2(a, sq * b))

    # its zero: against the axis over the first hold
    d = [v - r["pos"] for r in first for v in (at(r["t"]),) if v is not None]
    return {"name": "%satan2(%s, %s%s)" % ("" if sg > 0 else "-", p, "" if sq > 0 else "-", q), "at": at,
            "offset": mean(d) if d else 0.0}


def _gyro_map(ser, rows, tau):
    best = None
    for c in ("gyro_x", "gyro_y", "gyro_z"):
        if not ser[c]:
            continue
        xs, ys = [], []
        for r in rows:
            v = ser[c].at(r["t"] + tau)
            if v is not None:
                xs.append(r["vel"])
                ys.append(v)
        k, _, rr = linreg(xs, ys)
        if not math.isnan(k) and (best is None or abs(rr) > abs(best[2])):
            best = (c, k, rr)
    if best is None:
        return None
    c, k, rr = best
    sg = 1.0 if k > 0 else -1.0
    return {"name": "%s%s" % ("" if sg > 0 else "-", c), "sign": sg, "gain": abs(k), "corr": abs(rr),
            "at": ser[c].at}


def _creep_cause(h, check):
    """Why a hold's reading moved: the encoder moved (the rig), the raw accelerometer moved with
    it (the arm or the mount turned, the motor did not), or neither did (the sensor's filter)."""
    d = h["drift"]
    if abs(d) <= check["drift_tol"]:
        return ""
    if abs(h.get("axis_moved") or 0) > abs(d) / 2:
        return "the axis moved too"
    am = h.get("acc_moved")
    if am is None:
        return ""
    if abs(am - d) < abs(d) / 2:
        return "its accelerometer moved with it: the arm or the mount turned, not the motor"
    if abs(am) < abs(d) / 3:
        return "the encoder and its own accelerometer stayed still: the sensor's filter"
    return ""


def _creep_note(rep, check):
    """After a move, does the reading creep on in the direction of that move (a filter that keeps
    a wrong gyro offset learnt while moving)?"""
    hs = rep["holds"]
    rows = []
    for a, b in zip(hs, hs[1:]):
        mv = b["target"] - a["target"]
        if abs(mv) > 1 and b.get("creep") is not None and abs(b["drift"]) > check["drift_tol"] \
                and "filter" in _creep_cause(b, check):
            rows.append((mv, b))
    if len(rows) >= 2 and all((mv > 0) == (h["creep"] > 0) for mv, h in rows):
        worst = max(rows, key=lambda x: abs(x[1]["creep"]))[1]
        rep["notes"].append(
            "After %d moves the sensor's angle kept creeping in the direction of the move (up to %.3f deg/s, "
            "%+.3f deg over a hold at %g deg) while the encoder and the sensor's own accelerometer stood still: "
            "the sensor's filter, not the rig. Its gyro offset after a move may be wrong; run the Static "
            "accuracy test (60 s holds) to see how long it takes to settle." % (
                len(rows), abs(worst["creep"]), worst["drift"], worst["target"]))


def _alpha(rig):
    """The axis' angular acceleration (deg/s2) at each rig sample, from its speed over about
    +-50 ms (the inner samples only: the first and last have no neighbour on one side)."""
    _central(rig, "vel", "_acc")
    return {r["t"]: r["_acc"] for r in rig[1:-1]}


def _plot(rig, ser, ang_col, sign, offset, tau, gyro, acc_fit=None, n=1500):
    step = max(1, len(rig) // n)
    t0 = rig[0]["t"]
    p = {"t": [], "axis": [], "sensor": [], "err": [], "vel": [], "gyro": [], "dvel": [],
         "acc": [], "sacc": [], "dacc": [], "cmd": [], "cvel": [], "cacc": [], "ferr": [], "act": [],
         "sacc_from": ""}
    if "_cacc" not in rig[len(rig) // 2]:
        _central(rig, "cvel", "_cacc")
    alpha = acc_fit["alpha"] if acc_fit else _alpha(rig)
    if acc_fit and acc_fit["r"] > 0.005:
        p["sacc_from"] = "accelerometer sideways / r (r = %.3f m)" % acc_fit["r"]
    elif gyro:
        p["sacc_from"] = "the gyro's change"

    def sensor_acc(t):
        if acc_fit and acc_fit["r"] > 0.005:
            a = acc_fit["at"](t + acc_fit["lag"])
            if a is None:
                return None
            # the tilt the sideways push shows (deg), back to the push (m/s2), then / r: deg/s2
            pos_t = _pos_at(rig, t)
            if pos_t is None:
                return None
            return math.degrees(math.radians(a - acc_fit["offset"] - pos_t) * G / acc_fit["r"])
        if gyro:
            g0, g1 = gyro["at"](t + gyro["lag"] - 0.02), gyro["at"](t + gyro["lag"] + 0.02)
            return None if g0 is None or g1 is None else gyro["sign"] * (g1 - g0) / 0.04
        return None
    for r in rig[::step]:
        v = ser[ang_col].at(r["t"] + tau)
        p["t"].append(round(r["t"] - t0, 3))
        p["axis"].append(round(r["pos"], 4))
        p["sensor"].append(None if v is None else round(sign * v - offset, 4))
        p["err"].append(None if v is None else round(sign * v - offset - r["pos"], 4))
        p["vel"].append(round(r["vel"], 3))
        g = gyro["at"](r["t"] + gyro["lag"]) if gyro else None
        p["gyro"].append(None if g is None else round(gyro["sign"] * g, 3))
        p["dvel"].append(None if g is None else round(gyro["sign"] * g - r["vel"], 3))
        al = alpha.get(r["t"])
        sa = sensor_acc(r["t"])
        p["acc"].append(None if al is None else round(al, 2))
        p["sacc"].append(None if sa is None else round(sa, 2))
        p["dacc"].append(None if al is None or sa is None else round(sa - al, 2))
        p["cmd"].append(round(r["cmd"], 4))
        p["cvel"].append(round(r["cvel"], 3))
        p["cacc"].append(round(r.get("_cacc") or 0.0, 2))
        p["ferr"].append(round(r["cmd"] - r["pos"], 4))
        p["act"].append(r["act"])
    return p


SETTLE_DEG = 0.01      # an axis within this of its end point has settled (its encoder noise: ~0.004 deg)


def _follow(rig):
    """How the drive follows its command, from the commanded position the PLC logs with every
    10 ms sample. Per group (each swing set; the moves between holds; the holds): the command's
    largest speed and acceleration, the largest following error (command - axis), and at every
    end where the command stops after a stroke of 0.5 deg or more: how far the axis runs past the
    end point (overshoot), how long until it stays within SETTLE_DEG of it (settle), or that the
    next move began first (not settled). None for a log not sampled every 10 ms."""
    n = len(rig)
    if n < 50:
        return None
    dts = sorted(rig[i + 1]["t"] - rig[i]["t"] for i in range(0, n - 1, max(1, n // 500)))
    if dts[len(dts) // 2] > 0.03:
        return None
    _central(rig, "cvel", "_cacc")
    groups = {}

    def grp(r):
        key = ("swing set", r["run"]) if r["act"] == 3 else ("moves", 0) if r["act"] == 1 else ("holds", 0)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"kind": key[0], "run": key[1] if key[0] == "swing set" else None, "vmax": 0.0,
                               "amax": 0.0, "ferr": 0.0, "ferr_t": None, "ends": 0, "overshoot": 0.0,
                               "settle_ms": None, "unsettled": 0, "rest_ms": []}
        return g
    for r in rig:
        g = grp(r)
        g["vmax"] = max(g["vmax"], abs(r["cvel"]))
        g["amax"] = max(g["amax"], abs(r.get("_cacc") or 0.0))
        fe = r["cmd"] - r["pos"]
        if abs(fe) > abs(g["ferr"]):
            g["ferr"], g["ferr_t"] = fe, r["t"]
    # the command as logged = axis + following error in 0.0001 deg steps: at rest it wobbles by
    # up to 0.0001 deg, so it moves when it changes by more than 0.0002 deg in a sample
    moving = [False] + [abs(rig[i]["cmd"] - rig[i - 1]["cmd"]) > 2e-4 for i in range(1, n)]
    start = rig[0]["cmd"]
    i = 1
    while i < n:
        if not (moving[i - 1] and not moving[i]):
            i += 1
            continue
        j = i - 1                       # the command reached its end point here
        m = i
        while m < n and not moving[m]:
            m += 1                      # [j, m): the command rests at e
        e = rig[j]["cmd"]
        if abs(e - start) >= 0.5 and rig[j]["act"] in (1, 3):
            d = 1.0 if e > start else -1.0
            g = grp(rig[j])
            g["ends"] += 1
            win = rig[j:m]
            g["overshoot"] = max(g["overshoot"], max(d * (r["pos"] - e) for r in win))
            g["rest_ms"].append((win[-1]["t"] - rig[j]["t"]) * 1000.0)
            out = [k for k, r in enumerate(win) if abs(r["pos"] - e) > SETTLE_DEG]
            if out and out[-1] == len(win) - 1 and m < n:
                g["unsettled"] += 1     # still off the end point when the next move began
            elif out and out[-1] < len(win) - 1:
                ms = (win[out[-1] + 1]["t"] - rig[j]["t"]) * 1000.0
                g["settle_ms"] = ms if g["settle_ms"] is None else max(g["settle_ms"], ms)
            elif not out:
                g["settle_ms"] = g["settle_ms"] or 0.0
        start = e
        i = m
    order = {"holds": 0, "moves": 1, "swing set": 2}
    out = []
    for g in sorted(groups.values(), key=lambda g: (order[g["kind"]], g["run"] or 0)):
        rest = sorted(g.pop("rest_ms"))
        g["rest_ms"] = fnum(rest[len(rest) // 2], 0) if rest else None
        for k, nd in (("vmax", 1), ("amax", 0), ("ferr", 4), ("overshoot", 4)):
            g[k] = fnum(g[k], nd)
        g["settle_ms"] = fnum(g["settle_ms"], 0) if g["settle_ms"] is not None else None
        g.pop("ferr_t")
        out.append(g)
    return out


def _follow_report(rig, rep, measured):
    fol = _follow(rig)
    if not fol:
        return
    rep["follow"] = fol
    mv = [g for g in fol if g["kind"] != "holds"]
    hd = [g for g in fol if g["kind"] == "holds"]
    if not mv:
        return
    w = max(mv, key=lambda g: abs(g["ferr"]))
    name = "swing set %d" % w["run"] if w["kind"] == "swing set" else "the moves between holds"
    measured("Following error", "largest %+.3f deg (%s: %g deg/s, %g deg/s2)%s" % (
        w["ferr"], name, w["vmax"], w["amax"],
        "; at rest at most %.4f deg" % abs(hd[0]["ferr"]) if hd else ""),
        "the commanded minus the actual position, every 10 ms. The AKD faults (F439) when it passes "
        "the drive's own limit (PL.ERRFTHRESH): compare the two")
    ends = sum(g["ends"] for g in mv)
    if ends:
        o = max(mv, key=lambda g: g["overshoot"])
        measured("Overshoot at the ends", "largest %.4f deg past the end point (%d ends)" % (o["overshoot"], ends),
                 "how far the axis runs on past where its command stopped. Ringing, or a loose position "
                 "loop, shows here; a well-tuned drive stays within its encoder noise (~0.004 deg)")
        uns = sum(g["unsettled"] for g in mv)
        st = [g["settle_ms"] for g in mv if g["settle_ms"] is not None]
        rest = [g["rest_ms"] for g in mv if g["rest_ms"] is not None]
        if uns:
            val = "%d of %d ends still more than %g deg off when the next move began (the command rests " \
                  "about %g ms at an end)" % (uns, ends, SETTLE_DEG, min(rest) if rest else 0)
        else:
            val = "every end within %g deg after at most %g ms" % (SETTLE_DEG, max(st) if st else 0)
        measured("Settling at the ends", val,
                 "the time from the command's stop until the axis stays within %g deg of the end point. "
                 "Seen every 10 ms: ringing faster than ~25 Hz does not show; the AKD's scope sees it"
                 % SETTLE_DEG)


def _pos_at(rig, t, _cache={}):
    """The axis position at time t (linear between the rig's samples)."""
    key = id(rig)
    if _cache.get("key") != key:
        _cache.clear()
        _cache.update(key=key, ts=[r["t"] for r in rig])
    ts = _cache["ts"]
    i = bisect.bisect_left(ts, t)
    if i <= 0 or i >= len(ts):
        return None
    a, b = rig[i - 1], rig[i]
    k = (t - a["t"]) / (b["t"] - a["t"]) if b["t"] > a["t"] else 0.0
    return a["pos"] + (b["pos"] - a["pos"]) * k


def report_text(rep, rig_name, sensor_name):
    """The report as plain text (saved beside the logs)."""
    L = ["SST810 rig test report", "======================", "",
         "Test:       %s" % rep["info"].get("test", "-"),
         "Rig log:    %s" % rig_name, "Sensor log: %s" % sensor_name, "", rep["verdict"], ""]
    for c in rep["checks"]:
        L.append("%-28s %-5s %s   (limit %s)" % (c["name"], "PASS" if c["result"] else "FAIL", c["value"], c["limit"]))
    if rep.get("measured"):
        L += ["", "Measured, not judged:"]
        for m in rep["measured"]:
            L.append("  %-28s %s   (%s)" % (m["name"], m["value"], m["why"]))
    L += ["", "Holds (deg; noise = spread around the creep; creep in deg/s):",
          "  run  target     axis   sensor      err    noise    drift    creep   result"]
    for h in rep["holds"]:
        L.append("  %3d  %6.2f  %7.3f  %7.3f  %+7.3f  %7.4f  %+7.4f  %s   %s" % (
            h["run"], h["target"], h["axis"], h["sensor"], h["err"], h["noise"], h["drift"],
            "%+7.4f" % h["creep"] if h.get("creep") is not None else "      -",
            "PASS" if h["pass"] else "FAIL"))
    if rep["swings"]:
        L += ["", "Swings:", "  run   A deg  vmax deg/s  p99 err  max err  amplitude  other p99  drift  "
              "rate p99 deg/s  acc-tilt p99   result"]
        d = lambda v, f: "-" if v is None else f % v  # noqa: E731
        for s in rep["swings"]:
            L.append("  %3d  %6.2f  %10.1f  %7.3f  %7.3f  %9s  %9s  %5s  %14s  %12s   %s" % (
                s["run"], s["amp"], s["vmax"], s["p99"], s["max"], d(s.get("gain"), "%.4f"),
                d(s.get("cross_p99"), "%.3f"), d(s.get("drift"), "%+.3f"), d(s["rate_p99"], "%.2f"),
                d(s["acc_tilt_p99"], "%.3f"), "not judged (fast)" if s["pass"] is None else
                "PASS" if s["pass"] else "FAIL"))
    if rep.get("follow"):
        L += ["", "How the axis follows its command (every 10 ms; following error = command - axis, deg):",
              "  what          cmd vmax  cmd amax  follow err  ends  overshoot  settle ms  not settled  rest ms"]
        d = lambda v, f: "-" if v is None else f % v  # noqa: E731
        for g in rep["follow"]:
            L.append("  %-12s  %8.1f  %8.0f  %+10.4f  %4d  %9.4f  %9s  %11d  %7s" % (
                g["kind"] + (" %d" % g["run"] if g["run"] else ""), g["vmax"], g["amax"], g["ferr"], g["ends"],
                g["overshoot"], d(g["settle_ms"], "%.0f"), g["unsettled"], d(g["rest_ms"], "%.0f")))
    if rep.get("long_holds"):
        L += ["", "Long holds (sensor - axis, 10-minute means, deg):"]
        for x in rep["long_holds"]:
            L.append("  at %g deg for %.1f h: first %+.4f, last %+.4f, range %.4f" % (
                x["target"], x["hours"], x["first"], x["last"], x["range"]))
            L.append("    " + " ".join("%+.4f" % m for m in x["means"]))
    L += ["", "Details:"]
    for k, v in rep["info"].items():
        L.append("  %-22s %s" % (k, v))
    if rep["notes"]:
        L += ["", "Notes:"] + ["  - " + n for n in rep["notes"]]
    return "\r\n".join(L) + "\r\n"
