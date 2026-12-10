# SST810 rig: does the inclinometer hold its angle, and do its readings make sense?

A practical check of a Vigor SST810 / SST811 dynamic inclinometer on one servo axis, not a lab
test. The axis (an AKD on EtherCAT, robocnc) turns the sensor through known angles; its drive
feedback is the reference. The sensor is read by the rig's screen (**SST810 Rig**) on its COM port;
the PLC never talks to the sensor.

| folder | what |
|---|---|
| `robostudio/` | the RoboStudio project: one AKD axis `ROLL`, axis_id 0, degrees, +-35 deg, 60 deg/s, 400 deg/s2, no I/O cards |
| `roboplc/` | the RoboPLC program (the rig): bring-up, the test plan, the axis' position and speed for the UI |
| `ui/` | **SST810 Rig**, the rig's screen (Windows installer): one Start, the rest automatic (finds the sensor, switches the rig on, enables, runs, compares); the live axis, inclinometer and difference; a live table of every hold; what happened and why |

## What it checks

The sensor does not have to sit on the motor shaft: every point of a rigid body turns by the same
angle at the same rate, so its **angle** and **gyro rate** must equal the axis' wherever it is
mounted. Only the **accelerations** see the lever arm (r x alpha sideways, r x omega^2 toward the
shaft), and the comparison uses that: it estimates the lever arm from the data (check it against
the real mount), and it compares the sensor's angle with the raw accelerometer's tilt while
swinging (a real dynamic sensor rejects the sideways acceleration; a fake one is just as wrong).

A test is a plan (holds at a list of angles; swing sets: back and forth between +A and -A, N
cycles, with a speed and an acceleration, then a hold at 0; a return hold at 0), its limits and
how it is logged. The UI keeps several and runs the one selected. What every test judges:

