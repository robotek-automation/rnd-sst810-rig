# SST810 rig: does the inclinometer hold its angle, and do its readings make sense?

A practical check of a Vigor SST810 / SST811 dynamic inclinometer on one servo axis, not a lab
test. The axis (an AKD on EtherCAT, robocnc) turns the sensor through known angles; its drive
feedback is the reference. The sensor is read by the rig's screen (**SST810 Rig**) on its COM port;
the PLC never talks to the sensor.

| folder | what |
|---|---|
| `robostudio/` | the RoboStudio project: one AKD axis `ROLL`, axis_id 0, degrees, +-35 deg, 60 deg/s, 400 deg/s2, no I/O cards |
| `roboplc/` | the RoboPLC program (the rig): bring-up, the test plan, the axis' position and speed for the UI |
| `ui/` | **SST810 Rig**, the rig's screen (Windows installer), one step after the other: 1 sensor (connect, check the stream), 2 rig (switch on, enable, reference), 3 test (the plan, Start / Stop), 4 data (both logs), 5 compare, 6 result |

## What it checks

The sensor does not have to sit on the motor shaft: every point of a rigid body turns by the same
angle at the same rate, so its **angle** and **gyro rate** must equal the axis' wherever it is
mounted. Only the **accelerations** see the lever arm (r x alpha sideways, r x omega^2 toward the
shaft), and the comparison uses that: it estimates the lever arm from the data (check it against
the real mount), and it compares the sensor's angle with the raw accelerometer's tilt while
swinging (a real dynamic sensor rejects the sideways acceleration; a fake one is just as wrong).

1. **Holds** at a list of angles (default 0, 10, 20, 30, 0, -10, -20, -30, 0; 30 s each): the
   reading matches the axis within the threshold (0.10 deg), is quiet (1 sigma <= 0.02 deg) and
   does not creep (<= 0.05 deg in a hold); the last 0 matches the first; at rest |a| = 1 g, the
   accelerometer's tilt agrees, the gyro reads about 0.
2. **Swings**: back and forth between +A and -A, N cycles, at a few speeds (ordinary moves: the axis
   stops for a moment at each end); then a hold at 0. The angle follows the axis (latency taken
   out, p99 error <= 0.5 deg), the gyro reads the axis speed (gain 1 +- 5 %), the output is alive.
3. **Return** hold at 0.

Also: the angle's scale (a sensor turned 1 deg must read 1 deg: off = a scale error or a sensor
axis not parallel to the shaft), the stream (>= 90 Hz, no gaps), the latency (0 .. 200 ms).
Every threshold is set on the screen; the report says PASS / FAIL per check, with the holds and
swings in tables and two plots, and is saved beside the logs (Documents\SST810 Rig).

## Running a test

1. **RoboStudio**: open `robostudio/`, check the placeholders in its note (the AKD's bus address,
   direction, gear ratio, soft limits against the sensor cable), set the homing method so that
   Reference makes the levelled rig 0 deg, Apply. **RoboPLC Suite**: open `roboplc/`, upload.
2. The sensor, once: set it up with the SST810 Monitor (ASCII continuous output, 100 Hz, motion
   values on, 115200 baud), then close the Monitor (one program per COM port). Power it at least
   20 minutes before a test (warm-up).
3. **SST810 Rig**, the steps at the top of the screen go green one after the other:
   1. **Sensor**: pick the COM port, **Connect** (the next start connects it again). It must
      stream at >= 90 Hz without gaps, with its accelerometer and gyro values.
   2. **Rig**: the PLC address, Switch on, Enable, Reference.
   3. **Start test** (enabled only when 1 and 2 are green). Both logs open under one name
      (Documents\SST810 Rig\rig-<date>.csv, sensor-<date>.csv). Keep the UI open: without it for
      3 s the PLC stops the test; without the sensor's stream for 2 s the UI stops it.
   4. When the test ends, the logs close and are compared; the **Result** shows PASS / FAIL and
      the report is saved (report-<date>.txt). An earlier test can be compared again (with its
      own sensor log, or with another CSV, e.g. the SST810 Monitor's).

The reference is the drive's **actual** position (POSIN, the AKD's `PL.FB`), never the command,
so the drive's lag does not count against the sensor. The axis' **speed** is taken from that
position (central difference over the PLC's own sample times), not from the drive's speed
(VELIN): on the AKD that jumps by +-100 deg/s at standstill (one encoder step per sample); it is
logged (`vel_dps`) but not used.

Both logs carry this PC's clock; the PLC stamps every axis sample with the board's time, and the
UI maps that to the PC's clock (the fastest poll of the last 10 s), so the poll's delay does not
land in the comparison. The remaining constant delay is measured as the latency.

## The register contract (:502)

`ui/rigui/contract.py` is the one definition: holding registers 100..143 the UI writes
(heartbeat, command, the plan), 200..226 the PLC writes (state, position, speed, board time).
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
- `ui/installer/build-installer.sh`: the Windows installer `ui/installer/Output/SST810-Rig-Setup-<ver>.exe`
  (its own Python and pyserial; per-user, no admin rights).
- Trying the UI on a PC without a board: run `sim_server 15502`, then
  `python3 ui/server.py --port 8096` with `plc_host` 127.0.0.1, `plc_port` 15502.