| Check | Default limit | Catches |
|---|---|---|
| Sensor stream | >= 90 Hz, no gaps | link problems |
| Sensor frames: every frame counted against 100 Hz over the test, corrupt frames counted | none missing (+-0.02 % for the clocks), none corrupt | lost or garbled frames (the ASCII output has no frame counter or checksum, so only the count shows a loss) |
| Axis samples: every 10 ms PLC sample logged, each with a running count | none missed | a poll that came too late (the PLC keeps its last 16 samples) |
| Angle scale | 1 +- 3 % | gross scale error, sensor axis not along the shaft |
| Holds: angle (zero = the first hold) | +-0.10 deg (includes the motor feedback's own error) | wrong reading, scale error |
| Holds: noise (spread around the hold's straight-line trend) / steady (change within a hold) | 0.02 deg 1 sigma / 0.05 deg | noisy output / creeping output; the creep's rate is listed per hold (deg/s) and its cause named: the encoder moved (the rig), the raw accelerometer moved with it (the arm or mount), or neither (the sensor's filter) |
| Holds: same angle again (from above, from below) | the hold limit | hysteresis, repeatability |
| Zero after the motion | the hold limit | a zero that moves |
| Long-term drift (holds of 30 min or more) | range of the 10-min means <= 0.05 deg | slow drift; at an angle only = scale drift |
| Accelerometer at rest: \|a\|, its tilt vs the axis | 1 +- 0.03 g, +-0.3 deg | broken or wrong-unit accelerometer |
| Gyro at rest | <= 0.5 deg/s | gyro offset |
| Swings: angle (latency taken out), slow swings only | p99 <= 0.5 deg | slow, filtered or accelerometer-only angle |
| Swings: amplitude, slow swings only | 1 +- 2 % | a filter that rounds the motion (most at slow periods) |
| Swings: steady over time (sets of 5 min or more) | +-0.25 deg | error growing during a long roll |
| Gyro rate, slow swings only | gain 1 +- 5 %, correlation >= 0.98 | wrong gyro scale or axis |
| Acceleration rejection (the stress test) | raw accelerometer >= 1 deg and >= 3 x the sensor | a "dynamic" angle that is not |
| Gyro adds up: the gyro integrated over each move = the axis' change | +-(1 % + 0.05 deg) | a gyro that misses or adds rotation (scale, clipping, dropped samples) |
| Angle vs its own gyro: the sensor's angle change = its own gyro, integrated | +-(1 % + 0.05 deg) | angle and gyro that disagree (a filter that pulls the angle away) |
| Filter lag: the sensor's angle behind its own gyro (same frames, exact) | <= 20 ms | a Kalman filter that delays the angle |
| Accelerometer follows the motion: its sideways reading vs r x alpha of the arm | correlation >= 0.9 (r within 15 % of the lever arm, if entered) | an accelerometer that does not see the motion, or a wrong axis |

The motion checks compare whole moves, rest to rest, so the PC's time stamps do not enter: the
integral of the gyro over a move must equal the angle the axis turned, whatever the timing. A move counts
only when the axis rests at each end at least twice the sensor's latency (so the sensor has
stopped too); the quick back-and-forth of a swing usually does not, the moves between holds do. The
delays of the gyro and the accelerometer against the axis are measured and listed, not judged
(they include the serial link and the PLC's sampling).

**How the axis follows its command** (the drive alone, no sensor; measured, not judged): the PLC
logs the commanded position with every 10 ms sample, so the result lists per swing set (and for
the moves between holds) the command's top speed and acceleration, the largest following error
(command - axis), and at every end where the command stops: how far the axis runs past the end
point (overshoot), how long until it stays within 0.01 deg of it, or that the next move began
first. The figure draws the command beside the axis (tick **command**; the **Follow** pane is the
following error). A smooth command with a rippling or ringing axis is the drive's tuning; the
AKD faults (F439) when the following error passes its own limit (`PL.ERRFTHRESH`). Ringing faster
than about 25 Hz does not show at 10 ms: the AKD's scope (Workbench) sees it.

Only what the rig can prove is judged. The reference is real: the drive follows with small
deviations and the PC's time stamps jitter by a few ms. So a swing is judged only up to 31 deg/s and
110 deg/s2 (there the timing error stays under ~0.15 deg and the arm hardly bends); faster swings,
the latency (it includes the serial link to the PC and the PLC's sampling) and the other angle
while swinging (the arm may wobble sideways) are **measured, not judged** and listed apart in the
report. The rig's errors only add to the measured error: a PASS holds, a FAIL may be the rig (look
at the plot, run it again).

## The validation program

The standard tests, quick ones first, the overnight ones last (edit, copy or delete them on the
screen; the limits are per test). **Run all tests** runs every test marked "Part of Run all tests"
(in the test editor), the shortest first: Acceleration stress, Ship roll, Static accuracy,
Endurance roll, Drift (about 25.5 h in all). Two are left out: the Quick check (Static accuracy and
Ship roll cover all it does) and the Second axis (the sensor is turned by hand first).

| Test | About | What it proves |
|---|---|---|
| Quick check | 3 min | alive, right, plausible: before every session, for every new unit |
| Static accuracy | 13 min | 0 .. +-30 deg in 10 deg steps up and down, 60 s each, within 0.1 deg; hysteresis |
| Ship roll | 10 min | swings shaped like a ship's roll (10 and 20 deg at 10 s, 30 deg at 8 s, 20 deg at 12 s): angle, amplitude, gyro |
| Acceleration stress | 3 min | fast swings (40 deg/s, 200 deg/s2; the axis allows 60 and 400 once the drive is tuned): the raw accelerometer is off by degrees, the angle 3 x less |
| Second axis | 6 min | the same with the sensor turned 90 deg on the arm (its other angle) |
| Endurance roll | 1 h | 15 deg at 10 s for an hour: no growing error, no stream stop |
| Drift at +-15 deg | 24 h | 3 h at 0, 9 h at +15, 9 h at -15, 3 h at 0, logged as 1 s averages: drift and scale drift |

What this rig cannot prove, and how to cover it: the sideways acceleration of a real ship (0.1 ..
0.2 g lasting seconds, at 8 .. 12 s periods) needs metres of lever arm, not 0.15 m; mount the sensor
low near the roll centre, and in the sea trial log two units at different heights (the same roll,
different accelerations: if their angles differ, the filter leaks acceleration). A long steady
turn tilts any gravity-referenced sensor a little (centripetal acceleration): check it on the trial.
Temperature range, vibration and marine conditions (IEC 60945) are outside the rig.

## Running a test

Once, on the board side:

1. **RoboStudio**: open `robostudio/`, check the placeholders in its note (the AKD's bus address,
   direction, soft limits against the sensor cable), Apply. Switch **start at boot** on for robocnc
   and RoboPLC (System page): from then on the board comes up ready by itself.
2. **RoboPLC Suite**: open `roboplc/`, upload. Upload it again after every update of the rig:
   the screen refuses to start a test when the board's program is older than the screen (the PLC
   lamp turns yellow and the reason is shown).
3. The sensor: set it up with the SST810 Monitor (ASCII continuous output, 100 Hz, motion values
   on, 115200 baud), then close the Monitor (one program per COM port). Power it at least 20
   minutes before a test (warm-up).

Then everything is on the **SST810 Rig** screen, and automatic:

- At the top: the **axis** angle, the **inclinometer** angle and their **difference**, live. The
  inclinometer angle shown is the one that follows the axis (X or Y, either sign), learnt from
  the first motion and kept.
- Pick a test and press **Start**, or press **Run all tests** (it shows the list and the total
  time first). The screen finds the sensor (the port of last time, else every serial port in
  turn), switches the rig on, enables the axis, waits for it to stand still and runs the test;
  Run all runs the tests one after the other. **No reference is needed**: the comparison takes its zero
  from the first hold, so where the drive's zero lies does not matter.
- While it runs: what it does now, a live figure and a live table, one row per hold and swing set
  with its error against the first hold. Those are seen 5 times a second; PASS/FAIL comes from the
  full 100 Hz logs when the test ends.
- The figure has three panes: **position** (deg), **speed** (deg/s) and **acceleration** (deg/s2),
  each with the axis, the sensor and their difference (right scale): 9 curves. The buttons Pos,
  Vel, Acc and All show one pane or all; the boxes switch single curves (kept for next time). The
  sensor's speed is its gyro; its acceleration is the gyro's change live, and the accelerometer's
  sideways reading (r x alpha, r fitted) in the result. The curves are averaged over short time
  bins, not single samples, so speed and acceleration are continuous even when the motion is
  wobbly.
- It stops by itself, and says why, when: the axis does not move, the axis does not follow its
  command (more than 1.5 deg behind), the sensor does not follow the axis at rest (more than 3 deg
  away: loose), the sensor stream is lost for 2 s, the PLC link is lost for 10 s, the drive loses
  its enable, or a move does not arrive. **Stop** ends the test (and Run all) at once; the
  finished tests keep their results.
- **What happened** lists every step with its time: started, the rig switched on, the axis
  enabled, could not start (and why), stopped (and why), PASS/FAIL.
- Under the live values: the corrupt sensor frames and the axis samples taken and missed, counted
  from the start.
- The result (checks, plots, details) and the files are in Documents\SST810 Rig
  (rig-<date>.csv, sensor-<date>.csv with sensor-<date>.json = its frame counts, report-<date>.txt). The rig stays on and enabled after a
  test, ready for the next Start.
- **Settings** (folded at the bottom): the PLC's address and the test editor. A built-in test you
  have not changed always takes the defaults of the installed version; one you saved in the editor
  stays as you saved it.

The reference is the drive's **actual** position (POSIN, the AKD's `PL.FB`), never the command,
so the drive's lag does not count against the sensor. The axis' **speed** is taken from that
position (central difference over the PLC's own sample times), not from the drive's speed
(VELIN): on the AKD that jumps by +-100 deg/s at standstill (one encoder step per sample); it is
logged (`vel_dps`) but not used.

The axis is logged at the PLC's scan rate, every 10 ms: the PLC keeps its last 16 samples (each
with its board time, its following error, a running count and the test's segment), and the UI,
polling every 50 ms, logs each one once, with its commanded position (`cmd_deg`). The sensor is logged at its own 100 Hz: Windows' serial driver keeps the bytes
between reads, so none are lost while the UI waits; a frame's PC time is spread evenly over each
read. Both logs carry this PC's clock; the PLC stamps every axis sample with the board's time, and the
UI maps that to the PC's clock (the fastest poll of the last 10 s), so the poll's delay does not
land in the comparison. The remaining constant delay is measured as the latency.

## The register contract (:502)

`ui/rigui/contract.py` is the one definition: holding registers 100..143 the UI writes
(heartbeat, command, the plan), 200..227 the PLC writes (state, position, speed, board time,
the sample count) and 230..309 its last 16 axis samples (5 words each: position, the low word
of the board time, the following error in 0.0001 deg, the segment).
`ui/tools/gen_project.py` writes them into `roboplc/project.json` as located globals
(`--check` in the builds). Commands: 1 on, 2 off, 3 enable, 4 disable, 5 reference, 6 start,
7 stop, 8 go to, 9 clear fault, 10 reset. The PLC refuses what it cannot do and says why.

## Building and testing

- `roboplc/tests/run.sh`: compiles the PLC program (the Suite's headless build) and builds
  `sim_server`, the program with a simulated robocnc on a Modbus/TCP port (trapezoid moves,
  feedback 2 ms late).
- `ui/tests/e2e.py <sim_server>`: the UI against it and a streaming fake sensor that follows the
  axis (`ui/tests/stream_sensor.py`, over TCP): the gates, a short plan run, logged and compared to
  a PASS, the comparison against synthetic sensor logs (a wrong scale, an accelerometer-only
  "angle" and a stuck output must fail), an operator stop and a lost sensor. Run both outside `/mnt/c`
  (copy `ui/` to a scratch folder).
- `ui/tests/test_long_drift.py`: the long-hold drift judgement on synthetic 1 s-averaged logs (a
  steady sensor passes, one creeping 0.1 deg over 2 h at +15 deg fails).
- `ui/installer/build-installer.sh`: the Windows installer `ui/installer/Output/SST810-Rig-Setup-<ver>.exe`
  (its own Python and pyserial; per-user, no admin rights).
- Trying the UI on a PC without a board: run `sim_server 15502`, then
  `python3 ui/server.py --port 8096` with `plc_host` 127.0.0.1, `plc_port` 15502.
